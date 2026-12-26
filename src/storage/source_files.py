"""Source files of the cloud deployment, fetched from GCS when something first reads them.

They used to be downloaded on every cold start, although most visits never read a source file, and a failed
download was only a log line: the next sync then saw empty folders. Now each entry point that reads the source
directory calls ``ensure_sources_ready()``. The first call downloads, later calls return at once, and a failure
raises, so a sync stops before its first phase instead of reading "no file" as "nothing held".
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Optional, Tuple

from src.storage.gcs import download_sources_from_gcs

logger = logging.getLogger(__name__)

DEFAULT_CLOUD_DIR = "/tmp/sources"

_lock = threading.Lock()
_ready_for: Optional[Tuple[str, str]] = None  # (bucket, directory) of the finished download


class SourcesNotReadyError(RuntimeError):
    """The source files could not be fetched. Nothing is marked ready, so the next call tries again."""

    code = "SOURCES_NOT_READY"


def ensure_sources_ready() -> None:
    """Download ``gs://<bucket>/sources/`` once per process. No-op without ``UIS_GCS_BUCKET``.

    Blocking: concurrent callers wait for the one download. Raises ``SourcesNotReadyError``.
    """
    global _ready_for
    bucket = os.getenv("UIS_GCS_BUCKET")
    if not bucket:
        return
    wanted = (bucket, os.getenv("UIS_FINANCE_DIR") or DEFAULT_CLOUD_DIR)
    if _ready_for == wanted:
        return
    with _lock:
        if _ready_for == wanted:
            return
        started = time.monotonic()
        try:
            os.makedirs(wanted[1], exist_ok=True)
            files = download_sources_from_gcs(*wanted)
        except Exception as exc:
            logger.exception("Source files could not be downloaded from GCS")
            raise SourcesNotReadyError(
                f"Source files could not be downloaded from cloud storage ({type(exc).__name__}); please retry"
            ) from exc
        _ready_for = wanted
        logger.info("Source files ready: %d downloaded in %.1fs", len(files), time.monotonic() - started)


def reset_for_tests() -> None:
    global _ready_for
    with _lock:
        _ready_for = None
