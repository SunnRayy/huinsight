"""Cold-start compaction (ADR-031): when it runs, and that nothing it does can cost data or the start."""
from __future__ import annotations

import gzip
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb
import pytest

from src.database.compaction import _base_tables, _table_signature
from src.storage import auto_compact, gcs
from tests.storage.fake_gcs import FakeBucket, FakeClient

DB = "db/unified.duckdb"


@pytest.fixture(scope="module")
def built_db(tmp_path_factory) -> Path:
    """Bloated the way the cloud DB is: small keyed tables, each checkpointed into its own 256 KiB blocks."""
    path = tmp_path_factory.mktemp("source") / "unified.duckdb"
    conn = duckdb.connect(str(path))
    conn.execute("CREATE TABLE sync_state (key VARCHAR PRIMARY KEY, value TEXT, updated_at TIMESTAMP)")
    conn.execute("INSERT INTO sync_state VALUES ('other', 'keep me', '2026-01-01')")
    conn.execute("CREATE TABLE holdings AS SELECT i AS id, i * 0.5 AS market_value, i % 2 = 0 AS is_shadow "
                 "FROM range(700) t(i)")
    conn.execute("CREATE TABLE history AS SELECT i, md5(i::VARCHAR) AS h FROM range(60000) t(i)")
    for i in range(40):
        conn.execute(f"CREATE TABLE small_{i} (id INTEGER PRIMARY KEY)")
        conn.execute(f"INSERT INTO small_{i} VALUES ({i})")
        conn.execute("CHECKPOINT")
    conn.close()
    assert path.stat().st_size > 10 * 1024 * 1024
    return path


@pytest.fixture
def cloud(monkeypatch, tmp_path, built_db):
    """An instance that has just downloaded the DB; the child's work runs in this process, on a fake bucket."""
    bucket = FakeBucket()
    bucket.put(DB, built_db.read_bytes())
    monkeypatch.setattr(gcs, "_get_client", lambda: FakeClient(bucket))
    monkeypatch.delenv("UIS_AUTO_COMPACT_ENABLED", raising=False)
    monkeypatch.setenv("UIS_AUTO_COMPACT_THRESHOLD_MB", "5")
    monkeypatch.setattr(auto_compact, "_run_child", auto_compact.compact_and_upload)
    local = tmp_path / "data" / "unified.duckdb"
    gcs.download_db_from_gcs("b", str(local))
    return bucket, local


def _signatures(path: Path) -> dict:
    conn = duckdb.connect(str(path), read_only=True)
    try:
        return {table[1]: _table_signature(conn, table) for table in _base_tables(conn)}
    finally:
        conn.close()


def _state(path: Path) -> dict:
    conn = duckdb.connect(str(path), read_only=True)
    try:
        return dict(conn.execute("SELECT key, value FROM sync_state").fetchall())
    finally:
        conn.close()


def _set_state(path: Path, value: str) -> None:
    conn = duckdb.connect(str(path))
    conn.execute("INSERT INTO sync_state VALUES (?, ?, now()::TIMESTAMP)", [auto_compact.STATE_KEY, value])
    conn.close()


def _log_entry(capsys) -> dict:
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert len(lines) == 1 and lines[0]["event"] == "auto_compact"
    return lines[0]


def _assert_untouched(bucket: FakeBucket, local: Path, built_db: Path, generation: int) -> None:
    assert local.read_bytes() == built_db.read_bytes()
    assert bucket.objects[DB] == (built_db.read_bytes(), generation)
    assert gcs.get_known_generation() == generation
    assert [p.name for p in local.parent.iterdir()] == [local.name]  # no work folder left


# ── The run ──────────────────────────────────────────────────────────────────

def test_due_db_is_compacted_published_and_equivalent(cloud, built_db, capsys):
    bucket, local = cloud
    before = gcs.get_known_generation()

    assert auto_compact.maybe_auto_compact("b", str(local)) == "compacted"

    assert 1024 * 1024 <= local.stat().st_size < built_db.stat().st_size / 2
    assert bucket.objects[DB][0] == local.read_bytes()
    assert before < bucket.objects[DB][1] == gcs.get_known_generation()

    old, new = _signatures(built_db), _signatures(local)
    assert old.pop("sync_state") != new.pop("sync_state")
    assert old == new and len(new) == 42
    state = _state(local)
    stamp = datetime.fromisoformat(state.pop(auto_compact.STATE_KEY))
    assert state == {"other": "keep me"} and datetime.now(timezone.utc) - stamp < timedelta(minutes=5)

    snapshot, = bucket.names("backups/named/")
    assert "_auto-pre-compact_" in snapshot
    assert gzip.decompress(bucket.objects[snapshot][0]) == built_db.read_bytes()
    entry = _log_entry(capsys)
    assert entry["severity"] == "INFO" and entry["tables_verified"] == 43
    assert [p.name for p in local.parent.iterdir()] == [local.name]

    # the next flush of this instance goes through
    assert gcs.upload_db_to_gcs("b", str(local)).success


# ── When it does not run ─────────────────────────────────────────────────────

