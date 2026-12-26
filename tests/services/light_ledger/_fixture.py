"""An invented bank portfolio for the light web ledger tests (docs/api-specs/light-web-ledger.md §7).

Every asset, name and amount is made up. Balances are Financial Summary rows: labelled the first of a month,
holding the value of the month's end. USDCNY is 7.00 on every day of 2026.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Iterable, Optional, Tuple

from src.services.money.reporting import CurrencyChoice, ReportingContext, build_context
from tests.api import _money_fixture as fx

TODAY = date(2026, 6, 15)
RATE = 7.00
FS = "Financial_Summary_Excel"
WEALTH, BOND, PENSION, DEPOSIT = "Wealth_DEMO_A", "Bond_DEMO_B", "Pension_DEMO_C", "Wealth_CMB"


def seed(db, *, with_rates: bool = True) -> None:
    if with_rates:
        db.executemany("INSERT INTO fx_daily VALUES (?, 'USDCNY', ?, 'FRED:DEXCHUS')",
                       [(date(2025, 12, 1) + timedelta(days=n), RATE) for n in range(200)])
    for asset_id, cls in ((WEALTH, "CN Bonds"), (BOND, "CN Bonds"), (PENSION, "CN Bonds"), (DEPOSIT, "Cash")):
        register(db, asset_id, cls)


def register(db, asset_id: str, asset_class: Optional[str]) -> None:
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
               [asset_id, f"Sample {asset_id}", asset_class])


def build_db(work: Path, *, with_rates: bool = True) -> Path:
    return fx.build_db(work, with_rates=with_rates, seed=seed)


def balances(db, asset_id: str, months: Iterable[Tuple[str, float]], *, source: str = FS, native=None,
             currency: str = "CNY") -> None:
    """``(YYYY-MM, value)``: the month-end value under the month's first day. Only the newest row is active."""
    months = list(months)
    for i, (month, value) in enumerate(months):
        db.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, currency, "
            "source_system, is_shadow, market_value_native) VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?)",
            [f"{month}-01", asset_id, f"Sample {asset_id}", value, currency, source, i < len(months) - 1,
             value if currency == "CNY" else value / RATE])


def flow(db, asset_id: str, day: str, direction: str, amount: float, currency: str = "CNY") -> int:
    return db.execute(
        "INSERT INTO manual_asset_flows (asset_id, flow_date, direction, amount, currency) VALUES (?, ?, ?, ?, ?) "
        "RETURNING id", [asset_id, day, direction, amount, currency]).fetchone()[0]


def logged_cost(db, asset_id: str, cost, *, realized=None, as_of="2026-01-31", value=None) -> None:
    db.execute("INSERT INTO manual_asset_pnl (asset_id, cost_basis_cny, realized_pnl_cny, as_of_date, "
               "market_value_at_log) VALUES (?, ?, ?, ?, ?)", [asset_id, cost, realized, as_of, value])


def tag(db, asset_id: str, month: str, classification: str, amount: float) -> None:
    db.execute("INSERT INTO cash_flow_tags (source_table, source_row_key, classification, tagged_by, amount_cny, "
               "flow_date) VALUES ('fs_cash_delta', ?, ?, 'manual', ?, ?)",
               [f"fscash:{asset_id}|{month}", classification, amount, f"{month}-01"])


def context(db, currency: str = "CNY", today: date = TODAY) -> ReportingContext:
    return build_context(db, CurrencyChoice(currency, "query"), usd_ready=True, today=today)


def before_v234(db) -> None:
    """The database as an older version left it: the flow and authority tables are not there."""
    db.execute("DROP INDEX idx_manual_asset_flows_one_opening")
    for table in ("manual_asset_flows", "ledger_source_authority"):
        db.execute(f"ALTER TABLE {table} RENAME TO later_{table}")
