"""The 月度收支 ledger and RSU contributions in the reporting currency (goals-target-currency.md G5.1,
G5.2; acceptance G9 item 6).

Synthetic ledger months on an in-memory DB with pinned rates (``tests/services/money/_fx_helpers.py``):
the G5 worked example (a fund-platform column with no sibling, a broker column with its ``_USD``
sibling), the unknown cases (``missing_native``, ``ledger_sibling_unpaired``, ``missing_rate``), the
savings rate from R amounts, RSU retained in both views and the one-preload rule.
"""
from __future__ import annotations

import json
from datetime import date

import pytest

from src.database.connector import DatabaseConnector
from src.database.mapping_seeds import IEColumn
from src.database.schema import initialize_schema
from src.services.ie_ledger import default_ie_column_mapping
from src.services.ie_ledger_in_r import (
    LEDGER_SIBLING_UNPAIRED,
    MISSING_NATIVE,
    MISSING_RATE,
    ledger_siblings,
    payload_in_r,
)
from src.services.investment_contributions import contributions_summary_v2, monthly_investment_flows
from src.services.money.reporting import CurrencyChoice, build_context, cny_context
from src.services.rsu_contributions import rsu_retained_ttm, rsu_vest_gross_ttm
from tests.services.money._fx_helpers import seed_rate_path

TODAY = date(2026, 11, 20)
FUND, SCHWAB, SCHWAB_USD = "投资理财_股票基金_天天基金", "投资理财_股票基金_Schawab", "投资理财_股票基金_Schawab_USD"
SALARY, FOOD, OWNER_RATE = "收入_主动收入_工资", "必要开支_日常支出_餐饮娱乐", "参考_美元汇率"


@pytest.fixture
def conn():
    db = DatabaseConnector(":memory:")
    initialize_schema(db)
    seed_rate_path(db, {"2026-04-30": 7.20, "2026-05-29": 7.10, "2026-06-30": 6.90, TODAY.isoformat(): 7.00})
    yield db
    db.close()


def _month(db, label: str, payload: dict) -> None:
    db.execute("INSERT INTO income_expense_monthly (record_key, transaction_date, payload) VALUES (?, ?, ?)",
               [f"IE_{label.replace('-', '')}", label, json.dumps(payload, ensure_ascii=False)])


def _vest(db, day: str, qty: float, price: float, currency: str = "USD") -> None:
    db.execute("INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
               "price_unit, amount_gross, amount_net, currency, source_system, is_provisional) VALUES "
               "(?, 'RSU_P', 'RSU_P', 'vest', ?, ?, ?, ?, ?, 'RSU_Excel', FALSE)",
               [day, qty, price, qty * price, qty * price, currency])


def _usd(db):
    return build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=TODAY)


def _cny(db):
    return cny_context(db, today=TODAY)


WORKED = {FUND: 7100.0, SCHWAB: 14600.0, SCHWAB_USD: 2000.0, OWNER_RATE + " ": 7.30, SALARY: 40000.0}


# ── G5 worked example ────────────────────────────────────────────────────────

def test_worked_example_gross_invested_is_native_first(conn):
    """¥7,100 ÷ 7.10 + the sibling's $2,000 = $3,000.00, not ¥21,700 ÷ 7.10 = 3,056.34."""
    _month(conn, "2026-05-01", WORKED)
    usd = contributions_summary_v2(conn, ctx=_usd(conn))
    cny = contributions_summary_v2(conn, ctx=_cny(conn))
    assert usd["gross_invested_ttm"] == 3000.00
    assert usd["by_destination_ttm"]["cn_fund"] == 1000.00 and usd["by_destination_ttm"]["us_schwab"] == 2000.00
    assert round(21700 / 7.10, 2) == 3056.34 != usd["gross_invested_ttm"]
    assert cny["gross_invested_ttm"] == 21700.00
    assert contributions_summary_v2(conn) == cny            # no ctx: the CNY figures, unchanged
    assert "unavailable_reason" not in usd and "unavailable_reason" not in cny


def test_rsu_retained_both_views(conn):
    """10 shares at a $150 vest price: ¥10,500.00 at today's 7.00 in CNY, $1,500.00 in USD (basis T)."""
    _month(conn, "2026-05-01", WORKED)
    _vest(conn, "2026-05-15", 10, 150.0)
    usd, cny = contributions_summary_v2(conn, ctx=_usd(conn)), contributions_summary_v2(conn, ctx=_cny(conn))
    assert usd["rsu_retained_ttm"] == 1500.00 and cny["rsu_retained_ttm"] == 10500.00
    assert usd["investment_numerator_ttm"] == 3000.00 + 1500.00
    retained = rsu_retained_ttm(conn, "2026-05", "2026-05", ctx=_usd(conn))
    assert retained["retained"] == 1500.00 and retained["retained_cny"] == 10500.00
    assert rsu_vest_gross_ttm(conn, "2026-05", "2026-05", ctx=_usd(conn)) == 1500.00
    assert rsu_vest_gross_ttm(conn, "2026-05", "2026-05", ctx=_cny(conn)) == 10500.00


def test_a_cny_lot_is_divided_by_today_rate(conn):
    _vest(conn, "2026-05-15", 10, 70.0, currency="CNY")
    assert rsu_retained_ttm(conn, "2026-05", "2026-05", ctx=_usd(conn))["retained"] == 100.00


