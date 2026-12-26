"""Agent-started sync (docs/api-specs/agent-sync.md, Section D acceptance items 1-11).

No real sync runs: run_sync_background is replaced. Every database is a temp file
with synthetic rows; get_db is overridden so no request can reach the real DB.
"""
import logging
import shutil
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import bcrypt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api import main as api_main
from src.api.auth_cache import CachedCreds
from src.api.dependencies import get_db
from src.api.middleware.auth import AGENT_SYNC_PATHS, BearerTokenMiddleware
from src.api.routes import agent_sync
from src.api.routes import sync as sync_module
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

TOKEN = "synthetic-agent-token-" + "k" * 30          # 52 chars, test-only
OWNER_PW = "synthetic-owner-pw"
T0 = datetime(2026, 11, 14, 9, 0, 0)
START, STATUS = "/api/agent/sync/start", "/api/agent/sync/status"
AGENT = {"X-UIS-Agent-Token": TOKEN}
STATUS_KEYS = {"running", "started_at", "started_by", "last_run", "agent_starts_last_24h",
               "cap", "next_allowed_at"}
LAST_RUN_KEYS = {"started_by", "finished_at", "success", "warning_count", "error_count",
                 "integrity_passed", "integrity_total", "net_worth_moved_over_5pct"}


def _build_db(path, holdings_rows):
    conn = DatabaseConnector(str(path))
    initialize_schema(conn)
    conn.execute("INSERT INTO holdings (snapshot_date, asset_id) "
                 "SELECT DATE '2026-01-01', 'SYN_' || i FROM range(?) t(i)", [holdings_rows])
    # Synthetic padding so the file clears the 1 MB suspect-DB threshold.
    conn.execute("CREATE TABLE _pad AS SELECT i, md5(i::VARCHAR) || md5((i + 1)::VARCHAR) AS s "
                 "FROM range(60000) t(i)")
    conn.execute("CHECKPOINT")
    conn.close()


@pytest.fixture(scope="module")
def templates(tmp_path_factory):
    base = tmp_path_factory.mktemp("agent_sync")
    _build_db(base / "good.duckdb", 600)
    _build_db(base / "thin.duckdb", 599)
    assert (base / "good.duckdb").stat().st_size > agent_sync._MIN_DB_BYTES
    return base


@pytest.fixture
def db_path(templates, tmp_path, monkeypatch):
    path = tmp_path / "unified.duckdb"
    shutil.copy(templates / "good.duckdb", path)
    monkeypatch.setenv("UIS_DB_PATH", str(path))
    return path


@pytest.fixture
def clock(monkeypatch):
    now = {"t": T0}
    monkeypatch.setattr(agent_sync, "_now", lambda: now["t"])
    return now


@pytest.fixture
def bg(monkeypatch):
    """Fake background sync: records the trigger; releases the flag unless told to hold."""
    calls = {"triggers": [], "hold": False}

    def fake(db_path, loop, trigger="sync"):
        calls["triggers"].append(trigger)
        if not calls["hold"]:
            _release()

    monkeypatch.setattr(sync_module, "run_sync_background", fake)
    return calls


def _release():
    sync_module._sync_running, sync_module._sync_started_at, sync_module._sync_started_by = (
        False, None, None)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    monkeypatch.setenv("UIS_AGENT_TOKEN", TOKEN)
    monkeypatch.delenv("UIS_AUTH_TOKEN", raising=False)
    monkeypatch.setattr(agent_sync, "_agent_starts", [])
    monkeypatch.setattr(agent_sync, "_persisted_cache", None)
    _release()

    def _no_db():
        raise AssertionError("a request reached get_db")

    api_main.app.dependency_overrides[get_db] = _no_db
    yield
    api_main.app.dependency_overrides.pop(get_db, None)
    _release()


@pytest.fixture
def client():
    return TestClient(api_main.app)  # get_db is overridden in _isolate


def _write(db_path, sql, params=()):
    conn = DatabaseConnector(str(db_path))
    conn.execute(sql, list(params))
    conn.close()


