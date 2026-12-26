"""Synthetic Tier C portfolio: contributions, North Star flows, goals (goals-target-currency.md G9 item 1).

Built on the Returns window of ``tests/api/_returns_fixture.py`` (itself on the Tier A persona of
``tests/api/_money_fixture.py``: a falling USDCNY path 7.30 → 6.60, a stored row every calendar
day, today 2026-11-20). Adds what the Tier C surfaces read:

- a QDII fund (a CNY fund whose sub-class is foreign; ``not_included``) and a non-rebalanceable
  property (from the Tier A persona) for the rebalanceable filter;
- a second USD deposit, ``CASH_Deposit_BankB_USD``: an exposure asset of ``usd_deposits`` whose
  natives change month to month (its FS-cash deltas are flow candidates), its CNY value at the
  "workbook" rate of the Returns window; the household payloads gain its two columns;
- a 14-month ledger (``income_expense_monthly`` 2025-09 → 2026-10) with **one** ``_USD`` sibling
  (the Schwab investment column), the owner's rate column, income, expense, a redemption and both
  ends of a pass-through, plus an Excel aggregate column (never read);
- RSU vests and a sale (``RSU_Excel``), transfers in and out (USD and CNY);
- transaction and FS-cash tags (external contribution, internal transfer), including an exposure
  asset's delta, and untagged candidates;
- one CNY retirement goal.

Persona numbers only; no owner data, no network. Sessions 5d-4 and 5d-5 extend this fixture.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from tests.api import _money_fixture as fx
from tests.api import _returns_fixture as rf

BANK_B, BANK_B_NATIVE = "USD_Deposit_BankB", "USD_Deposit_BankB_USD"
BANK_B_ASSET = "CASH_Deposit_BankB_USD"
# Natives per Returns label (2025-10 → 2026-10); 0 = not open yet (no holdings row).
BANK_B_USD = [0, 0, 0, 1000, 1000, 3000, 3000, 3000, 2500, 2500, 4000, 4000, 4000]

# ── the ledger (income_expense_monthly) ──────────────────────────────────────
LEDGER_LABELS = [date(2025 + (8 + k) // 12, (8 + k) % 12 + 1, 1) for k in range(14)]   # 2025-09 → 2026-10
SALARY = "收入_主动收入_工资"
REIMBURSED = "收入_主动收入_报销"
REDEMPTION = "收入_被动收入_基金赎回"
EXPENSE_FOOD = "必要开支_日常支出_餐饮娱乐"
EXPENSE_RENT = "必要开支_日常支出_房租水电"
WORK_EXPENSE = "工作开支_出差/团建（全额报销）"
FUND_INVESTED = "投资理财_股票基金_天天基金"
SCHWAB, SCHWAB_USD = "投资理财_股票基金_Schawab", "投资理财_股票基金_Schawab_USD"
OWNER_RATE = "参考_美元汇率"
EXCEL_TOTAL_INCOME = "总收入合计"

SALARY_CNY = [40000, 40000, 41000, 41000, 41000, 42000, 42000, 42000, 43000, 43000, 43000, 44000, 44000, 44000]
FOOD_CNY = [6000, 6200, 5800, 7000, 6100, 6300, 6400, 5900, 6600, 6000, 6200, 6100, 6300, 6500]
RENT_CNY = [8000] * 14
FUND_CNY = [3000, 0, 5000, 2000, 0, 4000, 0, 3000, 0, 2500, 0, 0, 3500, 1000]
SCHWAB_NATIVE = [0, 1000, 0, 0, 2000, 0, 0, 1500, 0, 0, 0, 1000, 0, 500]
REDEMPTION_CNY = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 2000, 0, 0]
REIMBURSED_CNY = [0, 0, 1200, 0, 0, 0, 900, 0, 0, 0, 0, 0, 0, 0]
WORK_EXPENSE_CNY = [0, 1200, 0, 0, 0, 900, 0, 0, 0, 0, 0, 0, 0, 0]

# ── transactions (flow candidates and RSU) ───────────────────────────────────
# (date, asset_id, source, type, quantity, price, amount_gross, amount_net, currency)
TRANSACTIONS = [
    (date(2026, 3, 16), "CASH_USD", "Schwab_CSV", "transfer_in", None, None, 1000.0, 1000.0, "USD"),
    (date(2026, 10, 5), "CASH_USD", "Schwab_CSV", "transfer_in", None, None, 800.0, 800.0, "USD"),
    (date(2026, 1, 15), "CN_FUND_1", "CN_Fund_Excel", "transfer_in", None, None, 5000.0, 5000.0, "CNY"),
    (date(2026, 8, 20), "CN_FUND_1", "CN_Fund_Excel", "transfer_out", None, None, 2000.0, 2000.0, "CNY"),
    (date(2025, 8, 15), "RSU_ACME", "RSU_Excel", "vest", 4, 140.0, 560.0, 560.0, "USD"),
    (date(2026, 2, 15), "RSU_ACME", "RSU_Excel", "vest", 10, 150.0, 1500.0, 1500.0, "USD"),
    (date(2026, 5, 15), "RSU_ACME", "RSU_Excel", "vest", 10, 160.0, 1600.0, 1600.0, "USD"),
    (date(2026, 6, 20), "RSU_ACME", "RSU_Excel", "sell", -5, 170.0, 850.0, -850.0, "USD"),
]

# Tags: (source_table, key spec, classification). A transactions key spec is the TRANSACTIONS index.
TAGS = [
    ("transactions", 0, "external_contribution"),
    ("transactions", 2, "external_contribution"),
    ("transactions", 5, "external_contribution"),
    ("transactions", 6, "internal_transfer"),
    ("fs_cash_delta", (BANK_B_ASSET, "2026-03"), "external_contribution"),
    ("fs_cash_delta", (BANK_B_ASSET, "2026-06"), "internal_transfer"),
    ("fs_cash_delta", ("CASH_Deposit_CNY", "2026-10"), "external_contribution"),
]

GOAL = ("Retirement (persona)", 3_000_000.0, date(2040, 1, 1), "retirement")

EXPOSURE = json.loads(json.dumps(rf.EXPOSURE))
EXPOSURE["accounts"]["usd_deposits"]["assets"].append(
    {"asset_id": BANK_B_ASSET, "cny_column": BANK_B, "native_column": BANK_B_NATIVE})


def owner_rate(label: date) -> float:
    """The owner's month-end rate in the ledger (reference only, D1): the path + the workbook spread."""
    return rf.workbook_rate(label)


