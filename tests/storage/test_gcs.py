from pathlib import Path
from typing import Optional, List, Tuple

import pytest

from src.storage import gcs


class FakeBlob:
    def __init__(self, name: str, exists: bool = True, generation: Optional[int] = 7, upload_error: Optional[Exception] = None):
        self.name = name
        self._exists = exists
        self.generation = generation
        self.upload_error = upload_error
        self.download_error: Optional[Exception] = None
        self.download_targets: List[str] = []
        self.upload_calls: List[Tuple[str, Optional[int]]] = []

    def exists(self) -> bool:
        return self._exists

    def download_to_filename(self, filename: str) -> None:
        self.download_targets.append(filename)
        if self.download_error is not None:
            Path(filename).write_text("half a fi", encoding="utf-8")
            raise self.download_error
        Path(filename).write_text(f"content of {self.name}", encoding="utf-8")

    def upload_from_filename(self, filename: str, if_generation_match: Optional[int] = None) -> None:
        if self.upload_error is not None:
            raise self.upload_error
        self.upload_calls.append((filename, if_generation_match))


class FakeBucket:
    def __init__(self):
        self.blobs: dict[str, FakeBlob] = {}
        self.listed_blobs: list[FakeBlob] = []

    def blob(self, name: str) -> FakeBlob:
        if name not in self.blobs:
            self.blobs[name] = FakeBlob(name=name)
        return self.blobs[name]

    def get_blob(self, name: str) -> Optional[FakeBlob]:
        """Like bucket.blob() but returns None when blob does not exist (mirrors GCS SDK)."""
        b = self.blobs.get(name)
        if b is None or not b._exists:
            return None
        return b

    def list_blobs(self, prefix: str):
        assert prefix == "sources/"
        return self.listed_blobs


class FakeClient:
    def __init__(self, bucket: FakeBucket):
        self.bucket_obj = bucket
        self.bucket_calls: list[str] = []

    def bucket(self, name: str) -> FakeBucket:
        self.bucket_calls.append(name)
        return self.bucket_obj


def test_download_db_from_gcs_returns_false_when_blob_missing(monkeypatch, tmp_path):
    bucket = FakeBucket()
    bucket.blobs["db/unified.duckdb"] = FakeBlob(name="db/unified.duckdb", exists=False)
    client = FakeClient(bucket)
    monkeypatch.setattr(gcs, "_get_client", lambda: client)

    result = gcs.download_db_from_gcs("demo-bucket", str(tmp_path / "unified.duckdb"))

    assert result is False
    assert bucket.blobs["db/unified.duckdb"].download_targets == []


def test_download_db_from_gcs_downloads_when_blob_exists(monkeypatch, tmp_path):
    bucket = FakeBucket()
    blob = FakeBlob(name="db/unified.duckdb", exists=True)
    bucket.blobs["db/unified.duckdb"] = blob
    client = FakeClient(bucket)
    monkeypatch.setattr(gcs, "_get_client", lambda: client)

    dest = tmp_path / "unified.duckdb"
    result = gcs.download_db_from_gcs("demo-bucket", str(dest))

    assert result is True
    assert blob.download_targets == [str(dest)]


def test_download_sources_from_gcs_preserves_relative_paths(monkeypatch, tmp_path):
    bucket = FakeBucket()
    root_marker = FakeBlob(name="sources/", exists=True)
    blob_one = FakeBlob(name="sources/schwab/positions.csv", exists=True)
    blob_two = FakeBlob(name="sources/cn_fund/funds/latest.xlsx", exists=True)
    bucket.listed_blobs = [root_marker, blob_one, blob_two]
    client = FakeClient(bucket)
    monkeypatch.setattr(gcs, "_get_client", lambda: client)

    downloaded = gcs.download_sources_from_gcs("demo-bucket", str(tmp_path))

    assert downloaded == [
        str(tmp_path / "schwab" / "positions.csv"),
        str(tmp_path / "cn_fund" / "funds" / "latest.xlsx"),
    ]
    assert (tmp_path / "schwab" / "positions.csv").read_text() == "content of sources/schwab/positions.csv"
    assert (tmp_path / "cn_fund" / "funds" / "latest.xlsx").read_text() == "content of sources/cn_fund/funds/latest.xlsx"
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["latest.xlsx", "positions.csv"]


