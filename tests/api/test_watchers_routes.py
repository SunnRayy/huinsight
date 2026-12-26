"""HTTP contract tests for all /watchers/* endpoints and GET /decisions/alerts by_design_deviations."""
from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector, connect_readonly_with_retry
from src.database.schema import initialize_schema
from src.services import db_write
from src.services.light_ledger import clock as ledger_clock

TODAY = date(2026, 6, 15)


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "watchers_http.duckdb")
    with DatabaseConnector(path) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        conn.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', 7.0, 'FRED:DEXCHUS')", [TODAY])
        for aid, cls, cur, qty, mv, nat, rate in [
            ("DEMO_CASH_CNY", "Cash Checking", "CNY", 100000, 100000.0, 100000.0, 1.0),
            ("US_STK_BRK/B", "US Equity", "USD", 100, 210000.0, 30000.0, 7.0),
        ]:
            conn.execute(
                "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
                "VALUES (?, ?, ?, TRUE)", [aid, aid, cls]
            )
            conn.execute(
                "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
                "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'T', 'Manual', FALSE, ?, ?)",
                [TODAY, aid, aid, qty, nat / qty, mv, cur, nat, rate],
            )
        conn.execute(
            "INSERT INTO valuation_snapshots (snapshot_date, ticker, display_name, row_kind, asset_id, "
            "asset_class, pe_forward, pe_fwd_pct, pct_years, valuation_signal) "
            "VALUES (?, 'BRK-B', 'BRK-B', 'holding', 'US_STK_BRK/B', 'US_STOCK', 28.0, 88.0, 10, 'HIGH')",
            [TODAY],
        )
    return path


@pytest.fixture
def dirty(monkeypatch):
    calls: list[int] = []
    monkeypatch.setattr(db_write, "mark_dirty", lambda: calls.append(1))
    monkeypatch.setattr(ledger_clock, "app_today", lambda: TODAY)
    monkeypatch.setattr("src.services.watchers._common.app_today", lambda: TODAY)
    monkeypatch.setattr("src.services.watchers.obligations.app_today", lambda: TODAY)
    monkeypatch.setattr("src.services.watchers.earmarks.app_today", lambda: TODAY)
    monkeypatch.setattr("src.services.watchers.theses.app_today", lambda: TODAY)
    monkeypatch.setattr("src.services.watchers.exemptions.app_today", lambda: TODAY)
    monkeypatch.setattr("src.services.watchers.valuation_reviews.app_today", lambda: TODAY)
    monkeypatch.setattr("src.services.alert_generator.app_today", lambda: TODAY)
    return calls


@pytest.fixture
def client(db_path, dirty):
    def _ro():
        with connect_readonly_with_retry(db_path) as conn:
            yield conn

    app.dependency_overrides[get_db] = _ro
    yield TestClient(app)
    app.dependency_overrides.pop(get_db, None)


def test_obligations_routes_and_dirty_tracking(client, dirty):
    created = client.post("/watchers/obligations", json={
        "title": "Renew standing order", "category": "hard_deadline",
        "due_date": "2026-06-20", "recurrence_months": 1,
    })
    assert created.status_code == 201 and dirty == [1]
    oid = created.json()["id"]

    # Refused snooze past deadline -> 422, does NOT mark dirty
    bad = client.post(f"/watchers/obligations/{oid}/transition", json={
        "action": "snooze", "snoozed_until": "2026-06-25",
    })
    assert bad.status_code == 422 and bad.json() == {"detail": "obligation_snooze_past_deadline"}
    assert dirty == [1]

    # Complete with advance_next -> 200, creates next cycle
    done = client.post(f"/watchers/obligations/{oid}/transition", json={"action": "complete", "advance_next": True})
    assert done.status_code == 200 and done.json()["next_obligation"]["due_date"] == "2026-07-20"
    assert dirty == [1, 1]

    # Reopen blocked -> 409, does NOT mark dirty
    reopen = client.post(f"/watchers/obligations/{oid}/transition", json={"action": "reopen"})
    assert reopen.status_code == 409 and reopen.json() == {"detail": "obligation_next_cycle_exists"}
    assert dirty == [1, 1]

    assert client.get("/watchers/obligations?status=all").status_code == 200
    assert client.delete(f"/watchers/obligations/{oid}").json() == {"id": oid, "deleted": True}
    assert client.delete("/watchers/obligations/99999").status_code == 404


