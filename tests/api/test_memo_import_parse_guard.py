"""POST /memo-import/parse: one at a time, and file splitting off the event loop."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.api.routes import memo_import as route
from src.database.connector import DatabaseConnector
from src.services.memo_import import MemoImportValidationError
from tests.mcp._fixture import build_mcp_db

BODY = {"files": [{"filename": "2026-12-20-a.md", "content": "# A\n\nBody"}]}


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = build_mcp_db(tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "demo-key")

    def _override_db():
        with DatabaseConnector(str(db_path), read_only=True) as conn:
            yield conn

    app.dependency_overrides[get_db] = _override_db
    yield TestClient(app)
    app.dependency_overrides.pop(get_db, None)


def test_a_second_parse_is_refused_while_one_runs_and_allowed_afterwards(client, monkeypatch):
    started, finish = threading.Event(), threading.Event()

    def slow_preflight(*_args, **_kwargs):
        started.set()
        assert finish.wait(20)
        raise MemoImportValidationError("ERR_DEMO", "stopped by the test")

    monkeypatch.setattr(route, "preflight_and_prepare", slow_preflight)
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(client.post, "/memo-import/parse", json=BODY)
        assert started.wait(20)
        second = client.post("/memo-import/parse", json=BODY)
        finish.set()
        assert first.result(20).json()["error"]["code"] == "ERR_DEMO"
    assert second.status_code == 429 and second.headers["retry-after"] == "30"
    assert second.json()["error"]["code"] == "ERR_MEMO_PARSE_BUSY"
    # The failed first parse released the slot.
    assert client.post("/memo-import/parse", json=BODY).json()["error"]["code"] == "ERR_DEMO"


def test_the_slot_is_released_after_an_unexpected_error(client, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError("/private/path")

    monkeypatch.setattr(route, "preflight_and_prepare", broken)
    for _ in range(2):
        resp = client.post("/memo-import/parse", json=BODY)
        assert resp.status_code == 500 and "/private/path" not in resp.text


def test_preflight_runs_in_a_worker_thread(client, monkeypatch):
    loops = []

    def spy(*_args, **_kwargs):
        import asyncio
        try:
            asyncio.get_running_loop()
            loops.append(True)
        except RuntimeError:
            loops.append(False)
        raise MemoImportValidationError("ERR_DEMO", "stopped by the test")

    monkeypatch.setattr(route, "preflight_and_prepare", spy)
    client.post("/memo-import/parse", json=BODY)
    assert loops == [False]
