"""Synthetic Tier D portfolio: workbook pages, audit pages, mistakes and loss reviews (text-outputs-currency.md T17 item 1).

Built on the Tier C fixture (``tests/api/_tier_c_fixture.py``: the Returns window of 13 balance-sheet
months 2025-10 → 2026-10, a 14-month ledger with one ``_USD`` pair, a QDII fund, today 2026-11-20,
a falling USDCNY path 7.30 → 6.60). Sessions 5e-1 to 5e-6 reuse it. Adds what the Tier D surfaces read:

- **balance sheet**: the latest three snapshots (2026-08 → 2026-10) gain an HKD deposit pair, a gram
  column, a ratio column, the ``HKD Rate`` column and a CNY-only long liability; the household already
  has a USD deposit pair, a USD liability pair, ``合计总资产`` and ``USD Rate``. One old snapshot,
  2019-11, has an unpaired liability month (the CNY card bill, its ``_USD`` twin 0): unknown in a USD
  view (``missing_native``), as on the mirror;
- **ledger**: 2026-08 has the Schwab CNY investment with no ``_USD`` sibling (unknown, ``missing_native``);
  the latest month also carries an unmapped numeric key. The Excel aggregate and the owner's rate
  column are the Tier C ones;
- **sync reports**: a prior and a latest ``sync`` row of ``sync_audit_reports`` (stored CNY);
- **holdings**: USD with a native in class US Equity (VTI), a CNY row in the same class and source
  family (the QDII fund), and a USD row with a NULL native (``US_STK_NONAT``, class Intl Equity, a
  second source), plus the persona's CNY rows;
- **mistakes**: four entries (a cost, a NULL cost, a date with no rate near it, a soft-deleted one);
- **loss reviews**: an open review on the USD asset ``US_STK_VTI`` and a ruled one on a CNY fund;
- **trade logs**: with and without ``currency``.

Persona numbers only; no owner data, no network.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from tests.api import _money_fixture as fx
from tests.api import _returns_fixture as rf
from tests.api import _tier_c_fixture as tc

HKD_DEPOSIT, HKD_DEPOSIT_NATIVE = "HKD存款_HSBC", "HKD存款_HSBC_HKD"
GRAM_COLUMN = "投资资产_黄金_实物黄金(克)"
RATIO_COLUMN = "资产负债率 %"
LONG_LIABILITY = "长期负债_房贷"
HKD_NATIVE, GRAMS, MORTGAGE_CNY = 10000.0, 20.0, 355000.0
OLD_LABEL = date(2019, 11, 1)                 # the unpaired liability month
HKD_PER_USD = 0.128                           # synthetic HKDCNY = USDCNY × this
UNPAIRED_LEDGER_MONTH = date(2026, 8, 1)      # no _USD sibling for the Schwab column
UNMAPPED_LEDGER_KEY = "杂项_未映射"
LATEST_SYNC, PRIOR_SYNC = "td-sync-latest", "s1"      # s1: the persona's own row, now the prior
NO_NATIVE_ASSET, NO_NATIVE_CLASS = "US_STK_NONAT", "Intl Equity"
USD_REVIEW_ASSET, CNY_REVIEW_ASSET = "US_STK_VTI", "CN_FUND_1"

EXPOSURE = json.loads(json.dumps(tc.EXPOSURE))
EXPOSURE["accounts"]["hkd_deposit"] = {"currency": "HKD", "assets": [
    {"asset_id": "CASH_Deposit_HSBC_HKD", "cny_column": HKD_DEPOSIT, "native_column": HKD_DEPOSIT_NATIVE}]}
EXPOSURE["workbook_rate_columns"] = {"USD": "USD Rate", "HKD": "HKD Rate"}


def hkd_rate(day: date) -> float:
    return round(fx.path_rate(day) * HKD_PER_USD, 6)


def _workbook_hkd(label: date) -> float:
    return round(hkd_rate(rf.month_end(label)) + 0.001, 6)


def _update_payload(db, label: date, changes: dict) -> None:
    raw = db.execute("SELECT payload FROM balance_sheet_monthly WHERE snapshot_date = ?", [label]).fetchone()[0]
    data = json.loads(raw) if isinstance(raw, str) else raw
    data.update(changes)
    db.execute("UPDATE balance_sheet_monthly SET payload = ? WHERE snapshot_date = ?",
               [json.dumps(data, ensure_ascii=False), label])


def _seed_balance_sheet(db) -> None:
    for label in rf.LABELS[-3:]:
        w = _workbook_hkd(label)
        _update_payload(db, label, {
            HKD_DEPOSIT: round(HKD_NATIVE * w, 2), HKD_DEPOSIT_NATIVE: HKD_NATIVE, "HKD Rate": w,
            GRAM_COLUMN: GRAMS, RATIO_COLUMN: 12.5, LONG_LIABILITY: MORTGAGE_CNY})
    old = {rf.LIABILITY: 730.0, rf.LIABILITY_NATIVE: 0, rf.CNY_DEPOSIT: 71000.0, rf.TOTAL_ASSETS: 71000.0,
           "USD Rate": 7.05}
    db.execute("INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload, source_system) "
               "VALUES (?, ?, ?, 'Financial_Summary_Excel')",
               [OLD_LABEL.isoformat(), OLD_LABEL, json.dumps(old, ensure_ascii=False)])


def _seed_rates(db) -> None:
    """HKDCNY for the persona window, and both pairs near the 2019 month end (a rate exists there)."""
    rows, day = [], fx.RATE_START
    while day < fx.FROZEN_TODAY:
        rows.append((day, "HKDCNY", hkd_rate(day), "FRED:DEXHKUS"))
        day += timedelta(days=1)
    rows.append((fx.FROZEN_TODAY, "HKDCNY", round(fx.TODAY_RATE * HKD_PER_USD, 6), "live:yfinance"))
    for k in range(7):
        day = date(2019, 11, 24) + timedelta(days=k)
        rows += [(day, "USDCNY", 7.05, "FRED:DEXCHUS"), (day, "HKDCNY", 0.90, "FRED:DEXHKUS")]
    db.executemany("INSERT INTO fx_daily VALUES (?, ?, ?, ?)", rows)


def _seed_ledger(db) -> None:
    """2026-08: the Schwab CNY column without its ``_USD`` sibling; latest month: an unmapped key."""
    for label, change in ((UNPAIRED_LEDGER_MONTH, "drop"), (tc.LEDGER_LABELS[-1], "unmapped")):
        key = f"IE_{label.strftime('%Y%m%d')}"
        data = json.loads(db.execute("SELECT payload FROM income_expense_monthly WHERE record_key = ?",
                                     [key]).fetchone()[0])
        if change == "drop":
            data.pop(tc.SCHWAB_USD)
        else:
            data[UNMAPPED_LEDGER_KEY] = 321.0
        db.execute("UPDATE income_expense_monthly SET payload = ? WHERE record_key = ?",
                   [json.dumps(data, ensure_ascii=False), key])


def _seed_sync_reports(db) -> None:
    """Two sync rows (stored CNY): the persona's ``s1`` is rewritten as the prior, a latest one is added."""
    day = timedelta(days=1)
    cols = ("id, created_at, report_type, net_worth_before, net_worth_after, net_worth_change_pct, "
            "asset_count_before, asset_count_after, by_source_before, by_source_after, integrity_passed, "
            "integrity_total, integrity_checks, reader_counts, warnings, alert, is_no_change, info_messages")
    checks = [{"name": "market_value_cny", "passed": True, "actual_value": "1234.5", "threshold": "<=2000"},
              {"name": "cash_floor", "passed": False, "actual_value": "50000.0", "threshold": ">=60000"}]
    for run, created, before, after, src_before, src_after in (
            (PRIOR_SYNC, fx.FROZEN_NOW - day, 900000.0, 950000.0, {"Schwab_CSV": {"count": 2, "value": 70000.0}},
             {"Schwab_CSV": {"count": 2, "value": 72000.0}, "CN_Fund_Excel": {"count": 1, "value": 12000.0}}),
            (LATEST_SYNC, fx.FROZEN_NOW, 950000.0, 1000000.0,
             {"Schwab_CSV": {"count": 2, "value": 72000.0}, "CN_Fund_Excel": {"count": 1, "value": 12000.0}},
             {"Schwab_CSV": {"count": 2, "value": 73000.0}, "CN_Fund_Excel": {"count": 1, "value": 12500.0}})):
        if run == PRIOR_SYNC:
            db.execute("UPDATE sync_audit_reports SET created_at = ?, net_worth_before = ?, "
                       "net_worth_after = ?, net_worth_change_pct = 5.55, asset_count_before = 4, "
                       "asset_count_after = 5, by_source_before = ?, by_source_after = ?, "
                       "integrity_passed = 1, integrity_total = 2, integrity_checks = ?, reader_counts = ?, "
                       "warnings = ?, alert = FALSE, is_no_change = FALSE, info_messages = ? WHERE id = ?",
                       [created, before, after, json.dumps(src_before), json.dumps(src_after),
                        json.dumps(checks), json.dumps({"Schwab_CSV": 2}), json.dumps(["prior warning"]),
                        json.dumps(["prior info"]), run])
            continue
        db.execute(f"INSERT INTO sync_audit_reports ({cols}) VALUES (?, ?, 'sync', ?, ?, 5.26, 5, 5, ?, ?, 1, 2, "
                   "?, ?, ?, FALSE, FALSE, ?)",
                   [run, created, before, after, json.dumps(src_before), json.dumps(src_after),
                    json.dumps(checks), json.dumps({"Schwab_CSV": 2, "CN_Fund_Excel": 1}),
                    json.dumps(["latest warning"]), json.dumps(["latest info"])])


