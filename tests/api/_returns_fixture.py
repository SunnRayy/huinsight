"""A qualified synthetic Returns window for the Tier B endpoints (returns-in-usd.md C1 item 1).

Built on the Tier A persona portfolio (``tests/api/_money_fixture.py``: holdings, ledger, the
falling USDCNY path 7.30 → 6.60, today 2026-11-20) plus what the account window needs:

- ``balance_sheet_monthly``: 13 month ends, 2025-10-31 → 2026-10-31 (12 monthly returns, so the
  account risk has its annual statistics). The six Returns valuation columns: one CNY fund
  column, two USD columns with their ``_USD`` siblings (broker, RSU), the other three 0 with
  zero siblings. Household columns: a USD deposit with its native (an estimate asset of the
  exposure config), a CNY deposit, a property (non-rebalanceable), a USD liability (not in
  ``合计总资产``). The stored CNY of a USD column is at a "workbook" rate 0.02 above the
  ``fx_daily`` path, as the owner's month-end rate differs from it (returns-in-usd.md D1).
- ``investment_external_flows`` inside the window: a USD broker deposit, a USD RSU vest, a CNY
  fund deposit and a CNY fund withdrawal (plus the persona's earlier USD flow ``F1``).
- ``investment_twr_source``: quality ``estimated``, coverage = the window, fingerprints set with
  ``_valuation_fingerprint`` / ``_input_fingerprint``.

``EXPOSURE`` is the matching exposure config (persona column names: the Returns columns are the
ones ``src/financial_analysis/twr.py`` names). Synthetic numbers only; no owner data.
"""
from __future__ import annotations

import calendar
import json
from datetime import date
from pathlib import Path

from tests.api import _money_fixture as fx

CNY_FUND = "投资资产_股票基金_A股基金"
BROKER = "投资资产_股票基金_美股基金_Schwab"
BROKER_2 = "投资资产_股票基金_美股基金_IBKR"
RSU = "投资资产_公司RSU_Amazon Stock"
RSU_2 = "投资资产_公司RSU_Google Stock"
GOLD = "投资资产_黄金_纸黄金(元)"
USD_DEPOSIT, USD_DEPOSIT_NATIVE = "USD_Deposit_BankA", "USD_Deposit_BankA_USD"
CNY_DEPOSIT = "现金_活期_BankA"
PROPERTY = "房产_HOME"
LIABILITY, LIABILITY_NATIVE = "短期负债_信用卡", "短期负债_信用卡_USD"
TOTAL_ASSETS, NET_ASSETS = "合计总资产", "合计净资产"

