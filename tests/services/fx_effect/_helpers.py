"""Synthetic rows and config for the currency-effect tests (ADR-030 persona; no owner data)."""
from __future__ import annotations

import json
from datetime import date, timedelta

from src.services.money.exposure import parse_exposure

TODAY = date(2026, 11, 17)

CONFIG = {
    "version": 1,
    "accounts": {
        "us_brokers": {"currency": "USD", "holdings_sources": ["Schwab_CSV", "Broker_IBKR", "Consolidated"],
                       "flow_sources": ["Schwab", "IBKR"], "month_end_native_columns": ["Brokerage_A_USD"],
                       "cash_asset_id": "CASH_USD"},
        "rsu": {"currency": "USD", "holdings_sources": ["RSU_Excel"], "flow_sources": ["RSU"],
                "month_end_native_columns": ["Employer_Stock_USD"]},
        "usd_deposits": {"currency": "USD", "assets": [
            {"asset_id": "CASH_Deposit_BankA_USD", "cny_column": "USD_Deposit_BankA",
             "native_column": "USD_Deposit_BankA_USD"}]},
        "hkd_deposit": {"currency": "HKD", "assets": [
            {"asset_id": "CASH_Deposit_BankB_HKD", "cny_column": "HKD_Deposit_BankB",
             "native_column": "HKD_Deposit_BankB_HKD"}]},
    },
    "not_included": {"sub_classes": ["US Equity"], "holdings_sources": ["CN_Fund_Excel"]},
    "workbook_rate_columns": {"USD": "USD Rate"},
    "workbook_rate_tolerance_pct": 0.5,
}


# fx-effect.md A10.3: the exposure of a USD reader (persona twin of config/fx_exposure.example.yaml)
CNY_ACCOUNTS = {
    "cn_funds": {"holdings_sources": ["CN_Fund_Excel"], "flow_sources": ["TTFund"],
                 "month_end_native_columns": ["Fund_Platform_CNY"], "subtract_not_included": True},
    "gold": {"holdings_sources": ["Gold_Excel"], "flow_sources": ["Gold"],
             "month_end_native_columns": ["Paper_Gold_CNY"]},
    "cny_balances": {"assets": [{"asset_id": "CASH_CNY_BankA", "cny_column": "CNY_Cash_BankA"}]},
    # A10.14: the policy's latest reader value, held constant over the period
    "insurance": {"holdings_sources": ["Insurance_Excel"], "value": "latest_constant"},
}


def make_cfg(*groups, cny=()):
    """``accounts`` limited to ``groups`` (all when none); ``cny`` = the cny_accounts to add."""
    raw = json.loads(json.dumps(CONFIG))
    if groups:
        raw["accounts"] = {k: v for k, v in raw["accounts"].items() if k in groups}
    if cny:
        raw["cny_accounts"] = {k: v for k, v in json.loads(json.dumps(CNY_ACCOUNTS)).items() if k in cny}
    return parse_exposure(raw)


# ── row helpers (synthetic) ──────────────────────────────────────────────────

def rate(db, day, value, pair="USDCNY", source="FRED:DEXCHUS"):
    db.execute("INSERT INTO fx_daily VALUES (?, ?, ?, ?)", [day, pair, value, source])


def rate_path(db, start, end, first, step, pair="USDCNY"):
    """One row a day from ``start`` to ``end``: ``first + step × days``."""
    day, k, rows = start, 0, []
    while day <= end:
        rows.append((day, pair, round(first + step * k, 6), "FRED:DEXCHUS"))
        day += timedelta(days=1)
        k += 1
    db.executemany("INSERT INTO fx_daily VALUES (?, ?, ?, ?)", rows)


def holding(db, snap, asset, source, *, qty, native, rate_value=None, fx_date=None,
            currency="USD", shadow=False, name=None):
    mv = round(native * rate_value, 2) if (native is not None and rate_value is not None) else native
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, currency, "
        "account, source_system, is_shadow, market_value_native, fx_rate, fx_date) "
        "VALUES (?, ?, ?, ?, ?, ?, 'T', ?, ?, ?, ?, ?)",
        [snap, asset, name or asset, qty, mv, currency, source, shadow, native, rate_value, fx_date])


_flow_ids = iter(range(1, 10_000))


def flow(db, day, amount, recorded_rate, source="Schwab", currency="USD", kind="external_contribution"):
    db.execute(
        "INSERT INTO investment_external_flows (flow_id, event_date, amount_cny, original_amount, "
        "original_currency, fx_date, fx_cny_per_native, source, kind, evidence_status) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'test')",
        [f"F{next(_flow_ids)}", day, round(amount * recorded_rate, 2), amount, currency, day,
         recorded_rate, source, kind])


def trade(db, day, asset, ttype, qty, price, amount_net, source="Schwab_CSV", currency="USD"):
    db.execute(
        "INSERT INTO transactions (transaction_date, asset_id, transaction_type, quantity, price_unit, "
        "amount_net, currency, source_system, is_provisional) VALUES (?, ?, ?, ?, ?, ?, ?, ?, FALSE)",
        [day, asset, ttype, qty, price, amount_net, currency, source])


def payload(db, label, values):
    db.execute("INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload) VALUES (?, ?, ?)",
               [f"bs-{label}", label, json.dumps(values)])


def close(db, code, day, value):
    db.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES (?, ?, ?, 'test')",
               [code, day, value])


def twr_source(db, coverage_start=date(2019, 11, 30)):
    db.execute("INSERT INTO investment_twr_source (id, coverage_start, coverage_end, quality, "
               "source_sha256) VALUES (1, ?, ?, 'test', 'x')", [coverage_start, TODAY])


def snapshot_row(db, snap):
    db.execute("INSERT INTO sync_metrics_log (recorded_at, trigger, ledger_hashes, metrics) "
               "VALUES (?, 'sync', '{}', ?)", [snap["as_of"], json.dumps({"fx_snapshot": snap})])
