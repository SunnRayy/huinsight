"""V228 archives two paper-gold interest rows left behind when their date was corrected (B55). Temp DB, synthetic rows."""
from __future__ import annotations

import json
from datetime import date

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.attribution import RECOMPUTE_FROM_KEY, _recompute_from_hint

COLS = ("id, transaction_date, asset_id, asset_name, transaction_type, quantity, price_unit, amount_gross, "
        "amount_net, currency, account, source_system")
OLD_A, OLD_B = 1090571, 1090572


def _tx(conn, tid, day, qty, amount, account, ttype='interest'):
    conn.execute(f"INSERT INTO transactions ({COLS}) VALUES (?, ?, 'ALTS_Paper_Gold', 'Paper gold', ?, ?, 500, ?, ?, "
                 "'CNY', ?, 'Gold_Excel')", [tid, day, ttype, qty, amount, amount, account])


def _db(tmp_path, *, twin_a=(2.0, 1000.0, 'A', '2025-05-31'), hint=None, old=True) -> DatabaseConnector:
    conn = DatabaseConnector(str(tmp_path / "v228.duckdb"))
    initialize_schema(conn)
    _tx(conn, 5, '2025-03-01', 10, 5000, 'A', 'buy')
    _tx(conn, 6, '2026-08-29', 2, 1000, 'A')              # same date and values, another id: never touched
    if old:
        _tx(conn, OLD_A, '2026-08-29', 2, 1000, 'A')
        _tx(conn, OLD_B, '2026-08-29', 1, 500, 'B')
    if twin_a:
        _tx(conn, 1091038, twin_a[3], twin_a[0], twin_a[1], twin_a[2])
    _tx(conn, 1091039, '2025-10-21', 1, 500, 'B')
    if hint:
        conn.execute("CREATE TABLE IF NOT EXISTS sync_state (key VARCHAR PRIMARY KEY, value TEXT, "
                     "updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("INSERT INTO sync_state (key, value) VALUES (?, ?)", [RECOMPUTE_FROM_KEY, hint])
    conn.run_migrations()
    assert conn._migration_failures == []
    return conn


def _ids(conn):
    return [r[0] for r in conn.execute("SELECT id FROM transactions ORDER BY id").fetchall()]


def _archived(conn):
    return [r[0] for r in conn.execute("SELECT id FROM migration_v228_moved_gold_interest ORDER BY id").fetchall()]


def test_the_old_rows_are_archived_and_the_corrected_ones_kept(tmp_path):
    conn = _db(tmp_path)
    assert _ids(conn) == [5, 6, 1091038, 1091039]
    assert _archived(conn) == [OLD_A, OLD_B]
    assert _recompute_from_hint(conn) == date(2026, 8, 1)
    conn.close()


@pytest.mark.parametrize("twin", [
    None,
    (2.5, 1000.0, 'A', '2025-05-31'),       # another quantity
    (2.0, 1001.0, 'A', '2025-05-31'),       # another amount
    (2.0, 1000.0, 'B', '2025-05-31'),       # another account
    (2.0, 1000.0, 'A', '2026-09-30'),       # moved later, not earlier
])
def test_a_row_without_its_corrected_copy_stays(tmp_path, twin):
    conn = _db(tmp_path, twin_a=twin)
    assert OLD_A in _ids(conn) and _archived(conn) == [OLD_B]
    conn.close()


def test_a_database_without_the_rows_gets_no_hint(tmp_path):
    conn = _db(tmp_path, old=False)
    assert _ids(conn) == [5, 6, 1091038, 1091039] and _archived(conn) == []
    assert _recompute_from_hint(conn) is None
    conn.close()


@pytest.mark.parametrize("pending, expected", [
    ('{"from": "2026-02-01", "by": "other"}', date(2026, 2, 1)),
    ('{"from": "2026-11-01", "by": "other"}', date(2026, 8, 1)),
    ('not json', date(2026, 8, 1)),
])
def test_an_earlier_pending_month_wins(tmp_path, pending, expected):
    conn = _db(tmp_path, hint=pending)
    assert _recompute_from_hint(conn) == expected
    conn.close()


def test_rerun_changes_nothing(tmp_path):
    conn = _db(tmp_path)
    conn.execute("UPDATE sync_state SET value = NULL WHERE key = ?", [RECOMPUTE_FROM_KEY])     # a sync used it
    before = conn.execute("SELECT * FROM transactions ORDER BY id").fetchall()
    conn.execute("UPDATE schema_version SET version = 99228 WHERE version = 228")              # forget it ran
    conn.run_migrations()
    assert conn.execute("SELECT * FROM transactions ORDER BY id").fetchall() == before
    assert _archived(conn) == [OLD_A, OLD_B]
    assert _recompute_from_hint(conn) is None
    conn.close()


def test_the_archive_can_be_put_back(tmp_path):
    conn = _db(tmp_path)
    conn.execute("INSERT INTO transactions SELECT * EXCLUDE (archived_at) FROM migration_v228_moved_gold_interest")
    assert _ids(conn) == [5, 6, OLD_A, OLD_B, 1091038, 1091039]
    assert json.loads(conn.execute("SELECT value FROM sync_state WHERE key = ?",
                                   [RECOMPUTE_FROM_KEY]).fetchone()[0])["by"] == "v228_moved_gold_interest"
    conn.close()
