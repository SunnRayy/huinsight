"""V223 archives the deprecated 'AIA' import rows (BACKLOG B40, the owner 12-11). Temp DB, synthetic rows.

The seven decision-journal links move to the Schwab_CSV row of the same trade first (old links archived),
then every AIA transaction and holdings row is archived with all its columns and removed from live.
Guarded by ids plus source/asset/date, so another DB is left alone; a re-run changes nothing.
"""
from __future__ import annotations

from decimal import Decimal

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema

TX_COLS = ("id, transaction_date, asset_id, transaction_type, quantity, price_unit, amount_net, currency, "
           "memo, source_system, is_provisional")

# trade_log id -> (AIA id, Schwab id, asset, date, AIA type, Schwab type)
MOVES = {
    2522: (104913, 1089458, "US_STK_AGG", "2026-02-02", "Sell", "sell"),
    2523: (104914, 1089456, "US_STK_IBIT", "2026-02-03", "Buy", "buy"),
    2524: (104915, 1089455, "US_STK_ETHA", "2026-02-04", "Sell", "sell"),
    2527: (104918, 1089453, "US_STK_IEF", "2026-02-04", "Sell", "sell"),
    2531: (104922, 1089444, "US_STK_SGOV", "2026-02-05", "Sell", "sell"),
    2532: (395415, 1089441, "US_STK_SGOV", "2026-02-09", "Buy", "buy"),
    2533: (395416, 1089440, "US_STK_MSFT", "2026-02-23", "Buy", "buy"),
}
FIRST_IMPORT = [86840, 86841, 86842, 86845]  # the unreferenced first copies


def _tx(conn, tid, day, asset, ttype, source, *, qty=10, net=1000, currency="CNY", provisional=False, memo=None):
    conn.execute(f"INSERT INTO transactions ({TX_COLS}) VALUES (?, ?, ?, ?, ?, 100, ?, ?, ?, ?, ?)",
                 [tid, day, asset, ttype, qty, net, currency, memo, source, provisional])


def _holding(conn, hid, day, asset, source, *, shadow):
    conn.execute("INSERT INTO holdings (id, snapshot_date, asset_id, quantity, market_value, currency, "
                 "source_system, is_shadow) VALUES (?, ?, ?, 10, 1000, 'CNY', ?, ?)",
                 [hid, day, asset, source, shadow])


def _log(conn, lid, linked, asset, day, action):
    conn.execute("INSERT INTO trade_logs (id, log_date, asset_id, action, quantity, decision_reason, "
                 "suggestion_source, linked_transaction_id, verdict) VALUES (?, ?, ?, ?, 10, ?, 'memo', ?, 'neutral')",
                 [lid, day, asset, action, f"reason {lid}", linked])


def _db(tmp_path, *, aia=True, twins=True) -> DatabaseConnector:
    conn = DatabaseConnector(str(tmp_path / "v223.duckdb"))
    initialize_schema(conn)
    for lid, (old, new, asset, day, aia_type, schwab_type) in MOVES.items():
        if twins:
            _tx(conn, new, day, asset, schwab_type, "Schwab_CSV", currency="USD", memo="ISHARES ETF")
        if aia:
            _tx(conn, old, day, asset, aia_type, "AIA", provisional=True)
            _log(conn, lid, old, asset, day, aia_type)
        elif twins:
            _log(conn, lid, new, asset, day, aia_type)
    if twins:
        _tx(conn, 1089457, "2026-02-03", "US_STK_IBIT", "buy", "Schwab_CSV", currency="USD")  # second IBIT lot
        _tx(conn, 1089454, "2026-02-04", "US_STK_IBIT", "buy", "Schwab_CSV", currency="USD")
        _log(conn, 2525, 1089454, "US_STK_IBIT", "2026-02-04", "Buy")  # an ordinary reader link
        _holding(conn, 9001, "2026-02-06", "US_STK_IEF", "Schwab_CSV", shadow=False)
    if aia:
        for tid in FIRST_IMPORT:
            _tx(conn, tid, "2026-02-02", "US_STK_AGG", "Sell", "AIA", provisional=True)
        for hid, day in ((3063, "2026-02-06"), (3064, "2026-02-06"), (3840, "2026-02-09")):
            _holding(conn, hid, day, "US_STK_IEF" if hid != 3064 else "US_STK_SGOV", "AIA", shadow=True)
    conn.run_migrations()
    assert conn._migration_failures == []
    assert conn.execute("SELECT 1 FROM schema_version WHERE version = 223").fetchone()
    return conn


def _all(conn, sql):
    return conn.execute(sql).fetchall()


def _links(conn):
    return dict(_all(conn, "SELECT id, linked_transaction_id FROM trade_logs ORDER BY id"))


def test_links_move_to_the_schwab_rows_and_the_old_links_are_archived(tmp_path):
    conn = _db(tmp_path)
    expected = {lid: new for lid, (_, new, *_rest) in MOVES.items()}
    expected[2525] = 1089454
    assert _links(conn) == expected
    archived = _all(conn, "SELECT trade_log_id, old_transaction_id, new_transaction_id, reason "
                          "FROM migration_v223_aia_trade_log_links ORDER BY trade_log_id")
    assert [(a, b, c) for a, b, c, _ in archived] == [(lid, old, new) for lid, (old, new, *_r) in sorted(MOVES.items())]
    reasons = {a: r for a, _, _, r in archived}
    assert "1089457" in reasons[2523] and "lower id" in reasons[2523]
    assert _all(conn, "SELECT COUNT(*) FROM migration_v223_aia_trade_log_links WHERE archived_at IS NULL") == [(0,)]
    # The decision journal itself is untouched.
    assert _all(conn, "SELECT COUNT(*) FROM trade_logs WHERE decision_reason = 'reason ' || id "
                      "AND verdict = 'neutral'") == [(8,)]
    conn.close()