def _persist_agent_run(db_path, local_time, trigger="agent"):
    """What record_sync_metrics writes: recorded_at is naive UTC."""
    utc = local_time.astimezone(timezone.utc).replace(tzinfo=None)
    _write(db_path, "INSERT INTO sync_metrics_log (recorded_at, trigger, ledger_hashes, metrics) "
                    "VALUES (?, ?, '{}', '{}')", [utc, trigger])


# 1 ─ feature disabled ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("value", [None, "", "x" * 31])
@pytest.mark.parametrize("auth_mode", [False, True])
def test_disabled_feature_is_404_with_and_without_header(client, monkeypatch, value, auth_mode, bg):
    if value is None:
        monkeypatch.delenv("UIS_AGENT_TOKEN", raising=False)
    else:
        monkeypatch.setenv("UIS_AGENT_TOKEN", value)
    if auth_mode:
        monkeypatch.setenv("UIS_AUTH_TOKEN", "owner-secret")
    for headers in ({}, {"X-UIS-Agent-Token": value or "x"}, AGENT):
        for path in (START, STATUS, "/agent/sync/start", "/agent/sync/status"):
            r = (client.post if path.endswith("start") else client.get)(path, headers=headers)
            assert r.status_code == 404 and r.json() == {"detail": "Not Found"}, (path, headers)
    assert bg["triggers"] == []


# 2 ─ wrong token 401, right token 202 / 200 ───────────────────────────────────
@pytest.mark.parametrize("auth_mode", [False, True])
def test_wrong_token_401_right_token_202_200(client, db_path, clock, bg, monkeypatch, auth_mode):
    if auth_mode:
        monkeypatch.setenv("UIS_AUTH_TOKEN", "owner-secret")
    for bad in ({}, {"X-UIS-Agent-Token": TOKEN[:-1]}, {"X-UIS-Agent-Token": TOKEN + "x"}):
        assert client.post(START, headers=bad).status_code == 401
        assert client.get(STATUS, headers=bad).json() == {"detail": "Unauthorized"}
    assert bg["triggers"] == []
    r = client.post(START, headers=AGENT)
    assert r.status_code == 202, r.text
    assert r.json() == {"status": "started", "started_at": T0.isoformat(),
                        "agent_starts_last_24h": 1, "cap": 2}
    assert bg["triggers"] == ["agent"]
    assert client.get(STATUS, headers=AGENT).status_code == 200


# 3 ─ agent token anywhere else is no credential ───────────────────────────────
@pytest.mark.parametrize("method,path", [
    ("get", "/api/dashboard/kpi"), ("post", "/api/sync/start"), ("post", "/api/settings/llm"),
    ("post", "/api/auth/change-password"), ("get", "/api/sync/stream"),
])
def test_agent_token_rejected_on_other_paths(client, monkeypatch, bg, method, path):
    monkeypatch.setenv("UIS_AUTH_TOKEN", "owner-secret")
    with_token = getattr(client, method)(path, headers=AGENT)
    without = getattr(client, method)(path)
    assert with_token.status_code == 401 and without.status_code == 401
    assert with_token.json() == without.json()
    assert bg["triggers"] == [] and not sync_module._sync_running


# 4 ─ owner bearer is not accepted on the agent paths ──────────────────────────
@pytest.mark.parametrize("auth_mode", [False, True])
def test_owner_bearer_rejected_on_agent_paths(client, monkeypatch, bg, auth_mode):
    if auth_mode:
        monkeypatch.setenv("UIS_AUTH_TOKEN", "owner-secret")
    pw_hash = bcrypt.hashpw(OWNER_PW.encode(), bcrypt.gensalt()).decode()
    creds = CachedCreds(configured=True, password_hash=pw_hash, token_version=1)
    bearer = {"Authorization": f"Bearer {OWNER_PW}.1"}
    with patch("src.api.auth_cache.get", return_value=creds):
        assert client.get("/api/sync/status", headers=bearer).status_code == 200  # bearer is valid
        assert client.post(START, headers=bearer).status_code == 401
        assert client.get(STATUS, headers=bearer).status_code == 401
    assert bg["triggers"] == []


