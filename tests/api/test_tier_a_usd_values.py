"""Holdings value in the reporting currency R: the seven rows WS-5b session 1 flipped.

``/dashboard/kpi``, ``/dashboard/allocation``, ``/compass/report``, ``/compass/summary``,
``/compass/allocation`` (both shapes) and ``/performance/movers`` serve USD for
``?currency=USD`` (money-conversion-layer.md §A9 items 1, 2, 4, 7-9; worker brief WS-5b-1).
Synthetic persona portfolio (``tests/api/_money_fixture.py``), today's stored rate 6.60.
The CNY bodies are covered by ``test_money_envelope_golden.py``.
"""
from __future__ import annotations

import pytest

from tests.api import _money_fixture as fx
from tests.api import _money_usd_fixture as ux
from tests.api.money_endpoints import MONEY_ENDPOINTS

R = fx.TODAY_RATE
FLIPPED = [row for row in MONEY_ENDPOINTS if row[3] is True and row[2] != "D"]  # Tier D: its own fixture
ARRAY_BODIES = [("/dashboard/allocation", {}), ("/compass/report", {}), ("/compass/allocation", {})]


def _client(tmp_path, monkeypatch, seed=None, with_rates=True):
    return ux.client_for(monkeypatch, fx.build_db(tmp_path, seed=seed, with_rates=with_rates))


@pytest.fixture
def client(tmp_path, monkeypatch):
    return _client(tmp_path, monkeypatch)


def _both(client, path, params=None):
    params = params or {}
    cny = client.get(path, params=params)
    usd = client.get(path, params={**params, "currency": "USD"})
    assert cny.status_code == 200 and usd.status_code == 200, (path, usd.text[:300])
    return cny.json(), usd.json()


def _allocation(body):
    return body["allocation"] if isinstance(body, dict) else body


# ── Envelope ─────────────────────────────────────────────────────────────────

def test_every_flipped_row_is_served_in_usd(client):
    assert len(FLIPPED) == 39  # 7 in 5b-1, 4 P&L in 5b-2, 2 currency effect in 5b-3a, 2 Tier B in 5c-1, 3 in 5c-2,
    #                            the lifetime bridge in 5c-3, contributions and the two flow lists in 5d-2,
    #                            the three attribution reads in 5d-3, the goals list and a goal's probability in 5d-4,
    #                            the projection, defaults, levers and North Star panel in 5d-5, since-last-sync,
    #                            the ratio management status, /light-ledger/manual-flows in Phase 1D, the 3 headline
    #                            drill-down routes (P2), /watchers/earmarks in Phase 2A (P14), and /monthly-check (P15)
    for path, params, _tier, _ready in FLIPPED:
        resp = client.get(path, params={**params, "currency": "USD"})
        assert resp.status_code == 200, path
        assert resp.headers["X-Reporting-Currency"] == "USD", path
        assert resp.headers["X-FX-Rate"] == "6.6" and resp.headers["X-FX-As-Of"] == "2026-11-20"
        body = resp.json()
        if isinstance(body, dict):
            assert body["reporting_currency"] == "USD" and body["fx_rate"] == R
            assert body["currency_meta"]["reason"] is None
            assert body["currency_meta"]["requested_from"] == "query"


@pytest.mark.parametrize("path,params", ARRAY_BODIES)
def test_array_bodies_carry_usd_in_headers(client, path, params):
    resp = client.get(path, params={**params, "currency": "USD"})
    assert isinstance(resp.json(), list)
    assert resp.headers["X-Reporting-Currency"] == "USD"


def test_no_stored_rate_serves_cny_with_rate_unavailable(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, with_rates=False)
    for path, params, _tier, _ready in FLIPPED:
        cny, usd = _both(client, path, params)
        resp = client.get(path, params={**params, "currency": "USD"})
        assert resp.headers["X-Reporting-Currency"] == "CNY", path
        if isinstance(usd, dict):
            assert usd["currency_meta"]["reason"] == "rate_unavailable"
            assert usd["currency_meta"]["fx_basis"] == "config_fallback"
            usd = fx.canonical(usd, strip_envelope=True)
            cny = fx.canonical(cny, strip_envelope=True)
        assert usd == cny, path


# ── Net worth: native first ──────────────────────────────────────────────────

