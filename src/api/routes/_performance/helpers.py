"""Period aliases, the latest-snapshot CTE and the balance-only test."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from src.api.routes._performance import facade

# ===========================================================================
# P&L CALCULATION METHOD (read before modifying)
# ===========================================================================
# All P&L is computed in the native currency of each asset:
#   USD assets (Schwab_CSV, RSU_Excel): cost_price_unit and market_price_unit in USD
#   CNY assets (CN Fund, Gold, etc.):  all values in CNY
#
# FX conversion to CNY for display uses TODAY'S rate (constant-FX method).
# NOT the historical rate at each transaction date. This ensures:
#   1. A stable USD asset (e.g. SGOV) never shows a loss due to USD/CNY moves
#   2. XIRR reflects real investment return, not currency timing luck
#
# holdings.market_value is ALWAYS in CNY. Do NOT use
# (market_value - cost_price_unit * quantity) for USD assets — it mixes currencies.
# Use (market_price_unit - cost_price_unit) * quantity * today_fx for USD assets.
#
# Wire transfers (CNY->USD to fund Schwab) are not tracked as transactions.
# They appear only as USD cash balance changes in Schwab holdings.
# ===========================================================================
LATEST_SNAPSHOT_CTE = """
    WITH latest_per_asset AS (
        SELECT asset_id, MAX(snapshot_date) as latest_date
        FROM holdings WHERE is_shadow = FALSE
        GROUP BY asset_id
    )
"""

# SQL sub-class lists used in portfolio queries
CASH_CLASS_SQL_LIST = "'Cash', 'Cash Checking', 'Cash Deposit'"

# Bank Wealth behaves like a cash equivalent (~1% annualized return, no cost basis tracking).
CASH_EQUIV_SUBCLASS_SQL_LIST = "'Bank Wealth'"
PERIOD_ALL_TIME = "all_time"
PERIOD_LAST_36M = "last_36m"
PERIOD_LAST_12M = "last_12m"
PERIOD_LAST_1M = "last_1m"


def normalize_period(period: str) -> str:
    f = facade()
    period_key = (period or f.PERIOD_ALL_TIME).strip().lower()
    aliases = {
        "all": f.PERIOD_ALL_TIME,
        "all_time": f.PERIOD_ALL_TIME,
        "36m": f.PERIOD_LAST_36M,
        "last_36m": f.PERIOD_LAST_36M,
        "12m": f.PERIOD_LAST_12M,
        "last_12m": f.PERIOD_LAST_12M,
        "1m": f.PERIOD_LAST_1M,
        "last_1m": f.PERIOD_LAST_1M,
        "30d": f.PERIOD_LAST_1M,
    }
    return aliases.get(period_key, f.PERIOD_ALL_TIME)


def period_start_date(period: str) -> Optional[str]:
    f = facade()
    normalized = f.normalize_period(period)
    today = date.today()
    if normalized == f.PERIOD_LAST_36M:
        return (today - timedelta(days=365 * 3)).isoformat()
    if normalized == f.PERIOD_LAST_12M:
        return (today - timedelta(days=365)).isoformat()
    if normalized == f.PERIOD_LAST_1M:
        return (today - timedelta(days=30)).isoformat()
    return None


def latest_snapshot_cte(start_date: Optional[str]) -> tuple[str, list]:
    f = facade()
    if start_date:
        return (
            """
            WITH latest_per_asset AS (
                SELECT asset_id, MAX(snapshot_date) as latest_date
                FROM holdings
                WHERE is_shadow = FALSE
                  AND snapshot_date >= ?
                GROUP BY asset_id
            )
            """,
            [start_date],
        )
    return (f.LATEST_SNAPSHOT_CTE, [])


def _assets_with_transactions(db) -> set[str]:
    """asset_ids carrying at least one transaction — see is_balance_only_holding.

    A holding absent from this set AND without a cost basis is a reported balance
    (e.g. a Financial-Summary bond column) whose lifetime P&L is unknown. Every
    P&L surface must exclude such assets from its gain figures rather than book
    their whole market value as profit.
    """
    try:
        return {
            str(row[0])
            for row in db.execute(
                "SELECT DISTINCT asset_id FROM transactions WHERE asset_id IS NOT NULL"
            ).fetchall()
            if row and row[0]
        }
    except Exception:
        return set()


def _is_balance_only(*, top_class: str, sub_class: str, cost_price_unit, aid: str, txn_ids: set) -> bool:
    """A NON-cash holding with unknown cost (no cost basis, no transactions).

    Cash is excluded because a cash balance is its own principal (a real zero
    gain, handled by calculate_cost_basis_cny). Only balances like the FS bond
    columns land here — cost genuinely unknown, must not report a gain.
    """
    f = facade()
    if f.is_cash_equivalent_asset(top_class, sub_class):
        return False
    return f.is_balance_only_holding(
        cost_price_unit=cost_price_unit,
        has_transactions=str(aid) in txn_ids,
    )