# 5 ─ cap: third start 429, rolling window ─────────────────────────────────────
def test_third_start_429_until_window_passes(client, db_path, clock, bg):
    assert client.post(START, headers=AGENT).status_code == 202
    clock["t"] = T0 + timedelta(hours=1)
    assert client.post(START, headers=AGENT).json()["agent_starts_last_24h"] == 2
    clock["t"] = T0 + timedelta(hours=2)
    r = client.post(START, headers=AGENT)
    assert r.status_code == 429
    err = r.json()["error"]
    assert err["code"] == "ERR_AGENT_SYNC_CAP" and err["cap"] == 2
    assert err["next_allowed_at"] == (T0 + timedelta(hours=24)).isoformat()
    assert r.headers["Retry-After"] == str(22 * 3600)
    status = client.get(STATUS, headers=AGENT).json()
    assert status["next_allowed_at"] == (T0 + timedelta(hours=24)).isoformat()
    assert bg["triggers"] == ["agent", "agent"]
    clock["t"] = T0 + timedelta(hours=24)
    r = client.post(START, headers=AGENT)
    assert r.status_code == 202 and r.json()["agent_starts_last_24h"] == 2


# 6 ─ cap from the persisted record after a restart ────────────────────────────
def test_cap_counted_from_persisted_record_after_restart(client, db_path, clock, bg, monkeypatch):
    _persist_agent_run(db_path, T0 - timedelta(hours=30))  # outside the window
    _persist_agent_run(db_path, T0 - timedelta(hours=5))
    _persist_agent_run(db_path, T0 - timedelta(hours=3))
    _persist_agent_run(db_path, T0 - timedelta(hours=1), trigger="sync")  # owner run
    monkeypatch.setattr(agent_sync, "_agent_starts", [])  # simulated restart
    status = client.get(STATUS, headers=AGENT).json()
    assert status["agent_starts_last_24h"] == 2
    expected_next = (T0 - timedelta(hours=5) + timedelta(hours=24)).isoformat()
    assert status["next_allowed_at"] == expected_next
    r = client.post(START, headers=AGENT)
    assert r.status_code == 429 and r.json()["error"]["next_allowed_at"] == expected_next
    assert bg["triggers"] == []


# 7 ─ one sync at a time ───────────────────────────────────────────────────────
def test_start_while_running_409_nothing_counted(client, db_path, clock, bg):
    sync_module._sync_running, sync_module._sync_started_by = True, "owner"
    sync_module._sync_started_at = "2026-11-14T08:59:00"
    r = client.post(START, headers=AGENT)
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "ERR_SYNC_RUNNING" and err["started_by"] == "owner"
    assert err["started_at"] == "2026-11-14T08:59:00"
    assert agent_sync._agent_starts == [] and bg["triggers"] == []


def test_owner_gets_409_while_agent_sync_runs(client, db_path, clock, bg):
    bg["hold"] = True
    assert client.post(START, headers=AGENT).status_code == 202
    assert client.get("/sync/status").json() == {
        "running": True, "started_at": T0.isoformat(), "started_by": "agent"}
    assert client.post("/sync/start").status_code == 409
    status = client.get(STATUS, headers=AGENT).json()  # served while the writer holds the DB
    assert status["running"] is True and status["started_by"] == "agent"
    assert client.post(START, headers=AGENT).json()["error"]["started_by"] == "agent"
    assert bg["triggers"] == ["agent"]


# 8 ─ suspect database ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("kind", ["thin", "tiny", "missing"])
def test_suspect_db_503_nothing_started_or_counted(client, templates, tmp_path, monkeypatch,
                                                   clock, bg, kind):
    path = tmp_path / "suspect.duckdb"
    if kind == "thin":
        shutil.copy(templates / "thin.duckdb", path)
    elif kind == "tiny":
        path.write_bytes(b"x" * 100)
    monkeypatch.setenv("UIS_DB_PATH", str(path))
    r = client.post(START, headers=AGENT)
    assert r.status_code == 503 and r.json()["error"]["code"] == "ERR_DB_SUSPECT"
    assert bg["triggers"] == [] and agent_sync._agent_starts == []
    assert not sync_module._sync_running


