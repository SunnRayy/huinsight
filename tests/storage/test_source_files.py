"""Source files are fetched from GCS on first use, once, and a failure stops the caller."""
from __future__ import annotations

import threading
import time

import pytest

from src.storage import source_files
from src.storage.source_files import SourcesNotReadyError, ensure_sources_ready


class _Downloader:
    def __init__(self, delay: float = 0.0):
        self.calls, self.error, self.delay = [], None, delay

    def __call__(self, bucket, directory):
        self.calls.append((bucket, directory))
        time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        return ["one-file"]


@pytest.fixture
def cloud(tmp_path, monkeypatch):
    monkeypatch.setenv("UIS_GCS_BUCKET", "demo-bucket")
    monkeypatch.setenv("UIS_FINANCE_DIR", str(tmp_path / "sources"))
    downloader = _Downloader()
    monkeypatch.setattr(source_files, "download_sources_from_gcs", downloader)
    source_files.reset_for_tests()
    yield downloader, tmp_path
    source_files.reset_for_tests()


def test_local_mode_never_downloads(cloud, monkeypatch):
    downloader, _ = cloud
    monkeypatch.delenv("UIS_GCS_BUCKET")
    ensure_sources_ready()
    assert downloader.calls == []


def test_first_use_downloads_and_later_uses_do_not(cloud):
    downloader, tmp_path = cloud
    for _ in range(3):
        ensure_sources_ready()
    assert downloader.calls == [("demo-bucket", str(tmp_path / "sources"))]
    assert (tmp_path / "sources").is_dir()


def test_a_failure_raises_marks_nothing_ready_and_the_next_call_retries(cloud, caplog):
    downloader, _ = cloud
    downloader.error = ConnectionError("https://storage.example/secret-path")
    for _ in range(2):
        with pytest.raises(SourcesNotReadyError) as failed:
            ensure_sources_ready()
        assert "secret-path" not in str(failed.value) and "ConnectionError" in str(failed.value)
    downloader.error = None
    ensure_sources_ready()
    ensure_sources_ready()
    assert len(downloader.calls) == 3


def test_concurrent_first_uses_share_one_download(cloud):
    downloader, _ = cloud
    downloader.delay = 0.1
    threads = [threading.Thread(target=ensure_sources_ready) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(downloader.calls) == 1


# ── Entry points ─────────────────────────────────────────────────────────────

def _resolve(tmp_path):
    from src.services.source_storage import resolve_source_file
    resolve_source_file({"source_registry": {}}, "schwab")


def _funding_workbook(tmp_path):
    from src.financial_analysis.twr_rereview import funding_workbook_path
    funding_workbook_path({"finance_dir": str(tmp_path)})


def _reader_validation(tmp_path):
    from src.validation.run_reader_validation import run_full_validation
    run_full_validation(config={}, db_path=str(tmp_path / "missing.duckdb"))


def _sync(tmp_path):
    from src.sync.orchestrator import run_full_sync_v3

    class NoDatabase:
        def __getattr__(self, name):
            raise AssertionError(f"the sync touched the database ({name}) before its source files were ready")

    run_full_sync_v3(NoDatabase(), {})


@pytest.mark.parametrize("entry", [_resolve, _funding_workbook, _reader_validation, _sync])
def test_every_entry_point_stops_when_the_files_cannot_be_fetched(cloud, entry):
    """A sync over an empty folder would take every holding for sold, so it must not start at all."""
    downloader, tmp_path = cloud
    downloader.error = TimeoutError("slow network")
    with pytest.raises(SourcesNotReadyError):
        entry(tmp_path)
    assert len(downloader.calls) == 1


def test_upload_target_lookup_downloads_once(cloud):
    downloader, tmp_path = cloud
    _resolve(tmp_path)
    _resolve(tmp_path)
    assert len(downloader.calls) == 1