def _expected_usd(db_path, asset_filter=lambda cur, mv, nat: True):
    rows = [r for r in ux.current_rows(db_path) if asset_filter(*r)]
    return sum(nat if cur == "USD" else mv / R for cur, mv, nat in rows)


def test_kpi_net_worth_parity_when_every_usd_row_is_at_todays_rate(client):
    for params in ({}, {"include_non_rebalanceable": "true"}):
        cny, usd = _both(client, "/dashboard/kpi", params)
        assert usd["net_worth"] * R == pytest.approx(cny["net_worth"], abs=0.005)
        assert usd["cash_available"] * R == pytest.approx(cny["cash_available"], abs=0.005)
        assert usd["net_worth"] != cny["net_worth"]
        assert "net_worth_reason" not in usd and "net_worth_reason" not in cny


def test_kpi_uses_the_native_amount_not_the_cny_value_over_the_rate(tmp_path, monkeypatch):
    db_path = fx.build_db(tmp_path, seed=ux.seed_row_rate)
    client = ux.client_for(monkeypatch, db_path)
    cny, usd = _both(client, "/dashboard/kpi", {"include_non_rebalanceable": "true"})
    assert usd["net_worth"] == pytest.approx(_expected_usd(db_path), abs=0.005)
    # The VTI row carries 6.80: CNY ÷ 6.60 would overstate it (the two-sources failure).
    assert usd["net_worth"] != pytest.approx(cny["net_worth"] / R, abs=1.0)
    assert usd["net_worth"] - cny["net_worth"] / R == pytest.approx(11000 * (1 - ux.ROW_RATE / R), abs=0.01)
    cash_cny, cash_usd = cny["cash_available"], usd["cash_available"]
    assert cash_usd * R == pytest.approx(cash_cny, abs=0.005)  # the cash rows are all at 6.60


def test_missing_native_makes_every_aggregate_containing_it_null(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, seed=ux.seed_missing_native)
    cny, usd = _both(client, "/dashboard/kpi")
    assert usd["net_worth"] is None and usd["net_worth_reason"] == "missing_native"
    assert usd["cash_available"] is None and usd["cash_available_reason"] == "missing_native"
    assert cny["net_worth"] > 0 and "net_worth_reason" not in cny  # CNY knows the CNY value
    _cny, summary = _both(client, "/compass/summary")
    for key in ("total_net_worth", "drift_index", "classes_in_drift"):
        assert summary[key] is None and summary[f"{key}_reason"] == "missing_native"
    alloc = {row["name"]: row for row in _both(client, "/dashboard/allocation")[1]}
    assert alloc["Cash Checking"]["value"] is None
    assert alloc["Cash Checking"]["value_reason"] == "missing_native"
    assert alloc["US Equity"]["value"] == pytest.approx(11000.0)
    rows = _both(client, "/compass/allocation")[1]
    assert all(row["current_pct"] is None for row in rows)
    assert any(row["current_value"] is None for row in rows)
    assert all(row["status"] == "unknown" for row in rows)  # a share of an unknown total


# ── Allocation, Compass: shares equal, values in R ───────────────────────────

def test_dashboard_allocation_values_in_usd_names_unchanged(client):
    for params in ({}, {"include_non_rebalanceable": "true"}):
        cny, usd = _both(client, "/dashboard/allocation", params)
        assert [r["name"] for r in usd] == [r["name"] for r in cny]
        for c, u in zip(cny, usd):
            assert u["value"] * R == pytest.approx(c["value"], abs=0.005)
    usd = {r["name"]: r["value"] for r in _both(client, "/dashboard/allocation")[1]}
    assert usd["US Equity"] == pytest.approx(11000.0)  # the native amount, identity


def test_dashboard_allocation_agrees_with_kpi(client):
    """Owner ruling 2026-11-22: both read live holdings, so the card and the KPI agree."""
    for currency in ("CNY", "USD"):
        q = {"include_non_rebalanceable": "true", "currency": currency}
        alloc = client.get("/dashboard/allocation", params=q).json()
        kpi = client.get("/dashboard/kpi", params=q).json()
        assert sum(r["value"] for r in alloc) == pytest.approx(kpi["net_worth"], abs=0.01)


