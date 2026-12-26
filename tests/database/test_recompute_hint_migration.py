"""B62: a calculation-only attribution fix asks the next sync to recompute its months, once.

``DatabaseConnector._request_attribution_recompute`` writes the hint that
``attribution.recompute_after_sync`` reads (``RECOMPUTE_FROM_KEY``). Temp DBs, synthetic rows.
"""
from __future__ import annotations

import json
from datetime import date

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.attribution import RECOMPUTE_FROM_KEY, _recompute_from_hint

VERSION = 9001  # far above any real migration, so the test never collides with one


def _db(tmp_path, *, stored_months: bool = True) -> DatabaseConnector:
    conn = DatabaseConnector(str(tmp_path / "hint.duckdb"))
    initialize_schema(conn)
    conn.run_migrations()
    assert conn._migration_failures == []
    if stored_months:
        conn.execute("INSERT INTO attribution_monthly (month, asset_id) VALUES (DATE '2026-03-01', 'CN_FUND_000001')")
    conn.execute("DELETE FROM sync_state WHERE key = ?", [RECOMPUTE_FROM_KEY])
    return conn


def _hint(conn):
    row = conn.execute("SELECT value FROM sync_state WHERE key = ?", [RECOMPUTE_FROM_KEY]).fetchone()
    return json.loads(row[0]) if row and row[0] else None


def _set_hint(conn, value) -> None:
    conn.execute("INSERT INTO sync_state (key, value) VALUES (?, ?) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", [RECOMPUTE_FROM_KEY, value])


def _recorded(conn) -> bool:
    return conn.execute("SELECT 1 FROM schema_version WHERE version = ?", [VERSION]).fetchone() is not None


def test_writes_the_hint_the_attribution_service_reads(tmp_path):
    conn = _db(tmp_path)
    conn._request_attribution_recompute(VERSION, date(2026, 2, 17), "calc_fix")
    assert _hint(conn) == {"from": "2026-02-01", "by": "calc_fix"}
    assert _recompute_from_hint(conn) == date(2026, 2, 1)
    assert _recorded(conn)
    assert conn._migration_failures == []


def test_a_new_install_gets_no_hint_but_the_version_is_recorded(tmp_path):
    conn = _db(tmp_path, stored_months=False)
    conn._request_attribution_recompute(VERSION, date(2026, 1, 1), "calc_fix")
    assert _hint(conn) is None
    assert _recorded(conn)


def test_an_earlier_pending_hint_is_kept(tmp_path):
    conn = _db(tmp_path)
    _set_hint(conn, json.dumps({"from": "2026-01-01", "by": "rsu_restate"}))
    conn._request_attribution_recompute(VERSION, date(2026, 5, 1), "calc_fix")
    assert _hint(conn) == {"from": "2026-01-01", "by": "calc_fix"}


def test_a_later_pending_hint_moves_back(tmp_path):
    conn = _db(tmp_path)
    _set_hint(conn, json.dumps({"from": "2026-09-01", "by": "rsu_restate"}))
    conn._request_attribution_recompute(VERSION, date(2026, 5, 1), "calc_fix")
    assert _hint(conn)["from"] == "2026-05-01"


@pytest.mark.parametrize("pending", [None, "not json", '{"by": "no month"}'])
def test_a_cleared_or_unreadable_hint_is_replaced(tmp_path, pending):
    conn = _db(tmp_path)
    _set_hint(conn, pending)
    conn._request_attribution_recompute(VERSION, date(2026, 4, 1), "calc_fix")
    assert _hint(conn)["from"] == "2026-04-01"
    assert conn._migration_failures == []


def test_runs_once_a_cleared_hint_is_not_written_again(tmp_path):
    conn = _db(tmp_path)
    conn._request_attribution_recompute(VERSION, date(2026, 2, 1), "calc_fix")
    conn.execute("UPDATE sync_state SET value = NULL WHERE key = ?", [RECOMPUTE_FROM_KEY])  # the sync used it
    conn._request_attribution_recompute(VERSION, date(2026, 2, 1), "calc_fix")
    assert _hint(conn) is None
