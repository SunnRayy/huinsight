"""Reporting currency: storage, resolution, the settings endpoints and the fallback labels
(docs/api-specs/reporting-currency.md C1-C4, C8). Temp DBs, synthetic numbers, no network.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from src.api.dependencies import get_db, reporting_context
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.money import reporting
from src.services.money.reporting import CurrencyChoice, ReportingCurrencyError, with_envelope
from tests.api import _money_fixture as fx

REPO = Path(__file__).resolve().parents[2]


# ── C1: V216 ─────────────────────────────────────────────────────────────────

def _columns(conn) -> set:
    return {r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns "
                                       "WHERE table_name = 'user_profile'").fetchall()}


def _pre_v216(conn) -> None:
    """Turn a current temp DB back into one from before V216."""
    conn.execute("DELETE FROM schema_version WHERE version = 216")
    conn.execute("ALTER TABLE user_profile DROP COLUMN reporting_currency")


@pytest.mark.parametrize("with_row", [True, False])
def test_v216_adds_a_null_column_and_is_idempotent(tmp_path, with_row):
    conn = DatabaseConnector(str(tmp_path / "v216.duckdb"))
    try:
        initialize_schema(conn)
        conn.run_migrations()
        _pre_v216(conn)
        if with_row:
            conn.execute("INSERT INTO user_profile (id, display_name) VALUES (1, 'Persona')")
        assert "reporting_currency" not in _columns(conn)
        conn.run_migrations()
        assert "reporting_currency" in _columns(conn)
        assert conn.execute("SELECT 1 FROM schema_version WHERE version = 216").fetchone()
        rows = conn.execute("SELECT id, reporting_currency FROM user_profile").fetchall()
        assert rows == ([(1, None)] if with_row else [])
        conn.run_migrations()
        assert conn.execute("SELECT id, reporting_currency FROM user_profile").fetchall() == rows
        assert conn._migration_failures == []
    finally:
        conn.close()


# ── C2: resolution ───────────────────────────────────────────────────────────

@pytest.fixture
def profile_db():
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE user_profile (id INTEGER PRIMARY KEY, reporting_currency VARCHAR)")
    yield conn
    conn.close()


def test_resolution_order(profile_db, caplog):
    assert reporting.resolve_choice(profile_db, " usd ") == CurrencyChoice("USD", "query")
    assert reporting.resolve_choice(profile_db, "") == CurrencyChoice("CNY", "default")
    profile_db.execute("INSERT INTO user_profile VALUES (1, NULL)")
    assert reporting.resolve_choice(profile_db, None) == CurrencyChoice("CNY", "default")
    profile_db.execute("UPDATE user_profile SET reporting_currency = 'USD'")
    assert reporting.resolve_choice(profile_db, "") == CurrencyChoice("USD", "profile")
    assert reporting.resolve_choice(profile_db, "CNY") == CurrencyChoice("CNY", "query")
    profile_db.execute("UPDATE user_profile SET reporting_currency = 'EUR'")
    with caplog.at_level(logging.WARNING, logger=reporting.__name__):
        assert reporting.resolve_choice(profile_db, None) == CurrencyChoice("CNY", "default")
    assert "not CNY or USD" in caplog.text


def test_missing_column_resolves_to_the_default(caplog):
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE user_profile (id INTEGER PRIMARY KEY)")
    with caplog.at_level(logging.WARNING, logger=reporting.__name__):
        assert reporting.resolve_choice(conn, None) == CurrencyChoice("CNY", "default")
    assert "BinderException" in caplog.text
    conn.close()


def test_unsupported_query_value_raises(profile_db):
    for bad in ("EUR", "HKD", "us dollar"):
        with pytest.raises(ReportingCurrencyError):
            reporting.resolve_choice(profile_db, bad)


# ── C3, C4: the settings endpoints and the 422 ───────────────────────────────

@pytest.fixture
def api(tmp_path, monkeypatch):
    from src.api.main import app

    fx.isolate(monkeypatch, fx.build_db(tmp_path))
    dirty = []
    monkeypatch.setattr("src.api.routes.settings.mark_dirty", lambda: dirty.append(1))
    client = TestClient(app)
    client.dirty = dirty
    return client


def _rule12_422(resp, rejected: str):
    assert resp.status_code == 422
    assert resp.json() == {"error": {"code": "ERR_REPORTING_CURRENCY",
                                     "message": "Unsupported reporting currency; use CNY or USD"}}
    if rejected.strip():
        assert rejected.strip().lower() not in resp.text.lower()


def test_unsupported_currency_is_a_rule12_422(api):
    _rule12_422(api.get("/performance/summary", params={"currency": "EUR"}), "EUR")
    _rule12_422(api.get("/api/compass/summary", params={"currency": "xyz"}), "xyz")
    _rule12_422(api.put("/settings/reporting-currency", json={"reporting_currency": "eur "}), "eur ")
    _rule12_422(api.put("/settings/reporting-currency", json={}), "")
    assert api.dirty == []


def test_get_before_any_choice_is_the_default(api):
    assert api.get("/settings/reporting-currency").json() == {
        "reporting_currency": "CNY", "stored": None, "requested_from": "default",
        "supported": ["CNY", "USD"], "usd_rate_available": True}


def test_put_then_get_and_requests_follow_the_profile(api):
    resp = api.put("/settings/reporting-currency", json={"reporting_currency": " usd "})
    assert resp.status_code == 200
    expected = {"reporting_currency": "USD", "stored": "USD", "requested_from": "profile",
                "supported": ["CNY", "USD"], "usd_rate_available": True}
    assert resp.json() == expected
    assert api.dirty == [1]
    assert api.get("/api/settings/reporting-currency").json() == expected
    # /performance/summary is converted (WS-5b-2): the profile's USD is served.
    body = api.get("/performance/summary").json()
    meta = body["currency_meta"]
    assert (body["reporting_currency"], meta["requested"], meta["requested_from"], meta["reason"]) == (
        "USD", "USD", "profile", None)
    # /performance/lifetime-bridge, the last Tier A row, is converted too (WS-5c-3). An endpoint
    # that is not usd_ready answers CNY with endpoint_not_converted (test_convert_and_context.py).
    body = api.get("/performance/lifetime-bridge").json()
    meta = body["currency_meta"]
    assert (body["reporting_currency"], meta["requested"], meta["requested_from"], meta["reason"]) == (
        "USD", "USD", "profile", None)
    meta = api.get("/performance/summary", params={"currency": "CNY"}).json()["currency_meta"]
    assert (meta["requested"], meta["requested_from"], meta["reason"]) == ("CNY", "query", None)
    api.put("/settings/reporting-currency", json={"reporting_currency": "CNY"})
    assert api.get("/settings/reporting-currency").json()["stored"] == "CNY"


def test_put_handler_passes_the_mark_dirty_check():
    import ast
    import importlib.util

    spec = importlib.util.spec_from_file_location("check_mark_dirty", REPO / "scripts" / "check_mark_dirty.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    prefs_path = REPO / "src" / "api" / "routes" / "_settings" / "preferences.py"
    assert prefs_path in module.iter_route_files()
    tree = ast.parse(prefs_path.read_text(encoding="utf-8"), filename=str(prefs_path))
    async_funcs = {
        node.name for node in ast.walk(tree) if isinstance(node, ast.AsyncFunctionDef)
    }
    assert "put_reporting_currency" in async_funcs, (
        f"put_reporting_currency moved out of {prefs_path.relative_to(REPO)} — update this guard"
    )
    flagged = module.check_file(prefs_path)
    assert not [line for line in flagged if "reporting_currency" in line]


# ── C8: fallback and stale labels (test routes, real dependency) ─────────────

def _probe_app() -> FastAPI:
    app = FastAPI()

    @app.get("/probe")
    async def probe(db=Depends(get_db), ctx=Depends(reporting_context())):
        return with_envelope({"value": 1.0}, ctx)

    @app.get("/probe-usd")
    async def probe_usd(db=Depends(get_db), ctx=Depends(reporting_context(usd=True))):
        return with_envelope({"value": 1.0}, ctx)

    return app


def _rates(rows):
    def seed(db, *, with_rates):
        for day, value in rows:
            db.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', ?, 'FRED:DEXCHUS')", [day, value])
    return seed


@pytest.fixture
def probe(tmp_path, monkeypatch):
    def make(rows):
        fx.isolate(monkeypatch, fx.build_db(tmp_path / str(len(rows)), seed=_rates(rows)))
        return TestClient(_probe_app())
    return make


def test_no_stored_rate_is_the_labelled_fallback(probe):
    from src.data_manager.currency_converter import get_default_rate

    client = probe([])
    resp = client.get("/probe")
    body = resp.json()
    assert (body["reporting_currency"], body["fx_rate"], body["fx_as_of"]) == (
        "CNY", get_default_rate("USDCNY"), None)
    assert body["currency_meta"]["fx_basis"] == "config_fallback"
    assert body["currency_meta"]["fx_source"] == "config"
    assert resp.headers["X-FX-As-Of"] == ""
    body = client.get("/probe-usd", params={"currency": "USD"}).json()
    assert body["reporting_currency"] == "CNY"
    assert (body["currency_meta"]["reason"], body["currency_meta"]["fx_basis"]) == (
        "rate_unavailable", "config_fallback")


def test_a_stale_row_is_used_and_labelled(probe):
    old = date.today() - timedelta(days=9)
    client = probe([(old, 6.70)])
    body = client.get("/probe").json()
    assert (body["fx_rate"], body["fx_as_of"], body["currency_meta"]["fx_basis"]) == (
        6.70, old.isoformat(), "stale")
    body = client.get("/probe-usd", params={"currency": "USD"}).json()
    assert (body["reporting_currency"], body["currency_meta"]["reason"]) == ("USD", None)
    assert client.get("/probe-usd", params={"currency": "USD"}).headers["X-Reporting-Currency"] == "USD"
