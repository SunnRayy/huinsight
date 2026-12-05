"""A synthetic Monthly Attribution window for the WS-5d sessions (attribution.md AM.10 item 1).

Three months, 2026-08 → 2026-10 (boundaries 2026-07-31 … 2026-10-31), persona numbers only:

- ``US_STK_SYN``: a USD stock (Schwab_CSV), 100 sh, a buy of 10 sh on 2026-09-15 (cash-flow
  signed, AGENTS.md Rule 26).
- ``CN_FUND_SYN``: a CNY fund (CN_Fund_Excel), a buy of 100 units on 2026-08-12.
- ``QDII_FUND_SYN``: a CNY fund in a not-included sub class (``US Equity``, AM.3).
- ``CASH_Deposit_BankA_USD``: a USD deposit of the ``usd_deposits`` estimate group (stored CNY,
  qty 1, native in the workbook column).
- ``CASH_Deposit_BankB_HKD``: an HKD deposit of the ``hkd_deposit`` estimate group.
- ``CASH_CNY_BankA``: a ``cny_balances`` asset, FS cash, with an ``fs_cash_delta`` tag in 2026-09.
- ``cash_flow_tags`` on the two buys (``transactions``) and the FS-cash month.
- ``fx_daily``: USDCNY 7.20 → 7.05 at the month ends (dated trade days between), HKDCNY = USDCNY
  ÷ 7.80, written with ``seed_rate_path`` (business days).

``build_db`` copies the session template and runs the attribution writer (``compute_range``)
for the three months with this file's exposure config, so the stored rows are the engine's own.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from unittest.mock import patch

from tests.api import _money_fixture as fx

MONTHS = (date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1))
BOUNDARIES = (date(2026, 7, 31), date(2026, 8, 31), date(2026, 9, 30), date(2026, 10, 31))
LABELS = tuple(d.replace(day=1) for d in BOUNDARIES)  # balance_sheet_monthly labels (first day)

USD_RATES = {
    "2026-07-31": 7.20, "2026-08-12": 7.18, "2026-08-31": 7.15, "2026-09-15": 7.12,
    "2026-09-30": 7.10, "2026-10-14": 7.08, "2026-10-31": 7.05, "2026-11-20": 7.00,
}
HKD_PEG = 7.80
HKD_RATES = {day: round(rate / HKD_PEG, 6) for day, rate in USD_RATES.items()}

US_STOCK, CN_FUND, QDII = "US_STK_SYN", "CN_FUND_SYN", "QDII_FUND_SYN"
USD_DEPOSIT, HKD_DEPOSIT, CNY_CASH = "CASH_Deposit_BankA_USD", "CASH_Deposit_BankB_HKD", "CASH_CNY_BankA"
USD_COL, HKD_COL, CNY_COL = "USD_Deposit_BankA", "HKD_Deposit_BankB", "CNY_Cash_BankA"

# Per boundary (07-31, 08-31, 09-30, 10-31): quantity, native unit price.
STOCK = [(100, 50.0), (100, 52.0), (110, 51.0), (110, 55.0)]
FUND = [(1000, 10.00), (1100, 10.20), (1100, 10.50), (1100, 10.40)]
QDII_UNITS = [(700, 10.00), (700, 10.50), (700, 10.30), (700, 10.60)]
USD_DEPOSIT_NATIVE = [2000.0, 2000.0, 2500.0, 2500.0]
HKD_DEPOSIT_NATIVE = [10000.0, 10000.0, 10000.0, 12000.0]
CNY_CASH_CNY = [30000.0, 31000.0, 29500.0, 32000.0]

REGISTRY = {US_STOCK: "US Equity", CN_FUND: "CN Equity", QDII: "US Equity",
            USD_DEPOSIT: "Cash Deposit", HKD_DEPOSIT: "Cash Deposit", CNY_CASH: "Cash Deposit"}

# (date, asset, type, qty, price, amount_net, source, currency): reader sign conventions.
TRADES = [
    (date(2026, 8, 12), CN_FUND, "buy", 100, 10.30, 1030.0, "CN_Fund_Excel", "CNY"),
    (date(2026, 9, 15), US_STOCK, "buy", 10, 50.50, -505.0, "Schwab_CSV", "USD"),
]

EXPOSURE = {
    "version": 1,
    "accounts": {
        "us_brokers": {"currency": "USD", "holdings_sources": ["Schwab_CSV", "Broker_IBKR", "Consolidated"],
                       "flow_sources": ["Schwab", "IBKR"], "month_end_native_columns": ["Brokerage_A_USD"],
                       "cash_asset_id": "CASH_USD"},
        "usd_deposits": {"currency": "USD", "assets": [
            {"asset_id": USD_DEPOSIT, "cny_column": USD_COL, "native_column": USD_COL + "_USD"}]},
        "hkd_deposit": {"currency": "HKD", "assets": [
            {"asset_id": HKD_DEPOSIT, "cny_column": HKD_COL, "native_column": HKD_COL + "_HKD"}]},
    },
    "cny_accounts": {"cny_balances": {"assets": [{"asset_id": CNY_CASH, "cny_column": CNY_COL}]}},
    "not_included": {"sub_classes": ["US Equity"], "holdings_sources": ["CN_Fund_Excel"]},
    "workbook_rate_columns": {"USD": "USD Rate", "HKD": "HKD Rate"},
    "workbook_rate_tolerance_pct": 0.5,
}


def exposure_cfg():
    from src.services.money.exposure import parse_exposure

    return parse_exposure(json.loads(json.dumps(EXPOSURE)))


def usd_rate(day: date) -> float:
    return USD_RATES[day.isoformat()]


def hkd_rate(day: date) -> float:
    return HKD_RATES[day.isoformat()]


def _holding(db, snap, asset, source, qty, price, currency, native, rate, latest):
    mv = round(native * rate, 2)
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
        "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate, "
        "fx_date) VALUES (?, ?, ?, ?, ?, ?, ?, 'T', ?, ?, ?, ?, ?)",
        [snap, asset, asset, qty, price, mv, currency, source, not latest, native, rate,
         snap if currency != "CNY" else None])


def seed_attribution(db, *, with_rates: bool = True) -> None:
    from src.services.north_star_flows import _compose_fs_cash_key, compose_natural_key
    from tests.services.money._fx_helpers import seed_rate_path

    if with_rates:
        seed_rate_path(db, USD_RATES)
        seed_rate_path(db, HKD_RATES, pair="HKDCNY")
    for aid, cls in REGISTRY.items():
        db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
                   "VALUES (?, ?, ?, TRUE)", [aid, aid, cls])
    last = len(BOUNDARIES) - 1
    for k, snap in enumerate(BOUNDARIES):
        latest, rate = k == last, usd_rate(snap)
        qty, price = STOCK[k]
        _holding(db, snap, US_STOCK, "Schwab_CSV", qty, price, "USD", round(qty * price, 2), rate, latest)
        for asset, (units, nav) in ((CN_FUND, FUND[k]), (QDII, QDII_UNITS[k])):
            value = round(units * nav, 2)
            _holding(db, snap, asset, "CN_Fund_Excel", units, nav, "CNY", value, 1.0, latest)
        usd_cny = round(USD_DEPOSIT_NATIVE[k] * rate, 2)
        hkd_cny = round(HKD_DEPOSIT_NATIVE[k] * hkd_rate(snap), 2)
        for asset, value in ((USD_DEPOSIT, usd_cny), (HKD_DEPOSIT, hkd_cny), (CNY_CASH, CNY_CASH_CNY[k])):
            _holding(db, snap, asset, "Financial_Summary_Excel", 1, value, "CNY", value, 1.0, latest)
        payload = {USD_COL: usd_cny, USD_COL + "_USD": USD_DEPOSIT_NATIVE[k],
                   HKD_COL: hkd_cny, HKD_COL + "_HKD": HKD_DEPOSIT_NATIVE[k],
                   CNY_COL: CNY_CASH_CNY[k], "USD Rate": rate, "HKD Rate": hkd_rate(snap)}
        db.execute("INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload, source_system) "
                   "VALUES (?, ?, ?, 'Financial_Summary_Excel')",
                   [f"bs-{LABELS[k].isoformat()}", LABELS[k], json.dumps(payload)])
    for day, aid, ttype, qty, price, amount, source, currency in TRADES:
        db.execute(
            "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
            "price_unit, amount_net, amount_gross, source_system, currency, is_provisional) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, FALSE)",
            [day, aid, aid, ttype, qty, price, amount, abs(amount), source, currency])
        rate = usd_rate(day) if currency == "USD" else 1.0
        db.execute(
            "INSERT INTO cash_flow_tags (source_table, source_row_key, classification, tagged_by, "
            "amount_cny, flow_date) VALUES ('transactions', ?, 'external_contribution', 'owner', ?, ?)",
            [compose_natural_key(source, day, aid, ttype, abs(amount)), round(abs(amount) * rate, 2), day])
    db.execute(
        "INSERT INTO cash_flow_tags (source_table, source_row_key, classification, tagged_by, amount_cny, "
        "flow_date) VALUES ('fs_cash_delta', ?, 'external_contribution', 'owner', ?, ?)",
        [_compose_fs_cash_key(CNY_CASH, "2026-09"), CNY_CASH_CNY[2] - CNY_CASH_CNY[1], BOUNDARIES[2]])
    with patch("src.services.money.exposure.load_exposure", lambda *a, **k: exposure_cfg()):
        from src.services.attribution import compute_range

        compute_range(db, MONTHS[0], MONTHS[-1])


def build_db(work: Path, *, with_rates: bool = True) -> Path:
    return fx.build_db(work, with_rates=with_rates, seed=seed_attribution)


def isolate(monkeypatch, db_path: Path) -> None:
    """``_money_fixture.isolate`` with this window's exposure config."""
    fx.isolate(monkeypatch, db_path)
    monkeypatch.setattr("src.services.money.exposure.load_exposure", lambda *a, **k: exposure_cfg())


def client_for(monkeypatch, db_path: Path, paths=()):
    """A TestClient on ``db_path`` through the real get_db, no network, clock frozen (2026-11-20)."""
    from fastapi.testclient import TestClient

    from src.api.main import app

    isolate(monkeypatch, db_path)
    client = TestClient(app)
    for path in paths:  # warm-up: import the lazily loaded services before the clock freezes
        client.get(path)
    fx.freeze_clock(monkeypatch)
    return client
