"""Workbook pages and the cash-flow trend/forecast in the reporting currency (text-outputs-currency.md T3-T5,
acceptance T17 items 4-5; WS-5e session 1).

Served through the real routes on the Tier D fixture (``tests/api/_tier_d_fixture.py``: today 2026-11-20, a
falling USDCNY path, one ledger month without its ``_USD`` sibling, one old snapshot with an unpaired liability).
The CNY bodies are pinned by ``test_tier_d_golden.py``; the numbers of the T3.4 table are in
``tests/services/test_workbook_in_r.py``.
"""
from __future__ import annotations

import json
from datetime import date

import pytest

from tests.api import _money_fixture as fx
from tests.api import _returns_fixture as rf
from tests.api import _tier_c_fixture as tc
from tests.api import _tier_d_fixture as td
from tests.api.money_endpoints import MONEY_ENDPOINTS

ROWS = [(p, q) for p, q, tier, _ in MONEY_ENDPOINTS if tier == "D" and p.split("/")[1] in
        ("balance-sheet", "income-expense", "analytics")]
LEDGER_MONTHS = len(tc.LEDGER_LABELS)


def _repaired(db, *, with_rates=True):
    """The fixture with the 2026-08 sibling restored: every ledger month is known in R."""
    td.seed_tier_d(db, with_rates=with_rates)
    key = f"IE_{td.UNPAIRED_LEDGER_MONTH.strftime('%Y%m%d')}"
    data = json.loads(db.execute("SELECT payload FROM income_expense_monthly WHERE record_key = ?", [key]).fetchone()[0])
    data[tc.SCHWAB_USD] = 1000
    db.execute("UPDATE income_expense_monthly SET payload = ? WHERE record_key = ?", [json.dumps(data), key])


@pytest.fixture(scope="module")
def tier_d_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("tier_d_usd_workbook"))


@pytest.fixture(scope="module")
def repaired_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("tier_d_repaired"), seed=_repaired)


@pytest.fixture(scope="module")
def no_rates_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("tier_d_no_rates"), with_rates=False)


def _client(monkeypatch, db):
    return td.client_for(monkeypatch, db, paths=[p for p, _ in ROWS])


def _get(client, path, currency=None, **params):
    resp = client.get(path, params={**params, **({"currency": currency} if currency else {})})
    assert resp.status_code == 200, (path, resp.text[:300])
    return resp.json()


def _end(label: date) -> date:
    return rf.month_end(label)


# ── T17 item 5: the envelope on every flipped row ────────────────────────────

@pytest.mark.parametrize("path,params", ROWS)
def test_each_row_carries_the_envelope(tier_d_db, monkeypatch, path, params):
    client = _client(monkeypatch, tier_d_db)
    usd, cny = _get(client, path, "USD", **params), _get(client, path, **params)
    assert usd["reporting_currency"] == "USD" and usd["fx_rate"] == fx.TODAY_RATE
    assert usd["currency_meta"]["reason"] is None
    assert cny["reporting_currency"] == "CNY" and cny["currency_meta"]["reason"] is None


@pytest.mark.parametrize("path,params", ROWS)
def test_no_stored_rate_serves_cny_with_the_reason(no_rates_db, monkeypatch, path, params):
    client = _client(monkeypatch, no_rates_db)
    usd, cny = _get(client, path, "USD", **params), _get(client, path, **params)
    assert usd["reporting_currency"] == "CNY" and usd["currency_meta"]["reason"] == "rate_unavailable"
    strip = lambda b: {k: v for k, v in b.items() if k not in fx.ENVELOPE_KEYS}  # noqa: E731
    assert strip(usd) == strip(cny)


# ── T17 item 2: the balance sheet ────────────────────────────────────────────

