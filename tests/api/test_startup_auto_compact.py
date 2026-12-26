"""The lifespan compacts between the DB download and the first connection, and only when there is a DB."""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI

from src.api import main as api_main


@pytest.mark.parametrize("has_db", [True, False])
def test_order_in_a_cloud_cold_start(monkeypatch, tmp_path, has_db):
    monkeypatch.setenv("UIS_GCS_BUCKET", "demo-bucket")
    monkeypatch.setenv("UIS_DB_PATH", str(tmp_path / "demo.duckdb"))
    monkeypatch.setenv("UIS_SEED_PROFILE", "example")
    monkeypatch.setenv("UIS_FIRST_DEPLOY", "1")
    calls = []

    def record(name, result=None):
        return lambda *args, **kwargs: calls.append(name) or result

    async def run():
        async with api_main.lifespan(FastAPI()):
            pass

    names = ("download_settings_from_gcs", "download_reference_sheet_from_gcs", "download_verification_from_gcs",
             "bootstrap_database", "_seed_auth_credentials", "validate_operational_database")
    with patch.multiple(api_main, **{name: MagicMock() for name in names}), \
            patch.object(api_main, "download_db_from_gcs", record("download", has_db)), \
            patch.object(api_main, "maybe_auto_compact", record("compact")), \
            patch.object(api_main, "DatabaseConnector", record("open", MagicMock())), \
            patch.object(api_main, "_migration_versions", return_value=[]), \
            patch.object(api_main, "MarketDataScheduler", return_value=AsyncMock()), \
            patch("src.services.settings_manager.seed_missing_readers", return_value=[]), \
            patch("src.api.auth_cache.refresh_from_db"), \
            patch("src.storage.gcs_flush.start_flush_task", new=AsyncMock()), \
            patch("src.storage.gcs_flush.stop_flush_task", new=AsyncMock()):
        asyncio.run(run())

    assert calls == (["download", "compact", "open"] if has_db else ["download", "open"])