# 9 ─ status shape: exactly the interface keys, no amounts or names ────────────
def test_status_keys_and_last_run(client, db_path, clock, bg):
    body = client.get(STATUS, headers=AGENT).json()
    assert set(body) == STATUS_KEYS and body["last_run"] is None and body["started_by"] is None
    finished = T0 - timedelta(hours=2)
    _write(db_path, "INSERT INTO sync_audit_reports (id, created_at, report_type, net_worth_before,"
           " net_worth_after, net_worth_change_pct, integrity_passed, integrity_total, warnings,"
           " steps) VALUES ('syn-1', ?, 'sync', 100.0, 107.0, 7.0, 15, 16, ?, ?)",
           [finished, '["w1", "w2"]',
            '[{"name": "P2", "status": "failed", "critical": false},'
            ' {"name": "integrity_gate", "status": "ok", "critical": true}]'])
    _persist_agent_run(db_path, finished + timedelta(seconds=30))
    body = client.get(STATUS, headers=AGENT).json()
    assert set(body) == STATUS_KEYS and set(body["last_run"]) == LAST_RUN_KEYS
    assert body["last_run"] == {
        "started_by": "agent", "finished_at": finished.isoformat(), "success": True,
        "warning_count": 2, "error_count": 1, "integrity_passed": 15, "integrity_total": 16,
        "net_worth_moved_over_5pct": True}
    assert "107" not in str(body) and "w1" not in str(body)


def test_legacy_run_fields_are_null_not_zero(client, db_path, clock, bg):
    _write(db_path, "INSERT INTO sync_audit_reports (id, created_at, report_type, net_worth_before,"
           " net_worth_after, net_worth_change_pct, integrity_passed, integrity_total)"
           " VALUES ('syn-legacy', ?, 'sync', 0.0, 0.0, 0.0, 0, 0)", [T0 - timedelta(days=9)])
    last = client.get(STATUS, headers=AGENT).json()["last_run"]
    assert last == {"started_by": "unknown", "finished_at": (T0 - timedelta(days=9)).isoformat(),
                    "success": None, "warning_count": None, "error_count": None,
                    "integrity_passed": None, "integrity_total": None,
                    "net_worth_moved_over_5pct": None}


# 10 ─ owner start is uncapped and not counted ─────────────────────────────────
def test_owner_start_unaffected_by_cap(client, db_path, clock, bg):
    assert client.post("/sync/start").status_code == 200
    assert client.get(STATUS, headers=AGENT).json()["agent_starts_last_24h"] == 0
    client.post(START, headers=AGENT)
    client.post(START, headers=AGENT)
    assert client.post(START, headers=AGENT).status_code == 429
    assert client.post("/api/sync/start").status_code == 200
    assert client.get(STATUS, headers=AGENT).json()["agent_starts_last_24h"] == 2
    assert bg["triggers"] == ["sync", "agent", "agent", "sync"]


# 11 ─ both prefixes ───────────────────────────────────────────────────────────
def test_reachable_with_and_without_api_prefix(client, db_path, clock, bg):
    paths = {r.path for r in api_main.app.routes}
    assert {"/agent/sync/start", "/agent/sync/status", START, STATUS} <= paths
    assert client.get("/agent/sync/status", headers=AGENT).status_code == 200
    assert client.get(STATUS, headers=AGENT).status_code == 200
    assert client.post("/agent/sync/start", headers=AGENT).status_code == 202


def test_middleware_alone_decides_agent_paths(monkeypatch):
    """Without the route's own check: the middleware gives 404/401/pass in both modes."""
    bare = FastAPI()
    for p in AGENT_SYNC_PATHS:
        bare.add_api_route(p, lambda: {"reached": True}, methods=["GET", "POST"])
    bare.add_middleware(BearerTokenMiddleware)
    c = TestClient(bare)
    for auth_mode in (False, True):
        if auth_mode:
            monkeypatch.setenv("UIS_AUTH_TOKEN", "owner-secret")
        for p in AGENT_SYNC_PATHS:
            monkeypatch.setenv("UIS_AGENT_TOKEN", TOKEN)
            assert c.get(p).status_code == 401
            assert c.get(p, headers={"Authorization": "Bearer owner-secret"}).status_code == 401
            assert c.post(p, headers=AGENT).json() == {"reached": True}
            monkeypatch.delenv("UIS_AGENT_TOKEN")
            assert c.post(p, headers=AGENT).status_code == 404


