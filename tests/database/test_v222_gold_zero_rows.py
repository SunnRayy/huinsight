"""V222 archives the three paper-gold rows stored without their amount (the owner 12-05). Temp DB, synthetic rows.

Guarded: only the named ids, only with no gross amount and a zero net amount, and only when a twin with a
real amount exists. A re-run changes nothing.
"""
from __future__ import annotations

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

COLS = ("id, transaction_date, asset_id, asset_name, transaction_type, quantity, price_unit, amount_gross, "
        "amount_net, currency, account, source_system")


def _tx(conn, tid, day, ttype, qty, price, gross, net, account="招行"):
    conn.execute(f"INSERT INTO transactions ({COLS}) VALUES (?, ?, 'ALTS_Paper_Gold', '纸黄金', ?, ?, ?, ?, ?, "
                 "'CNY', ?, 'Gold_Excel')", [tid, day, ttype, qty, price, gross, net, account])


def _db(tmp_path, *, with_twins=True) -> DatabaseConnector:
    conn = DatabaseConnector(str(tmp_path / "v222.duckdb"))
    initialize_schema(conn)
    _tx(conn, 1087550, '2025-06-21', 'interest', 0.001, 800, None, 0)
    _tx(conn, 1087571, '2025-12-31', 'buy', 10, 900, None, 0)
    _tx(conn, 1087572, '2025-12-31', 'buy', 10, 950, None, 0)
    if with_twins:
        _tx(conn, 1089133, '2025-06-21', 'interest', 0.001, 800, 0.80, 0.80)
        _tx(conn, 1089154, '2025-12-31', 'buy', 10, 900, 9000, 9000)
        _tx(conn, 1089155, '2025-12-31', 'buy', 10, 950, 9500, 9500)
    conn.run_migrations()
    assert conn._migration_failures == []
    return conn


def _ids(conn):
    return [r[0] for r in conn.execute(
        "SELECT id FROM transactions WHERE asset_id = 'ALTS_Paper_Gold' ORDER BY id").fetchall()]


def test_the_zero_amount_rows_are_archived_and_their_twins_kept(tmp_path):
    conn = _db(tmp_path)
    assert _ids(conn) == [1089133, 1089154, 1089155]
    archived = conn.execute("SELECT id FROM migration_v222_gold_zero_rows ORDER BY id").fetchall()
    assert archived == [(1087550,), (1087571,), (1087572,)]
    conn.close()


def test_a_row_without_a_real_twin_is_left_alone(tmp_path):
    conn = _db(tmp_path, with_twins=False)
    assert _ids(conn) == [1087550, 1087571, 1087572]
    assert conn.execute("SELECT COUNT(*) FROM migration_v222_gold_zero_rows").fetchone()[0] == 0
    conn.close()


def test_rerun_changes_nothing(tmp_path):
    conn = _db(tmp_path)
    before = conn.execute("SELECT * FROM transactions ORDER BY id").fetchall()
    conn.execute("DELETE FROM schema_version WHERE version = 222")
    conn.run_migrations()
    assert conn.execute("SELECT * FROM transactions ORDER BY id").fetchall() == before
    assert conn.execute("SELECT COUNT(*) FROM migration_v222_gold_zero_rows").fetchone()[0] == 3
    conn.close()
