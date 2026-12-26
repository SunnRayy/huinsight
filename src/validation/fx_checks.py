"""Integrity checks over the dated rate store ``fx_daily`` (Program DCY).

``fx_rate_coverage`` — docs/api-specs/fx-rate.md A7. Advisory (not in
``BLOCKING_CHECKS``): a FRED or network outage must not fail a sync.

``holdings_native_value_consistency`` — docs/api-specs/native-values.md A6. Advisory:
native amount, rate and CNY value agree on holdings rows (V212 columns).

``CheckResult`` is imported inside each function: ``data_integrity_gate`` imports
this module to register the check, so a module-level import would be circular.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import List, Optional, Tuple

from src.services.money import fx

logger = logging.getLogger(__name__)

#: First day that must have a rate: the first data month is 2019-11.
COVERAGE_START = date(2019, 11, 1)
_MAX_GAPS_IN_DETAILS = 5


def _has_foreign_exposure(connector) -> bool:
    """True when a holdings row is USD/HKD or a transaction (flow) is in USD/HKD."""
    for table in ("holdings", "transactions"):
        try:
            row = connector.execute(
                f"SELECT 1 FROM {table} WHERE UPPER(COALESCE(currency, '')) IN ('USD', 'HKD') LIMIT 1"
            ).fetchone()
        except Exception as exc:  # table absent on a partial/test schema
            logger.debug("fx_rate_coverage: %s not readable (%s)", table, type(exc).__name__)
            continue
        if row:
            return True
    return False


def _fmt_gap(gap: Tuple[date, date]) -> str:
    first, last = gap
    days = (last - first).days + 1
    return f"{first.isoformat()}..{last.isoformat()} ({days} d)"


def _gaps(connector, pair: str, end: date) -> List[Tuple[date, date]]:
    """Uncovered days: settled history in full, the refetch window by staleness only.

    FRED publishes about a week late, so between its newest row and today's live row
    there can be a hole of more than five days that the next sync's refetch
    (``fx.REFETCH_DAYS``) fills. A gap that starts inside that window counts only
    when it runs to today, i.e. the newest row of the pair is older than ``today - 5``.
    """
    settled_end = end - timedelta(days=fx.REFETCH_DAYS)
    return [gap for gap in fx.coverage_gaps(connector, pair, COVERAGE_START, end)
            # a gap reaching today means the newest row is older than today - 5
            if gap[0] <= settled_end or gap[1] == end]


def check_fx_rate_coverage(connector, today: Optional[date] = None):
    """Every settled day since 2019-11-01 has a rate within the 5-day lookup window.

    Per pair (USDCNY, HKDCNY): every day in ``[2019-11-01, today - REFETCH_DAYS]``
    has a row within 5 days before it, and the newest row is on or after
    ``today - 5`` (see ``_gaps``). ``actual_value`` = uncovered days per pair; ``details``
    = the first five gaps per pair. Skipped when the DB has no USD/HKD holdings
    row and no USD/HKD transaction (fresh or test DB).
    """
    from src.validation.data_integrity_gate import CheckResult

    name = "fx_rate_coverage"
    threshold = (f"every day {COVERAGE_START.isoformat()}..today-{fx.REFETCH_DAYS} has a rate "
                 f"within {fx.LOOKBACK_DAYS} days before it; newest rate on or after today-{fx.LOOKBACK_DAYS}")
    if not _has_foreign_exposure(connector):
        return CheckResult(name=name, passed=True, actual_value="no_foreign_currency_data",
                           threshold=threshold, skipped=True,
                           details="No USD/HKD holdings or transactions — no rate needed; skipped.")
    end = today or date.today()
    uncovered, detail_parts = {}, []
    for pair in fx.PAIRS:
        gaps = _gaps(connector, pair, end)
        uncovered[pair] = sum((last - first).days + 1 for first, last in gaps)
        if gaps:
            shown = "; ".join(_fmt_gap(g) for g in gaps[:_MAX_GAPS_IN_DETAILS])
            more = f" (+{len(gaps) - _MAX_GAPS_IN_DETAILS} more)" if len(gaps) > _MAX_GAPS_IN_DETAILS else ""
            detail_parts.append(f"{pair}: {len(gaps)} gap(s): {shown}{more}")
    passed = not any(uncovered.values())
    actual = ", ".join(f"{pair} {days} d uncovered" for pair, days in uncovered.items())
    details = ("Both pairs covered from 2019-11-01 to today." if passed else
               " | ".join(detail_parts) + ". Fix: the sync step P3.b_fx_rates backfills from FRED.")
    return CheckResult(name=name, passed=passed, actual_value=actual, threshold=threshold,
                       details=details)


def stored_usd_cny_or_skip(connector, check_name: str, threshold: str):
    """``(rate, None)`` from the newest stored USDCNY row, or ``(None, skipped CheckResult)``.

    For checks that convert USD amounts (fx-rate.md A5 row 10): no stored rate means
    the check cannot evaluate, so it is skipped — never run at a constant rate. When
    the DB holds no USD transaction the rate is not needed and ``(None, None)`` is returned.
    """
    from src.validation.data_integrity_gate import CheckResult

    try:
        row = fx.latest(connector, "USDCNY")
    except Exception as exc:
        logger.warning("%s: stored USD/CNY lookup failed (%s)", check_name, type(exc).__name__)
        row = None
    if row is not None:
        return row.rate, None
    try:
        needs_rate = connector.execute(
            "SELECT 1 FROM transactions WHERE UPPER(COALESCE(currency, '')) = 'USD' LIMIT 1"
        ).fetchone() is not None
    except Exception:
        needs_rate = True
    if not needs_rate:
        return None, None
    return None, CheckResult(
        name=check_name, passed=True, actual_value="no_rate_stored", threshold=threshold,
        details="No stored USD/CNY rate (fx_daily) to convert USD amounts — skipped.",
        skipped=True,
    )


# ── holdings_native_value_consistency (docs/api-specs/native-values.md A6) ──────

_MAX_ROWS_IN_DETAILS = 5

_FOREIGN = "UPPER(COALESCE(currency, 'CNY')) IN ('USD', 'HKD')"
_CURRENT_ACTIVE = (
    "is_shadow = FALSE AND snapshot_date = (SELECT MAX(c.snapshot_date) FROM holdings c "
    "WHERE c.asset_id = holdings.asset_id AND c.source_system = holdings.source_system)"
)


def _native_conditions() -> List[Tuple[str, str]]:
    """(label, WHERE) for the three failing conditions of A6."""
    from src.services.money.native import CNY_ROW_SQL, INVARIANT_BREACH_SQL
    from src.sync.phases._common import LEGACY_HOLDING_SOURCES

    legacy = ", ".join(f"'{s}'" for s in sorted(LEGACY_HOLDING_SOURCES))
    return [
        ("invariant", INVARIANT_BREACH_SQL),
        # A zero position stores native 0 and rate NULL by design (A2), so it needs no rate.
        ("current_foreign_missing",
         f"{_FOREIGN} AND COALESCE(source_system, '') NOT IN ({legacy}) AND {_CURRENT_ACTIVE} "
         "AND (market_value_native IS NULL "
         "OR (fx_rate IS NULL AND CAST(market_value_native AS DOUBLE) <> 0))"),
        ("cny_rate_not_1",
         f"{CNY_ROW_SQL} AND fx_rate IS NOT NULL AND ABS(CAST(fx_rate AS DOUBLE) - 1) > 1e-9"),
    ]


#: Information only: foreign rows whose market_value holds the native amount (A2 case 4).
_MV_NOT_CNY = (
    f"{_FOREIGN} AND market_value_native IS NOT NULL AND market_value_native > 0 "
    "AND market_value IS NOT NULL AND ABS(CAST(market_value AS DOUBLE) "
    "/ CAST(market_value_native AS DOUBLE) - 1) < 0.001"
)


def _per_source(connector, where: str) -> dict:
    rows = connector.execute(
        f"SELECT COALESCE(source_system, '?'), COUNT(*) FROM holdings WHERE {where} "
        "GROUP BY 1 ORDER BY 1"
    ).fetchall()
    return {str(src): int(n) for src, n in rows}


def check_holdings_native_value_consistency(connector):
    """Native amount, rate and CNY value agree on every holdings row (A6). Advisory.

    Fails when (1) a row with native and rate set breaks
    ``|market_value - native x rate| <= 0.05``; (2) a current, active USD/HKD row of a
    non-legacy source has no native amount, or has a non-zero native amount and no rate;
    (3) a CNY row has a rate other than 1. ``details``: counts per source and up to five
    (asset_id, source_system, snapshot_date) per condition, plus, as information only, the
    rows whose ``market_value`` holds the native amount. Skipped before V212 (no columns).
    """
    from src.services.money.native import INVARIANT_TOLERANCE, has_native_columns
    from src.validation.data_integrity_gate import CheckResult

    name = "holdings_native_value_consistency"
    threshold = (f"|market_value - native x fx_rate| <= {INVARIANT_TOLERANCE}; current active "
                 "USD/HKD reader rows have native and rate; CNY rows have rate 1")
    if not has_native_columns(connector):
        return CheckResult(name=name, passed=True, actual_value="no_native_columns",
                           threshold=threshold, skipped=True,
                           details="holdings has no native-value columns (before V212) — skipped.")
    counts, parts = {}, []
    for label, where in _native_conditions():
        by_source = _per_source(connector, where)
        counts[label] = sum(by_source.values())
        if not by_source:
            continue
        sample = connector.execute(
            f"SELECT asset_id, source_system, CAST(snapshot_date AS VARCHAR) FROM holdings "
            f"WHERE {where} ORDER BY snapshot_date DESC, asset_id LIMIT {_MAX_ROWS_IN_DETAILS}"
        ).fetchall()
        shown = ", ".join(f"({a}, {s}, {d})" for a, s, d in sample)
        per = ", ".join(f"{s} {n}" for s, n in by_source.items())
        parts.append(f"{label}: {counts[label]} [{per}] e.g. {shown}")
    not_cny = _per_source(connector, _MV_NOT_CNY)
    info = (f"Info: {sum(not_cny.values())} USD/HKD rows hold the native amount in market_value"
            + (f" [{', '.join(f'{s} {n}' for s, n in not_cny.items())}]" if not_cny else "")
            + " (not repaired; A2).")
    passed = not any(counts.values())
    actual = ", ".join(f"{label} {n}" for label, n in counts.items())
    details = ("Native values consistent. " if passed else " | ".join(parts) + ". ") + info
    return CheckResult(name=name, passed=passed, actual_value=actual, threshold=threshold,
                       details=details)