def ledger_payload(k: int) -> dict:
    label = LEDGER_LABELS[k]
    w = owner_rate(label)
    income = SALARY_CNY[k] + REIMBURSED_CNY[k] + REDEMPTION_CNY[k]
    return {
        SALARY: SALARY_CNY[k], REIMBURSED: REIMBURSED_CNY[k], REDEMPTION: REDEMPTION_CNY[k],
        EXPENSE_FOOD: FOOD_CNY[k], EXPENSE_RENT: RENT_CNY[k], WORK_EXPENSE: WORK_EXPENSE_CNY[k],
        FUND_INVESTED: FUND_CNY[k],
        SCHWAB: round(SCHWAB_NATIVE[k] * w, 2), SCHWAB_USD: SCHWAB_NATIVE[k],
        OWNER_RATE + " ": w,                     # the live header carries a trailing space
        EXCEL_TOTAL_INCOME: income,              # an aggregate: never an input
    }


def bank_b_cny(k: int) -> float:
    return round(BANK_B_USD[k] * rf.workbook_rate(rf.LABELS[k]), 2)


def _tag_key(spec, source_table: str) -> str:
    from src.services.north_star_flows import compose_natural_key

    if source_table == "transactions":
        day, asset, source, kind, _q, _p, gross, _n, _c = TRANSACTIONS[spec]
        return compose_natural_key(source, day, asset, kind, gross)
    asset, month = spec
    return f"fscash:{asset}|{month}"