def test_earmarks_stored_only_writes_and_usd_envelope_on_get(client, dirty):
    created = client.post("/watchers/earmarks", json={
        "name": "Tax Reserve", "purpose": "Annual tax", "category": "tax_reserve",
        "allocation_mode": "fixed_amount", "amount": 14000, "currency": "CNY",
    })
    assert created.status_code == 201 and dirty == [1]
    body = created.json()
    assert "reporting_currency" not in body and "resolved_value" not in body
    eid = body["id"]

    updated = client.put(f"/watchers/earmarks/{eid}", json={
        "name": "Tax Reserve 2", "purpose": "Annual tax", "category": "tax_reserve",
        "allocation_mode": "fixed_amount", "amount": 21000, "currency": "CNY",
    })
    assert updated.status_code == 200 and "reporting_currency" not in updated.json()

    usd = client.get("/watchers/earmarks?currency=USD")
    assert usd.status_code == 200
    assert usd.headers["X-Reporting-Currency"] == "USD"
    ubody = usd.json()
    assert ubody["reporting_currency"] == "USD" and ubody["fx_rate"] == 7.0
    assert ubody["earmarks"][0]["resolved_value"] == 3000.0

    # Refused write -> 422, does NOT mark dirty
    dirty.clear()
    bad = client.post("/watchers/earmarks", json={
        "name": "Bad", "purpose": "Bad", "category": "other",
        "allocation_mode": "fixed_amount", "asset_id": "DEMO_CASH_CNY", "amount": 1000, "currency": "CNY",
    })
    assert bad.status_code == 422 and bad.json() == {"detail": "earmark_asset_forbidden"} and dirty == []
    assert client.delete(f"/watchers/earmarks/{eid}").json() == {"id": eid, "deleted": True}


def test_theses_slash_asset_id_and_review_route(client, dirty):
    put = client.put("/watchers/theses/US_STK_BRK/B", json={
        "thesis_summary": "Long-term compounder", "invalidation_criteria": "PB above 1.6",
        "review_cadence_days": 90, "anchor_ticker": "BRK/B",
    })
    assert put.status_code == 200 and put.json()["asset_id"] == "US_STK_BRK/B"
    assert put.json()["anchor_ticker"] == "BRK-B"

    rev = client.post("/watchers/theses/US_STK_BRK/B/review", json={})
    assert rev.status_code == 200 and rev.json()["next_review_date"] == "2026-09-13"

    listed = client.get("/watchers/theses")
    assert listed.status_code == 200 and len(listed.json()["theses"]) == 1
    assert client.delete("/watchers/theses/US_STK_BRK/B").json() == {"asset_id": "US_STK_BRK/B", "deleted": True}
    assert client.delete("/watchers/theses/US_STK_BRK/B").status_code == 404


def test_exemptions_and_decisions_alerts_by_design_deviations(client, dirty):
    bad = client.post("/watchers/exemptions", json={
        "asset_class": "Cash", "direction": "overweight",
        "reason_code": "other", "reason_note": "Missing guard",
    })
    assert bad.status_code == 422 and bad.json() == {"detail": "exemption_guard_required"} and dirty == []

    ok = client.post("/watchers/exemptions", json={
        "asset_class": "Cash", "direction": "overweight", "max_exempt_drift_pp": 50.0,
        "reason_code": "earmarked_staging_pool", "reason_note": "Cash pool for staged buys",
        "expires_on": "2026-12-31",
    })
    assert ok.status_code == 201
    ex_id = ok.json()["id"]

    alerts = client.get("/decisions/alerts")
    assert alerts.status_code == 200
    body = alerts.json()
    assert "by_design_deviations" in body
    assert any(d["exemption_id"] == ex_id for d in body["by_design_deviations"])
    assert client.delete(f"/watchers/exemptions/{ex_id}").json() == {"id": ex_id, "deleted": True}


def test_valuation_reviews_routes_and_api_prefix_parity(client, dirty):
    listed = client.get("/watchers/valuation-reviews")
    assert listed.status_code == 200 and listed.json()["counts"]["unruled_high"] == 1
    assert client.get("/api/watchers/valuation-reviews").json() == listed.json()

    scan = client.post("/watchers/valuation-reviews/scan")
    assert scan.status_code == 200 and scan.json()["opened"] == 1

    ruling = client.post("/watchers/valuation-reviews/ruling", json={
        "asset_id": "US_STK_BRK/B", "ruling": "hold_overvalued",
        "rationale": "Quality core position held despite high multiple",
    })
    assert ruling.status_code == 200 and ruling.json()["status"] == "ruled"

    bad = client.post("/watchers/valuation-reviews/ruling", json={
        "asset_id": "US_STK_BRK/B", "ruling": "hold_overvalued", "rationale": "Too early re-rule",
    })
    assert bad.status_code == 409 and bad.json() == {"detail": "valuation_review_not_due"}


def test_busy_database_maps_to_503(client, monkeypatch):
    def busy(path, *_a, **_k):
        raise RuntimeError(f"Connection Error: Can't open {path} with a different configuration")

    monkeypatch.setattr(db_write, "connect_writable_with_retry", busy)
    res = client.post("/watchers/obligations", json={
        "title": "Test", "category": "system_task", "due_date": "2026-06-20",
    })
    assert res.status_code == 503 and res.json()["error"]["code"] == "ERR_WATCHERS"


def test_oversized_numbers_return_422_not_500(client, dirty):
    r1 = client.post("/watchers/earmarks", json={
        "name": "Huge", "purpose": "Huge", "category": "other",
        "allocation_mode": "fixed_amount", "amount": 1e19, "currency": "CNY",
    })
    assert r1.status_code == 422 and r1.json() == {"detail": "earmark_amount_invalid"}
    r2 = client.post("/watchers/obligations", json={
        "title": "Huge qty", "category": "system_task", "due_date": "2026-06-20", "target_quantity": 1e15,
    })
    assert r2.status_code == 422 and r2.json() == {"detail": "obligation_quantity_invalid"}
    assert dirty == []