def test_failed_source_download_never_leaves_a_half_written_file(monkeypatch, tmp_path):
    bucket = FakeBucket()
    blob = FakeBlob(name="sources/schwab/positions.csv")
    blob.download_error = ConnectionError("network")
    bucket.listed_blobs = [blob]
    monkeypatch.setattr(gcs, "_get_client", lambda: FakeClient(bucket))
    target = tmp_path / "schwab" / "positions.csv"

    with pytest.raises(ConnectionError):
        gcs.download_sources_from_gcs("demo-bucket", str(tmp_path))
    assert not target.exists()

    blob.download_error = None
    assert gcs.download_sources_from_gcs("demo-bucket", str(tmp_path)) == [str(target)]
    assert target.read_text() == "content of sources/schwab/positions.csv"


def test_upload_db_to_gcs_writes_backup_then_canonical_with_precondition(monkeypatch, tmp_path):
    local_db = tmp_path / "unified.duckdb"
    local_db.write_text("content", encoding="utf-8")

    bucket = FakeBucket()
    canonical_blob = FakeBlob(name="db/unified.duckdb", exists=True, generation=42)
    backup_blob = FakeBlob(name="backups/placeholder", exists=False)
    bucket.blobs["db/unified.duckdb"] = canonical_blob

    def _blob(name: str) -> FakeBlob:
        if name.startswith("backups/"):
            bucket.blobs[name] = backup_blob
            backup_blob.name = name
            return backup_blob
        return bucket.blobs[name]

    bucket.blob = _blob  # type: ignore[method-assign]
    client = FakeClient(bucket)
    monkeypatch.setattr(gcs, "_get_client", lambda: client)

    gcs.set_known_generation(42)
    result = gcs.upload_db_to_gcs("demo-bucket", str(local_db))

    assert result.success is True
    assert backup_blob.name.startswith("backups/")
    assert backup_blob.name.endswith("_unified.duckdb.gz")
    assert len(backup_blob.upload_calls) == 1
    assert backup_blob.upload_calls[0][1] is None
    assert not Path(backup_blob.upload_calls[0][0]).exists()
    assert canonical_blob.upload_calls == [(str(local_db), 42)]


def test_upload_source_to_gcs_uses_reader_prefix(monkeypatch, tmp_path):
    local_file = tmp_path / "Schwab-2026-04-08.csv"
    local_file.write_text("x", encoding="utf-8")

    bucket = FakeBucket()
    client = FakeClient(bucket)
    monkeypatch.setattr(gcs, "_get_client", lambda: client)

    gcs.upload_source_to_gcs("demo-bucket", "schwab", str(local_file))

    blob = bucket.blobs["sources/schwab/Schwab-2026-04-08.csv"]
    assert blob.upload_calls == [(str(local_file), None)]


# ── Program OSR WS-4b: reference_sheet.yaml / verification.yaml restore ────────

def test_download_reference_sheet_from_gcs_returns_false_when_blob_missing(monkeypatch, tmp_path):
    bucket = FakeBucket()
    bucket.blobs["config/reference_sheet.yaml"] = FakeBlob(
        name="config/reference_sheet.yaml", exists=False
    )
    client = FakeClient(bucket)
    monkeypatch.setattr(gcs, "_get_client", lambda: client)

    result = gcs.download_reference_sheet_from_gcs("demo-bucket", str(tmp_path / "reference_sheet.yaml"))

    assert result is False
    assert bucket.blobs["config/reference_sheet.yaml"].download_targets == []


def test_download_reference_sheet_from_gcs_downloads_when_blob_exists(monkeypatch, tmp_path):
    bucket = FakeBucket()
    blob = FakeBlob(name="config/reference_sheet.yaml", exists=True)
    bucket.blobs["config/reference_sheet.yaml"] = blob
    client = FakeClient(bucket)
    monkeypatch.setattr(gcs, "_get_client", lambda: client)

    dest = tmp_path / "reference_sheet.yaml"
    result = gcs.download_reference_sheet_from_gcs("demo-bucket", str(dest))

    assert result is True
    assert blob.download_targets == [str(dest)]


def test_download_verification_from_gcs_returns_false_when_blob_missing(monkeypatch, tmp_path):
    bucket = FakeBucket()
    bucket.blobs["config/verification.yaml"] = FakeBlob(
        name="config/verification.yaml", exists=False
    )
    client = FakeClient(bucket)
    monkeypatch.setattr(gcs, "_get_client", lambda: client)

    result = gcs.download_verification_from_gcs("demo-bucket", str(tmp_path / "verification.yaml"))

    assert result is False
    assert bucket.blobs["config/verification.yaml"].download_targets == []