@pytest.fixture
def no_child(monkeypatch):
    monkeypatch.setattr(auto_compact, "_run_child", lambda *a: pytest.fail("must not start"))


def test_default_threshold_is_64_mib(cloud, no_child, monkeypatch, tmp_path):
    _, local = cloud
    monkeypatch.delenv("UIS_AUTO_COMPACT_THRESHOLD_MB")
    exactly = tmp_path / "exactly.duckdb"
    with exactly.open("wb") as handle:
        handle.truncate(64 * 1024 * 1024)
    assert auto_compact.maybe_auto_compact("b", str(local)) == "below-threshold"
    assert auto_compact.maybe_auto_compact("b", str(exactly)) == "below-threshold"


def test_kill_switch(cloud, no_child, monkeypatch):
    monkeypatch.setenv("UIS_AUTO_COMPACT_ENABLED", "0")
    assert auto_compact.maybe_auto_compact("b", str(cloud[1])) == "disabled"


def test_no_baseline_generation(cloud, no_child):
    gcs.set_known_generation(None)
    assert auto_compact.maybe_auto_compact("b", str(cloud[1])) == "no-baseline"


def test_cooldown_of_seven_days(cloud, monkeypatch, capsys):
    bucket, local = cloud
    _set_state(local, (datetime.now(timezone.utc) - timedelta(days=6, hours=23)).isoformat())
    assert auto_compact.maybe_auto_compact("b", str(local)) == "cooldown"
    assert _log_entry(capsys)["severity"] == "WARNING"
    assert bucket.names("backups/") == []


def test_runs_again_after_the_cooldown(cloud):
    _, local = cloud
    old = (datetime.now(timezone.utc) - timedelta(days=7, minutes=1)).isoformat()
    _set_state(local, old)
    assert auto_compact.maybe_auto_compact("b", str(local)) == "compacted"
    assert _state(local)[auto_compact.STATE_KEY] > old