@pytest.mark.parametrize("keep", [(), ("US Equity",)])
def test_dashboard_allocation_ignores_a_short_current_allocations_table(tmp_path, monkeypatch, keep):
    """BACKLOG B16: an empty or one-row current_allocations no longer reaches a failing path."""
    client = _client(tmp_path, monkeypatch, seed=ux.seed_allocations(keep))
    for currency in ("CNY", "USD"):
        resp = client.get("/dashboard/allocation", params={"currency": currency})
        assert resp.status_code == 200, resp.text[:300]
        names = {r["name"] for r in resp.json()}
        assert {"US Equity", "CN Equity", "Cash Checking", "Cash Deposit"} <= names


def test_compass_report_shares_and_statuses_equal_the_cny_view(client):
    cny, usd = _both(client, "/compass/report")
    by_class = {r["asset_class"]: r for r in cny}
    assert len(usd) == len(cny)
    for u in usd:
        c = by_class[u["asset_class"]]
        for key in ("current_pct", "target_pct", "drift_pct", "status", "tolerance"):
            assert u[key] == c[key], (u["asset_class"], key)
        assert u["current_value"] * R == pytest.approx(c["current_value"], abs=0.005)


def test_compass_summary_in_usd(client):
    for params in ({}, {"include_non_rebalanceable": "true"}):
        cny, usd = _both(client, "/compass/summary", params)
        assert usd["total_net_worth"] * R == pytest.approx(cny["total_net_worth"], abs=0.04)
        for key in ("drift_index", "classes_in_drift", "total_classes", "last_sync_date"):
            assert usd[key] == cny[key], key


@pytest.mark.parametrize("params", [{}, {"include_non_rebalanceable": "true"}])
def test_compass_allocation_shares_targets_statuses_equal(client, params):
    cny, usd = _both(client, "/compass/allocation", params)
    assert [r["class_name"] for r in usd] == [r["class_name"] for r in cny]
    for c, u in zip(cny, usd):
        assert u["currency"] == "USD" and c["currency"] == "CNY"
        for key in ("current_pct", "target_pct", "drift_pct", "tolerance_pct", "status", "has_target"):
            assert u[key] == c[key], (u["class_name"], key)
        assert u["current_value"] * R == pytest.approx(c["current_value"], abs=0.04)


def test_pending_usd_trade_delta_in_each_currency(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, seed=ux.seed_usd_pending)
    cny, usd = _both(client, "/compass/allocation", {"include_pending": "true"})
    assert usd["meta"] == cny["meta"] == {"pending_trade_count": 1, "is_provisional": True}
    usd_delta = {r["class_name"]: r["provisional_delta"] for r in usd["allocation"]}
    cny_delta = {r["class_name"]: r["provisional_delta"] for r in cny["allocation"]}
    moved = [k for k, v in usd_delta.items() if v]
    assert moved and all(usd_delta[k] == 1000.0 for k in moved)
    assert all(cny_delta[k] == 6600.0 for k in moved)
    for c, u in zip(cny["allocation"], usd["allocation"]):
        assert u["provisional_pct"] == pytest.approx(c["provisional_pct"], abs=0.011)
        assert "provisional_delta_cny" not in u and "provisional_delta_cny" not in c


# ── Movers ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("level", ["asset", "sub_class", "top_class"])
def test_movers_pct_change_identical_impact_in_usd(client, level):
    cny, usd = _both(client, "/performance/movers", {"window": "30d", "level": level})
    by_key = {m["key"]: m for m in cny["movers"]}
    assert {m["key"] for m in usd["movers"]} == set(by_key)
    for u in usd["movers"]:
        c = by_key[u["key"]]
        tol = 0.0 if level == "asset" else 1e-3  # groups divide rounded impacts
        assert u["pct_change"] == pytest.approx(c["pct_change"], abs=tol)
        assert u["pl_impact"] * R == pytest.approx(c["pl_impact"], abs=0.04)
        assert "pl_impact_cny" not in u and "pl_impact_cny" not in c
    assert usd["excluded_unpriced_count"] == cny["excluded_unpriced_count"]