def test_download_verification_from_gcs_downloads_when_blob_exists(monkeypatch, tmp_path):
    bucket = FakeBucket()
    blob = FakeBlob(name="config/verification.yaml", exists=True)
    bucket.blobs["config/verification.yaml"] = blob
    client = FakeClient(bucket)
    monkeypatch.setattr(gcs, "_get_client", lambda: client)

    dest = tmp_path / "verification.yaml"
    result = gcs.download_verification_from_gcs("demo-bucket", str(dest))

    assert result is True
    assert blob.download_targets == [str(dest)]


# ── Generated reference workbook round-trip ──────────────────────────────────

class TestReferenceDataRoundTrip:
    """The generated reference workbook survives a cloud round-trip atomically."""

    def test_upload_returns_false_when_nothing_to_upload(self, tmp_path, monkeypatch):
        from src.storage import gcs
        monkeypatch.setattr(gcs, "_get_client", lambda: pytest.fail(
            "must not contact GCS when the file is absent"))
        assert gcs.upload_reference_data_to_gcs("b", str(tmp_path / "nope.xlsx")) is False

    def test_upload_uses_the_exports_blob(self, tmp_path, monkeypatch):
        from src.storage import gcs
        src = tmp_path / "UIS_Reference_Data.xlsx"
        src.write_bytes(b"xlsx")
        seen = {}

        class _Blob:
            def upload_from_filename(self, path): seen["path"] = path

        class _Bucket:
            def blob(self, name):
                seen["blob"] = name
                return _Blob()

        monkeypatch.setattr(gcs, "_get_client", lambda: type("C", (), {"bucket": lambda s, n: _Bucket()})())
        assert gcs.upload_reference_data_to_gcs("b", str(src)) is True
        assert seen["blob"] == "exports/UIS_Reference_Data.xlsx"

    def test_download_absent_leaves_existing_file_untouched(self, tmp_path, monkeypatch):
        """A missing cloud copy must not destroy a stale-but-valid local one."""
        from src.storage import gcs
        dest = tmp_path / "UIS_Reference_Data.xlsx"
        dest.write_bytes(b"existing")

        class _Blob:
            def exists(self): return False

        class _Bucket:
            def blob(self, name): return _Blob()

        monkeypatch.setattr(gcs, "_get_client", lambda: type("C", (), {"bucket": lambda s, n: _Bucket()})())
        assert gcs.download_reference_data_from_gcs("b", str(dest)) is False
        assert dest.read_bytes() == b"existing"

    def test_download_is_atomic_and_leaves_no_part_file(self, tmp_path, monkeypatch):
        from src.storage import gcs
        dest = tmp_path / "UIS_Reference_Data.xlsx"
        dest.write_bytes(b"old")

        class _Blob:
            def exists(self): return True
            def download_to_filename(self, path): Path(path).write_bytes(b"new")

        class _Bucket:
            def blob(self, name): return _Blob()

        monkeypatch.setattr(gcs, "_get_client", lambda: type("C", (), {"bucket": lambda s, n: _Bucket()})())
        assert gcs.download_reference_data_from_gcs("b", str(dest)) is True
        assert dest.read_bytes() == b"new"
        assert not list(tmp_path.glob("*.part")), "temp file must not be left behind"

    def test_failed_download_does_not_clobber_the_local_workbook(self, tmp_path, monkeypatch):
        from src.storage import gcs
        dest = tmp_path / "UIS_Reference_Data.xlsx"
        dest.write_bytes(b"old")

        class _Blob:
            def exists(self): return True
            def download_to_filename(self, path):
                Path(path).write_bytes(b"trunc")
                raise OSError("connection reset mid-download")

        class _Bucket:
            def blob(self, name): return _Blob()

        monkeypatch.setattr(gcs, "_get_client", lambda: type("C", (), {"bucket": lambda s, n: _Bucket()})())
        with pytest.raises(OSError):
            gcs.download_reference_data_from_gcs("b", str(dest))
        assert dest.read_bytes() == b"old", "a torn download must not replace the good file"
        assert not list(tmp_path.glob("*.part"))
