"""Native values on holdings: the A1 invariant in one place (docs/api-specs/native-values.md).

``holdings.market_value`` stays CNY (AGENTS.md Rule 2). Since V212 each row may also carry
``market_value_native`` (value in ``holdings.currency``), ``fx_rate`` (CNY per unit) and
``fx_date``. Wherever native and rate are both set,
``|market_value - market_value_native * fx_rate| <= INVARIANT_TOLERANCE``.

Used by the V213 post-condition (``src/database/connector.py``) and by the integrity check
``holdings_native_value_consistency`` (``src/validation/fx_checks.py``), so the two cannot
disagree about what a breach is. Every function takes ``db`` (a DatabaseConnector or a DuckDB
connection) and never opens its own.
"""
from __future__ import annotations

from dataclasses import dataclass

#: CNY; covers 2-dp rounding of market_value and of the native amount.
INVARIANT_TOLERANCE = 0.05

NATIVE_COLUMNS = ("market_value_native", "fx_rate", "fx_date")

#: Rows with native and rate set whose CNY value is not native x rate (DOUBLE, never DECIMAL equality).
INVARIANT_BREACH_SQL = (
    "market_value_native IS NOT NULL AND fx_rate IS NOT NULL AND market_value IS NOT NULL "
    "AND ABS(CAST(market_value AS DOUBLE) - CAST(market_value_native AS DOUBLE) "
    f"* CAST(fx_rate AS DOUBLE)) > {INVARIANT_TOLERANCE}"
)

#: A CNY row (NULL currency counts as CNY, Rule 2).
CNY_ROW_SQL = "UPPER(COALESCE(currency, 'CNY')) = 'CNY'"


def reader_values_in_cny(df, usd_cny):
    """Reader holdings for a reader-vs-DB comparison: CNY ``market_value`` where a hook gave only
    the native amount (Schwab/IBKR/RSU since WS-2), at ``usd_cny`` (the stored rate the caller
    already uses to convert back). ``usd_cny`` None leaves the value unknown (NaN). Pure: no DB.
    """
    if df is None or getattr(df, "empty", True) or "market_value_native" not in df.columns:
        return df
    out = df.copy()
    if "market_value" not in out.columns:
        out["market_value"] = float("nan")
    out["market_value"] = out["market_value"].astype(float)
    missing = out["market_value"].isna() & out["market_value_native"].notna()
    if usd_cny is not None:
        out.loc[missing, "market_value"] = (
            out.loc[missing, "market_value_native"].astype(float) * float(usd_cny)).round(2)
    return out


def has_native_columns(db) -> bool:
    """True when ``holdings`` has all three V212 columns (False on a pre-V212 DB or no table)."""
    try:
        rows = db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'holdings'"
        ).fetchall()
    except Exception:
        return False
    names = {str(r[0]).lower() for r in rows}
    return all(col in names for col in NATIVE_COLUMNS)


@dataclass(frozen=True)
class BackfillPostCondition:
    """V213 post-condition (spec A2). ``ok`` only when both counts are zero."""
    cny_unfilled: int        # CNY rows with a market_value but no market_value_native
    invariant_breaches: int  # rows with native and rate set that break the A1 invariant

    @property
    def ok(self) -> bool:
        return self.cny_unfilled == 0 and self.invariant_breaches == 0


def backfill_post_condition(db) -> BackfillPostCondition:
    """Count what V213 must have left at zero.

    A CNY row whose ``market_value`` is itself NULL has no native value to copy, so it is
    not counted: its native stays NULL (unknown is unknown, spec A1).
    """
    cny = db.execute(
        f"SELECT COUNT(*) FROM holdings WHERE {CNY_ROW_SQL} "
        "AND market_value_native IS NULL AND market_value IS NOT NULL"
    ).fetchone()[0]
    breaches = db.execute(
        f"SELECT COUNT(*) FROM holdings WHERE {INVARIANT_BREACH_SQL}"
    ).fetchone()[0]
    return BackfillPostCondition(int(cny), int(breaches))
