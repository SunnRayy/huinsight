"""V225 reprices superseded holdings rows that carry a later close (BACKLOG B42). Temp DB, synthetic rows.

Before c83358c1 the price refresh wrote the latest close to every non-shadowed row of an asset. V225
archives each superseded non-legacy row whose price is dated after its next snapshot, then reprices it
with the close of its own day (at most 7 days back) and, for USD/HKD, the rate of its own day (at most
5 days back). Newest rows, legacy rows and healthy rows are untouched; a re-run changes nothing.
"""
from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.attribution import RECOMPUTE_FROM_KEY, _recompute_from_hint
from src.sync.dsa_sync import _MD_MATCH

SQL = Path(__file__).resolve().parents[2] / "src/database/migrations/225_reprice_superseded_history.sql"
ARCHIVE = "migration_v225_repriced_holdings"

# id -> (snapshot_date, asset_id, source, currency, quantity, price, price_updated_at, shadow)
ROWS = {
    # USD asset, three snapshots; the two older rows carry the newest close (damaged)
    1: ("2026-03-02", "US_STK_SYNA", "Schwab_CSV", "USD", 10, 50, "2026-07-03", True),
    2: ("2026-04-01", "US_STK_SYNA", "Schwab_CSV", "USD", 12, 50, "2026-07-03", True),
    3: ("2026-05-04", "US_STK_SYNA", "Schwab_CSV", "USD", 12, 50, "2026-07-03", False),
    # CNY fund: the older row carries a later NAV
    4: ("2026-03-31", "CN_FUND_SYN1", "CN_Fund_Excel", "CNY", 100, 2.5, "2026-07-03", False),
    5: ("2026-06-30", "CN_FUND_SYN1", "CN_Fund_Excel", "CNY", 100, 2.5, "2026-07-03", False),
    # no close within 7 days of the older snapshot
    6: ("2026-03-02", "US_STK_SYNB", "Broker_IBKR", "USD", 5, 30, "2026-07-03", False),
    7: ("2026-06-01", "US_STK_SYNB", "Broker_IBKR", "USD", 5, 30, "2026-07-03", False),
    # HKD row with a close but no HKDCNY rate near its date
    8: ("2026-03-02", "HK_STK_SYNH", "Broker_IBKR", "HKD", 20, 8, "2026-07-03", False),
    9: ("2026-06-01", "HK_STK_SYNH", "Broker_IBKR", "HKD", 20, 8, "2026-07-03", False),
    # legacy PIS rows with the same signature: out of scope
    10: ("2026-03-02", "US_STK_SYNA", "PIS", "USD", 10, 50, "2026-07-03", True),
    11: ("2026-05-04", "US_STK_SYNA", "PIS", "USD", 10, 50, "2026-07-03", True),
    # healthy superseded row: its price is dated on its own snapshot
    12: ("2026-03-31", "CN_FUND_SYN2", "CN_Fund_Excel", "CNY", 40, 1.5, "2026-03-31", True),
    13: ("2026-06-30", "CN_FUND_SYN2", "CN_Fund_Excel", "CNY", 40, 1.8, "2026-06-30", False),
    # RSU-style id (one underscore): matched through the second regex of _MD_MATCH
    14: ("2026-03-03", "RSU_SYNR", "RSU_Excel", "USD", 4, 90, "2026-07-03", True),
    15: ("2026-05-04", "RSU_SYNR", "RSU_Excel", "USD", 4, 90, "2026-07-03", False),
}
CLOSES = [  # (code, date, close)
    ("SYNA", "2026-02-27", 40), ("SYNA", "2026-03-02", 42), ("SYNA", "2026-04-01", 45),
    ("SYNA", "2026-05-04", 50),
    ("SYN1", "2026-03-27", 2.0), ("SYN1", "2026-06-30", 2.5), ("SYN1", "2026-07-03", 2.5),
    ("SYNB", "2026-02-20", 25), ("SYNB", "2026-06-01", 30),
    ("SYNH", "2026-03-02", 7), ("SYNH", "2026-06-01", 8),
    ("SYN2", "2026-03-31", 1.5), ("SYN2", "2026-06-30", 1.8),
    ("SYNR", "2026-03-02", 80), ("SYNR", "2026-05-04", 90),
]
RATES = [  # (date, pair, rate)
    ("2026-03-02", "USDCNY", 7.0), ("2026-03-31", "USDCNY", 7.1), ("2026-05-04", "USDCNY", 7.2),
    ("2026-06-01", "USDCNY", 7.3), ("2026-06-01", "HKDCNY", 0.9),
]


def _rate_for(currency):
    return {"USD": 7.3, "HKD": 0.9}.get(currency, 1)


