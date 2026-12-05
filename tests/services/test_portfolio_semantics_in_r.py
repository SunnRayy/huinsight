"""Portfolio semantics in the reporting currency R (text-outputs-currency.md T10.3; WS-5e session 5e-4).

Synthetic Tier D fixture (today 2026-11-20 at 6.60). The CNY view returns the existing functions' results
unchanged; the USD view is native first, sums of per-asset R figures, ratios from the R figures.
"""
from __future__ import annotations

import pytest

from src.database.connector import connect_readonly_with_retry
from src.services.money.reporting import CurrencyChoice, build_context, cny_context
from src.services.portfolio_semantics import build_portfolio_summary_semantics, fetch_wealthos_active_holdings
from src.services.portfolio_semantics_in_r import active_holdings_in_r, summary_semantics_in_r
from tests.api import _money_fixture as fx
from tests.api import _tier_d_fixture as td

RATE = fx.TODAY_RATE


def _seed_known(db, with_rates=True):
    td.seed_tier_d(db, with_rates=with_rates)
    db.execute("UPDATE holdings SET market_value_native = 1000.0 WHERE asset_id = ?", [td.NO_NATIVE_ASSET])


@pytest.fixture(scope="module")
def paths(tmp_path_factory):
    return (td.build_db(tmp_path_factory.mktemp("psir_known"), seed=_seed_known),
            td.build_db(tmp_path_factory.mktemp("psir_fixture")))


@pytest.fixture
def db(paths, monkeypatch):
    td.client_for(monkeypatch, paths[0])
    conn = connect_readonly_with_retry()
    yield conn
    conn.close()


@pytest.fixture
def db_unknown(paths, monkeypatch):
    td.client_for(monkeypatch, paths[1])
    conn = connect_readonly_with_retry()
    yield conn
    conn.close()


def usd(conn):
    ctx = build_context(conn, CurrencyChoice("USD", "query"), usd_ready=True)
    assert ctx.currency == "USD"
    return ctx


def by_id(rows):
    return {row["asset_id"]: row for row in rows}


def test_the_cny_view_is_the_existing_functions_result(db):
    assert summary_semantics_in_r(db, True, None) == build_portfolio_summary_semantics(db, include_non_rebalanceable=True)
    assert summary_semantics_in_r(db, True, cny_context(db)) == build_portfolio_summary_semantics(
        db, include_non_rebalanceable=True)
    rows = fetch_wealthos_active_holdings(db, include_non_rebalanceable=True)
    assert active_holdings_in_r(db, rows, None) is rows
    assert active_holdings_in_r(db, rows, cny_context(db)) is rows


def test_usd_summary_is_the_cny_summary_over_the_rate(db):
    cny = summary_semantics_in_r(db, True, None)
    out = summary_semantics_in_r(db, True, usd(db))
    assert out["reasons"] == {} and out["asset_count"] == cny["asset_count"]
    assert abs(out["net_worth"] * RATE - cny["net_worth"]) < 0.1
    assert abs(out["total_cost_basis"] * RATE - cny["total_cost_basis"]) < 0.1
    assert out["unrealized_pl_pct"] == cny["unrealized_pl_pct"]                 # a ratio: the same in both views
    assert set(cny) | {"reasons"} == set(out)


def test_usd_summary_without_a_native_amount_is_unknown_with_its_reason(db_unknown):
    out = summary_semantics_in_r(db_unknown, True, usd(db_unknown))
    assert out["net_worth"] is None and out["reasons"]["net_worth_reason"] == "missing_native"
    assert out["total_cost_basis"] is not None                                  # a known total stays known


def test_holdings_in_usd_use_native_for_usd_rows_and_the_rate_for_the_rest(db):
    rows = fetch_wealthos_active_holdings(db, include_non_rebalanceable=True)
    cny, in_usd = by_id(rows), by_id(active_holdings_in_r(db, rows, usd(db)))
    assert in_usd["US_STK_VTI"]["market_value"] == 11000.0                       # 50 × $220, native
    assert in_usd["US_STK_VTI"]["lifetime_pl"] == 1000.0                         # native price gain
    assert abs(in_usd["CN_FUND_1"]["market_value"] * RATE - cny["CN_FUND_1"]["market_value"]) < 0.01
    assert in_usd["US_STK_VTI"]["unrealized_pct"] == cny["US_STK_VTI"]["unrealized_pct"] == 10.0
    assert all(not key.endswith("_reason") for row in in_usd.values() for key in row)


def test_a_balance_only_cost_stays_null_without_a_reason(db):
    rows = fetch_wealthos_active_holdings(db, include_non_rebalanceable=True)
    cny, in_usd = by_id(rows), by_id(active_holdings_in_r(db, rows, usd(db)))
    balance_only = [aid for aid, row in cny.items() if row["cost_basis"] is None]
    assert balance_only
    for aid in balance_only:
        assert in_usd[aid]["cost_basis"] is None and in_usd[aid]["lifetime_pl"] is None
        assert "cost_basis_reason" not in in_usd[aid] and "lifetime_pl_reason" not in in_usd[aid]


def test_a_missing_native_value_is_none_with_a_reason_never_zero(db_unknown):
    rows = fetch_wealthos_active_holdings(db_unknown, include_non_rebalanceable=True)
    row = by_id(active_holdings_in_r(db_unknown, rows, usd(db_unknown)))[td.NO_NATIVE_ASSET]
    assert row["market_value"] is None and row["market_value_reason"] == "missing_native"