def _seed_holdings(db) -> None:
    """A USD row with no native in a second class and source (the T9.1 ``missing_native`` case)."""
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
               "VALUES (?, ?, ?, TRUE)", [NO_NATIVE_ASSET, NO_NATIVE_ASSET, NO_NATIVE_CLASS])
    for snap, shadow in ((date(2026, 10, 31), True), (fx.FROZEN_TODAY, False)):
        db.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
            "market_price_unit, market_value, currency, account, source_system, is_shadow, "
            "market_value_native, fx_rate) VALUES (?, ?, ?, 10, 90.0, 100.0, 6600.0, 'USD', 'T', "
            "'Broker_IBKR', ?, NULL, ?)", [snap, NO_NATIVE_ASSET, NO_NATIVE_ASSET, shadow, fx.TODAY_RATE])


def _seed_mistakes_and_reviews(db) -> None:
    mistakes = [  # (id, error_date, description, cost, root cause, rule, deleted)
        (1, date(2026, 10, 12), "Sold a core fund on a routine signal", 900.0, "Skipped the valuation check",
         "Never sell a LOW-valuation core holding", False),
        (2, date(2026, 9, 3), "Missed a rebalance window", None, None, None, False),
        (3, date(2024, 6, 1), "Bought on a headline", 1500.0, "Chased momentum", None, False),
        (4, date(2026, 5, 20), "A duplicate entry, removed", 300.0, None, None, True),
    ]
    for mid, day, text, cost, cause, rule, deleted in mistakes:
        db.execute("INSERT INTO unforced_errors (id, error_date, description, est_cost_cny, root_cause, "
                   "linked_rule, created_at, deleted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   [mid, day, text, cost, cause, rule, fx.FROZEN_NOW, fx.FROZEN_NOW if deleted else None])
    opened = fx.FROZEN_NOW - timedelta(days=10)
    for rid, asset, status, ruling, pct in ((1, USD_REVIEW_ASSET, "open", None, -30.0),
                                            (2, CNY_REVIEW_ASSET, "ruled", "hold_with_thesis", -26.0)):
        db.execute("INSERT INTO value_trap_reviews (id, asset_id, asset_name, status, trigger_threshold_pct, "
                   "unrealized_return_pct, opened_at, ruling, last_ruling, last_reviewed_at, "
                   "thesis_restated, falsification_check, would_buy_today) "
                   "VALUES (?, ?, ?, ?, -25.0, ?, ?, ?, ?, ?, ?, ?, ?)",
                   [rid, asset, asset, status, pct, opened, ruling, ruling,
                    fx.FROZEN_NOW - timedelta(days=9) if ruling else None,
                    "Index thesis intact." if ruling else None, "Tracking error above 1%." if ruling else None,
                    "Yes." if ruling else None])
    db.execute("INSERT INTO trade_logs (id, log_date, asset_id, asset_name, action, price, quantity, amount, "
               "currency, verification_status) VALUES (2, ?, 'US_STK_VTI', 'US_STK_VTI', 'SELL', 215.0, 5, "
               "1075, 'USD', 'pending')", [date(2026, 11, 10)])
    db.execute("INSERT INTO trade_logs (id, log_date, asset_id, asset_name, action, price, quantity, amount, "
               "currency, verification_status) VALUES (3, ?, 'US_STK_VTI', 'US_STK_VTI', 'BUY', 205.0, 3, "
               "615, NULL, 'pending')", [date(2026, 11, 12)])


def seed_tier_d(db, *, with_rates: bool = True) -> None:
    tc.seed_tier_c(db, with_rates=with_rates)
    _seed_balance_sheet(db)
    if with_rates:
        _seed_rates(db)
    _seed_ledger(db)
    _seed_sync_reports(db)
    _seed_holdings(db)
    _seed_mistakes_and_reviews(db)


def build_db(work: Path, *, with_rates: bool = True, seed=None) -> Path:
    return fx.build_db(work, with_rates=with_rates, seed=seed or seed_tier_d)


def exposure_cfg():
    from src.services.money.exposure import parse_exposure

    return parse_exposure(json.loads(json.dumps(EXPOSURE)))


def isolate(monkeypatch, db_path: Path) -> None:
    """``_money_fixture.isolate`` with this fixture's exposure config."""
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
