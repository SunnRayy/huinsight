from __future__ import annotations

import fnmatch
import logging
import os
import re
import tempfile
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from src.storage.backup_history import gzip_copy

logger = logging.getLogger(__name__)


def _get_client():
    from google.cloud import storage  # noqa: PLC0415

    return storage.Client()


def _is_precondition_failed(exc: Exception) -> bool:
    return exc.__class__.__name__ == "PreconditionFailed"


class GCSGenerationConflictError(RuntimeError):
    """Another writer replaced the canonical DB since this process read it. It was not overwritten."""

    code = "GCS_GENERATION_CONFLICT"

    def __init__(self, *, expected_generation: int, conflict_backup: str | None) -> None:
        super().__init__(
            f"canonical DB is no longer generation {expected_generation}; "
            f"local copy kept at {conflict_backup or 'no conflict copy'}"
        )
        self.expected_generation = expected_generation
        self.conflict_backup = conflict_backup  # object name under backups/conflict/, None when not saved


# Generation of the canonical DB this process's local file descends from: set by the download, moved
# forward by each successful upload, 0 when the bucket had no DB (first deploy), None before a download.
_known_generation: int | None = None


def get_known_generation() -> int | None:
    return _known_generation


def set_known_generation(generation: int | None) -> None:
    global _known_generation
    _known_generation = generation


def download_db_from_gcs(bucket_name: str, local_path: str) -> bool:
    """Download canonical DuckDB from GCS and record its generation as the baseline for later uploads.

    Returns False when blob does not exist.
    """
    logger.info("Downloading database from gs://%s/db/unified.duckdb to %s", bucket_name, local_path)
    client = _get_client()
    bucket = client.bucket(bucket_name)
    # get_blob() pins the generation: the download below reads exactly that one.
    blob = bucket.get_blob("db/unified.duckdb")

    if blob is None:
        logger.info("No canonical database found in bucket %s (first deploy).", bucket_name)
        set_known_generation(0)
        return False

    pinned = blob.generation
    Path(local_path).parent.mkdir(parents=True, exist_ok=True)
    blob.download_to_filename(local_path)
    set_known_generation(blob.generation or pinned)  # the SDK refreshes it from the download's headers
    logger.info("Downloaded database to %s (generation=%s)", local_path, get_known_generation())
    return True


class GCSUploadResult:
    """Structured return value for upload_db_to_gcs so callers can distinguish success from failure."""

    def __init__(self, *, success: bool, generation: int | None = None, error: str | None = None) -> None:
        self.success = success
        self.generation = generation  # GCS object generation after a successful upload
        self.error = error  # Human-readable failure reason

    def __repr__(self) -> str:
        if self.success:
            return f"GCSUploadResult(success=True, generation={self.generation})"
        return f"GCSUploadResult(success=False, error={self.error!r})"


