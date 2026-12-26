"""Outcome percentages from text and market prices, and market-code resolution."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from src.services._decision_scorer import facade


def compute_outcome_pct_from_text(verification_result: str) -> float | None:
    """Extract percentage value like +3.11% or -8.99% from text."""
    if not verification_result:
        return None
    match = re.search(r"([+-]?\d+\.?\d*)%", verification_result)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _to_date(value: Any) -> date | None:
    f = facade()
    if value is None:
        return None
    if isinstance(value, f.datetime):
        return value.date()
    if isinstance(value, f.date):
        return value
    if isinstance(value, str):
        try:
            return f.datetime.strptime(value[:10], "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def _extract_market_code(asset_id: str) -> str | None:
    """Extract primary market code from a canonical asset_id.

    Uses the same two-level regex as dsa_sync:
      - 3-part ID  CN_FUND_161725  → '161725'
      - 2-part ID  RSU_AMZN        → 'AMZN'
      - Fallback   last _-segment  (legacy / unexpected patterns)
    Strips any trailing '.'-suffixed exchange qualifier (e.g. 'BABA.HK' → 'BABA').
    """
    if not asset_id:
        return None
    # 3-part canonical: PREFIX_TYPE_CODE
    m3 = re.match(r'^[^_]+_[^_]+_(.+)$', asset_id)
    if m3:
        code = m3.group(1).split(".")[0]
        return code or None
    # 2-part canonical: PREFIX_CODE
    m2 = re.match(r'^[^_]+_(.+)$', asset_id)
    if m2:
        code = m2.group(1).split(".")[0]
        return code or None
    # Single token
    return asset_id.split(".")[0] or None


def _resolve_market_codes(db: Any, asset_id: str) -> list[str]:
    """Return candidate market codes for *asset_id*, most-specific first.

    Primary: code derived by regex from the canonical_id (matches dsa_sync logic).
    Secondary (via asset_registry / asset_source_mappings): any source_id associated
    with the same canonical_id — these are the raw broker codes used in market_daily.

    All lookups are defensive: missing tables/columns/rows return an empty list.
    """
    f = facade()
    primary = f._extract_market_code(asset_id)
    candidates: list[str] = []
    if primary:
        candidates.append(primary)

    # Fallback: look up alternative codes from asset_source_mappings
    try:
        rows = db.execute(
            """
            SELECT DISTINCT source_id
            FROM asset_source_mappings
            WHERE canonical_id = ?
              AND source_id IS NOT NULL
              AND TRIM(source_id) != ''
            """,
            [asset_id],
        ).fetchall()
        for (src_id,) in rows:
            code = (src_id or "").split(".")[0].strip()
            if code and code not in candidates:
                candidates.append(code)
    except Exception as exc:
        f.logger.debug("_resolve_market_codes: asset_source_mappings lookup failed for %s: %s", asset_id, exc)

    return candidates


def _lookup_close_price(db: Any, code: str, target_date: date, lookback_days: int = 3) -> float | None:
    f = facade()
    try:
        row = db.execute(
            """
            SELECT close
            FROM market_daily
            WHERE code = ?
              AND date <= ?
              AND date >= ?
            ORDER BY date DESC
            LIMIT 1
            """,
            (code, target_date, target_date - timedelta(days=lookback_days)),
        ).fetchone()
    except Exception as exc:
        f.logger.debug("_lookup_close_price: query failed for code=%s date=%s: %s", code, target_date, exc)
        return None
    if not row or row[0] is None:
        return None
    return float(row[0])


def compute_outcome_to_date(
    db: Any,
    asset_id: str,
    action: str,
    log_date: Any,
) -> "tuple[float, date] | None":
    """Compute interim 'outcome so far' from trade date to the most recent available price.

    baseline = close at or near log_date (7-day lookback, same window as score path).
    latest   = most recent close in [log_date, today]; requires latest_date > log_date.
    pct      = (latest − baseline) / baseline × 100; sign-flipped for sells (same
               convention as compute_outcome_pct_from_prices).

    Returns (pct_rounded_to_4dp, asof_date) or None if any required price is unavailable.
    Never raises.
    """
    f = facade()
    start_date = f._to_date(log_date)
    if not start_date:
        return None
    today = f.date.today()
    if start_date >= today:
        return None

    candidates = f._resolve_market_codes(db, asset_id)
    if not candidates:
        return None

    for code in candidates:
        baseline = f._lookup_close_price(db, code, start_date, lookback_days=7)
        if baseline is None or baseline <= 0:
            continue
        # Fetch most recent close in [start_date, today].
        try:
            row = db.execute(
                """
                SELECT close, date
                FROM market_daily
                WHERE code = ?
                  AND date >= ?
                  AND date <= ?
                ORDER BY date DESC
                LIMIT 1
                """,
                (code, start_date, today),
            ).fetchone()
        except Exception as exc:
            f.logger.debug("compute_outcome_to_date: query failed for code=%s: %s", code, exc)
            continue
        if not row or row[0] is None:
            continue
        latest_price = float(row[0])
        latest_date = f._to_date(row[1])
        # Require a price strictly newer than log_date — no movement yet is not an outcome.
        if latest_date is None or latest_date <= start_date:
            continue
        raw = (latest_price - baseline) / baseline * 100
        action_lower = (action or "").lower()
        if "sell" in action_lower or "卖" in action_lower:
            raw = -raw
        f.logger.debug(
            "compute_outcome_to_date: asset_id=%s code=%s baseline=%.4f latest=%.4f asof=%s → %.4f%%",
            asset_id, code, baseline, latest_price, latest_date, raw,
        )
        return (round(raw, 4), latest_date)

    f.logger.debug(
        "compute_outcome_to_date: no price data for asset_id=%s (tried: %s)",
        asset_id, candidates,
    )
    return None


def compute_outcome_pct_from_prices(
    db: Any,
    row_id: int,
    asset_id: str,
    action: str,
    log_date: Any,
) -> float | None:
    """Estimate outcome_pct from market prices around trade date and +30 days.

    Tries candidate market codes in order (primary extracted code first, then any
    alternative codes from asset_source_mappings) and returns the first match found.
    Returns None honestly when no candidate has price data — never raises.
    """
    f = facade()
    _ = row_id
    start_date = f._to_date(log_date)
    if not start_date:
        return None

    candidates = f._resolve_market_codes(db, asset_id)
    if not candidates:
        return None

    end_date = start_date + timedelta(days=30)
    for code in candidates:
        # lookback_days=7 for BOTH lookups — parity with compute_outcome_to_date.
        # A 3-day lookback here would show a to-date preview for 30 days and then
        # block the trade at maturity when the baseline sits 4-7 days before log_date.
        start_px = f._lookup_close_price(db, code, start_date, lookback_days=7)
        end_px = f._lookup_close_price(db, code, end_date, lookback_days=7)
        if start_px is None or end_px is None or start_px <= 0:
            continue
        # Found a candidate with prices
        raw = (end_px - start_px) / start_px * 100
        action_lower = (action or "").lower()
        if "sell" in action_lower or "卖" in action_lower:
            raw = -raw
        f.logger.debug(
            "compute_outcome_pct_from_prices: asset_id=%s resolved via code=%s → %.4f%%",
            asset_id, code, raw,
        )
        return round(raw, 4)

    f.logger.debug(
        "compute_outcome_pct_from_prices: no price data for asset_id=%s (tried: %s)",
        asset_id, candidates,
    )
    return None


def _extract_trade_ticker(asset_id: str) -> str:
    f = facade()
    return (f._extract_market_code(asset_id) or "").upper()
