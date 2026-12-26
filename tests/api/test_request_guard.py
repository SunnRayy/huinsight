"""Request guard: body limits, Origin and Host checks (docs/api-specs/auth.md, "Request guard")."""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import FastAPI, Request
from fastapi.dependencies.utils import get_flat_dependant
from fastapi.params import File
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from src.api import allowed_origins
from src.api import main as api_main
from src.api.middleware.request_guard import (
    DEFAULT_BODY_LIMIT, KIB, MIB, RequestGuardMiddleware, UPLOAD_BODY_LIMIT, body_limit,
)

# These tests use a bare app, or are refused before any route runs: no get_db, no database.


@pytest.fixture(autouse=True)
def _no_configured_origin(monkeypatch):
    for name in ("UIS_ALLOWED_ORIGIN", "UIS_SCHEDULER_AUDIENCE", "UIS_AUTH_TOKEN", "UIS_MCP_TOKEN", "UIS_GCS_BUCKET"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def guarded():
    """Every path answers with the number of body bytes the route could read."""
    app = FastAPI()

    @app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def echo(path: str, request: Request):
        return {"size": len(await request.body())}

    app.add_middleware(RequestGuardMiddleware)
    return TestClient(app)


def _chunks(total: int, piece: int = 64 * KIB):
    while total > 0:
        yield b"x" * min(piece, total)
        total -= piece


# ── Body limits ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path, limit", [
    ("/auth/login", 4 * KIB),
    ("/mcp", 256 * KIB),
    ("/memo-import/propose-json", 512 * KIB),
    ("/memo-import/parse", 2 * MIB),
    ("/watchers/obligations", 1 * MIB),
    ("/settings/sources/upload/schwab", 30 * MIB),
    ("/settings/import-adapters/demo/upload", 30 * MIB),
    ("/intake/batches/b-1/files", 30 * MIB),
    ("/performance/ttfund-cli-import", 30 * MIB),
])
def test_limit_per_route_with_and_without_content_length(guarded, path, limit):
    for url in (path, "/api" + path, f"/api{path}/"):
        assert body_limit(url) == limit, url
    if limit > 2 * MIB:
        assert guarded.post(path, content=b"x" * (2 * MIB)).json() == {"size": 2 * MIB}
        declared = guarded.post(path, content=b"x", headers={"Content-Length": str(limit + 1)})
        assert declared.status_code == 413
        return
    url = "/api" + path
    assert guarded.post(url, content=b"x" * limit).json() == {"size": limit}
    assert guarded.post(url, content=_chunks(limit)).json() == {"size": limit}
    for body in (b"x" * (limit + 1), _chunks(limit + 1)):  # declared size, then chunked transfer without one
        refused = guarded.post(url, content=body)
        assert refused.status_code == 413
        assert refused.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


@pytest.mark.parametrize("path", ["/settings/sources/upload", "/settings/sources/upload/a/b", "/x/settings/sources/upload/a",
                                  "/auth/login/x", "/API/auth/login"])
def test_paths_that_only_look_like_a_listed_one_get_the_default(path):
    assert body_limit(path) == DEFAULT_BODY_LIMIT


def test_every_file_route_of_the_app_has_the_upload_limit():
    """A new UploadFile route missing from UPLOAD_PATHS would refuse every file above 1 MiB."""
    found = []
    for route in api_main.app.routes:
        if not isinstance(route, APIRoute):
            continue
        params = get_flat_dependant(route.dependant).body_params
        if any(isinstance(param.field_info, File) for param in params):
            found.append(route.path)
            assert body_limit(route.path.replace("{", "").replace("}", "")) == UPLOAD_BODY_LIMIT, route.path
    assert len(found) >= 3


def _run_asgi(app, messages, headers=(), path="/auth/login"):
    """Drive an ASGI app by hand. Returns what it sent and how many body messages it took."""
    sent, taken = [], []
    queue = list(messages)

    async def receive():
        taken.append(1)
        return queue.pop(0)

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": path, "query_string": b"", "http_version": "1.1",
             "headers": [(b"host", b"localhost"), *headers]}
    asyncio.run(app(scope, receive, send))
    return sent, len(taken)


def test_oversized_stream_is_cut_off_at_the_limit_not_read_to_the_end():
    """The memory attack on the public login route: an endless chunked body."""
    async def greedy(scope, receive, send):
        while (await receive()).get("more_body"):
            pass
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"late answer"})

    endless = [{"type": "http.request", "body": b"x" * 1024, "more_body": True}] * 1000
    sent, taken = _run_asgi(RequestGuardMiddleware(greedy), endless)
    assert taken == 5  # 4 KiB fit, the fifth piece crosses the limit
    assert [m["type"] for m in sent] == ["http.response.start", "http.response.body"]
    assert sent[0]["status"] == 413 and json.loads(sent[1]["body"])["error"]["code"] == "PAYLOAD_TOO_LARGE"


def test_wrong_content_length_does_not_lift_the_limit():
    async def reads_once(scope, receive, send):
        await receive()

    body = [{"type": "http.request", "body": b"x" * 5000, "more_body": False}]
    sent, _ = _run_asgi(RequestGuardMiddleware(reads_once), body, headers=[(b"content-length", b"10")])
    assert sent[0]["status"] == 413


def test_an_error_inside_the_app_is_not_swallowed():
    async def broken(scope, receive, send):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        _run_asgi(RequestGuardMiddleware(broken), [])


# ── Origin ───────────────────────────────────────────────────────────────────