def upload_db_to_gcs(bucket_name: str, local_path: str, expected_generation: int | None = None,
                     *, keep_conflict_copy: bool = True) -> GCSUploadResult:
    """Upload a timestamped backup, then the canonical DB object if nobody else has written it.

    ``expected_generation`` defaults to the tracked baseline. With no baseline at all it is 0, which
    only ever creates the object: an existing DB this process never read is not overwritten.

    When the canonical object has another generation, this never fetches the new one and retries: that
    would silently drop the other writer's data. It saves the local file under ``backups/conflict/``
    (unless ``keep_conflict_copy`` is False) and raises GCSGenerationConflictError.

    The timestamped backup is always uploaded first and is NOT subject to the precondition. Any other
    failure propagates — callers must not treat a raised exception as a silent no-op.
    """
    if expected_generation is None:
        expected_generation = get_known_generation() or 0
    logger.info("Uploading database %s to bucket %s", local_path, bucket_name)
    client = _get_client()
    bucket = client.bucket(bucket_name)

    file_name = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}_unified.duckdb"
    with ExitStack() as cleanup:
        try:
            work = cleanup.enter_context(tempfile.TemporaryDirectory(prefix="uis-pre-flush-"))
            compressed = Path(work) / "unified.duckdb.gz"
            gzip_copy(Path(local_path), compressed)
        except Exception:
            logger.warning("Backup compression failed; uploading uncompressed backup", exc_info=True)
            backup_path = local_path
        else:
            file_name += ".gz"
            backup_path = str(compressed)
        bucket.blob(f"backups/{file_name}").upload_from_filename(backup_path)
        logger.info("Uploaded DB backup to gs://%s/backups/%s", bucket_name, file_name)

        canonical_blob = bucket.blob("db/unified.duckdb")
        try:
            canonical_blob.upload_from_filename(local_path, if_generation_match=expected_generation)
        except Exception as exc:
            if not _is_precondition_failed(exc):
                raise
            conflict_backup = None
            if keep_conflict_copy:
                conflict_backup = _save_conflict_copy(bucket, f"backups/conflict/{file_name}", backup_path)
            raise GCSGenerationConflictError(
                expected_generation=expected_generation, conflict_backup=conflict_backup) from exc

    set_known_generation(canonical_blob.generation)
    logger.info("Uploaded canonical DB to gs://%s/db/unified.duckdb (generation=%s)",
                bucket_name, canonical_blob.generation)
    return GCSUploadResult(success=True, generation=canonical_blob.generation)


def _save_conflict_copy(bucket, name: str, path: str) -> str | None:
    """Keep the refused DB for manual reconciliation. None when that fails: the conflict is still raised."""
    try:
        bucket.blob(name).upload_from_filename(path, if_generation_match=0)
        return name
    except Exception:
        logger.error("Could not save the conflict copy %s", name, exc_info=True)
        return None


def create_named_snapshot(bucket, reason: str) -> str:
    """Snapshot a pinned canonical generation; never change the canonical object."""
    if not re.fullmatch(r"[a-z0-9-]{3,40}", reason):
        raise ValueError("reason must match [a-z0-9-]{3,40}")
    canonical = bucket.get_blob("db/unified.duckdb")
    if canonical is None:
        raise FileNotFoundError("Canonical database does not exist")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    name = f"backups/named/{timestamp}_{reason}_unified.duckdb.gz"
    with tempfile.TemporaryDirectory(prefix="uis-snapshot-") as work:
        source = Path(work) / "unified.duckdb"
        compressed = Path(work) / "unified.duckdb.gz"
        canonical.download_to_filename(str(source), if_generation_match=canonical.generation)
        gzip_copy(source, compressed)
        bucket.blob(name).upload_from_filename(str(compressed), if_generation_match=0)
    return name


def download_settings_from_gcs(bucket_name: str, local_path: str) -> bool:
    """Download config/settings.yaml from GCS if it exists. Returns True when downloaded."""
    client = _get_client()
    bucket = client.bucket(bucket_name)
    blob = bucket.blob("config/settings.yaml")
    if not blob.exists():
        return False
    Path(local_path).parent.mkdir(parents=True, exist_ok=True)
    blob.download_to_filename(local_path)
    logger.info("Downloaded settings.yaml from GCS to %s", local_path)
    return True


def upload_settings_to_gcs(bucket_name: str, local_path: str) -> None:
    """Upload config/settings.yaml to GCS. No-op if local file does not exist."""
    if not Path(local_path).exists():
        return
    client = _get_client()
    bucket = client.bucket(bucket_name)
    blob = bucket.blob("config/settings.yaml")
    blob.upload_from_filename(local_path)
    logger.info("Uploaded settings.yaml to gs://%s/config/settings.yaml", bucket_name)


