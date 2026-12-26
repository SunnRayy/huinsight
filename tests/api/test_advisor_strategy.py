"""GET /advisor/strategy/alignment and GET /advisor/strategy/memo-decision-counts (Program RVW WS-6b).

Contract: docs/api-specs/advisor-strategy.md, Section C backend items 1, 5-8. Synthetic
persona-style rows on in-memory or temp-file databases; the clock is injected through
the router's ``get_today``. Section arithmetic is covered in
tests/services/test_advisor_strategy.py.
"""
from __future__ import annotations

from datetime import date

import duckdb
import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.api.routes.advisor_strategy import get_today
from src.database.connector import DatabaseConnector, connect_readonly_with_retry
from src.services import advisor_strategy as service
from src.services.compass_allocation import build_compass_allocation
from tests.services.test_advisor_strategy import TODAY, _prepare, memo, seed_portfolio, trade

PATHS = ["/advisor/strategy/alignment", "/advisor/strategy/memo-decision-counts"]


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    _prepare(conn)
    yield conn
    conn.close()


@pytest.fixture
def client(db):
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_today] = lambda: TODAY
    yield TestClient(app)
    app.dependency_overrides.clear()


def _seed(db) -> int:
    seed_portfolio(db)
    memo_id = memo(db)
    trade(db, date(2026, 6, 1), linked_memo_id=memo_id, suggestion_source="manual")
    trade(db, date(2026, 5, 30), decision_reason="trim after the run", suggestion_source="manual")
    trade(db, date(2026, 6, 10), suggestion_source="imported", decision_reason="SYN BROKER DESC")
    return memo_id


# ── 1. The allocation card is the Allocation Report's numbers ─────────────


def test_alignment_payload(client, db):
    memo_id = _seed(db)
    r = client.get("/advisor/strategy/alignment?days=30")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"as_of", "allocation", "memo_share", "trading_frequency", "errors"}
    assert body["as_of"] == "2026-06-15" and body["errors"] == {}

    report = {row["class_name"]: row for row in build_compass_allocation(db) if row["is_top_level"]}
    for cls in body["allocation"]["classes"]:
        assert cls["actual_pct"] == report[cls["class_name"]]["current_pct"]
        assert cls["status"] == report[cls["class_name"]]["status"]
    assert body["allocation"]["largest_drift"]["class_name"] == "Equity"

    assert body["memo_share"] == {"days": 30, "from": "2026-05-16", "to": "2026-06-15",
                                  "decisions": 2, "memo_linked": 1, "pct": 50.0}
    assert [w["decisions"] for w in body["trading_frequency"]["windows"]] == [2, 2, 2]

    counts = client.get("/advisor/strategy/memo-decision-counts").json()
    assert counts == {str(memo_id): 1}


def test_days_defaults_to_90_and_is_bounded(client):
    assert client.get("/advisor/strategy/alignment").json()["memo_share"]["days"] == 90
    for bad in ("0", "366", "abc"):
        assert client.get(f"/advisor/strategy/alignment?days={bad}").status_code == 422, bad


# ── 7. Empty database ───────────────────────────────────────────────────────


def test_empty_database_is_a_200_with_unknowns(client):
    r = client.get("/advisor/strategy/alignment")
    assert r.status_code == 200
    body = r.json()
    assert body["errors"] == {}
    assert body["allocation"] == {"risk_profile": None, "classes": [], "largest_drift": None,
                                  "drifting_count": None, "exempted_drifting_count": None, "report_path": "/compass"}
    assert body["memo_share"]["pct"] is None and body["memo_share"]["decisions"] == 0
    assert [w["decisions"] for w in body["trading_frequency"]["windows"]] == [0, 0, 0]
    r = client.get("/advisor/strategy/memo-decision-counts")
    assert r.status_code == 200 and r.json() == {}


# ── 8. Partial and total failure ─────────────────────────────────────────