def test_history_converts_known_snapshots_native_first(tier_d_db, monkeypatch):
    client = _client(monkeypatch, tier_d_db)
    cny = {s["snapshot_date"]: s for s in _get(client, "/balance-sheet/history")["snapshots"]}
    usd = {s["snapshot_date"]: s for s in _get(client, "/balance-sheet/history", "USD")["snapshots"]}
    label = rf.LABELS[-1]
    (item,), (stored,) = usd[label.isoformat()]["items"], cny[label.isoformat()]["items"]
    assert usd[label.isoformat()]["currency_reason"] is None
    u, h = fx.path_rate(_end(label)), td.hkd_rate(_end(label))
    assert item[rf.USD_DEPOSIT] == rf.DEPOSIT_USD == stored[rf.USD_DEPOSIT_NATIVE]      # the native, not CNY / u
    assert item[td.HKD_DEPOSIT] == pytest.approx(td.HKD_NATIVE * h / u, abs=0.005)
    assert item[rf.LIABILITY] == rf.LIABILITY_USD                                       # the liability's twin
    assert item[rf.CNY_FUND] == pytest.approx(stored[rf.CNY_FUND] / u, abs=0.005)
    assert item[td.LONG_LIABILITY] == pytest.approx(td.MORTGAGE_CNY / u, abs=0.005)
    for natives in (rf.USD_DEPOSIT_NATIVE, td.HKD_DEPOSIT_NATIVE, td.GRAM_COLUMN, "USD Rate", "HKD Rate"):
        assert item[natives] == stored[natives]                                          # as stored
    assert item[rf.TOTAL_ASSETS] is None and item[td.RATIO_COLUMN] is None
    assert {rf.TOTAL_ASSETS, td.RATIO_COLUMN} <= set(_get(client, "/balance-sheet/history", "USD")["columns_not_converted"])


def test_an_unpaired_liability_month_is_unknown_and_nothing_else(tier_d_db, monkeypatch):
    client = _client(monkeypatch, tier_d_db)
    snaps = _get(client, "/balance-sheet/history", "USD")["snapshots"]
    unknown = [s for s in snaps if s["currency_reason"]]
    assert [(s["snapshot_date"], s["currency_reason"]) for s in unknown] == [(td.OLD_LABEL.isoformat(), "missing_native")]
    (item,) = unknown[0]["items"]
    assert item[rf.CNY_DEPOSIT] is None and item[rf.LIABILITY] is None and item["USD Rate"] == 7.05
    assert len(snaps) == len(rf.LABELS) + 1


def test_summary_is_the_latest_snapshot_in_r(tier_d_db, monkeypatch):
    client = _client(monkeypatch, tier_d_db)
    body = _get(client, "/balance-sheet/summary", "USD")
    cny = _get(client, "/balance-sheet/summary")
    assert body["currency_reason"] is None and cny["currency_reason"] is None and cny["columns_not_converted"] == []
    (row,) = body["rows"]
    assert row[rf.USD_DEPOSIT] == rf.DEPOSIT_USD and row[rf.TOTAL_ASSETS] is None
    assert (body["latest_snapshot"], body["snapshot_count"]) == (cny["latest_snapshot"], cny["snapshot_count"])


# ── T17 item 3: income and expense ───────────────────────────────────────────

def test_ledger_leaves_are_native_first_and_one_month_is_unknown(tier_d_db, monkeypatch):
    client = _client(monkeypatch, tier_d_db)
    cny = {m["month"]: m["items"][0] for m in _get(client, "/income-expense/history")["months"]}
    body = _get(client, "/income-expense/history", "USD")
    usd = {m["month"]: m for m in body["months"]}
    assert [m for m, v in usd.items() if v["currency_reason"]] == [td.UNPAIRED_LEDGER_MONTH.isoformat()]
    assert usd["2026-08-01"]["currency_reason"] == "missing_native"
    assert usd["2026-08-01"]["items"][0][tc.SALARY] is None and cny["2026-08-01"][tc.SALARY] == tc.SALARY_CNY[11]
    last = tc.LEDGER_LABELS[-1]
    item = usd[last.isoformat()]["items"][0]
    assert item[tc.SALARY] == pytest.approx(cny[last.isoformat()][tc.SALARY] / fx.path_rate(_end(last)), abs=0.005)
    assert item[tc.SCHWAB] == tc.SCHWAB_NATIVE[-1] and item[tc.SCHWAB_USD] == tc.SCHWAB_NATIVE[-1]
    assert item[tc.OWNER_RATE + " "] == cny[last.isoformat()][tc.OWNER_RATE + " "]       # reference: as stored
    assert item[tc.EXCEL_TOTAL_INCOME] is None and item[td.UNMAPPED_LEDGER_KEY] is None  # computed / unmapped
    assert {tc.EXCEL_TOTAL_INCOME, td.UNMAPPED_LEDGER_KEY} <= set(body["columns_not_converted"])