def download_reference_sheet_from_gcs(bucket_name: str, local_path: str) -> bool:
    """Download config/reference_sheet.yaml from GCS if it exists.

    Program OSR WS-4b: mirrors download_settings_from_gcs — reference_sheet.yaml
    is one of the three real configs gitignored alongside settings.yaml (see
    src.config._resolve_config_file's .example fallback for the no-GCS case).
    Unlike settings.yaml, this file has no in-app edit/save path today, so
    there is no matching upload_reference_sheet_to_gcs — restore-at-boot only.
    Returns True when downloaded.
    """
    client = _get_client()
    bucket = client.bucket(bucket_name)
    blob = bucket.blob("config/reference_sheet.yaml")
    if not blob.exists():
        return False
    Path(local_path).parent.mkdir(parents=True, exist_ok=True)
    blob.download_to_filename(local_path)
    logger.info("Downloaded reference_sheet.yaml from GCS to %s", local_path)
    return True


# ── Generated reference workbook (UIS_Reference_Data.xlsx) ───────────────────
# Distinct from config/reference_sheet.yaml above: that YAML is the INPUT that
# declares which rows the sheet contains; this is the generated OUTPUT the owner
# links his Financial-Summary cells to.
#
# It needs a GCS round-trip because syncs run cloud-only, and on Cloud Run
# `finance_dir` is overridden to /tmp/sources — so export_reference_sheet wrote
# every refresh into ephemeral container storage that is discarded on the next
# revision. The workbook on the owner's machine silently stopped updating at the
# cloud migration and was five weeks stale before anyone noticed (its Schwab row
# read less than half the real value). The sync now uploads here; pull-cloud
# fetches it back beside the owner's spreadsheet.
REFERENCE_DATA_BLOB = "exports/UIS_Reference_Data.xlsx"


def upload_reference_data_to_gcs(bucket_name: str, local_path: str) -> bool:
    """Upload the generated UIS_Reference_Data.xlsx. False if there is nothing to upload."""
    if not Path(local_path).exists():
        return False
    client = _get_client()
    bucket = client.bucket(bucket_name)
    bucket.blob(REFERENCE_DATA_BLOB).upload_from_filename(local_path)
    logger.info("Uploaded UIS_Reference_Data.xlsx to gs://%s/%s",
                bucket_name, REFERENCE_DATA_BLOB)
    return True


