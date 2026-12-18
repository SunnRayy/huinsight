"""V221 repairs the USD holdings rows V213 could not split (BACKLOG C7). Temp DB, synthetic rows.

V213 gives a USD row whose value equals units x unit price a native amount and no rate. V221 tells the
two cases apart by the unit price against the asset's USD price on a nearby rated row.
"""
from __future__ import annotations

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema


def _row(conn, day, asset, qty, price, value):
    conn.execute("INSERT INTO holdings (snapshot_date, asset_id, quantity, market_price_unit, market_value, "
                 "currency, source_system, is_shadow) VALUES (?, ?, ?, ?, ?, 'USD', 'Schwab_CSV', TRUE)",
                 [day, asset, qty, price, value])


def _db(tmp_path) -> DatabaseConnector:
    conn = DatabaseConnector(str(tmp_path / "v221.duckdb"))
    initialize_schema(conn)
    _row(conn, '2026-01-10', 'US_STK_X', 10, 100, 7000)   # reference: USD price, CNY value (rate 7)
    _row(conn, '2026-01-12', 'US_STK_X', 10, 100, 1000)   # raw USD in market_value
    _row(conn, '2026-01-11', 'US_STK_X', 10, 700, 7000)   # CNY unit price: the value is right
    _row(conn, '2026-01-11', 'US_STK_Y', 1, 5000, 5000)   # no reference for Y: left as it is
    conn.execute("INSERT INTO fx_daily (date, pair, rate, source) VALUES ('2026-01-09', 'USDCNY', 7.1, 'test')")
    conn.run_migrations()
    assert conn._migration_failures == []
    return conn


def _get(conn, day, asset):
    return conn.execute("SELECT CAST(market_value AS DOUBLE), CAST(market_value_native AS DOUBLE), "
                        "CAST(fx_rate AS DOUBLE), fx_date FROM holdings WHERE snapshot_date = ? AND asset_id = ?",
                        [day, asset]).fetchone()


def test_raw_usd_is_converted_and_a_cny_value_gets_its_native_amount(tmp_path):
    conn = _db(tmp_path)
    value, native, rate, fx_date = _get(conn, '2026-01-12', 'US_STK_X')
    assert (value, native, rate, str(fx_date)) == (7100.0, 1000.0, 7.1, '2026-01-09')
    value, native, rate, _ = _get(conn, '2026-01-11', 'US_STK_X')
    assert (value, native, rate) == (7000.0, 985.92, 7.1)
    assert _get(conn, '2026-01-11', 'US_STK_Y')[2] is None
    kinds = conn.execute("SELECT kind, COUNT(*) FROM migration_v221_usd_holdings GROUP BY 1 ORDER BY 1").fetchall()
    assert kinds == [('cny_value', 1), ('raw_usd', 1)]
    conn.close()


def test_rerun_changes_nothing(tmp_path):
    conn = _db(tmp_path)
    before = conn.execute("SELECT * FROM holdings ORDER BY id").fetchall()
    conn.execute("DELETE FROM schema_version WHERE version = 221")
    conn.run_migrations()
    assert conn.execute("SELECT * FROM holdings ORDER BY id").fetchall() == before
    conn.close()