def _seed(conn, rows=ROWS):
    for hid, (day, asset, source, cur, qty, price, pu, shadow) in rows.items():
        rate = _rate_for(cur)
        native = round(qty * price, 2)
        conn.execute(
            """INSERT INTO holdings (id, snapshot_date, asset_id, quantity, cost_price_unit, market_price_unit,
                   market_value, currency, source_system, is_shadow, price_updated_at, price_source,
                   market_value_native, fx_rate, fx_date)
               VALUES (?, ?, ?, ?, 11, ?, ?, ?, ?, ?, ?, 'yfinance', ?, ?, ?)""",
            [hid, day, asset, qty, price, round(native * rate, 2), cur, source, shadow, pu, native, rate,
             pu if cur != "CNY" else None])
    for code, day, close in CLOSES:
        conn.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES (?, ?, ?, 'synthetic')",
                     [code, day, close])
    for day, pair, rate in RATES:
        conn.execute("INSERT INTO fx_daily VALUES (?, ?, ?, 'synthetic')", [day, pair, rate])


def _db(tmp_path, *, rows=ROWS, hint=None) -> DatabaseConnector:
    conn = DatabaseConnector(str(tmp_path / "v225.duckdb"))
    initialize_schema(conn)
    _seed(conn, rows)
    if hint is not None:
        conn.execute("CREATE TABLE IF NOT EXISTS sync_state (key VARCHAR PRIMARY KEY, value TEXT, "
                     "updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("INSERT INTO sync_state (key, value) VALUES (?, ?)", [RECOMPUTE_FROM_KEY, hint])
    conn.run_migrations()
    assert conn._migration_failures == []
    assert conn.execute("SELECT 1 FROM schema_version WHERE version = 225").fetchone()
    return conn


def _statements():
    body = "\n".join(line for line in SQL.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith("--"))
    return [part.strip() for part in body.split(";") if part.strip()]


def _holdings(conn):
    return conn.execute(
        "SELECT id, quantity, is_shadow, snapshot_date, cost_price_unit, market_price_unit, market_value, "
        "market_value_native, fx_rate, fx_date, price_source, price_updated_at FROM holdings ORDER BY id"
    ).fetchall()


def _row(conn, hid):
    return conn.execute(
        "SELECT market_price_unit, market_value_native, market_value, fx_rate, fx_date, "
        "CAST(price_updated_at AS DATE), price_source FROM holdings WHERE id = ?", [hid]).fetchone()


def _hint(conn):
    row = conn.execute("SELECT value FROM sync_state WHERE key = ?", [RECOMPUTE_FROM_KEY]).fetchone()
    return row[0] if row else None


def test_usd_rows_take_their_own_day_close_and_rate(tmp_path):
    conn = _db(tmp_path)
    assert _row(conn, 1) == (Decimal("42"), Decimal("420.00"), Decimal("2940.00"), Decimal("7.0"),
                             date(2026, 3, 2), date(2026, 3, 2), "b42_restated_close")
    # 04-01 rate: the newest rate on or before the snapshot (03-31)
    assert _row(conn, 2) == (Decimal("45"), Decimal("540.00"), Decimal("3834.00"), Decimal("7.1"),
                             date(2026, 3, 31), date(2026, 4, 1), "b42_restated_close")


def test_cny_fund_row_uses_close_within_window_and_keeps_rate_convention(tmp_path):
    conn = _db(tmp_path)
    # close four days before the snapshot; CNY keeps fx_rate 1 and no fx_date
    assert _row(conn, 4) == (Decimal("2"), Decimal("200.00"), Decimal("200.00"), Decimal("1"), None,
                             date(2026, 3, 27), "b42_restated_close")


def test_rsu_style_id_matches_through_second_regex(tmp_path):
    conn = _db(tmp_path)
    # snapshot 03-03, close 03-02, USD rate 03-02
    assert _row(conn, 14)[:5] == (Decimal("80"), Decimal("320.00"), Decimal("2240.00"), Decimal("7.0"),
                                  date(2026, 3, 2))


def test_untouched_rows_newest_legacy_healthy_and_not_repriced(tmp_path):
    before_conn = DatabaseConnector(str(tmp_path / "plain.duckdb"))
    initialize_schema(before_conn)
    _seed(before_conn)
    before = {r[0]: r for r in _holdings(before_conn)}
    before_conn.close()
    conn = _db(tmp_path)
    after = {r[0]: r for r in _holdings(conn)}
    for hid in (3, 5, 7, 9, 15, 6, 8, 10, 11, 12, 13):
        assert after[hid] == before[hid], hid
    for hid in after:  # quantity, is_shadow, snapshot_date and cost never change
        assert after[hid][1:5] == before[hid][1:5], hid
    assert conn.execute("SELECT COUNT(*) FROM holdings").fetchone()[0] == len(ROWS)


def test_archive_holds_every_signature_row_with_status(tmp_path):
    conn = _db(tmp_path)
    rows = conn.execute(
        f"SELECT id, status, reason, CAST(old_price_updated_at AS DATE), old_market_price_unit, close_date, "
        f"new_fx_date FROM {ARCHIVE} ORDER BY id").fetchall()
    assert [(r[0], r[1], r[2]) for r in rows] == [
        (1, "repriced", None), (2, "repriced", None), (4, "repriced", None),
        (6, "not_repriced", "no_close"), (8, "not_repriced", "no_fx_rate"), (14, "repriced", None)]
    old = {r[0]: r for r in rows}
    assert old[1][3:6] == (date(2026, 7, 3), Decimal("50"), date(2026, 3, 2))
    assert old[6][5] is None and old[8][5] == date(2026, 3, 2) and old[8][6] is None
    cols = [r[0] for r in conn.execute(f"DESCRIBE {ARCHIVE}").fetchall()]
    for col in ("old_market_value", "old_market_value_native", "old_fx_rate", "old_fx_date", "old_price_source",
                "old_updated_at", "new_close", "new_fx_rate", "new_market_value", "archived_at"):
        assert col in cols


def test_recompute_hint_written_from_february(tmp_path):
    conn = _db(tmp_path)
    assert json.loads(_hint(conn))["from"] == "2026-02-01"
    assert _recompute_from_hint(conn) == date(2026, 2, 1)


@pytest.mark.parametrize("pending, expected", [
    (json.dumps({"from": "2026-01-01", "by": "rsu_restate"}), "2026-01-01"),   # earlier pending wins
    (json.dumps({"from": "2026-05-01", "by": "rsu_restate"}), "2026-02-01"),   # later one is moved back
    (None, "2026-02-01"),                                                      # cleared hint
    ("not json", "2026-02-01"),                                                # unreadable is replaced
])
def test_recompute_hint_earlier_pending_wins(tmp_path, pending, expected):
    conn = _db(tmp_path, hint=pending)
    assert json.loads(_hint(conn))["from"] == expected


def test_db_without_damage_gets_no_hint_and_no_change(tmp_path):
    healthy = {k: v for k, v in ROWS.items() if k in (12, 13)}
    conn = _db(tmp_path, rows=healthy)
    assert conn.execute(f"SELECT COUNT(*) FROM {ARCHIVE}").fetchone()[0] == 0
    assert _hint(conn) is None


def test_second_application_changes_nothing(tmp_path):
    conn = _db(tmp_path)
    holdings, archive = _holdings(conn), conn.execute(f"SELECT * FROM {ARCHIVE} ORDER BY id").fetchall()
    hint = conn.execute("SELECT value, updated_at FROM sync_state WHERE key = ?", [RECOMPUTE_FROM_KEY]).fetchone()
    for stmt in _statements():
        conn.execute(stmt)
    assert _holdings(conn) == holdings
    assert conn.execute(f"SELECT * FROM {ARCHIVE} ORDER BY id").fetchall() == archive
    assert conn.execute("SELECT value, updated_at FROM sync_state WHERE key = ?",
                        [RECOMPUTE_FROM_KEY]).fetchone() == hint
    # after the recompute cleared the hint, a re-run does not ask again
    conn.execute("UPDATE sync_state SET value = NULL WHERE key = ?", [RECOMPUTE_FROM_KEY])
    for stmt in _statements():
        conn.execute(stmt)
    assert _hint(conn) is None


def test_repriced_rows_no_longer_match_signature(tmp_path):
    conn = _db(tmp_path)
    assert all(pu <= snap for pu, snap in conn.execute(
        f"SELECT CAST(h.price_updated_at AS DATE), h.snapshot_date FROM holdings h JOIN {ARCHIVE} a "
        f"ON a.id = h.id WHERE a.status = 'repriced'").fetchall())


def test_code_match_is_dsa_sync_md_match():
    """The migration matches market_daily with the same rule as _update_from_dsa (h = d)."""
    def norm(text):
        return re.sub(r"\s+", " ", text).strip()

    assert norm(_MD_MATCH.format(h="d")) in norm(SQL.read_text(encoding="utf-8"))


def test_registered_after_v224():
    src = (Path(__file__).resolve().parents[2] / "src/database/connector.py").read_text(encoding="utf-8")
    assert src.index('_apply_sql_file(224,') < src.index(
        '_apply_sql_file(225, "225_reprice_superseded_history.sql", "V225 reprice superseded history")')