def download_reference_data_from_gcs(bucket_name: str, local_path: str) -> bool:
    """Download the generated UIS_Reference_Data.xlsx. False when absent.

    Writes via a temp file + os.replace so an interrupted download can never
    leave the owner with a truncated workbook where a stale-but-valid one was.
    """
    client = _get_client()
    bucket = client.bucket(bucket_name)
    blob = bucket.blob(REFERENCE_DATA_BLOB)
    if not blob.exists():
        return False
    dest = Path(local_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        blob.download_to_filename(str(tmp))
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    logger.info("Downloaded UIS_Reference_Data.xlsx from GCS to %s", local_path)
    return True


def download_verification_from_gcs(bucket_name: str, local_path: str) -> bool:
    """Download config/verification.yaml from GCS if it exists.

    Program OSR WS-4b: mirrors download_settings_from_gcs — verification.yaml
    is one of the three real configs gitignored alongside settings.yaml. No
    in-app edit/save path today, so restore-at-boot only (no upload counterpart).
    Returns True when downloaded.
    """
    client = _get_client()
    bucket = client.bucket(bucket_name)
    blob = bucket.blob("config/verification.yaml")
    if not blob.exists():
        return False
    Path(local_path).parent.mkdir(parents=True, exist_ok=True)
    blob.download_to_filename(local_path)
    logger.info("Downloaded verification.yaml from GCS to %s", local_path)
    return True


def download_sources_from_gcs(bucket_name: str, local_dir: str) -> list[str]:
    """Download all source files from sources/ prefix into local_dir preserving paths."""
    logger.info("Downloading source files from gs://%s/sources/ to %s", bucket_name, local_dir)
    client = _get_client()
    bucket = client.bucket(bucket_name)
    downloaded_paths: list[str] = []
    local_root = Path(local_dir)
    resolved_root = local_root.resolve()

    for blob in bucket.list_blobs(prefix="sources/"):
        if not blob.name or blob.name.endswith("/"):
            continue
        relative = blob.name.removeprefix("sources/")
        destination = local_root / relative
        resolved_dest = destination.resolve()

        # Path traversal guard: reject any blob name that escapes local_dir
        if not str(resolved_dest).startswith(str(resolved_root) + "/"):
            logger.warning("Skipping blob with suspicious path: %s", blob.name)
            continue

        if resolved_dest.exists():
            local_mtime = resolved_dest.stat().st_mtime
            blob_updated = blob.updated
            if blob_updated is not None and local_mtime >= blob_updated.timestamp():
                logger.info("Skipping download for %s; local file is newer or equal", resolved_dest)
                continue

        # Temp file + os.replace: a file cut off by a dropped connection would look newer than the
        # blob above, so a retry would skip it and a sync would read a truncated workbook.
        resolved_dest.parent.mkdir(parents=True, exist_ok=True)
        partial = resolved_dest.with_name(f".{resolved_dest.name}.partial")
        try:
            blob.download_to_filename(str(partial))
            os.replace(partial, resolved_dest)
        finally:
            partial.unlink(missing_ok=True)
        downloaded_paths.append(str(resolved_dest))
        logger.info("Downloaded source file gs://%s/%s to %s", bucket_name, blob.name, destination)

    return downloaded_paths


def download_seed_pack_from_gcs(bucket_name: str, profile: str, local_dir: str) -> list[str]:
    """Download every file under gs://bucket/seeds/<profile>/ into local_dir,
    preserving relative paths. Returns the downloaded local paths (empty list
    if the prefix has no blobs — a first deploy before the pack was ever
    uploaded, or a profile name typo, is not fatal, matching
    download_sources_from_gcs's shape).

    Program OSR WS-3b: this is the delivery path for a PRIVATE profile (e.g.
    'private-ray') that must never be baked into the public Docker image —
    it stays gitignored locally and lives only in the private deployment's
    GCS bucket, mirroring how config/settings.yaml is restored (never
    committed, GCS-resident, downloaded at boot). Public profiles
    (example/empty) ship in the image via the Dockerfile instead and don't
    need this path at all.
    """
    logger.info("Downloading seed pack '%s' from gs://%s/seeds/%s/ to %s", profile, bucket_name, profile, local_dir)
    client = _get_client()
    bucket = client.bucket(bucket_name)
    prefix = f"seeds/{profile}/"
    downloaded_paths: list[str] = []
    local_root = Path(local_dir)
    resolved_root = local_root.resolve()

    for blob in bucket.list_blobs(prefix=prefix):
        if not blob.name or blob.name.endswith("/"):
            continue
        relative = blob.name.removeprefix(prefix)
        destination = local_root / relative
        resolved_dest = destination.resolve()

        # Path traversal guard: reject any blob name that escapes local_dir
        if not str(resolved_dest).startswith(str(resolved_root) + "/"):
            logger.warning("Skipping seed-pack blob with suspicious path: %s", blob.name)
            continue

        resolved_dest.parent.mkdir(parents=True, exist_ok=True)
        blob.download_to_filename(str(resolved_dest))
        downloaded_paths.append(str(resolved_dest))
        logger.info("Downloaded seed-pack file gs://%s/%s to %s", bucket_name, blob.name, destination)

    return downloaded_paths


def upload_seed_pack_to_gcs(bucket_name: str, profile: str, local_dir: str) -> None:
    """Upload every file under local_dir to gs://bucket/seeds/<profile>/,
    preserving relative paths. No-op if local_dir does not exist."""
    local_root = Path(local_dir)
    if not local_root.is_dir():
        logger.info("upload_seed_pack_to_gcs: %s does not exist, nothing to upload", local_dir)
        return

    client = _get_client()
    bucket = client.bucket(bucket_name)
    uploaded = 0
    for local_file in local_root.rglob("*"):
        if not local_file.is_file():
            continue
        relative = local_file.relative_to(local_root)
        blob_name = f"seeds/{profile}/{relative.as_posix()}"
        bucket.blob(blob_name).upload_from_filename(str(local_file))
        uploaded += 1
    logger.info("Uploaded %d file(s) to gs://%s/seeds/%s/", uploaded, bucket_name, profile)


def upload_source_to_gcs(bucket_name: str, reader_name: str, local_path: str, *, client=None) -> None:
    """Upload a single source file to sources/{reader_name}/{filename}.

    ``client`` replaces the GCS library client (for a local install without google-cloud-storage)."""
    filename = Path(local_path).name
    blob_name = f"sources/{reader_name}/{filename}"
    logger.info("Uploading source file %s to gs://%s/%s", local_path, bucket_name, blob_name)

    client = client or _get_client()
    bucket = client.bucket(bucket_name)
    blob = bucket.blob(blob_name)
    blob.upload_from_filename(local_path)
    logger.info("Uploaded source file to gs://%s/%s", bucket_name, blob_name)


def delete_source_from_gcs(bucket: str, reader: str, filename: str) -> None:
    """Delete ``sources/{reader}/{filename}``. An object that is not there counts as deleted; any other
    failure raises, so a rollback can report the file it could not remove."""
    from google.api_core.exceptions import NotFound  # noqa: PLC0415

    if not filename or Path(filename).name != filename:
        raise ValueError("filename must be a plain file name")
    try:
        _get_client().bucket(bucket).blob(f"sources/{reader}/{filename}").delete()
        logger.info("Deleted source object gs://%s/sources/%s/%s", bucket, reader, filename)
    except NotFound:
        logger.info("Source object gs://%s/sources/%s/%s was not there", bucket, reader, filename)


def prune_source_blobs(bucket_name: str, reader: str, keep: int = 3, *, pattern: str | None = None,
                       protected: Iterable[str] = (), client=None) -> list[str]:
    """Prune old source blobs under sources/{reader}/, keeping the newest ``keep`` blobs.

    Policy:
    - List all blobs under ``sources/{reader}/`` (excluding folder-sentinel blobs); with ``pattern``
      only those whose file name matches it, so one role of a reader never evicts another's file.
    - Sort by ``blob.updated`` descending (newest first).
    - Keep the first ``keep`` blobs and every file name in ``protected``; delete the rest.
    - **Never** delete the newest blob (index 0) — it is always protected.

    Returns:
        List of blob names that were deleted.

    Tolerates non-existent prefix (returns []).
    Does NOT raise — callers should treat failures as non-fatal warnings.
    ``client``: as in upload_source_to_gcs.
    """
    client = client or _get_client()
    bucket = client.bucket(bucket_name)
    prefix = f"sources/{reader}/"
    kept = set(protected)

    blobs = list(bucket.list_blobs(prefix=prefix))
    # Exclude folder-sentinel pseudo-blobs (empty name suffix or trailing /)
    blobs = [b for b in blobs if b.name and not b.name.endswith("/")]
    if pattern is not None:
        blobs = [b for b in blobs if fnmatch.fnmatchcase(b.name[len(prefix):], pattern)]

    if len(blobs) <= keep:
        return []

    # Sort newest first by updated timestamp; blobs with no updated go to the end
    blobs.sort(
        key=lambda b: b.updated if b.updated is not None else datetime(1970, 1, 1, tzinfo=timezone.utc),
        reverse=True,
    )

    to_delete = [b for b in blobs[max(keep, 1):] if b.name[len(prefix):] not in kept]
    deleted: list[str] = []
    for blob in to_delete:
        try:
            blob.delete()
            logger.info("Pruned GCS source blob: gs://%s/%s", bucket_name, blob.name)
            deleted.append(blob.name)
        except Exception as exc:
            logger.warning(
                "Failed to delete GCS source blob gs://%s/%s: %s", bucket_name, blob.name, exc
            )
    return deleted
