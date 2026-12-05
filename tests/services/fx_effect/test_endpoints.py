"""The two currency-effect endpoints (docs/api-specs/fx-effect.md A3, A5; Section C 6 and 9).

400 cases in the Rule 12 error shape, the /api mount, series bounds, and read-only: the engine
runs on a read-only DuckDB connection for every period and grouping.
"""
from __future__ import annotations

from datetime import date

import duckdb
import pytest
from fastapi.testclient import TestClient

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.fx_effect import compute_fx_effect, compute_series
from src.services.fx_effect.periods import GROUP_BYS, PERIODS
from tests.services.fx_effect._helpers import (
    TODAY, flow, holding, make_cfg, payload, rate, trade, twr_source,
)


@pytest.fixture
def client(db, monkeypatch):
    from src.api.dependencies import get_db
    from src.api.main import app

    monkeypatch.setattr("src.services.money.exposure.load_exposure", lambda *a, **k: make_cfg())
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.mark.parametrize("query", [
    "from=2025-12-30",                       # not a month end
    "from=2025-12-31&to=2026-10-30",         # to not a month end
    "from=2026-10-31&to=2026-10-31",         # from >= to
    "from=2026-10-31&to=2025-12-31",
    "period=ytd&from=2025-12-31",            # both
    "to=2026-10-31",                         # to without from
    "period=weekly",
    "group_by=fund",
])
def test_fx_effect_refusals_are_400(client, query):
    resp = client.get(f"/performance/fx-effect?{query}")
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "ERR_FX_EFFECT_REQUEST"


@pytest.mark.parametrize("months, status", [(0, 400), (61, 400), (1, 200), (60, 200)])
def test_series_bounds(client, months, status):
    resp = client.get(f"/performance/fx-effect/series?months={months}")
    assert resp.status_code == status
    if status == 200:
        items = resp.json()["items"]
        assert len(items) == months and items[-1]["partial"] is True
        assert all(not i["partial"] for i in items[:-1])


def test_both_mounts_answer_with_the_contract_shape(client, db):
    rate(db, TODAY, 6.6)
    for path in ("/performance/fx-effect", "/api/performance/fx-effect"):
        resp = client.get(f"{path}?period=all&group_by=account")
        assert resp.status_code == 200, path
        body = resp.json()
        assert set(body) == {"period", "from_date", "to_date", "reporting_currency", "rates",
                             "exposure_rates", "total",
                             "rows", "not_included", "reconciliation", "problems", "computed_at",
                             "fx_rate", "fx_as_of", "currency_meta"}  # + envelope (reporting-currency.md A5)
        assert set(body["total"]) == {"currency_effect", "price_effect", "total_change", "method",
                                      "reason", "price_reason", "price_scope", "complete", "missing"}
        assert set(body["rows"][0]) == {
            "key", "label", "label_cn", "group", "currency", "currency_effect", "price_effect",
            "total_change", "method", "reason", "price_reason", "native_start", "native_end",
            "net_flows_native", "value_end", "is_remainder"}
    assert client.get("/api/performance/fx-effect/series?months=2").status_code == 200


def test_engine_never_writes(tmp_path):
    """Every period and grouping, and the series, on a connection DuckDB opens read-only."""
    path = str(tmp_path / "fx_effect.duckdb")
    conn = DatabaseConnector(path)
    initialize_schema(conn)
    rate(conn, date(2025, 3, 3), 7.3)
    rate(conn, date(2025, 12, 31), 7.1)
    rate(conn, date(2026, 10, 30), 6.7)
    rate(conn, TODAY, 6.6, source="live:yfinance")
    twr_source(conn)
    flow(conn, date(2025, 3, 3), 10_000.0, 7.3)
    trade(conn, date(2025, 3, 3), "US_STK_VTI", "buy", 50, 200.0, -10_000.0)
    holding(conn, TODAY, "US_STK_VTI", "Schwab_CSV", qty=50, native=10_000.0, rate_value=6.6,
            fx_date=TODAY)
    payload(conn, date(2025, 12, 1), {"Brokerage_A_USD": 10_000.0})
    payload(conn, date(2026, 10, 1), {"Brokerage_A_USD": 10_000.0})
    conn.close()

    ro = duckdb.connect(path, read_only=True)
    try:
        cfg = make_cfg()
        for period in PERIODS:
            for group_by in GROUP_BYS:
                body = compute_fx_effect(ro, period=period, group_by=group_by, today=TODAY, cfg=cfg)
                assert body["period"] == period
        compute_fx_effect(ro, from_="2025-12-31", to="2026-10-31", group_by="asset", today=TODAY, cfg=cfg)
        assert len(compute_series(ro, months=60, today=TODAY, cfg=cfg)["items"]) == 60
    finally:
        ro.close()