def test_savings_rate_is_recomputed_from_r_amounts(conn):
    """Months convert at different rates, so the USD ratio differs slightly from the CNY one."""
    _month(conn, "2026-04-01", {SALARY: 36000.0, FOOD: 7200.0, FUND: 3600.0})
    _month(conn, "2026-06-01", {SALARY: 69000.0, FOOD: 34500.0, FUND: 6900.0})
    usd, cny = contributions_summary_v2(conn, ctx=_usd(conn)), contributions_summary_v2(conn, ctx=_cny(conn))
    income, expense = 36000 / 7.20 + 69000 / 6.90, 7200 / 7.20 + 34500 / 6.90
    assert usd["income_basis_ttm"] == round(income, 2) and usd["expense_basis_ttm"] == round(expense, 2)
    assert usd["savings_rate_ttm"] == pytest.approx((round(income, 2) - round(expense, 2)) / round(income, 2))
    assert cny["savings_rate_ttm"] == pytest.approx((105000 - 41700) / 105000)
    assert usd["savings_rate_ttm"] != pytest.approx(cny["savings_rate_ttm"], abs=1e-6)


# ── unknown months ───────────────────────────────────────────────────────────

def test_a_missing_sibling_is_missing_native(conn):
    payload = {FUND: 7100.0, SCHWAB: 14600.0, SALARY: 40000.0}      # the USD sibling is absent
    assert payload_in_r(payload, default_ie_column_mapping(), "2026-05-01", _usd(conn)) == (None, MISSING_NATIVE)
    _month(conn, "2026-05-01", payload)
    usd = contributions_summary_v2(conn, ctx=_usd(conn))
    assert usd["unavailable_reason"] == MISSING_NATIVE
    assert usd["gross_invested_ttm"] is None and usd["savings_rate_ttm"] is None
    assert set(usd["by_destination_ttm"].values()) == {None}
    assert usd["window_start_month"] == "2026-05" and usd["months_with_contribution_window"] == 1
    month = monthly_investment_flows(conn, ctx=_usd(conn))[0]
    assert month["gross_invested"] is None and month["unavailable_reason"] == MISSING_NATIVE
    assert contributions_summary_v2(conn, ctx=_cny(conn))["gross_invested_ttm"] == 21700.00


def test_a_sibling_without_its_cny_value_is_missing_native(conn):
    for payload in ({SCHWAB: 0.0, SCHWAB_USD: 100.0, SALARY: 1.0}, {SCHWAB_USD: 100.0, SALARY: 1.0}):
        assert payload_in_r(payload, default_ie_column_mapping(), "2026-05-01", _usd(conn))[1] == MISSING_NATIVE


def test_an_unpaired_usd_key_is_ledger_sibling_unpaired(conn):
    mapping = {**default_ie_column_mapping(), "投资理财_其他_Foo_USD": IEColumn("invested", "foo", "USD")}
    pairs, unpaired = ledger_siblings(mapping)
    assert unpaired == ("投资理财_其他_Foo_USD",) and pairs[SCHWAB] == SCHWAB_USD
    payload = {**WORKED, "投资理财_其他_Foo_USD": 50.0}
    assert payload_in_r(payload, mapping, "2026-05-01", _usd(conn)) == (None, LEDGER_SIBLING_UNPAIRED)
    assert payload_in_r({**WORKED, "投资理财_其他_Foo_USD": 0}, mapping, "2026-05-01", _usd(conn))[1] is None


def test_the_seed_mapping_pairs_every_usd_sibling():
    pairs, unpaired = ledger_siblings(default_ie_column_mapping())
    assert unpaired == () and len(pairs) == 4


def test_a_month_without_a_rate_is_missing_rate(conn):
    _month(conn, "2019-01-01", {FUND: 1000.0, SALARY: 5000.0})
    assert payload_in_r({FUND: 1000.0}, default_ie_column_mapping(), "2019-01-01", _usd(conn)) == (None, MISSING_RATE)
    assert contributions_summary_v2(conn, ctx=_usd(conn))["unavailable_reason"] == MISSING_RATE


def test_cny_view_is_the_identity_and_non_leaf_columns_are_kept(conn):
    mapping = default_ie_column_mapping()
    assert payload_in_r(WORKED, mapping, "2026-05-01", _cny(conn)) == (WORKED, None)
    converted, reason = payload_in_r({**WORKED, "总收入合计": 40000.0}, mapping, "2026-05-01", _usd(conn))
    assert reason is None and converted[OWNER_RATE + " "] == 7.30 and converted["总收入合计"] == 40000.0
    assert converted[SCHWAB_USD] == 2000.0 and converted[SCHWAB] == 2000.0
    assert converted[SALARY] == pytest.approx(40000 / 7.10)


def test_one_rate_query_per_request(conn):
    for label in ("2026-04-01", "2026-05-01", "2026-06-01"):
        _month(conn, label, WORKED)
    ctx, real, seen = _usd(conn), conn.execute, []

    def counting(sql, *args, **kwargs):
        seen.append(sql)
        return real(sql, *args, **kwargs)

    conn.execute = counting
    try:
        monthly_investment_flows(conn, ctx=ctx)
    finally:
        conn.execute = real
    assert sum("fx_daily" in sql for sql in seen) == 1
