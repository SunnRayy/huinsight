"""A cloud cold start restores the database and settings, but leaves the source files for first use."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api import main as api_main
from src.storage import source_files
from src.storage.source_files import SourcesNotReadyError

# No get_db here: the database opened at startup is a mock.


def _start_and_stop(monkeypatch, tmp_path):
    monkeypatch.setenv("UIS_GCS_BUCKET", "demo-bucket")
    monkeypatch.setenv("UIS_FINANCE_DIR", str(tmp_path / "sources"))
    monkeypatch.setenv("UIS_DB_PATH", str(tmp_path / "demo.duckdb"))
    monkeypatch.setenv("UIS_SEED_PROFILE", "example")

    async def run():
        async with api_main.lifespan(FastAPI()):
            pass

    names = ("download_settings_from_gcs", "download_reference_sheet_from_gcs", "download_verification_from_gcs",
             "bootstrap_database", "_seed_auth_credentials", "validate_operational_database")
    with patch.multiple(api_main, **{name: MagicMock() for name in names}), \
            patch.object(api_main, "download_db_from_gcs", return_value=True) as database, \
            patch.object(api_main, "DatabaseConnector", return_value=MagicMock()), \
            patch.object(api_main, "_migration_versions", return_value=[]), \
            patch.object(api_main, "MarketDataScheduler", return_value=AsyncMock()), \
            patch("src.services.settings_manager.seed_missing_readers", return_value=[]), \
            patch("src.api.auth_cache.refresh_from_db"), \
            patch("src.storage.gcs_flush.start_flush_task", new=AsyncMock()), \
            patch("src.storage.gcs_flush.stop_flush_task", new=AsyncMock()), \
            patch.object(source_files, "download_sources_from_gcs", return_value=[]) as sources:
        asyncio.run(run())
        assert database.call_count == 1
        assert sources.call_count == 0
        source_files.ensure_sources_ready()
        assert sources.call_count == 1


def test_cold_start_does_not_download_the_source_files(monkeypatch, tmp_path):
    _start_and_stop(monkeypatch, tmp_path)
    assert not hasattr(api_main, "download_sources_from_gcs")


def test_a_failed_download_answers_503_with_retry_after(monkeypatch):
    monkeypatch.delenv("UIS_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("UIS_GCS_BUCKET", raising=False)
    with patch("src.api.routes.settings._resolve_source_file", side_effect=SourcesNotReadyError("not ready")):
        resp = TestClient(api_main.app).get("/api/settings/sources/files/schwab")
    assert resp.status_code == 503 and resp.headers["retry-after"] == "5"
    assert resp.json()["error"] == {"code": "SOURCES_NOT_READY", "message": "not ready"}