def test_failed_attempt_is_not_repeated_at_every_cold_start(cloud, built_db, monkeypatch):
    bucket, local = cloud
    generation = gcs.get_known_generation()
    monkeypatch.setattr(auto_compact, "compact_database", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert auto_compact.maybe_auto_compact("b", str(local)) == "failed"
    assert auto_compact.maybe_auto_compact("b", str(local)) == "recent-attempt"
    assert len(bucket.names("backups/named/")) == 1
    _assert_untouched(bucket, local, built_db, generation)

    data, name = b"", bucket.names("backups/named/")[0]
    del bucket.objects[name]
    yesterday = datetime.now(timezone.utc) - timedelta(days=1, minutes=1)
    bucket.put(f"backups/named/{yesterday:%Y%m%dT%H%M%S%f}Z_auto-pre-compact_unified.duckdb.gz", data)
    monkeypatch.undo()
    assert auto_compact._attempted_recently(bucket) is False


# ── When it fails ────────────────────────────────────────────────────────────

def test_failed_verification_keeps_the_original(cloud, built_db, monkeypatch, capsys):
    bucket, local = cloud
    generation = gcs.get_known_generation()
    monkeypatch.setattr("src.database.compaction.verify_equivalent",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Row-hash mismatch: holdings")))
    assert auto_compact.maybe_auto_compact("b", str(local)) == "failed"
    _assert_untouched(bucket, local, built_db, generation)
    entry = _log_entry(capsys)
    assert entry["severity"] == "WARNING" and entry["error"] == "RuntimeError"


@pytest.mark.parametrize("limit, value", [("MIN_COMPACTED_BYTES", 10**9), ("before", None)])
def test_unusable_size_is_not_published(cloud, built_db, monkeypatch, limit, value):
    bucket, local = cloud
    generation = gcs.get_known_generation()
    if value:
        monkeypatch.setattr(auto_compact, limit, value)
    else:  # nothing gained: the "compacted" file is as large as the original
        monkeypatch.setattr(auto_compact, "compact_database", lambda *a, **k: {"tables_verified": 43})
        monkeypatch.setattr(auto_compact, "_stamp", lambda path: None)
    assert auto_compact.maybe_auto_compact("b", str(local)) == "failed"
    _assert_untouched(bucket, local, built_db, generation)


def test_snapshot_failure_stops_before_compacting(cloud, built_db, monkeypatch):
    bucket, local = cloud
    generation = gcs.get_known_generation()
    monkeypatch.setattr(auto_compact, "compact_database", lambda *a, **k: pytest.fail("no snapshot, no compaction"))
    bucket.before_upload = lambda name: (_ for _ in ()).throw(ConnectionError("network"))
    assert auto_compact.maybe_auto_compact("b", str(local)) == "failed"
    _assert_untouched(bucket, local, built_db, generation)


def _other_instance_writes(bucket: FakeBucket, tmp_path: Path, built_db: Path) -> bytes:
    newer = tmp_path / "newer.duckdb"
    shutil.copyfile(built_db, newer)
    conn = duckdb.connect(str(newer))
    conn.execute("INSERT INTO holdings VALUES (9999, 1, FALSE)")
    conn.close()
    bucket.put(DB, newer.read_bytes())
    return newer.read_bytes()


def test_generation_conflict_discards_ours_and_starts_on_the_latest(cloud, built_db, tmp_path, capsys):
    bucket, local = cloud
    written = {}

    def write_just_before_our_upload(name):
        if name == DB and not written:
            written["data"] = _other_instance_writes(bucket, tmp_path, built_db)

    bucket.before_upload = write_just_before_our_upload
    assert auto_compact.maybe_auto_compact("b", str(local)) == "conflict"

    assert local.read_bytes() == bucket.objects[DB][0] == written["data"]
    assert gcs.get_known_generation() == bucket.objects[DB][1]
    assert bucket.names("backups/conflict/") == []  # nothing of value in the discarded file
    assert _log_entry(capsys)["redownloaded"] is True


def test_upload_with_an_unknown_outcome_starts_on_what_the_bucket_holds(cloud, monkeypatch, capsys):
    """Killed after GCS took the file, before the answer was written down."""
    bucket, local = cloud

    def killed_at_the_end(*args):
        auto_compact.compact_and_upload(*args)
        raise auto_compact.subprocess.TimeoutExpired("child", 90)

    baseline = gcs.get_known_generation()
    monkeypatch.setattr(auto_compact, "_run_child", killed_at_the_end)
    assert auto_compact.maybe_auto_compact("b", str(local)) == "timeout"
    assert baseline < gcs.get_known_generation() == bucket.objects[DB][1]
    assert local.read_bytes() == bucket.objects[DB][0]
    assert _log_entry(capsys)["redownloaded"] is True


def test_failed_redownload_keeps_the_original_and_its_old_baseline(cloud, built_db, tmp_path, monkeypatch):
    """The next flush then conflicts visibly instead of overwriting the other instance."""
    bucket, local = cloud
    baseline = gcs.get_known_generation()
    bucket.before_upload = lambda name: name == DB and _other_instance_writes(bucket, tmp_path, built_db)
    monkeypatch.setattr(gcs, "download_db_from_gcs", lambda *a: (_ for _ in ()).throw(ConnectionError("network")))
    assert auto_compact.maybe_auto_compact("b", str(local)) == "failed"
    assert local.read_bytes() == built_db.read_bytes() and gcs.get_known_generation() == baseline


def test_missing_or_broken_file_never_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("UIS_AUTO_COMPACT_THRESHOLD_MB", "0")
    broken = tmp_path / "broken.duckdb"
    broken.write_bytes(b"not a database" * 100)
    assert auto_compact.maybe_auto_compact("b", str(tmp_path / "missing.duckdb")) == "failed"
    assert auto_compact.maybe_auto_compact("b", str(broken)) == "failed"


# ── The real child process ───────────────────────────────────────────────────

@pytest.fixture
def real_child(cloud, monkeypatch):
    monkeypatch.setattr(auto_compact, "_run_child", _REAL_RUN_CHILD)
    return cloud


_REAL_RUN_CHILD = auto_compact._run_child


def test_child_is_killed_at_the_time_limit(real_child, built_db, monkeypatch, capsys):
    bucket, local = real_child
    generation = gcs.get_known_generation()
    assert auto_compact.HARD_TIMEOUT_SECONDS == 90
    monkeypatch.setattr(auto_compact, "HARD_TIMEOUT_SECONDS", 0.5)
    monkeypatch.setattr(auto_compact, "_child_command",
                        lambda *a: [sys.executable, "-c", "import time; time.sleep(30)"])
    assert auto_compact.maybe_auto_compact("b", str(local)) == "timeout"
    _assert_untouched(bucket, local, built_db, generation)
    assert _log_entry(capsys)["seconds"] < 10


def test_child_crash_keeps_the_original(real_child, built_db, monkeypatch):
    bucket, local = real_child
    generation = gcs.get_known_generation()
    monkeypatch.setattr(auto_compact, "_child_command", lambda *a: [sys.executable, "-c", "raise SystemExit(137)"])
    assert auto_compact.maybe_auto_compact("b", str(local)) == "failed"
    _assert_untouched(bucket, local, built_db, generation)


def test_child_command_line_reaches_the_worker_and_its_result_comes_back(real_child, monkeypatch):
    """The real `python -m` entry point, with the cloud work replaced inside the child."""
    _, local = real_child
    work = local.parent / "work"
    work.mkdir()
    real_command = auto_compact._child_command("b", str(local), 7, work)
    assert real_command[1:3] == ["-m", "src.storage.auto_compact"]
    code = ("import sys, src.storage.auto_compact as a; "
            "a.compact_and_upload = lambda *args: {'status': 'recent-attempt', 'args': [str(x) for x in args]}; "
            "a._main(sys.argv[1:])")
    monkeypatch.setattr(auto_compact, "_child_command", lambda *a: [sys.executable, "-c", code, *real_command[3:]])
    result = auto_compact._run_child("b", str(local), 7, work)
    assert result == {"status": "recent-attempt", "args": ["b", str(local), "7", str(work)]}
