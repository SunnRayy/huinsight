"""The canonical DB is only replaced by a process that has read its current generation."""
from __future__ import annotations

import asyncio
import gzip
import json

import pytest

from src.storage import gcs, gcs_flush
from tests.storage.fake_gcs import FakeBucket, FakeClient

DB = "db/unified.duckdb"


@pytest.fixture
def bucket(monkeypatch):
    fake = FakeBucket()
    monkeypatch.setattr(gcs, "_get_client", lambda: FakeClient(fake))
    return fake


@pytest.fixture
def local(tmp_path):
    return tmp_path / "unified.duckdb"


def test_download_records_the_generation_it_read(bucket, local):
    generation = bucket.put(DB, b"v1")

    assert gcs.download_db_from_gcs("b", str(local)) is True

    assert local.read_bytes() == b"v1"
    assert gcs.get_known_generation() == generation


def test_first_deploy_may_create_the_object_once(bucket, local):
    local.write_bytes(b"new")
    assert gcs.download_db_from_gcs("b", str(local)) is False
    assert gcs.get_known_generation() == 0

    result = gcs.upload_db_to_gcs("b", str(local))

    assert result.success and result.generation == bucket.objects[DB][1] == gcs.get_known_generation()


def test_failed_download_keeps_the_previous_baseline(bucket, local, monkeypatch):
    bucket.put(DB, b"v1")
    gcs.set_known_generation(5)
    monkeypatch.setattr("tests.storage.fake_gcs.FakeBlob.download_to_filename",
                        lambda *a, **k: (_ for _ in ()).throw(ConnectionError("network")))
    with pytest.raises(ConnectionError):
        gcs.download_db_from_gcs("b", str(local))
    assert gcs.get_known_generation() == 5


def test_consecutive_uploads_move_the_generation_forward(bucket, local):
    bucket.put(DB, b"v1")
    gcs.download_db_from_gcs("b", str(local))
    seen = [gcs.get_known_generation()]
    for content in (b"v2", b"v3"):
        local.write_bytes(content)
        seen.append(gcs.upload_db_to_gcs("b", str(local)).generation)
        assert bucket.objects[DB] == (content, seen[-1]) and gcs.get_known_generation() == seen[-1]
    assert seen == sorted(set(seen))
    assert bucket.names("backups/conflict/") == []


def test_conflict_keeps_the_other_writers_db_and_saves_ours(bucket, local):
    bucket.put(DB, b"v1")
    gcs.download_db_from_gcs("b", str(local))
    baseline = gcs.get_known_generation()
    theirs = (b"other instance", bucket.put(DB, b"other instance"))
    local.write_bytes(b"ours")

    with pytest.raises(gcs.GCSGenerationConflictError) as caught:
        gcs.upload_db_to_gcs("b", str(local))

    assert bucket.objects[DB] == theirs
    assert caught.value.expected_generation == baseline == gcs.get_known_generation()
    assert [caught.value.conflict_backup] == bucket.names("backups/conflict/")
    assert caught.value.conflict_backup.endswith("_unified.duckdb.gz")
    assert gzip.decompress(bucket.objects[caught.value.conflict_backup][0]) == b"ours"


def test_a_process_without_a_baseline_never_overwrites_an_existing_db(bucket, local):
    bucket.put(DB, b"theirs")
    local.write_bytes(b"ours")
    with pytest.raises(gcs.GCSGenerationConflictError):
        gcs.upload_db_to_gcs("b", str(local))
    assert bucket.objects[DB][0] == b"theirs"


def test_conflict_is_raised_even_when_the_copy_cannot_be_saved(bucket, local):
    bucket.put(DB, b"theirs")
    local.write_bytes(b"ours")

    def fail_on_conflict_copy(name):
        if name.startswith("backups/conflict/"):
            raise ConnectionError("network")

    bucket.before_upload = fail_on_conflict_copy
    with pytest.raises(gcs.GCSGenerationConflictError) as caught:
        gcs.upload_db_to_gcs("b", str(local))
    assert caught.value.conflict_backup is None