LOOPBACK = ["http://localhost:5003", "https://localhost", "http://127.0.0.1:9999", "http://[::1]:5003"]
FOREIGN = ["https://evil.example", "null", "http://localhost.evil.example", "http://127.0.0.1.evil.example",
           "https://localhost@evil.example", "file://", "http://localhost:5003/path", "", "http://localhost:99999"]


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_cross_site_writes_are_refused(guarded, method):
    for origin in FOREIGN:
        refused = guarded.request(method, "/api/watchers/obligations", headers={"Origin": origin})
        assert refused.status_code == 403, origin
        assert refused.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"
        assert "access-control-allow-origin" not in refused.headers
    for origin in LOOPBACK:
        assert guarded.request(method, "/api/watchers/obligations", headers={"Origin": origin}).status_code == 200, origin
    assert guarded.request(method, "/api/watchers/obligations").status_code == 200  # curl, Cloud Scheduler


def test_reads_with_a_foreign_origin_are_left_to_cors(guarded):
    assert guarded.get("/api/dashboard/kpi", headers={"Origin": "https://evil.example"}).status_code == 200


@pytest.mark.parametrize("path", ["/mcp", "/api/mcp", "/api/mcp/"])
def test_mcp_checks_the_origin_of_every_method(guarded, path):
    for method in ("GET", "POST", "DELETE"):
        assert guarded.request(method, path, headers={"Origin": "https://evil.example"}).status_code == 403
        assert guarded.request(method, path, headers={"Origin": "http://localhost:5003"}).status_code == 200
        assert guarded.request(method, path).status_code == 200  # desktop and CLI clients send no Origin


def test_configured_origins_and_the_second_cloud_run_address(guarded, monkeypatch):
    monkeypatch.setenv("UIS_ALLOWED_ORIGIN", "https://app.example.com, https://uis-1.run.app/")
    listed = {"Origin": "https://app.example.com"}
    other_form = {"Host": "uis-abc-uc.a.run.app", "Origin": "https://uis-abc-uc.a.run.app"}
    assert guarded.post("/api/mcp", headers=listed).status_code == 200
    assert guarded.post("/api/x", headers=listed).status_code == 200
    assert guarded.post("/api/x", headers={"Origin": "http://app.example.com"}).status_code == 403  # http, not https
    assert guarded.post("/api/x", headers={"Origin": "https://app.example.com:8443"}).status_code == 403
    # The same service under its other URL: its own page may write, but MCP keeps the strict list.
    assert guarded.post("/api/x", headers=other_form).status_code == 200
    assert guarded.post("/api/mcp", headers=other_form).status_code == 403
    # Another Cloud Run service is a stranger.
    assert guarded.post("/api/x", headers={**other_form, "Origin": "https://evil-uc.a.run.app"}).status_code == 403


def test_a_star_does_not_switch_the_check_off(guarded, monkeypatch):
    monkeypatch.setenv("UIS_ALLOWED_ORIGIN", "*")
    assert guarded.post("/api/x", headers={"Origin": "https://evil.example"}).status_code == 403


def test_two_origin_headers_are_refused():
    async def never(scope, receive, send):
        raise AssertionError("the app must not run")

    twice = [(b"origin", b"http://localhost:5003"), (b"origin", b"https://evil.example")]
    sent, _ = _run_asgi(RequestGuardMiddleware(never), [], headers=twice)
    assert sent[0]["status"] == 403


# ── Host ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("host", ["localhost", "localhost:8008", "LOCALHOST", "127.0.0.1:8008", "[::1]:8008", "testserver",
                                  "uis-abc-uc.a.run.app", "uis-abc-uc.a.run.app.", "jobs.example.com", "app.example.com:443"])
def test_own_hosts_pass(guarded, monkeypatch, host):
    monkeypatch.setenv("UIS_ALLOWED_ORIGIN", "https://app.example.com")
    monkeypatch.setenv("UIS_SCHEDULER_AUDIENCE", "https://jobs.example.com")
    assert guarded.get("/api/x", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize("host", ["evil.example", "localhost.evil.example", "run.app.evil.example", "evilrun.app",
                                  "h/api/mcp?", "localhost/x", "a b", "user@localhost", "192.168.1.20:8008", "[::2]"])
def test_foreign_hosts_are_refused(guarded, host):
    """DNS rebinding: the page's own name stays in Host even when it resolves to 127.0.0.1."""
    refused = guarded.get("/api/dashboard/kpi", headers={"Host": host})
    assert refused.status_code == 400 and refused.json()["error"]["code"] == "HOST_NOT_ALLOWED"


# ── On the real app ──────────────────────────────────────────────────────────

def test_guard_is_the_outermost_middleware_of_the_app():
    assert api_main.app.user_middleware[0].cls is RequestGuardMiddleware


def test_real_app_refuses_before_auth_and_an_allowed_page_can_read_the_error(monkeypatch):
    monkeypatch.setenv("UIS_AUTH_TOKEN", "owner-token-for-tests")
    client = TestClient(api_main.app)
    big = client.post("/api/auth/login", content=_chunks(5 * KIB), headers={"Origin": "http://localhost:5003"})
    assert big.status_code == 413
    assert big.headers["access-control-allow-origin"] == "http://localhost:5003"
    assert client.post("/api/auth/login", json={"password": "x"},
                       headers={"Origin": "https://evil.example"}).status_code == 403


def test_real_app_preflight(monkeypatch):
    monkeypatch.setenv("UIS_AUTH_TOKEN", "owner-token-for-tests")
    client = TestClient(api_main.app)
    ask = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "authorization"}
    ok = client.options("/api/watchers/obligations", headers={**ask, "Origin": "http://localhost:5003"})
    assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == "http://localhost:5003"
    foreign = client.options("/api/watchers/obligations", headers={**ask, "Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in foreign.headers


def test_cors_and_guard_agree_on_the_default_origins():
    assert all(allowed_origins.is_allowed_origin(origin) for origin in allowed_origins.cors_allow_origins())
