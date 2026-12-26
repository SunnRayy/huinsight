"""PUT /settings/llm primary-model validation and the removed legacy advisor PUT.

Uses a temp settings.yaml (settings_manager paths are monkeypatched), never the
real config/settings.yaml, and never opens the DB.
"""
from __future__ import annotations

import pytest
import yaml
from fastapi.testclient import TestClient

from src.services import settings_manager


def _initial() -> dict:
    return {
        "other": {"keep": True},
        "llm": {
            "channels": [],
            "primary_model": "old/model",
            "fallback_models": [],
            "temperature": 0.5,
            "max_output_tokens": 1000,
        },
    }


@pytest.fixture
def settings_file(tmp_path, monkeypatch):
    path = tmp_path / "settings.yaml"
    path.write_text(yaml.safe_dump(_initial()))
    monkeypatch.setattr(settings_manager, "SETTINGS_PATH", path)
    monkeypatch.setattr(settings_manager, "SETTINGS_LOCK_PATH", path.with_suffix(".lock"))
    monkeypatch.delenv("UIS_GCS_BUCKET", raising=False)
    return path


@pytest.fixture
def client(settings_file):
    from src.api.dependencies import get_db
    from src.api.main import app

    # These routes never touch the DB; override so the real one is never opened.
    app.dependency_overrides[get_db] = lambda: None
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


def _body(primary: str, *, enabled: bool = True, fallbacks=None) -> dict:
    return {
        "channels": [
            {
                "name": "Gemini",
                "provider": "gemini",
                "enabled": enabled,
                "api_key_env": "GEMINI_API_KEY",
                "models": ["gemini-4-hydrogen", "gemini-4-carbon"],
            }
        ],
        "primary_model": primary,
        "fallback_models": fallbacks or [],
        "temperature": 0.7,
        "max_output_tokens": 4096,
    }


def test_valid_primary_saves(client, settings_file):
    resp = client.put("/settings/llm", json=_body("gemini/gemini-4-hydrogen"))
    assert resp.status_code == 200
    assert resp.json()["primary_model"] == "gemini/gemini-4-hydrogen"
    saved = yaml.safe_load(settings_file.read_text())
    assert saved["llm"]["primary_model"] == "gemini/gemini-4-hydrogen"
    assert saved["other"] == {"keep": True}


def test_orphaned_primary_rejected_and_nothing_saved(client, settings_file):
    before = settings_file.read_text()
    resp = client.put("/settings/llm", json=_body("gemini/gemini-3.8-flash"))
    assert resp.status_code == 422
    err = resp.json()["error"]
    assert err["code"] == "ERR_PRIMARY_MODEL_NOT_IN_CHANNEL"
    assert "gemini/gemini-3.8-flash" in err["message"]
    assert settings_file.read_text() == before


def test_primary_in_disabled_channel_rejected(client, settings_file):
    before = settings_file.read_text()
    resp = client.put(
        "/settings/llm", json=_body("gemini/gemini-4-hydrogen", enabled=False)
    )
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "ERR_PRIMARY_MODEL_NOT_IN_CHANNEL"
    assert settings_file.read_text() == before


def test_rejection_writes_no_api_key(client, settings_file, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "src.api.routes.settings.env_manager.update_key",
        lambda *a, **k: calls.append(a),
    )
    body = _body("gemini/nope")
    body["channels"][0]["api_key_value"] = "sk-test-not-real"
    resp = client.put("/settings/llm", json=body)
    assert resp.status_code == 422
    assert calls == []


def test_fallback_equal_to_primary_is_dropped(client, settings_file):
    resp = client.put(
        "/settings/llm",
        json=_body(
            "gemini/gemini-4-hydrogen",
            fallbacks=["gemini/gemini-4-hydrogen", "gemini/gemini-4-carbon"],
        ),
    )
    assert resp.status_code == 200
    assert resp.json()["fallback_models"] == ["gemini/gemini-4-carbon"]
    saved = yaml.safe_load(settings_file.read_text())
    assert saved["llm"]["fallback_models"] == ["gemini/gemini-4-carbon"]


def test_legacy_advisor_put_removed(client, settings_file):
    before = settings_file.read_text()
    resp = client.put(
        "/ai-advisor/settings/llm",
        json={
            "primary_model": "x/y",
            "fallback_models": [],
            "temperature": 0.1,
            "max_output_tokens": 10,
        },
    )
    assert resp.status_code in (404, 405)
    assert settings_file.read_text() == before