def test_summary_ledger_row_in_r(tier_d_db, monkeypatch):
    client = _client(monkeypatch, tier_d_db)
    body = _get(client, "/income-expense/summary", "USD")
    assert body["latest_month"] == tc.LEDGER_LABELS[-1].isoformat() and body["currency_reason"] is None
    assert body["rows"][0][tc.EXCEL_TOTAL_INCOME] is None
    assert _get(client, "/income-expense/summary")["currency_reason"] is None


# ── T17 item 4: cash flow ────────────────────────────────────────────────────

def test_trends_from_r_months_with_the_rate_from_r_averages(repaired_db, monkeypatch):
    client = _client(monkeypatch, repaired_db)
    body = _get(client, "/analytics/cashflow-trends", "USD")
    months = body["monthly"]
    assert len(months) == LEDGER_MONTHS and all(m["total_income"] is not None for m in months)
    trends = body["trends"]
    avg_income = sum(m["total_income"] for m in months) / len(months)
    avg_net = sum(m["net"] for m in months) / len(months)
    assert trends["avg_income"] == pytest.approx(avg_income, abs=0.01)
    assert trends["savings_rate"] == round(avg_net / avg_income * 100, 1)
    last = tc.LEDGER_LABELS[-1]
    cny = _get(client, "/analytics/cashflow-trends")["monthly"][-1]
    assert months[-1]["total_income"] == pytest.approx(cny["total_income"] / fx.path_rate(_end(last)), abs=0.01)
    assert "unavailable_reason" not in trends


def test_one_unknown_month_makes_the_averages_null_with_the_reason(tier_d_db, monkeypatch):
    client = _client(monkeypatch, tier_d_db)
    body = _get(client, "/analytics/cashflow-trends", "USD")
    august = next(m for m in body["monthly"] if m["month"] == "2026-08")
    assert august["total_income"] is None and august["net"] is None and august["reason"] == "missing_native"
    trends = body["trends"]
    assert trends["avg_income"] is None and trends["savings_rate"] is None
    assert trends["unavailable_reason"] == "missing_native"
    assert trends["months_analyzed"] == LEDGER_MONTHS and trends["latest_month"] == "2026-10"
    assert trends["latest_income"] is not None                    # the last month is known
    assert _get(client, "/analytics/cashflow-trends")["trends"]["avg_income"] > 0   # CNY unchanged


def test_forecast_is_null_with_the_reason_while_a_month_is_unknown(tier_d_db, monkeypatch):
    client = _client(monkeypatch, tier_d_db)
    body = _get(client, "/analytics/cashflow-forecast", "USD")
    assert (body["income_forecast"], body["expense_forecast"], body["net_forecast"]) == (None, None, None)
    assert body["forecast_reason"] == "missing_native" and body["historical_months"] == LEDGER_MONTHS
    cny = _get(client, "/analytics/cashflow-forecast")
    assert cny["forecast_reason"] is None and len(cny["income_forecast"]) == 6


def test_forecast_extends_the_r_months(repaired_db, monkeypatch):
    client = _client(monkeypatch, repaired_db)
    usd, cny = (_get(client, "/analytics/cashflow-forecast", c) for c in ("USD", None))
    assert usd["forecast_reason"] is None and len(usd["income_forecast"]) == 6 and usd["months"] == 6
    trend_usd = _get(client, "/analytics/cashflow-trends", "USD")["monthly"]
    assert usd["income_forecast"][0] == pytest.approx(trend_usd[-1]["total_income"], rel=0.2)   # same scale, no rate forecast
    assert cny["income_forecast"][0] > usd["income_forecast"][0] * 5


def test_the_forecast_reads_the_db_merged_mapping(tier_d_db, tmp_path, monkeypatch):
    def override(db, with_rates=True):
        td.seed_tier_d(db, with_rates=with_rates)
        db.execute("UPDATE reader_mappings SET status = 'ignored' WHERE reader_key = 'financial_summary' "
                   "AND mapping_kind = 'ie_column' AND map_key = ?", [tc.SALARY])

    plain = _get(_client(monkeypatch, tier_d_db), "/analytics/cashflow-forecast")
    merged = _get(td.client_for(monkeypatch, td.build_db(tmp_path, seed=override)), "/analytics/cashflow-forecast")
    assert merged["income_forecast"] != plain["income_forecast"]       # the owner's override applies