LABELS = [date(2025, 10, 1)] + [date(2025 + (10 + k) // 12, (10 + k) % 12 + 1, 1) for k in range(12)]
WORKBOOK_SPREAD = 0.02          # the owner's month-end rate − the fx_daily path (D1)

# Month-by-month values (13 points): CNY fund in CNY; broker, RSU, deposit natives in USD.
FUND_CNY = [50000, 50800, 49900, 51200, 57100, 56400, 56000, 59300, 58100, 60200, 59800, 59100, 61000]
BROKER_USD = [10000, 10200, 9900, 10400, 10600, 11800, 11700, 12100, 11900, 12300, 12600, 12400, 12900]
RSU_USD = [3000, 3100, 2950, 3050, 3200, 3150, 3300, 4900, 4800, 5010, 5100, 4950, 5200]
DEPOSIT_USD = 2000.0
CNY_DEPOSIT_CNY = 30000.0
PROPERTY_CNY = 300000.0
LIABILITY_USD = 500.0

# (flow_id, date, source, currency, native amount); CNY flows have native = CNY.
FLOWS = [
    ("R1", date(2026, 1, 15), "TTFund", "CNY", 5000.0),
    ("R2", date(2026, 3, 16), "Schwab", "USD", 1000.0),
    ("R3", date(2026, 5, 11), "RSU", "USD", 1500.0),
    ("R4", date(2026, 8, 20), "TTFund", "CNY", -2000.0),
]

EXPOSURE = {
    "version": 1,
    "accounts": {
        "us_brokers": {"currency": "USD", "holdings_sources": ["Schwab_CSV", "Broker_IBKR", "Consolidated"],
                       "flow_sources": ["Schwab", "IBKR"],
                       "month_end_native_columns": [BROKER + "_USD", BROKER_2 + "_USD"],
                       "cash_asset_id": "CASH_USD"},
        "rsu": {"currency": "USD", "holdings_sources": ["RSU_Excel"], "flow_sources": ["RSU"],
                "month_end_native_columns": [RSU + "_USD", RSU_2 + "_USD"]},
        "usd_deposits": {"currency": "USD", "assets": [
            {"asset_id": "CASH_Deposit_BankA_USD", "cny_column": USD_DEPOSIT,
             "native_column": USD_DEPOSIT_NATIVE}]},
    },
    "workbook_rate_columns": {"USD": "USD Rate"},
    "workbook_rate_tolerance_pct": 0.5,
}


def month_end(label: date) -> date:
    return label.replace(day=calendar.monthrange(label.year, label.month)[1])


def workbook_rate(label: date) -> float:
    return round(fx.path_rate(month_end(label)) + WORKBOOK_SPREAD, 6)


def payload(k: int) -> dict:
    """The payload of month ``k`` (0 = 2025-10)."""
    label = LABELS[k]
    w = workbook_rate(label)
    cny = {
        CNY_FUND: FUND_CNY[k],
        BROKER: round(BROKER_USD[k] * w, 2), BROKER_2: 0,
        RSU: round(RSU_USD[k] * w, 2), RSU_2: 0,
        GOLD: 0,
        USD_DEPOSIT: round(DEPOSIT_USD * w, 2),
        CNY_DEPOSIT: CNY_DEPOSIT_CNY,
        PROPERTY: PROPERTY_CNY,
    }
    total = round(sum(cny.values()), 2)
    liability = round(LIABILITY_USD * w, 2)
    return {
        **cny,
        BROKER + "_USD": BROKER_USD[k], BROKER_2 + "_USD": 0,
        RSU + "_USD": RSU_USD[k], RSU_2 + "_USD": 0,
        USD_DEPOSIT_NATIVE: DEPOSIT_USD,
        LIABILITY: liability, LIABILITY_NATIVE: LIABILITY_USD,
        TOTAL_ASSETS: total, NET_ASSETS: round(total - liability, 2),
        "USD Rate": w,
    }


def seed_returns(db, *, with_rates: bool = True) -> None:
    from src.financial_analysis.twr import _input_fingerprint, _valuation_fingerprint

    fx.seed_portfolio(db, with_rates=with_rates)
    for k, label in enumerate(LABELS):
        db.execute("INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload, source_system) "
                   "VALUES (?, ?, ?, 'Financial_Summary_Excel')",
                   [label.isoformat(), label, json.dumps(payload(k), ensure_ascii=False)])
    for flow_id, day, source, currency, native in FLOWS:
        rate = fx.path_rate(day) if currency == "USD" else 1.0
        db.execute(
            "INSERT INTO investment_external_flows (flow_id, event_date, amount_cny, original_amount, "
            "original_currency, fx_date, fx_cny_per_native, source, kind, evidence_status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'test')",
            [flow_id, day, round(native * rate, 2), native, currency, day, rate, source,
             "external_contribution" if native > 0 else "external_withdrawal"])
    start, end = month_end(LABELS[0]), month_end(LABELS[-1])
    db.execute("UPDATE investment_twr_source SET coverage_start = ?, coverage_end = ?, "
               "quality = 'estimated' WHERE id = 1", [start, end])
    db.execute("UPDATE investment_twr_source SET valuation_sha256 = ? WHERE id = 1",
               [_valuation_fingerprint(db, start, end)])
    db.execute("UPDATE investment_twr_source SET input_fingerprint = ? WHERE id = 1",
               [_input_fingerprint(db, start, end)])


def build_db(work: Path, *, with_rates: bool = True, seed=None) -> Path:
    return fx.build_db(work, with_rates=with_rates, seed=seed or seed_returns)


def exposure_cfg():
    from src.services.money.exposure import parse_exposure

    return parse_exposure(json.loads(json.dumps(EXPOSURE)))


def isolate(monkeypatch, db_path: Path) -> None:
    """``_money_fixture.isolate`` with this window's exposure config."""
    fx.isolate(monkeypatch, db_path)
    monkeypatch.setattr("src.services.money.exposure.load_exposure", lambda *a, **k: exposure_cfg())


def client_for(monkeypatch, db_path: Path, paths=()):
    """A TestClient on ``db_path`` through the real get_db, no network, clock frozen."""
    from fastapi.testclient import TestClient

    from src.api.main import app

    isolate(monkeypatch, db_path)
    client = TestClient(app)
    for path in paths:  # warm-up: import the lazily loaded services before the clock freezes
        client.get(path)
    fx.freeze_clock(monkeypatch)
    return client