def seed_tier_c(db, *, with_rates: bool = True) -> None:
    from src.financial_analysis.twr import _input_fingerprint, _valuation_fingerprint

    rf.seed_returns(db, with_rates=with_rates)

    # The second USD deposit in the household payloads (totals kept consistent), fingerprints redone.
    for k, label in enumerate(rf.LABELS):
        raw = db.execute("SELECT payload FROM balance_sheet_monthly WHERE snapshot_date = ?", [label]).fetchone()[0]
        data = json.loads(raw) if isinstance(raw, str) else raw
        data[BANK_B], data[BANK_B_NATIVE] = bank_b_cny(k), BANK_B_USD[k]
        data[rf.TOTAL_ASSETS] = round(data[rf.TOTAL_ASSETS] + bank_b_cny(k), 2)
        data[rf.NET_ASSETS] = round(data[rf.NET_ASSETS] + bank_b_cny(k), 2)
        db.execute("UPDATE balance_sheet_monthly SET payload = ? WHERE snapshot_date = ?",
                   [json.dumps(data, ensure_ascii=False), label])
        if BANK_B_USD[k]:
            db.execute(
                "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
                "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate) "
                "VALUES (?, ?, ?, 1, ?, ?, 'CNY', 'T', 'Financial_Summary_Excel', ?, ?, 1.0)",
                [label, BANK_B_ASSET, BANK_B_ASSET, bank_b_cny(k), bank_b_cny(k), k < len(rf.LABELS) - 1,
                 bank_b_cny(k)])
    start, end = rf.month_end(rf.LABELS[0]), rf.month_end(rf.LABELS[-1])
    db.execute("UPDATE investment_twr_source SET valuation_sha256 = ? WHERE id = 1",
               [_valuation_fingerprint(db, start, end)])
    db.execute("UPDATE investment_twr_source SET input_fingerprint = ? WHERE id = 1",
               [_input_fingerprint(db, start, end)])
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
               "VALUES (?, ?, 'Cash Deposit', TRUE)", [BANK_B_ASSET, BANK_B_ASSET])

    # A QDII fund: CNY-denominated, foreign sub-class (not_included).
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
               "VALUES ('CN_FUND_QDII', 'CN_FUND_QDII', 'US Equity', TRUE)")
    for snap, shadow in ((date(2026, 10, 31), True), (fx.FROZEN_TODAY, False)):
        db.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
            "market_price_unit, market_value, currency, account, source_system, is_shadow, "
            "market_value_native, fx_rate) VALUES (?, 'CN_FUND_QDII', 'CN_FUND_QDII', 5000, 1.0, 1.1, "
            "5500, 'CNY', 'T', 'CN_Fund_Excel', ?, 5500, 1.0)", [snap, shadow])

    for k, label in enumerate(LEDGER_LABELS):
        db.execute("INSERT INTO income_expense_monthly (record_key, transaction_date, payload) VALUES (?, ?, ?)",
                   [f"IE_{label.strftime('%Y%m%d')}", label, json.dumps(ledger_payload(k), ensure_ascii=False)])

    db.executemany(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
        "price_unit, amount_gross, amount_net, currency, source_system, is_provisional) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, FALSE)",
        [(d, a, a, t, q, p, g, n, c, s) for d, a, s, t, q, p, g, n, c in TRANSACTIONS])

    for source_table, spec, classification in TAGS:
        if source_table == "transactions":
            day, *_rest, gross, net, currency = TRANSACTIONS[spec]
            stored = abs(net) * (fx.TODAY_RATE if currency == "USD" else 1.0)
        else:
            day, stored = date.fromisoformat(spec[1] + "-01"), None
        if classification == "internal_transfer":
            stored = 0.0
        db.execute(
            "INSERT INTO cash_flow_tags (source_table, source_row_key, classification, tagged_by, "
            "amount_cny, flow_date) VALUES (?, ?, ?, 'manual', ?, ?)",
            [source_table, _tag_key(spec, source_table), classification, stored, day])

    name, target, target_date, goal_type = GOAL
    db.execute("INSERT INTO goals (name, target_amount, target_date, goal_type, status, created_at) "
               "VALUES (?, ?, ?, ?, 'active', ?)", [name, target, target_date, goal_type, fx.FROZEN_NOW])


def build_db(work: Path, *, with_rates: bool = True, seed=None) -> Path:
    return fx.build_db(work, with_rates=with_rates, seed=seed or seed_tier_c)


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