def test_one_failing_section_still_serves_the_others(client, db, monkeypatch):
    _seed(db)

    def boom(*_a, **_k):
        raise RuntimeError("synthetic failure at /private/path")

    monkeypatch.setattr(service, "memo_share", boom)
    r = client.get("/advisor/strategy/alignment")
    assert r.status_code == 200
    body = r.json()
    assert body["memo_share"] is None and body["errors"] == {"memo_share": "RuntimeError"}
    assert body["allocation"]["classes"] and body["trading_frequency"]["windows"]
    assert "/private/path" not in r.text


def test_total_failure_is_an_error_not_an_empty_200(client, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("synthetic failure")

    for name in ("allocation_vs_profile", "memo_share", "trading_frequency", "memo_decision_counts"):
        monkeypatch.setattr(service, name, boom)
    for path in PATHS:
        r = client.get(path)
        assert r.status_code == 500, path
        assert set(r.json()) == {"error"}, path


# ── 5. Neither endpoint writes ─────────────────────────────────────────────


@pytest.fixture
def db_file(tmp_path):
    path = str(tmp_path / "advisor_strategy.duckdb")
    conn = DatabaseConnector(path)
    _prepare(conn)
    _seed(conn)
    conn.close()
    return path


def _snapshot(conn) -> dict:
    tables = [r[0] for r in conn.execute("SHOW TABLES").fetchall()]
    state = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    state["trade_logs_rows"] = conn.execute("SELECT * FROM trade_logs ORDER BY id").fetchall()
    return state


def _record_writer_opens(monkeypatch) -> list:
    """Every read-write duckdb.connect (DatabaseConnector and raw callers go through it)."""
    real_connect = duckdb.connect
    writer_opens: list = []

    def guarded(database=":memory:", read_only=False, **kwargs):
        if not read_only:
            writer_opens.append(database)
        return real_connect(database, read_only=read_only, **kwargs)

    monkeypatch.setattr(duckdb, "connect", guarded)
    return writer_opens


def test_the_writer_guard_sees_a_writer_open(db_file, monkeypatch):
    """Anti-vacuity: the guard below does record a read-write open."""
    writer_opens = _record_writer_opens(monkeypatch)
    DatabaseConnector(db_file, read_only=False).close()
    monkeypatch.undo()
    assert writer_opens == [db_file]


@pytest.mark.parametrize("path", PATHS)
def test_get_opens_no_writer_and_works_read_only(db_file, monkeypatch, path):
    """Served on a read-only connection (a write would raise); no read-write open is attempted."""
    reader = connect_readonly_with_retry(db_file)
    before = _snapshot(reader)
    writer_opens = _record_writer_opens(monkeypatch)
    app.dependency_overrides[get_db] = lambda: reader
    app.dependency_overrides[get_today] = lambda: TODAY
    try:
        r = TestClient(app).get(path)
    finally:
        app.dependency_overrides.clear()
        monkeypatch.undo()
    assert r.status_code == 200, r.text
    if path.endswith("alignment"):
        assert r.json()["errors"] == {}
    assert writer_opens == []
    assert _snapshot(reader) == before
    reader.close()


@pytest.mark.parametrize("path", PATHS)
def test_get_leaves_every_table_unchanged_on_a_writable_connection(db_file, path):
    conn = DatabaseConnector(db_file, read_only=False)
    before = _snapshot(conn)
    app.dependency_overrides[get_db] = lambda: conn
    app.dependency_overrides[get_today] = lambda: TODAY
    try:
        r = TestClient(app).get(path)
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200, r.text
    assert _snapshot(conn) == before
    conn.close()


# ── 6. Mounted bare and under /api ─────────────────────────────────────────


@pytest.mark.parametrize("path", PATHS)
def test_reachable_with_and_without_api_prefix(client, db, path):
    _seed(db)
    bare = client.get(path)
    prefixed = client.get(f"/api{path}")
    assert bare.status_code == 200 and prefixed.status_code == 200
    assert bare.json() == prefixed.json()
