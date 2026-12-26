"""The one safe way to write from a request (docs/api-specs/ratio-management.md A1).

DuckDB refuses a writable connection while the request's own read-only one is open, a writer may have to wait
for other readers, two overlapping updates of one row fail, and a write that is not marked dirty never reaches
the stored copy. ``write_in_thread`` covers all four, so a caller cannot forget one of them. A caller without an
open connection uses ``write_path_in_thread``. Nothing here imports the web layer;
``src/api/routes/_db_write.py`` re-exports both for the routes.
"""
from __future__ import annotations

import asyncio
import threading
from typing import Any, Callable, Tuple, Type

from src.database.connector import DatabaseConnector, connect_writable_with_retry
from src.storage.gcs_flush import mark_dirty

#: One write at a time. A save reads before it writes (is the key taken, is there room), so two at the same
#: moment could both pass, or end in DuckDB's "Conflict on update". Held for ``work`` only, never while waiting
#: for readers. The app is one process, so a thread lock is enough.
_WRITING = threading.Lock()


async def write_in_thread(db: DatabaseConnector, work: Callable[[DatabaseConnector], Any], *,
                          refused: Tuple[Type[Exception], ...] = ()) -> Any:
    """``work`` on a writable connection, in a worker thread. Returns its result.

    ``db`` is the request's injected connection: its path is used and it is closed first. The database is
    marked dirty in the thread, so a dropped request cannot skip it. ``refused`` lists the exceptions ``work``
    raises before it has written anything (bad input, unknown key, duplicate key): those do not mark it. Every
    other failure does, because part of the work may be stored.
    """
    path = db.db_path
    db.close()
    return await write_path_in_thread(path, work, refused=refused)


async def write_path_in_thread(path: str, work: Callable[[DatabaseConnector], Any], *,
                               refused: Tuple[Type[Exception], ...] = ()) -> Any:
    """``write_in_thread`` for a caller that never opened a connection of its own."""

    def run() -> Any:
        try:
            with connect_writable_with_retry(path) as writable, _WRITING:
                result = work(writable)
        except refused:
            raise
        except Exception:
            mark_dirty()
            raise
        mark_dirty()
        return result

    return await asyncio.to_thread(run)
