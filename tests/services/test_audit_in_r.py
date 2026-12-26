"""The audit pages' live sums in the reporting currency (text-outputs-currency.md T9.1; T17 item 13).

In-memory DB, USDCNY 7.10 today (2026-11-20). One class and source holds a USD row (native $1,000.00,
stored CNY 7,300.00 at the sync's rate) and a CNY row of 7,100.00: in USD that is 2,000.00 (native first),
not 14,400 / 7.10 = 2,028.17. A second class holds a USD row without its native: unknown, that class only.
"""
from __future__ import annotations

from datetime import date

import pytest

from src.services import audit_in_r as air
from src.services.money.holdings_value import r_sums_sql
from src.services.money.reporting import CurrencyChoice, build_context, cny_context
from tests.services._loss_review_helpers import make_db
from tests.services.money._fx_helpers import seed_rate_path

TODAY = date(2026, 11, 20)


@pytest.fixture
def db():
    conn = make_db()
    seed_rate_path(conn, {"2026-11-20": 7.10})
    yield conn
    conn.close()


def _usd(db):
    return build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=TODAY)


def _class_row(ctx, cls, rows):
    """A (class, source) query row shaped as ``r_sums_sql`` appends it, from (mv, native, currency) rows."""
    total = sum(mv for mv, _n, _c in rows)
    row = {"asset_class": cls, "source_system": "S", "total_value": total}
    if ctx.currency != "CNY":
        r = [(mv, n) for mv, n, c in rows if c == "USD"]
        row["sum_native"] = sum(n for _mv, n in r if n is not None) if r else None
        row["sum_cny"] = sum(mv for mv, _n in r) if r else None
        row["missing"] = sum(1 for mv, n in r if n is None and mv)
    return row


def test_the_t17_example_native_first_to_the_cent(db):
    rows = [(7300.0, 1000.0, "USD"), (7100.0, None, "CNY")]
    usd = air.class_totals(_usd(db), [_class_row(_usd(db), "A", rows)])["A"]
    assert usd.known and usd.value == pytest.approx(2000.00, abs=0.005)
    assert usd.value != pytest.approx(14400 / 7.10, abs=0.005)       # 2,028.17: a CNY total / u
    cny = air.class_totals(cny_context(db, today=TODAY), [_class_row(cny_context(db), "A", rows)])["A"]
    assert cny.value == 14400.0                                      # as stored


def test_a_usd_row_without_native_is_unknown_for_its_class_only(db):
    ctx = _usd(db)
    totals = air.class_totals(ctx, [
        _class_row(ctx, "A", [(7300.0, 1000.0, "USD"), (7100.0, None, "CNY")]),
        _class_row(ctx, "B", [(6600.0, None, "USD")]),
    ])
    assert totals["A"].known and totals["B"].value is None and totals["B"].reason == "missing_native"


def test_row_value_in_r_native_first_and_identity(db):
    ctx, cny = _usd(db), cny_context(db, today=TODAY)
    assert air.row_value_in_r(ctx, 7300.0, 1000.0, "USD").value == 1000.0          # native, not 7300 / 7.10
    assert air.row_value_in_r(ctx, 7100.0, None, "CNY").value == pytest.approx(1000.0)
    unknown = air.row_value_in_r(ctx, 6600.0, None, "USD")
    assert unknown.value is None and unknown.reason == "missing_native"
    assert air.row_value_in_r(ctx, None, None, "USD").value is None and air.row_value_in_r(ctx, None, None, "USD").known
    assert air.row_value_in_r(ctx, 0.0, None, "USD").value == 0.0                  # a zero value is not missing
    stored = 7300.0
    assert air.row_value_in_r(cny, stored, 1000.0, "USD").value is stored          # the identity


def test_no_stored_rate_serves_cny_with_the_stored_figure():
    conn = make_db()
    try:
        ctx = build_context(conn, CurrencyChoice("USD", "query"), usd_ready=True, today=TODAY)
        assert ctx.currency == "CNY"                          # the envelope falls back (rate_unavailable)
        assert air.row_value_in_r(ctx, 7100.0, None, "CNY").value == 7100.0
    finally:
        conn.close()


def test_value_fields_names_the_reason_and_the_currency(db):
    ctx = _usd(db)
    known = air.value_fields(ctx, "market_value", air.row_value_in_r(ctx, 7300.0, 1000.0, "USD"))
    assert known == {"market_value": 1000.0, "value_currency": "USD"}
    unknown = air.value_fields(ctx, "market_value", air.row_value_in_r(ctx, 6600.0, None, "USD"),
                               with_currency=False)
    assert unknown == {"market_value": None, "market_value_reason": "missing_native"}


def test_r_sums_sql_is_empty_in_the_cny_view(db):
    assert r_sums_sql(cny_context(db, today=TODAY), "active") == ""
    assert "active.market_value_native" in r_sums_sql(_usd(db), "active")


def test_the_stored_field_lists_are_the_spec_ones():
    assert air.PIPELINE_CNY_BY_DESIGN_FIELDS == ["last_run.net_worth_after"]
    assert air.PORTFOLIO_CNY_BY_DESIGN_FIELDS == [
        "source_reconciliation[].db_value", "source_reconciliation[].prior_value",
        "integrity_grouped[].fails[].actual", "integrity_grouped[].fails[].thr", "sync_changelog[].detail"]


@pytest.mark.parametrize("view", ["CNY", "USD"])
def test_a_stored_row_without_a_value_is_unknown_not_zero(db, view):
    """BACKLOG B23: the asset-class audit and the case file once served a NULL market_value as 0.0."""
    ctx = _usd(db) if view == "USD" else cny_context(db, today=TODAY)
    row = {"market_value": None, "market_value_native": None, "currency": "CNY"}
    value = air.case_file_value(ctx, row)
    assert value.value is None and value.reason == air.MISSING_VALUE
    values, total = air.asset_class_values(ctx, [row, {"market_value": 7100.0, "market_value_native": None,
                                                       "currency": "CNY"}])
    assert values[0].reason == air.MISSING_VALUE and values[1].known
    assert total.value is None and total.reason == air.MISSING_VALUE          # one unknown part: the total is unknown
    assert air.value_fields(ctx, "market_value", value)["market_value_reason"] == "missing_value"
