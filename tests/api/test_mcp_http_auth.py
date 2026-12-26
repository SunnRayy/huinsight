"""Tests for remote Streamable HTTP MCP transport, fail-closed auth matrix, token scoping, and batch writes."""
from __future__ import annotations

import importlib
import json
from unittest.mock import patch

import bcrypt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.auth_cache import CachedCreds
from src.api.dependencies import get_db_path
from src.api.main import app
from src.api.middleware.auth import BearerTokenMiddleware, mcp_token_check
from src.mcp import PROTOCOL_VERSION
from tests.mcp._fixture import build_mcp_db

VALID_MCP_TOKEN = "mcp-test-token-0123456789abcdef0123456789"
SHORT_MCP_TOKEN = "too-short-token"
OWNER_TOKEN = "owner-secret-token"
AGENT_TOKEN = "agent-token-0123456789abcdef0123456789ab"


def _empty_creds() -> CachedCreds:
    return CachedCreds(configured=False, password_hash=None, token_version=None)


@pytest.fixture
def mcp_client(tmp_path, monkeypatch):
    db_path = build_mcp_db(tmp_path)
    monkeypatch.delenv("UIS_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("UIS_MCP_TOKEN", raising=False)
    monkeypatch.delenv("UIS_MCP_ALLOW_PROPOSALS", raising=False)
    monkeypatch.delenv("UIS_AGENT_TOKEN", raising=False)
    monkeypatch.delenv("UIS_GCS_BUCKET", raising=False)
    monkeypatch.setenv("UIS_DB_MIN_FILE_BYTES", "0")  # the demo database is smaller than a real one

    app.dependency_overrides[get_db_path] = lambda: str(db_path)
    try:
        yield TestClient(app), db_path
    finally:
        app.dependency_overrides.clear()


def test_http_method_status_codes_and_limits(mcp_client):
    client, _db_path = mcp_client

    # GET & DELETE -> 405 with Allow: POST
    for fn in (client.get, client.delete):
        resp = fn("/api/mcp")
        assert resp.status_code == 405
        assert resp.headers.get("allow") == "POST"
        assert resp.json()["error"]["code"] == "ERR_MCP_METHOD_NOT_ALLOWED"

    # OPTIONS -> CORS preflight passes
    assert client.options("/api/mcp").status_code != 401

    # Wrong Content-Type -> 415
    assert client.post("/api/mcp", content="{}", headers={"Content-Type": "text/plain"}).status_code == 415

    # Oversized body (> 256 KiB) -> 413
    big = b"{" + b" " * 263_000 + b"}"
    assert client.post("/api/mcp", content=big, headers={"Content-Type": "application/json"}).status_code == 413

    # Malformed JSON -> 400 with -32700
    bad = client.post("/api/mcp", content="{bad", headers={"Content-Type": "application/json"})
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == -32700
    assert bad.headers.get("mcp-protocol-version") == PROTOCOL_VERSION

    # Deeply nested JSON (RecursionError) and lone surrogate -> 400 with -32700 (never 500)
    deep = client.post("/api/mcp", content=("[" * 2000 + "]" * 2000), headers={"Content-Type": "application/json"})
    assert deep.status_code == 400 and deep.json()["error"]["code"] == -32700
    surrogate = client.post(
        "/api/mcp",
        content='{"jsonrpc":"2.0","id":1,"method":"\\ud800"}',
        headers={"Content-Type": "application/json"},
    )
    assert surrogate.status_code == 400 and surrogate.json()["error"]["code"] == -32700

    # Notification-only -> 202 empty body
    notif = client.post("/api/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert notif.status_code == 202
    assert notif.content == b""
    assert notif.headers.get("mcp-protocol-version") == PROTOCOL_VERSION

    # Normal ping -> 200
    ok = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert ok.status_code == 200
    assert ok.json() == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert ok.headers.get("mcp-protocol-version") == PROTOCOL_VERSION


def test_four_state_mcp_token_check_and_six_row_auth_matrix(mcp_client, monkeypatch):
    client, _db_path = mcp_client
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}

    # Unit check of all 4 verdict states
    monkeypatch.delenv("UIS_MCP_TOKEN", raising=False)
    assert mcp_token_check({}) == "unset"
    monkeypatch.setenv("UIS_MCP_TOKEN", SHORT_MCP_TOKEN)
    assert mcp_token_check({"authorization": f"Bearer {SHORT_MCP_TOKEN}"}) == "misconfigured"
    monkeypatch.setenv("UIS_MCP_TOKEN", VALID_MCP_TOKEN)
    assert mcp_token_check({}) == "unauthorized"
    assert mcp_token_check({"authorization": f"Bearer {VALID_MCP_TOKEN}"}) == "ok"
    assert mcp_token_check({"Authorization": f"Bearer {VALID_MCP_TOKEN}"}) == "ok"

    # Row 1: UIS_AUTH_TOKEN unset + UIS_MCP_TOKEN unset -> local dev pass-through
    monkeypatch.delenv("UIS_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("UIS_MCP_TOKEN", raising=False)
    assert client.post("/api/mcp", json=ping).status_code == 200

    # Row 2: UIS_AUTH_TOKEN unset + UIS_MCP_TOKEN misconfigured (<32) -> FAIL CLOSED 401!
    monkeypatch.setenv("UIS_MCP_TOKEN", SHORT_MCP_TOKEN)
    assert client.post("/api/mcp", json=ping).status_code == 401
    assert client.post("/api/mcp", json=ping, headers={"Authorization": f"Bearer {SHORT_MCP_TOKEN}"}).status_code == 401
    assert client.options("/api/mcp").status_code != 401

    # Row 3: UIS_AUTH_TOKEN unset + UIS_MCP_TOKEN valid -> only MCP token accepted
    monkeypatch.setenv("UIS_MCP_TOKEN", VALID_MCP_TOKEN)
    assert client.post("/api/mcp", json=ping, headers={"Authorization": f"Bearer {VALID_MCP_TOKEN}"}).status_code == 200
    assert client.post("/api/mcp", json=ping).status_code == 401
    assert client.post("/api/mcp", json=ping, headers={"Authorization": f"Bearer {OWNER_TOKEN}"}).status_code == 401

    # Rows 4-6: UIS_AUTH_TOKEN set -> the owner token never opens the MCP endpoint
    monkeypatch.setenv("UIS_AUTH_TOKEN", OWNER_TOKEN)
    owner = {"Authorization": f"Bearer {OWNER_TOKEN}"}
    with patch("src.api.auth_cache.get", return_value=_empty_creds()):
        # Rows 4-5: UIS_MCP_TOKEN unset, or misconfigured (too short / a copy of the owner token) -> 503 for everybody
        for configured in (None, SHORT_MCP_TOKEN, "  "):
            _assert_mcp_not_configured(client, monkeypatch, configured, ping)

        # Row 6: UIS_MCP_TOKEN valid -> only the MCP token works
        monkeypatch.setenv("UIS_MCP_TOKEN", VALID_MCP_TOKEN)
        assert client.post("/api/mcp", json=ping, headers={"Authorization": f"Bearer {VALID_MCP_TOKEN}"}).status_code == 200
        for headers in ({}, owner, {"Authorization": f"Bearer {VALID_MCP_TOKEN}x"}, {"Authorization": VALID_MCP_TOKEN}):
            refused = client.post("/api/mcp", json=ping, headers=headers)
            assert refused.status_code == 401 and refused.headers["www-authenticate"] == "Bearer"
        assert client.get("/mcp").status_code == 401


def _assert_mcp_not_configured(client, monkeypatch, configured, ping):
    if configured is None:
        monkeypatch.delenv("UIS_MCP_TOKEN", raising=False)
    else:
        monkeypatch.setenv("UIS_MCP_TOKEN", configured)
    for token in (None, OWNER_TOKEN, SHORT_MCP_TOKEN, VALID_MCP_TOKEN):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        # GET /mcp too: the SPA-shell exemption for GET must not reach it.
        for resp in (client.post("/api/mcp", json=ping, headers=headers), client.get("/mcp", headers=headers)):
            assert resp.status_code == 503, (configured, token)
            assert resp.json()["error"]["code"] == "MCP_TOKEN_NOT_CONFIGURED"
            assert OWNER_TOKEN not in resp.text and SHORT_MCP_TOKEN not in resp.text
    assert client.options("/api/mcp").status_code not in (401, 503)


def test_versioned_session_token_is_refused_on_mcp(mcp_client, monkeypatch):
    """The token the login page hands out opens the REST API, never the MCP endpoint."""
    client, _db_path = mcp_client
    session = "demo-password.3"
    creds = CachedCreds(configured=True, password_hash=bcrypt.hashpw(b"demo-password", bcrypt.gensalt(4)).decode(),
                        token_version=3)
    monkeypatch.setenv("UIS_AUTH_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("UIS_MCP_TOKEN", VALID_MCP_TOKEN)
    headers = {"Authorization": f"Bearer {session}"}
    with patch("src.api.auth_cache.get", return_value=creds):
        assert client.get("/api/auth/validate", headers=headers).status_code == 200
        assert client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers=headers).status_code == 401


def test_mcp_token_equal_to_the_owner_token_counts_as_not_configured(mcp_client, monkeypatch):
    client, _db_path = mcp_client
    monkeypatch.setenv("UIS_AUTH_TOKEN", VALID_MCP_TOKEN)
    monkeypatch.setenv("UIS_MCP_TOKEN", VALID_MCP_TOKEN)
    resp = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                       headers={"Authorization": f"Bearer {VALID_MCP_TOKEN}"})
    assert resp.status_code == 503 and resp.json()["error"]["code"] == "MCP_TOKEN_NOT_CONFIGURED"


def test_cloud_mode_without_an_owner_token_still_fails_closed(mcp_client, monkeypatch):
    """The two secrets are set separately in the deploy, so a bucket alone must be enough to demand the MCP token."""
    client, _db_path = mcp_client
    monkeypatch.setenv("UIS_GCS_BUCKET", "demo-bucket")
    ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    assert client.post("/api/mcp", json=ping).status_code == 503
    monkeypatch.setenv("UIS_MCP_TOKEN", VALID_MCP_TOKEN)
    assert client.post("/api/mcp", json=ping).status_code == 401
    # Cloud mode refuses the settings template, and this checkout has no real settings.yaml.
    with patch("src.api.routes.mcp.load_settings", return_value={}):
        ok = client.post("/api/mcp", json=ping, headers={"Authorization": f"Bearer {VALID_MCP_TOKEN}"})
    assert ok.status_code == 200


def test_mcp_token_scoping_rejects_all_non_mcp_routes_and_trailing_slash(mcp_client, monkeypatch):
    client, _db_path = mcp_client
    monkeypatch.setenv("UIS_AUTH_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("UIS_MCP_TOKEN", VALID_MCP_TOKEN)
    monkeypatch.setenv("UIS_AGENT_TOKEN", AGENT_TOKEN)
    headers = {"Authorization": f"Bearer {VALID_MCP_TOKEN}"}

    with patch("src.api.auth_cache.get", return_value=_empty_creds()):
        for method, path in (
            ("GET", "/api/dashboard/kpi"),
            ("GET", "/api/settings"),
            ("GET", "/api/watchers/obligations"),
            ("GET", "/api/export/ai-context"),
            ("POST", "/api/agent/sync/start"),
            ("POST", "/api/mcp/"),
        ):
            resp = client.request(method, path, headers=headers)
            assert resp.status_code == 401, f"{method} {path} unexpectedly returned {resp.status_code}"

        # Host-header auth-bypass regression (request.scope["path"] vs forged request.url.path).
        # The request guard already refuses such a Host; auth alone must refuse it too (next test).
        forged_mcp = client.get(
            "/api/dashboard/kpi",
            headers={"Host": "h/api/mcp?", "Authorization": f"Bearer {VALID_MCP_TOKEN}"},
        )
        assert forged_mcp.status_code == 400
        forged_health = client.get("/api/dashboard/kpi", headers={"Host": "h/health?"})
        assert forged_health.status_code == 400


def test_auth_alone_ignores_a_forged_host_path(monkeypatch):
    monkeypatch.setenv("UIS_AUTH_TOKEN", OWNER_TOKEN)
    monkeypatch.setenv("UIS_MCP_TOKEN", VALID_MCP_TOKEN)
    bare = FastAPI()
    bare.add_middleware(BearerTokenMiddleware)
    client = TestClient(bare)
    with patch("src.api.auth_cache.get", return_value=_empty_creds()):
        for host in ("h/api/mcp?", "h/health?"):
            headers = {"Host": host, "Authorization": f"Bearer {VALID_MCP_TOKEN}"}
            assert client.get("/api/dashboard/kpi", headers=headers).status_code == 401


def test_http_proposals_default_readonly_and_enabled_mixed_write_read_batch(mcp_client, monkeypatch):
    client, _db_path = mcp_client

    # Default UIS_MCP_ALLOW_PROPOSALS unset -> hidden in tools/list, refused with -32003
    tools = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).json()["result"]["tools"]
    assert "propose_strategy_changes" not in {t["name"] for t in tools}

    refused = client.post(
        "/api/mcp",
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "propose_strategy_changes", "arguments": {}}},
    ).json()
    assert refused["error"]["code"] == -32003

    # Enable proposals -> validation error skips mark_dirty; valid batch writes + marks dirty + post-write read succeeds!
    monkeypatch.setenv("UIS_MCP_ALLOW_PROPOSALS", "true")
    with patch("src.services.db_write.mark_dirty") as mock_dirty:
        bad_prop = client.post(
            "/api/mcp",
            json={
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {
                    "name": "propose_strategy_changes",
                    "arguments": {
                        "source_label": "Bad Test",
                        "items": [{"entity_type": "emergency_fund", "payload": {"mode": "fixed_amount", "fixed_amount": -1, "fixed_currency": "CNY"}}],
                    },
                },
            },
        ).json()
        assert bad_prop["result"]["isError"] is True
        assert mock_dirty.call_count == 0

        # Mixed write + read JSON-RPC batch: write_in_thread closes db, next read item must reopen short-lived RO!
        batch_payload = [
            {
                "jsonrpc": "2.0", "id": 10, "method": "tools/call",
                "params": {
                    "name": "propose_strategy_changes",
                    "arguments": {
                        "source_label": "HTTP Batch Session",
                        "summary": "Mixed write+read batch",
                        "items": [{
                            "entity_type": "emergency_fund",
                            "payload": {"mode": "fixed_amount", "fixed_amount": 60000, "fixed_currency": "CNY"},
                        }],
                    },
                },
            },
            {
                "jsonrpc": "2.0", "id": 11, "method": "tools/call",
                "params": {"name": "list_strategy_proposals", "arguments": {"status": "pending_review"}},
            },
        ]
        batch_resp = client.post("/api/mcp", json=batch_payload)
        assert batch_resp.status_code == 200
        results = batch_resp.json()
        assert len(results) == 2
        created = json.loads(results[0]["result"]["content"][0]["text"])
        listed = json.loads(results[1]["result"]["content"][0]["text"])
        assert created["source_label"] == "HTTP Batch Session"
        assert listed["count"] == 1
        assert listed["batches"][0]["batch_id"] == created["batch_id"]
        assert mock_dirty.call_count == 1


def test_cloud_run_mode_mounts_only_api_mcp(monkeypatch):
    import src.api.main as api_main

    monkeypatch.setenv("UIS_GCS_BUCKET", "test-bucket-mcp")
    monkeypatch.setenv("UIS_AUTH_TOKEN", OWNER_TOKEN)
    try:
        reloaded = importlib.reload(api_main)
        paths = {r.path for r in reloaded.app.routes if hasattr(r, "path")}
        assert "/api/mcp" in paths
        assert "/mcp" not in paths
    finally:
        monkeypatch.delenv("UIS_GCS_BUCKET", raising=False)
        monkeypatch.delenv("UIS_AUTH_TOKEN", raising=False)
        importlib.reload(api_main)
