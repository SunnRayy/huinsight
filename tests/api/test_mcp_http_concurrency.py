"""The MCP endpoint never holds a database connection while a body arrives, and reads run off the event loop."""
from __future__ import annotations

import asyncio
import json
import threading
import time
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from src.api.dependencies import get_db_path
from src.api.main import app
from src.api.routes import mcp as mcp_route
from tests.mcp._fixture import build_mcp_db

CALL = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "get_ratio_management_status", "arguments": {}}}


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    for name in ("UIS_AUTH_TOKEN", "UIS_MCP_TOKEN", "UIS_GCS_BUCKET", "UIS_MCP_ALLOW_PROPOSALS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("UIS_DB_MIN_FILE_BYTES", "0")
    path = str(build_mcp_db(tmp_path))
    app.dependency_overrides[get_db_path] = lambda: path
    yield path
    app.dependency_overrides.clear()


async def _post(body_parts, on_part=lambda index: None):
    """POST /api/mcp through ASGI by hand, so the test sees the moment each body part is asked for."""
    parts = list(body_parts)
    sent = []

    async def receive():
        index = len(body_parts) - len(parts)
        on_part(index)
        await asyncio.sleep(0)
        if not parts:
            return {"type": "http.disconnect"}
        body = parts.pop(0)
        return {"type": "http.request", "body": body, "more_body": bool(parts)}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "POST", "path": "/api/mcp", "raw_path": b"/api/mcp", "query_string": b"",
             "root_path": "", "scheme": "http", "http_version": "1.1", "client": ("127.0.0.1", 1), "server": ("localhost", 80),
             "headers": [(b"host", b"localhost"), (b"content-type", b"application/json")]}
    await app(scope, receive, send)
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    return status, json.loads(b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body"))


def _recording_connect(events, delay=0.0):
    real = mcp_route.connect_readonly_with_retry

    @contextmanager
    def connect(path):
        events.append(("open", threading.current_thread()))
        try:
            with real(path) as conn:
                time.sleep(delay)
                yield conn
        finally:
            events.append(("close", threading.current_thread()))

    return connect


def test_database_opens_only_after_the_whole_body_and_in_a_worker_thread(db_path):
    events = []
    raw = json.dumps(CALL).encode()
    parts = [raw[i:i + 20] for i in range(0, len(raw), 20)]
    opened_while_reading = []
    with patch.object(mcp_route, "connect_readonly_with_retry", _recording_connect(events)):
        status, answer = asyncio.run(_post(parts, lambda index: opened_while_reading.append(
            index < len(parts) and bool(events))))
    assert status == 200 and answer["result"]["isError"] is False
    assert not any(opened_while_reading)
    assert [name for name, _ in events] == ["open", "close"]
    assert all(thread is not threading.main_thread() for _, thread in events)


@pytest.mark.parametrize("body, status", [(b"{bad", 400), (json.dumps([{**CALL, "id": n} for n in range(6)]).encode(), 200)])
def test_a_refused_body_never_opens_the_database(db_path, body, status):
    events = []
    with patch.object(mcp_route, "connect_readonly_with_retry", _recording_connect(events)):
        got, answer = asyncio.run(_post([body]))
    assert got == status and answer["error"]["code"] in (-32700, -32600)
    assert events == []


def test_at_most_two_reads_at_once_and_the_event_loop_stays_free(db_path):
    events = []

    async def scenario():
        calls = asyncio.gather(*(_post([json.dumps(CALL).encode()]) for _ in range(6)))
        ticks = 0
        while not calls.done():
            await asyncio.sleep(0.01)
            ticks += 1
        return await calls, ticks

    # A stub in place of DuckDB: this test is about scheduling only.
    with patch.object(mcp_route, "connect_readonly_with_retry", _stub_connect(events, 0.05)), \
            patch.object(mcp_route, "validate_operational_database"):
        answers, ticks = asyncio.run(scenario())
    assert [status for status, _ in answers] == [200] * 6
    active = peak = 0
    for name, _thread in events:
        active += 1 if name == "open" else -1
        peak = max(peak, active)
    assert peak == mcp_route.MAX_CONCURRENT_READS == 2
    assert ticks >= 5


def _stub_connect(events, delay):
    @contextmanager
    def connect(_path):
        events.append(("open", threading.current_thread()))
        time.sleep(delay)
        try:
            yield MagicMock()
        finally:
            events.append(("close", threading.current_thread()))

    return connect
