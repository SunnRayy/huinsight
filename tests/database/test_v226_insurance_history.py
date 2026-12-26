"""V226 restates superseded insurance values from the Financial Summary (BACKLOG B45). Temp DB, synthetic rows.

Policy A has a Financial Summary column (its later workbook name is longer); policy B has none, so it is
worth 0. The migration takes its rows by id, source and date, so any other database must stay untouched.
"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.attribution import RECOMPUTE_FROM_KEY, _latest_snapshot_by_asset, _recompute_from_hint

SQL = Path(__file__).resolve().parents[2] / "src/database/migrations/226_restate_insurance_history.sql"
ARCHIVE = "migration_v226_insurance_history"
FS = "投资资产_长期保险_安泰人生"
A, A_LONG, B = "INS_安泰人生", "INS_安泰人生20(主险+附加)", "INS_PolicyB"
OLD, NEW = Decimal("1000.00"), Decimal("1300.00")
MARK = "b45_restated_value"

# id -> (snapshot_date, asset, source, quantity, cost, unit price, value, shadow)
ROWS = {
    2296: ("2025-12-31", A, "PIS_Historical", 2, 0, 250, 500, True),
    2297: ("2025-12-31", B, "PIS_Historical", 4, 0, 10, 40, True),
    2345: ("2026-01-31", A, "PIS_Historical", 1, 500, 250, 500, True),
    6698: ("2026-02-28", A, "Insurance_Excel", 1, 9000, None, 9000, True),
    6700: ("2026-02-28", B, "Insurance_Excel", 1, 700, None, 700, True),
    8382: ("2026-03-09", A, "Insurance_Excel", 1, 1000, None, 1000, True),  # right already, not listed
    8384: ("2026-03-09", B, "Insurance_Excel", 1, 700, None, 700, True),
    111085: ("2026-06-06", A_LONG, "Insurance_Excel", 1, 2500, None, 2500, True),
    111086: ("2026-06-06", B, "Insurance_Excel", 1, 0, None, 0, True),
    140379: ("2026-12-01", A_LONG, "Insurance_Excel", 1, 1300, None, 1300, False),
    140380: ("2026-12-01", B, "Insurance_Excel", 1, 0, None, 0, False),
    900: ("2026-06-06", "US_STK_SYN", "Schwab_CSV", 1, 5, 5, 5, False),
}
CORRECTED = {2296, 2297, 2345, 6698, 6700, 8384, 111085}
MONTHS = {m: OLD for m in ("2025-12-01", "2026-01-01", "2026-02-01", "2026-03-01", "2026-05-01", "2026-06-01")}
MONTHS["2026-11-01"] = NEW


def _db(tmp_path, *, rows=ROWS, months=MONTHS, hint=None, fs_key=FS) -> DatabaseConnector:
    conn = DatabaseConnector(str(tmp_path / "v226.duckdb"))
    initialize_schema(conn)
    for hid, (day, asset, source, qty, cost, price, value, shadow) in rows.items():
        conn.execute(
            """INSERT INTO holdings (id, snapshot_date, asset_id, asset_name, quantity, cost_price_unit,
                   market_price_unit, market_value, market_value_native, fx_rate, currency, source_system, is_shadow)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'CNY', ?, ?)""",
            [hid, day, asset, asset[4:], qty, cost, price, value, value, source, shadow])
    for month, value in months.items():
        payload = {"日期": month, fs_key: None if value is None else str(value)}
        conn.execute("INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload, source_system) "
                     "VALUES (?, ?, ?, 'Financial_Summary_Excel')", [month, month, json.dumps(payload)])
    if hint is not None:
        conn.execute("CREATE TABLE IF NOT EXISTS sync_state (key VARCHAR PRIMARY KEY, value TEXT, "
                     "updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("INSERT INTO sync_state (key, value) VALUES (?, ?)", [RECOMPUTE_FROM_KEY, hint])
    conn.run_migrations()
    assert conn._migration_failures == []
    assert conn.execute("SELECT 1 FROM schema_version WHERE version = 226").fetchone()
    return conn


def _statements():
    body = "\n".join(line for line in SQL.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith("--"))
    return [part.strip() for part in body.split(";") if part.strip()]


def _holdings(conn, where="TRUE"):
    return conn.execute(
        "SELECT id, snapshot_date, asset_id, quantity, cost_price_unit, market_price_unit, market_value, "
        f"market_value_native, is_shadow, price_source, updated_at FROM holdings WHERE {where} ORDER BY id").fetchall()


def _values(conn):
    return dict(conn.execute("SELECT id, market_value FROM holdings WHERE price_source = ? "
                             "AND snapshot_date <> '2026-11-30'", [MARK]).fetchall())


def _added(conn):
    return conn.execute("SELECT asset_id, market_value, market_value_native, cost_price_unit, is_shadow, "
                        "price_updated_at FROM holdings WHERE snapshot_date = '2026-11-30' ORDER BY 1").fetchall()


def _hint(conn):
    row = conn.execute("SELECT value FROM sync_state WHERE key = ?", [RECOMPUTE_FROM_KEY]).fetchone()
    return row[0] if row else None


def test_rows_take_the_months_recorded_value_or_zero(tmp_path):
    conn = _db(tmp_path)
    assert _values(conn) == {2296: OLD, 2345: OLD, 6698: OLD, 111085: OLD,
                             2297: Decimal(0), 6700: Decimal(0), 8384: Decimal(0)}
    price, cost, native = conn.execute(
        "SELECT market_price_unit, cost_price_unit, market_value_native FROM holdings WHERE id = 2296").fetchone()
    assert (price, cost, native) == (500, 0, OLD)  # 2 units; a cost that was 0 stays 0
    assert conn.execute("SELECT cost_price_unit, market_price_unit FROM holdings WHERE id = 6698").fetchone() == (OLD, None)
    assert conn.execute("SELECT MAX(market_value) FROM holdings WHERE id = 8382").fetchone() == (OLD,)
    assert _recompute_from_hint(conn) == date(2026, 1, 1)


def test_november_holds_the_full_list_at_the_november_value(tmp_path):
    conn = _db(tmp_path)
    assert _added(conn) == [(B, Decimal(0), Decimal(0), Decimal(0), True, None), (A_LONG, NEW, NEW, NEW, True, None)]
    closes = {day: sum(v["market_value"] for a, v in _latest_snapshot_by_asset(conn, day).items()
                       if a.startswith("INS_"))
              for day in (date(2025, 12, 31), date(2026, 1, 31), date(2026, 2, 28), date(2026, 4, 30),
                          date(2026, 10, 31), date(2026, 11, 30), date(2026, 12, 31))}
    assert list(closes.values()) == [1000, 1000, 1000, 1000, 1000, 1300, 1300]


def test_active_rows_are_untouched(tmp_path):
    conn = _db(tmp_path)
    active = conn.execute("SELECT id, market_value, price_source FROM holdings WHERE NOT is_shadow ORDER BY id").fetchall()
    assert active == [(900, 5, None), (140379, NEW, None), (140380, 0, None)]


@pytest.mark.parametrize("shift", ["id", "active", "source"])
def test_another_database_is_untouched(tmp_path, shift):
    rows = {}
    for hid, row in ROWS.items():
        row = list(row)
        if shift == "active":
            row[7] = True if row[0] == "2026-12-01" else False
        if shift == "source":
            row[2] = "Other_Reader" if row[2] != "PIS_Historical" else "PIS"
        rows[hid + 1_000_000 if shift == "id" else hid] = tuple(row)
    conn = _db(tmp_path, rows=rows)
    assert conn.execute(f"SELECT COUNT(*) FROM {ARCHIVE}").fetchone() == (0,)
    assert len(_holdings(conn)) == len(ROWS)
    assert _values(conn) == {} and _added(conn) == [] and _hint(conn) is None


@pytest.mark.parametrize("case", ["no_rows_at_all", "other_column", "null_month", "missing_month"])
def test_a_month_without_a_recorded_value_is_left_alone(tmp_path, case):
    months = dict(MONTHS)
    if case == "no_rows_at_all":
        months = {}
    elif case == "null_month":
        months["2026-02-01"] = None
    elif case == "missing_month":
        months = {m: v for m, v in months.items() if m != "2026-02-01"}
    conn = _db(tmp_path, months=months, fs_key="投资资产_其他" if case == "other_column" else FS)
    left = CORRECTED if case in ("no_rows_at_all", "other_column") else {6698, 6700}
    assert set(_values(conn)) == CORRECTED - left
    assert {r[0] for r in conn.execute(
        f"SELECT id FROM {ARCHIVE} WHERE action = 'not_corrected'").fetchall()} == left
    assert conn.execute("SELECT market_value FROM holdings WHERE id = 6698").fetchone() == (9000,)
    if left == CORRECTED:
        assert _added(conn) == [] and _hint(conn) is None


@pytest.mark.parametrize("case", ["null", "missing"])
def test_no_november_rows_without_the_november_value(tmp_path, case):
    months = {**MONTHS, "2026-11-01": None} if case == "null" else {
        m: v for m, v in MONTHS.items() if m != "2026-11-01"}
    conn = _db(tmp_path, months=months)
    assert set(_values(conn)) == CORRECTED and _added(conn) == []


def test_november_is_skipped_when_it_already_has_rows_and_ignores_a_newer_upload(tmp_path):
    have = {**ROWS, 130000: ("2026-11-30", A_LONG, "Insurance_Excel", 1, 1300, None, 1300, True)}
    conn = _db(tmp_path, rows=have)
    assert [r[0] for r in _added(conn)] == [A_LONG] and set(_values(conn)) == CORRECTED
    conn.close()
    (tmp_path / "later").mkdir()
    newer = {**ROWS, 150000: ("2026-12-16", "INS_PolicyC", "Insurance_Excel", 1, 60, None, 60, False)}
    conn = _db(tmp_path / "later", rows=newer)
    assert [r[0] for r in _added(conn)] == [B, A_LONG]


@pytest.mark.parametrize("hint, expected", [
    ('{"from": "2025-11-01", "by": "x"}', "2025-11-01"), ('{"from": "2026-05-01", "by": "x"}', "2026-01-01"),
    ("not json", "2026-01-01")])
def test_an_earlier_hint_wins(tmp_path, hint, expected):
    conn = _db(tmp_path, hint=hint)
    assert json.loads(_hint(conn))["from"] == expected


def test_rerun_changes_nothing_even_after_the_hint_was_used(tmp_path):
    conn = _db(tmp_path)
    conn.execute("UPDATE sync_state SET value = NULL WHERE key = ?", [RECOMPUTE_FROM_KEY])
    before = _holdings(conn)
    for stmt in _statements():
        conn.execute(stmt)
    assert _holdings(conn) == before and _hint(conn) is None


@pytest.mark.parametrize("done", range(1, 6))
def test_a_run_that_stopped_part_way_is_finished_by_the_next(tmp_path, done):
    whole = _db(tmp_path)
    expected = [(r[1], r[2], *r[4:10]) for r in _holdings(whole)]
    (tmp_path / "part").mkdir()
    conn = DatabaseConnector(str(tmp_path / "part" / "v226.duckdb"))
    original = DatabaseConnector._apply_sql_file

    def partial(self, version, filename, label):
        if version != 226:
            return original(self, version, filename, label)
        for stmt in _statements()[:done]:
            self.execute(stmt)

    conn.close()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(DatabaseConnector, "_apply_sql_file", partial)
        with pytest.raises(AssertionError, match=""):
            _db(tmp_path / "part")  # version 226 is not recorded
    conn = DatabaseConnector(str(tmp_path / "part" / "v226.duckdb"))
    conn.run_migrations()
    assert [(r[1], r[2], *r[4:10]) for r in _holdings(conn)] == expected
    assert _recompute_from_hint(conn) == date(2026, 1, 1)


def test_the_archive_restores_every_row(tmp_path):
    conn = _db(tmp_path)
    conn.execute(
        f"""UPDATE holdings SET market_value = a.old_market_value, market_value_native = a.old_market_value_native,
               cost_price_unit = a.old_cost_price_unit, market_price_unit = a.old_market_price_unit,
               price_source = a.old_price_source, updated_at = a.old_updated_at
            FROM {ARCHIVE} a WHERE holdings.id = a.id AND a.action = 'corrected'""")
    for hid, (_, _, _, qty, cost, price, value, shadow) in ROWS.items():
        assert conn.execute("SELECT quantity, cost_price_unit, market_price_unit, market_value, market_value_native, "
                            "is_shadow, price_source FROM holdings WHERE id = ?", [hid]).fetchone() == (
            qty, cost, price, value, value, shadow, None)
    extra = conn.execute(
        f"""SELECT COUNT(*), COUNT(a.asset_id) FROM holdings h LEFT JOIN {ARCHIVE} a
              ON a.action = 'added' AND a.snapshot_date = h.snapshot_date AND a.asset_id = h.asset_id
             AND a.source_system = h.source_system AND h.price_source = '{MARK}'
            WHERE h.snapshot_date = '2026-11-30'""").fetchone()
    assert extra == (2, 2)  # the archive names exactly the rows to remove


def test_empty_database(tmp_path):
    conn = _db(tmp_path, rows={}, months={})
    assert conn.execute(f"SELECT COUNT(*) FROM {ARCHIVE}").fetchone() == (0,)
    assert _hint(conn) is None
