"""SQL of the D1 tables (valuation-d1-engine.md F6): bulk writes, one transaction, values by date."""
import time
from datetime import date, datetime, timedelta

import pytest

from src.database.connector import DatabaseConnector
from src.services.valuation import d1_store as store
from src.services.valuation.d1_engine import SeriesPoint

NOW = datetime(2026, 12, 23, 1, 0, 0)
DAY = date(2026, 6, 1)


@pytest.fixture
def db(tmp_path):
    with DatabaseConnector(str(tmp_path / "store.duckdb")) as conn:
        conn.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY, label VARCHAR NOT NULL)")
        conn.execute("CREATE TABLE market_daily (code VARCHAR, date DATE, close DECIMAL(20,4))")
        conn._apply_sql_file(231, "231_valuation_d1.sql", "V231")
        yield conn


def points(count, start=DAY, pe=10.0):
    return [SeriesPoint(start + timedelta(days=i), round(pe + (i % 700) / 100, 2)) for i in range(count)]


def test_first_load_of_14000_rows_takes_under_a_second(db):
    series = points(2000, date(2015, 12, 23))
    started = time.perf_counter()
    with store.transaction(db):
        for n in range(7):
            store.write_series(db, f"syn_{n}", series, [], NOW)
    elapsed = time.perf_counter() - started
    assert db.execute("SELECT COUNT(*) FROM valuation_d1_history").fetchone()[0] == 14_000
    assert store.load_series(db, "syn_3") == {p.day: p.pe for p in series}     # exact at 2 decimals
    assert elapsed < 1.0


def test_upsert_and_removal_on_one_series_in_one_transaction(db):
    store.write_series(db, "syn", points(10), [], NOW)
    later = NOW + timedelta(days=1)
    changed = [SeriesPoint(DAY, 99.99), SeriesPoint(DAY + timedelta(days=10), 12.0)]
    with store.transaction(db):
        store.write_series(db, "syn", changed, [DAY + timedelta(days=4), DAY + timedelta(days=5)], later)
    rows = store.load_series(db, "syn")
    assert len(rows) == 9
    assert (rows[DAY], rows[DAY + timedelta(days=10)]) == (99.99, 12.0)
    assert DAY + timedelta(days=4) not in rows
    stamps = dict(db.execute("SELECT observed_date, fetched_at FROM valuation_d1_history").fetchall())
    assert (stamps[DAY], stamps[DAY + timedelta(days=1)]) == (later, NOW)      # untouched rows keep their stamp


def test_a_failed_transaction_leaves_everything_as_it_was(db):
    store.write_series(db, "syn", points(3), [], NOW)
    before = store.load_series(db, "syn")
    with pytest.raises(RuntimeError):
        with store.transaction(db):
            store.write_series(db, "syn", [SeriesPoint(DAY, 50.0)], [DAY + timedelta(days=1)], NOW)
            raise RuntimeError("synthetic")
    assert store.load_series(db, "syn") == before


def test_a_failed_attempt_keeps_the_last_good_value(db):
    store.write_snapshot(db, "csi_000300", {"pe_ttm": 13.5, "percentile": 49.03, "fetched_at": NOW,
                                            "near_decision_lines_json": "[50]"},
                         status="ok", error_code=None, attempted_at=NOW)
    later = NOW + timedelta(hours=1)
    store.write_snapshot(db, "csi_000300", {}, status="failed", error_code="timeout", attempted_at=later)
    row = store.load_snapshots(db)["csi_000300"]
    assert (float(row["pe_ttm"]), float(row["percentile"]), row["fetched_at"]) == (13.5, 49.03, NOW)
    assert (row["status"], row["error_code"], row["attempted_at"]) == ("failed", "timeout", later)
    assert (row["near_decision_lines"], row["calendar"]) == ([50], None)
    with pytest.raises(ValueError):
        store.write_snapshot(db, "csi_000300", {"typo": 1}, status="ok", error_code=None, attempted_at=NOW)


def _override(db, as_of, percentile, now=NOW):
    store.write_override(db, "hsi_official", as_of,
                         {"pe_ttm": 12.0, "percentile": percentile, "source_label": "Synthetic", "notes": None}, now)


def test_overrides_are_kept_by_date(db):
    november, december = date(2026, 11, 28), date(2026, 12, 20)
    _override(db, november, 55.0)
    _override(db, december, 61.0)
    _override(db, december, 62.0, NOW + timedelta(minutes=5))                  # same date: replaced
    assert db.execute("SELECT COUNT(*) FROM valuation_d1_manual_overrides").fetchone()[0] == 2
    latest = store.latest_override(db, "hsi_official", date(2026, 12, 23))
    assert (latest["as_of_date"], float(latest["percentile"])) == (december, 62.0)
    assert (latest["created_at"], latest["updated_at"]) == (NOW, NOW + timedelta(minutes=5))
    assert store.latest_override(db, "hsi_official", date(2026, 11, 30))["as_of_date"] == november
    assert store.latest_override(db, "hsi_official", date(2026, 11, 1)) is None
    assert store.latest_override(db, "hsi_danjuan", december) is None


def test_clearing_the_latest_or_all_overrides(db):
    for day in (1, 10, 20):
        _override(db, date(2026, 12, day), 50.0)
    assert store.clear_overrides(db, "hsi_official", latest_only=True) == (1, 2)
    assert store.latest_override(db, "hsi_official", date(2026, 12, 23))["as_of_date"] == date(2026, 12, 10)
    assert store.clear_overrides(db, "hsi_official", latest_only=False) == (2, 0)
    assert store.clear_overrides(db, "hsi_official", latest_only=True) == (0, 0)


def test_anchor_settings_and_observations_do_not_overwrite_each_other(db):
    store.write_anchor_settings(db, "ACME", "pb_ratio", {"invalidation_threshold": 2.10, "notes": "a"}, NOW)
    store.write_anchor_observation(db, "ACME", "pb_ratio", {"auto_price": 320.0, "auto_currency": "USD"},
                                   status="ok", error_code=None, attempted_at=NOW)
    store.write_anchor_settings(db, "ACME", "pb_ratio", {"recovery_threshold": 1.30}, NOW)
    row = store.load_anchors(db, "ACME", "pb_ratio")[0]
    assert (row["invalidation_threshold"], float(row["recovery_threshold"]), row["notes"]) == (None, 1.30, None)
    assert (float(row["auto_price"]), row["auto_status"]) == (320.0, "ok")
    store.write_anchor_observation(db, "GONE", "pb_ratio", {"auto_price": 1.0}, status="ok", error_code=None,
                                   attempted_at=NOW)
    assert [r["ticker"] for r in store.load_anchors(db)] == ["ACME"]           # a deleted anchor stays deleted
    assert store.delete_anchor(db, "ACME", "pb_ratio") is True
    assert store.delete_anchor(db, "ACME", "pb_ratio") is False


def test_latest_close_is_per_ticker(db):
    db.execute("INSERT INTO market_daily VALUES ('ACME', '2026-12-18', 318), ('ACME', '2026-12-19', NULL), "
               "('OTHER', '2026-12-22', 5)")
    day, close = store.latest_close(db, "ACME")
    assert (day, float(close)) == (date(2026, 12, 18), 318.0)
    assert store.latest_close(db, "NONE") is None