def test_movers_usd_asset_impact_is_native_value_times_price_ratio(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, seed=ux.seed_row_rate)  # VTI row at 6.80
    cny, usd = _both(client, "/performance/movers", {"window": "30d"})
    vti_usd = next(m for m in usd["movers"] if m["key"] == "US_STK_VTI")
    vti_cny = next(m for m in cny["movers"] if m["key"] == "US_STK_VTI")
    assert vti_usd["market_value"] == pytest.approx(11000.0)
    assert vti_usd["pl_impact"] == pytest.approx(round(11000.0 * ux.window_ratio(), 2), abs=0.005)
    assert vti_usd["pct_change"] == vti_cny["pct_change"]
    fund = next(m for m in usd["movers"] if m["key"] == "CN_FUND_1")
    assert fund["market_value"] == pytest.approx(12500.0 / R)


def test_movers_missing_native_is_null_not_zero(tmp_path, monkeypatch):
    db_path = fx.build_db(tmp_path, seed=ux.seed_row_rate)
    import duckdb

    conn = duckdb.connect(str(db_path))
    conn.execute("UPDATE holdings SET market_value_native = NULL WHERE asset_id = 'US_STK_VTI'")
    conn.close()
    client = ux.client_for(monkeypatch, db_path)
    for level in ("asset", "top_class"):
        usd = client.get("/performance/movers",
                         params={"window": "30d", "level": level, "currency": "USD"}).json()
        unknown = [m for m in usd["movers"] if m["pl_impact"] is None]
        assert unknown and all(m["value_reason"] == "missing_native" for m in unknown)
        assert usd["movers"][-1]["pl_impact"] is None  # unknown sorts last


# ── C10: the allocation card adds up to the KPI net worth ────────────────────

def _seed_c10(db, *, with_rates=True):
    """The two holdings the card once treated differently from the KPI: a non-rebalanceable asset whose
    class is not named Real Estate/Insurance, and a holding without a registry row."""
    fx.seed_money(db, with_rates=with_rates)
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
               "VALUES ('ART_1', 'ART_1', 'Collectibles', FALSE)")
    for aid, value in (("ART_1", 5000.0), ("CN_UNREGISTERED", 700.0)):
        db.execute("INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
                   "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate) "
                   "VALUES (?, ?, ?, 1, ?, ?, 'CNY', 'T', 'Manual', FALSE, ?, 1.0)",
                   [fx.FROZEN_TODAY, aid, aid, value, value, value])


@pytest.mark.parametrize("currency", ["CNY", "USD"])
@pytest.mark.parametrize("include", [False, True])
def test_the_allocation_card_sums_to_the_kpi_net_worth(tmp_path, monkeypatch, currency, include):
    """BACKLOG C10 (the owner 12-05): the card leaves out the KPI's non-rebalanceable asset ids, not class names."""
    client = _client(tmp_path, monkeypatch, seed=_seed_c10)
    params = {"currency": currency, "include_non_rebalanceable": str(include).lower()}
    kpi = client.get("/dashboard/kpi", params=params).json()["net_worth"]
    card = client.get("/dashboard/allocation", params=params).json()
    assert sum(row["value"] for row in card) == pytest.approx(kpi, abs=0.01)


def test_watchers_earmarks_reconciliation_parity_in_usd(client):
    cny, usd = _both(client, "/watchers/earmarks")
    rc, ru = cny["reconciliation"], usd["reconciliation"]
    assert ru["liquid_cash_total"] * R == pytest.approx(rc["liquid_cash_total"], abs=0.05)
    assert ru["emergency_fund_in_liquid"] * R == pytest.approx(rc["emergency_fund_in_liquid"], abs=0.05)
    assert ru["unencumbered_cash"] * R == pytest.approx(rc["unencumbered_cash"], abs=0.05)


def test_monthly_check_money_parity_in_usd(client):
    cny, usd = _both(client, "/monthly-check")
    for body in (cny, usd):
        nested_ratio = body["ratio_management"]["status"]
        for key in ("reporting_currency", "fx_rate", "fx_as_of", "currency_meta"):
            assert key not in nested_ratio
    dc, du = cny["ratio_management"]["status"]["denominator"], usd["ratio_management"]["status"]["denominator"]
    assert du["effective_denominator"] * R == pytest.approx(dc["effective_denominator"], abs=0.05)
    ec, eu = cny["watchers"]["earmarks_reconciliation"], usd["watchers"]["earmarks_reconciliation"]
    assert eu["liquid_cash_total"] * R == pytest.approx(ec["liquid_cash_total"], abs=0.05)
