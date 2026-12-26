"""V229 archives four insurance premium rows left behind when their amount was corrected (B56). Temp DB, synthetic rows."""
from __future__ import annotations

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

COLS = "id, transaction_date, asset_id, asset_name, transaction_type, quantity, amount_gross, amount_net, currency, " \
       "account, source_system"
OLD = (1088260, 1088337, 1088338, 1088339)
DAYS = {1088260: '2026-05-01', 1088337: '2026-03-01', 1088338: '2026-04-01', 1088339: '2026-05-01'}
ASSET = {1088260: 'INS_P1'}


def _tx(conn, tid, day, asset, amount, account='Insurance', ttype='premium_payment'):
    conn.execute(f"INSERT INTO transactions ({COLS}) VALUES (?, ?, ?, ?, ?, 0, ?, ?, 'CNY', ?, 'Insurance_Excel')",
                 [tid, day, asset, asset, ttype, amount, amount, account])


def _db(tmp_path, twin=lambda old: (old + 3000, 120.0, 'Insurance'), linked=()) -> DatabaseConnector:
    conn = DatabaseConnector(str(tmp_path / "v229.duckdb"))
    initialize_schema(conn)
    _tx(conn, 5, '2026-01-01', 'INS_P2', 100.0)
    for old in OLD:
        asset = ASSET.get(old, 'INS_P2')
        _tx(conn, old, DAYS[old], asset, 100.0)
        spec = twin(old)
        if spec:
            _tx(conn, spec[0], DAYS[old], asset, spec[1], spec[2])
    for old in linked:
        conn.execute("INSERT INTO trade_logs (log_date, asset_id, action, linked_transaction_id) VALUES (?, ?, 'buy', ?)",
                     [DAYS[old], ASSET.get(old, 'INS_P2'), old])
    conn.run_migrations()
    assert conn._migration_failures == []
    return conn


def _archived(conn):
    return [r[0] for r in conn.execute("SELECT id FROM migration_v229_insurance_left_behind ORDER BY id").fetchall()]


def _ids(conn):
    return [r[0] for r in conn.execute("SELECT id FROM transactions ORDER BY id").fetchall()]


def test_the_four_old_rows_are_archived_and_their_corrections_kept(tmp_path):
    conn = _db(tmp_path)
    assert _archived(conn) == list(OLD)
    assert _ids(conn) == [5] + [old + 3000 for old in OLD]
    conn.close()


@pytest.mark.parametrize("twin", [
    lambda old: None,                                   # no corrected copy
    lambda old: (old + 3000, 100.0, 'Insurance'),       # same amount: not a correction
    lambda old: (old - 3000, 120.0, 'Insurance'),       # older, not newer
    lambda old: (old + 3000, 120.0, 'Another'),         # another account
])
def test_a_row_without_its_correction_stays(tmp_path, twin):
    conn = _db(tmp_path, twin=twin)
    assert _archived(conn) == [] and all(old in _ids(conn) for old in OLD)
    conn.close()


def test_a_row_a_trade_log_points_at_stays(tmp_path):
    conn = _db(tmp_path, linked=(1088337,))
    assert _archived(conn) == [1088260, 1088338, 1088339] and 1088337 in _ids(conn)
    conn.close()


def test_rerun_changes_nothing_and_the_archive_can_be_put_back(tmp_path):
    conn = _db(tmp_path)
    before = conn.execute("SELECT * FROM transactions ORDER BY id").fetchall()
    conn.execute("UPDATE schema_version SET version = 99229 WHERE version = 229")      # forget it ran
    conn.run_migrations()
    assert conn.execute("SELECT * FROM transactions ORDER BY id").fetchall() == before
    assert _archived(conn) == list(OLD)
    conn.execute("INSERT INTO transactions SELECT * EXCLUDE (archived_at) FROM migration_v229_insurance_left_behind")
    assert len(_ids(conn)) == 9
    conn.close()
