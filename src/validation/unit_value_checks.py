"""Integrity check ``holdings_priced_at_market_close`` (BACKLOG C13): unit errors in current values.

``twr_in_range`` compares portfolio value a year apart, so a unit error present at both ends (all US
stocks ×7, say) passes it, and today it covers mainly the house. This check compares each current
priced holding with its own market close instead:

- Rows: the per-asset newest non-shadow row (AGENTS.md Rule 3) with ``quantity > 0`` whose asset id
  is a priced family (``JUDGED_PREFIXES``). Cash, deposits, insurance, property and pension carry no
  close and are not judged.
- Close: matched by code exactly as the price refresh matches it (``dsa_sync._MD_MATCH``), the newest
  close > 0 on or before the row's price date (``price_updated_at``, else ``snapshot_date``) and at most
  ``CLOSE_LOOKBACK_DAYS`` before it (fund quotes can lag weeks; a row stored at that older close still
  agrees with it).
- Rate: the stored dated rate (``money.fx.rate_for_currency``), not the row's own ``fx_rate``, so a
  wrong rate on the row fails too. No stored rate, or an unknown currency, means not judged.
- Fails when ``market_value / quantity`` is outside ``BAND`` × close × rate (×7, ÷7, ×100 fail), or when
  a judged close is outside ``CONTINUITY_BAND`` × the code's previous close (a ×7 close inside
  ``market_daily`` would otherwise agree with a row priced from it).

Advisory: a unit error corrupts today's net worth, but a sync cannot repair it and a stale quote
must not fail a sync.

``CheckResult`` is imported inside the function: ``data_integrity_gate`` imports this module to
register the check, so a module-level import would be circular.
"""
from __future__ import annotations

import logging
from typing import List, Tuple

logger = logging.getLogger(__name__)

NAME = "holdings_priced_at_market_close"
#: Asset-id families that carry a market close (US stocks and ETFs, RSU, CN funds, paper gold).
JUDGED_PREFIXES = ("US_STK_", "RSU_", "CN_FUND_", "ALTS_Paper_Gold")
CLOSE_LOOKBACK_DAYS = 45
BAND = (0.8, 1.25)
CONTINUITY_BAND = (0.5, 2.0)
_MAX_ROWS_IN_DETAILS = 5


def check_holdings_priced_at_market_close(connector):
    """Current priced holdings agree with their market close at the stored dated rate (see module doc)."""
    from src.services.money import fx
    from src.sync.dsa_sync import _MD_MATCH
    from src.validation.data_integrity_gate import CheckResult

    threshold = (f"0 rows outside {BAND[0]}–{BAND[1]} × close × rate; "
                 f"0 closes outside {CONTINUITY_BAND[0]}–{CONTINUITY_BAND[1]} × the previous close")
    families = " OR ".join(f"h.asset_id LIKE '{p}%'" for p in JUDGED_PREFIXES)
    query = f"""
        WITH latest AS (
            SELECT asset_id, MAX(snapshot_date) AS d
            FROM holdings WHERE COALESCE(is_shadow, FALSE) = FALSE GROUP BY asset_id
        ),
        rows AS (
            SELECT h.asset_id, h.source_system, h.quantity, h.market_value, UPPER(COALESCE(h.currency, 'CNY')) AS cur,
                   COALESCE(CAST(h.price_updated_at AS DATE), CAST(h.snapshot_date AS DATE)) AS price_date
            FROM holdings h JOIN latest l ON l.asset_id = h.asset_id AND l.d = h.snapshot_date
            WHERE COALESCE(h.is_shadow, FALSE) = FALSE AND COALESCE(h.quantity, 0) > 0
              AND h.market_value IS NOT NULL AND ({families})
        ),
        matched AS (
            SELECT r.asset_id, r.source_system, r.quantity, r.market_value, r.cur, r.price_date,
                   md.code, md.date AS close_date, md.close,
                   ROW_NUMBER() OVER (PARTITION BY r.asset_id, r.source_system ORDER BY md.date DESC) AS rn
            FROM rows r JOIN market_daily md ON {_MD_MATCH.format(h="r")}
            WHERE md.close > 0 AND md.date <= r.price_date
              AND md.date >= r.price_date - INTERVAL {CLOSE_LOOKBACK_DAYS} DAY
        )
        SELECT m.asset_id, m.source_system, CAST(m.quantity AS DOUBLE), CAST(m.market_value AS DOUBLE), m.cur,
               m.close_date, CAST(m.close AS DOUBLE),
               (SELECT CAST(p.close AS DOUBLE) FROM market_daily p
                 WHERE p.code = m.code AND p.date < m.close_date AND p.close > 0
                 ORDER BY p.date DESC LIMIT 1) AS previous_close
        FROM matched m WHERE m.rn = 1
        ORDER BY m.asset_id, m.source_system
    """
    try:
        rows = connector.execute(query).fetchall()
        candidates = connector.execute(
            f"SELECT COUNT(DISTINCT h.asset_id) FROM holdings h WHERE COALESCE(h.is_shadow, FALSE) = FALSE "
            f"AND COALESCE(h.quantity, 0) > 0 AND ({families})"
        ).fetchone()[0]
    except Exception as exc:  # a partial/test schema without holdings or market_daily
        logger.debug("%s: not readable (%s)", NAME, type(exc).__name__)
        return CheckResult(name=NAME, passed=True, actual_value="skipped", threshold=threshold, skipped=True,
                           details="holdings or market_daily is not readable — check skipped.")

    judged = 0
    no_rate: List[str] = []
    off: List[Tuple[str, str]] = []
    for asset_id, source, qty, value, cur, close_date, close, previous in rows:
        rate = fx.rate_for_currency(connector, cur, close_date)
        if rate is None:
            no_rate.append(asset_id)
            continue
        judged += 1
        ratio = (value / qty) / (close * rate.rate)
        if not BAND[0] <= ratio <= BAND[1]:
            off.append((asset_id, f"{asset_id} ({source}): value/qty is {ratio:.2f} × close {close:g} "
                                  f"on {close_date} × rate {rate.rate:g}"))
        if previous and not CONTINUITY_BAND[0] <= close / previous <= CONTINUITY_BAND[1]:
            off.append((asset_id, f"{asset_id}: close {close:g} on {close_date} is {close / previous:.2f} × "
                                  f"the previous close {previous:g}"))

    unmatched = max(0, int(candidates or 0) - len(rows))
    notes = []
    if no_rate:
        notes.append(f"{len(no_rate)} not judged without a stored rate ({', '.join(no_rate[:3])})")
    if unmatched:
        notes.append(f"{unmatched} without a close within {CLOSE_LOOKBACK_DAYS} days")
    tail = ("; " + "; ".join(notes)) if notes else ""
    if judged == 0:
        return CheckResult(name=NAME, passed=True, actual_value="skipped", threshold=threshold, skipped=True,
                           details=f"No current priced holding with a close to compare{tail} — check skipped.")
    if not off:
        return CheckResult(name=NAME, passed=True, actual_value=0, threshold=threshold,
                           details=f"All {judged} current priced holdings agree with their close{tail}.")
    shown = "; ".join(text for _, text in off[:_MAX_ROWS_IN_DETAILS])
    return CheckResult(
        name=NAME, passed=False, actual_value=len(off), threshold=threshold,
        details=(f"{len(off)} disagreement(s) among {judged} judged rows (first {_MAX_ROWS_IN_DETAILS}): {shown}"
                 f"{tail}. A unit or currency error in a stored value or a stored close."),
    )