def test_other_upload_errors_are_not_reported_as_conflicts(bucket, local):
    local.write_bytes(b"ours")

    def fail_on_db(name):
        if name == DB:
            raise ConnectionError("network")

    bucket.before_upload = fail_on_db
    with pytest.raises(ConnectionError):
        gcs.upload_db_to_gcs("b", str(local))
    assert bucket.names("backups/conflict/") == []


# ── gcs_flush + /health/deep ─────────────────────────────────────────────────

@pytest.fixture
def flush(monkeypatch, bucket, local):
    """gcs_flush with fresh state, flushing ``local`` (the CHECKPOINT step is not part of this test)."""
    for name, value in {"_write_seq": 1, "_flushed_seq": 0, "_conflict_seq": None, "_last_flush_time": None,
                        "_last_flush_error": None, "_last_flush_generation": None}.items():
        monkeypatch.setattr(gcs_flush, name, value)
    monkeypatch.setattr(gcs_flush, "_do_checkpoint_upload",
                        lambda: gcs.upload_db_to_gcs("b", str(local)).generation)

    async def run():
        monkeypatch.setattr(gcs_flush, "_upload_lock", asyncio.Lock())
        return await gcs_flush.flush_now()
    return run


@pytest.mark.asyncio
async def test_flush_conflict_is_reported_and_not_repeated_until_there_are_new_writes(bucket, local, flush):
    bucket.put(DB, b"v1")
    gcs.download_db_from_gcs("b", str(local))
    theirs = bucket.put(DB, b"theirs")
    local.write_bytes(b"ours 1")

    assert await flush() is False
    status = gcs_flush.get_flush_status()
    assert status["last_flush_error"] == "GCS_GENERATION_CONFLICT"
    assert status["flushed_seq"] == 0 and status["dirty"] is True and status["last_flush_time"] is None
    assert len(bucket.names("backups/")) == 2  # the timestamped backup and the conflict copy

    assert await flush() is False  # the 60s loop: same data, nothing more to save
    assert len(bucket.names("backups/")) == 2

    local.write_bytes(b"ours 2")
    gcs_flush._write_seq += 1
    assert await flush() is False
    saved = [gzip.decompress(bucket.objects[n][0]) for n in bucket.names("backups/conflict/")]
    assert saved == [b"ours 1", b"ours 2"]
    assert bucket.objects[DB] == (b"theirs", theirs)
    assert gcs_flush.get_flush_status()["flushed_seq"] == 0


@pytest.mark.asyncio
async def test_flush_retries_when_the_conflict_copy_was_not_saved(bucket, local, flush):
    bucket.put(DB, b"theirs")
    local.write_bytes(b"ours")
    offline = {"on": True}

    def fail_while_offline(name):
        if offline["on"] and name.startswith("backups/conflict/"):
            raise ConnectionError("network")

    bucket.before_upload = fail_while_offline
    assert await flush() is False
    assert gcs_flush.get_flush_status()["last_flush_error"] == "GCS_GENERATION_CONFLICT"
    offline["on"] = False
    assert await flush() is False
    assert len(bucket.names("backups/conflict/")) == 1


@pytest.mark.asyncio
async def test_health_deep_is_degraded_with_a_code_only(bucket, local, flush, monkeypatch):
    from src.api import main as api_main

    monkeypatch.delenv("UIS_GCS_BUCKET", raising=False)
    bucket.put(DB, b"theirs")
    local.write_bytes(b"ours")
    await flush()

    payload = await api_main.health_deep()

    assert payload["status"] == "degraded"
    persistence = payload["subsystems"]["gcs_persistence"]
    assert persistence["ok"] is False and persistence["last_flush_error"] == "GCS_GENERATION_CONFLICT"
    assert "backups/conflict" not in json.dumps(payload)