# Path tricks: never an agent path that reaches another handler ────────────────
@pytest.mark.parametrize("url", [
    "/api/agent/sync/start/", "/api/agent/sync/start/x", "/API/agent/sync/start",
    "http://testserver//api/agent/sync/start", "/api/agent/sync/startx",
])
@pytest.mark.parametrize("auth_mode", [False, True])
def test_path_variants_are_not_agent_paths(client, db_path, clock, bg, monkeypatch, url, auth_mode):
    if auth_mode:
        monkeypatch.setenv("UIS_AUTH_TOKEN", "owner-secret")
    r = client.post(url, headers=AGENT, follow_redirects=False)
    if auth_mode:
        assert r.status_code == 401  # treated as any other path: no owner bearer
    else:
        assert r.status_code in (307, 404, 405)
    assert bg["triggers"] == [] and agent_sync._agent_starts == []


# Audit log lines, and the token never logged ──────────────────────────────────
def test_token_never_logged_and_starts_audited(client, db_path, clock, bg, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("UIS_AUTH_TOKEN", "owner-secret")
    client.post(START, headers={"X-UIS-Agent-Token": "wrong-" + TOKEN})
    client.post(START, headers=AGENT)
    client.get(STATUS, headers=AGENT)
    client.get("/api/dashboard/kpi", headers=AGENT)
    sync_module._sync_running, sync_module._sync_started_by = True, "owner"
    client.post(START, headers=AGENT)
    text = "\n".join(r.getMessage() + repr(r.args) for r in caplog.records)
    assert TOKEN not in text and TOKEN[:20] not in text
    msgs = [r.getMessage() for r in caplog.records if r.getMessage().startswith("AGENT_SYNC start")]
    assert msgs == ["AGENT_SYNC start refused reason=ERR_UNAUTHORIZED",
                    "AGENT_SYNC start accepted reason=OK",
                    "AGENT_SYNC start refused reason=ERR_SYNC_RUNNING"]
    assert all(r.levelno == logging.WARNING for r in caplog.records
               if r.getMessage().startswith("AGENT_SYNC start"))


# The trigger reaches the persisted record ─────────────────────────────────────
def test_trigger_threads_from_background_to_record_sync_metrics(monkeypatch):
    fake_full = MagicMock(return_value=MagicMock(success=True, info_messages=[], warnings=[]))
    monkeypatch.setattr(sync_module, "run_full_sync_v3", fake_full)
    monkeypatch.setattr(sync_module, "load_config", lambda: {})
    monkeypatch.setattr(sync_module, "DatabaseConnector", MagicMock())
    monkeypatch.setattr(sync_module, "_flush_and_report", lambda loop: None)
    sync_module.run_sync_background(":memory:", MagicMock(), trigger="agent")
    assert fake_full.call_args.kwargs["trigger"] == "agent"
    sync_module.run_sync_background(":memory:", MagicMock())
    assert fake_full.call_args.kwargs["trigger"] == "sync"

    import src.sync.orchestrator as orch
    from src.sync.phases.manifest import PIPELINE_MANIFEST
    for spec in PIPELINE_MANIFEST:
        monkeypatch.setattr(orch, spec.runner, lambda *a, **k: None)
    monkeypatch.setattr(orch, "_capture_sync_summary", lambda connector: {})
    monkeypatch.setattr("src.sync.reference_export.export_reference_sheet",
                        MagicMock(side_effect=RuntimeError("not in tests")))
    monkeypatch.setattr("src.services.attribution.compute_month", lambda *a, **k: None)
    seen = []
    monkeypatch.setattr("src.services.sync_metrics_log.record_sync_metrics",
                        lambda db, config, *, trigger="sync", note=None, run_rates=None,
                        sync_audit_id=None: seen.append(trigger) or 1)
    orch.run_full_sync_v3(connector=object(), config={}, trigger="agent")
    orch.run_full_sync_v3(connector=object(), config={})
    assert seen == ["agent", "sync"]