def test_aia_rows_are_archived_with_every_column_and_gone_from_live(tmp_path):
    conn = _db(tmp_path)
    assert _all(conn, "SELECT COUNT(*) FROM transactions WHERE source_system = 'AIA'") == [(0,)]
    assert _all(conn, "SELECT COUNT(*) FROM holdings WHERE source_system = 'AIA'") == [(0,)]

    tx_cols = [r[0] for r in _all(conn, "DESCRIBE transactions")]
    arch_cols = [r[0] for r in _all(conn, "DESCRIBE migration_v223_aia_transactions")]
    assert arch_cols == tx_cols + ["archived_at", "archive_reason"]
    h_cols = [r[0] for r in _all(conn, "DESCRIBE holdings")]
    assert [r[0] for r in _all(conn, "DESCRIBE migration_v223_aia_holdings")] == h_cols + [
        "archived_at", "archive_reason"]

    expected_tx = sorted([old for old, *_r in MOVES.values()] + FIRST_IMPORT)
    assert [r[0] for r in _all(conn, "SELECT id FROM migration_v223_aia_transactions ORDER BY id")] == expected_tx
    row = _all(conn, "SELECT asset_id, transaction_type, quantity, amount_net, is_provisional, source_system, "
                     "archived_at IS NOT NULL, archive_reason FROM migration_v223_aia_transactions WHERE id = 104914")
    assert row[0][:7] == ("US_STK_IBIT", "Buy", Decimal("10"), Decimal("1000"), True, "AIA", True)
    assert "AIA" in row[0][7]
    assert [r[0] for r in _all(conn, "SELECT id FROM migration_v223_aia_holdings ORDER BY id")] == [3063, 3064, 3840]
    assert _all(conn, "SELECT COUNT(*) FROM migration_v223_aia_holdings WHERE is_shadow AND archive_reason "
                      "IS NOT NULL AND archived_at IS NOT NULL") == [(3,)]
    conn.close()


def test_reader_rows_are_untouched_and_the_foreign_key_holds(tmp_path):
    conn = _db(tmp_path)
    schwab = _all(conn, "SELECT id FROM transactions WHERE source_system = 'Schwab_CSV' ORDER BY id")
    assert [r[0] for r in schwab] == sorted([new for _, new, *_r in MOVES.values()] + [1089454, 1089457])
    assert _all(conn, "SELECT id, is_shadow FROM holdings ORDER BY id") == [(9001, False)]
    assert _all(conn, "SELECT COUNT(*) FROM trade_logs tl WHERE linked_transaction_id IS NOT NULL AND NOT EXISTS "
                      "(SELECT 1 FROM transactions t WHERE t.id = tl.linked_transaction_id)") == [(0,)]
    conn.close()


def test_rerun_changes_nothing(tmp_path):
    conn = _db(tmp_path)
    tables = ("transactions", "holdings", "trade_logs", "migration_v223_aia_trade_log_links",
              "migration_v223_aia_transactions", "migration_v223_aia_holdings")
    before = {t: _all(conn, f"SELECT * FROM {t} ORDER BY 1") for t in tables}
    conn.execute("DELETE FROM schema_version WHERE version = 223")
    conn.run_migrations()
    assert conn._migration_failures == []
    assert {t: _all(conn, f"SELECT * FROM {t} ORDER BY 1") for t in tables} == before
    conn.close()


def test_a_db_without_aia_rows_is_left_alone(tmp_path):
    # Same ids on the trade logs, but they already point at reader rows (a fresh or public DB).
    conn = _db(tmp_path, aia=False)
    expected = {lid: new for lid, (_, new, *_rest) in MOVES.items()}
    expected[2525] = 1089454
    assert _links(conn) == expected
    for t in ("migration_v223_aia_trade_log_links", "migration_v223_aia_transactions",
              "migration_v223_aia_holdings"):
        assert _all(conn, f"SELECT COUNT(*) FROM {t}") == [(0,)]
    assert _all(conn, "SELECT COUNT(*) FROM transactions") == [(9,)]
    conn.close()


def test_an_aia_row_without_its_twin_stays_linked_and_live(tmp_path):
    # Fail closed: no Schwab twin, so no link moves, and a still-referenced AIA row is neither archived
    # nor removed (the foreign key would refuse it). Unreferenced AIA rows are still archived.
    conn = _db(tmp_path, twins=False)
    assert _links(conn) == {lid: old for lid, (old, *_r) in MOVES.items()}
    assert _all(conn, "SELECT COUNT(*) FROM migration_v223_aia_trade_log_links") == [(0,)]
    live = sorted(r[0] for r in _all(conn, "SELECT id FROM transactions WHERE source_system = 'AIA'"))
    assert live == sorted(old for old, *_r in MOVES.values())
    assert [r[0] for r in _all(conn, "SELECT id FROM migration_v223_aia_transactions ORDER BY id")] == FIRST_IMPORT
    conn.close()
