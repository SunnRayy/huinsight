"""B43: P2 step 2.4.10a reprices superseded snapshots that carry a later close (V225's repair, every sync).

Temp-file DuckDB with the project schema and migrations; synthetic assets and figures only.
"""
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from src.database.connector import DatabaseConnector
from src.services import attribution
from src.services.money.fx import RunRate, RunRates
from src.sync.dsa_sync import _update_from_dsa
from src.sync.phases.superseded_reprice import (
    PRICE_SOURCE,
    plan_superseded_reprice,
    reprice_superseded_rows,
)
from src.validation.data_integrity_gate import _check_superseded_rows_not_repriced


@pytest.fixture
def db(tmp_path):
    with DatabaseConnector(str(tmp_path / "reprice.duckdb")) as conn:
        conn.execute(Path("src/database/schema.sql").read_text())
        conn.run_migrations()
        yield conn


def _row(db, day, asset, source, qty, price, price_day=None, *, currency="USD", rate=7.0, shadow=False):
    native = round(qty * price, 2)
    fx = 1 if currency == "CNY" else rate
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, quantity, cost_price_unit, market_price_unit, "
        "market_value, currency, source_system, is_shadow, price_updated_at, price_source, "
        "market_value_native, fx_rate, fx_date) VALUES (?, ?, ?, 3, ?, ?, ?, ?, ?, ?, 'file', ?, ?, ?)",
        [day, asset, qty, price, round(native * fx, 2), currency, source, shadow, price_day, native, fx,
         None if currency == "CNY" else price_day])


def _close(db, code, day, close):
    db.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES (?, ?, ?, 'synthetic')",
               [code, day, close])


def _rate(db, day, rate, pair="USDCNY"):
    db.execute("INSERT INTO fx_daily VALUES (?, ?, ?, 'synthetic')", [day, pair, rate])


def _get(db, day, asset, source):
    return db.execute(
        "SELECT market_price_unit, market_value_native, market_value, fx_rate, fx_date, "
        "CAST(price_updated_at AS DATE), price_source, quantity, is_shadow, cost_price_unit "
        "FROM holdings WHERE snapshot_date = ? AND asset_id = ? AND source_system = ?",
        [day, asset, source]).fetchone()


def _all(db):
    return db.execute("SELECT * EXCLUDE (updated_at) FROM holdings ORDER BY id").fetchall()


def _hint(db):
    row = db.execute("SELECT value FROM sync_state WHERE key = ?", [attribution.RECOMPUTE_FROM_KEY]).fetchone()
    return row[0] if row else None


def _refresh_then_earlier_reader_row(db):
    """The 12-03/12-04 path: the refresh prices the newest row with a later close, then a reader
    snapshot dated before that close lands."""
    _row(db, "2026-11-20", "US_STK_SYNA", "Schwab_CSV", 10, 50)
    _close(db, "SYNA", "2026-11-20", 50)
    _close(db, "SYNA", "2026-11-27", 55)
    _close(db, "SYNA", "2026-12-02", 60)
    _rate(db, "2026-11-19", 7.1)
    _rate(db, "2026-12-02", 7.2)
    rates = RunRates({"USDCNY": RunRate("USDCNY", 7.2, date(2026, 12, 2), "synthetic", "today")})
    assert _update_from_dsa(db, rates) == 1
    assert _get(db, "2026-11-20", "US_STK_SYNA", "Schwab_CSV")[5] == date(2026, 12, 2)
    _row(db, "2026-11-27", "US_STK_SYNA", "Schwab_CSV", 12, 55)        # the later sync's reader row


def test_row_superseded_after_a_refresh_takes_its_own_day_close_and_rate(db):
    _refresh_then_earlier_reader_row(db)
    newest_before = _get(db, "2026-11-27", "US_STK_SYNA", "Schwab_CSV")

    repriced, left, notes = reprice_superseded_rows(db)

    assert (repriced, left, notes) == (1, 0, [])
    # close of 11-20, rate of 11-19 (newest on or before the snapshot, within 5 days)
    assert _get(db, "2026-11-20", "US_STK_SYNA", "Schwab_CSV") == (
        Decimal("50"), Decimal("500.00"), Decimal("3550.00"), Decimal("7.1"), date(2026, 11, 19),
        date(2026, 11, 20), PRICE_SOURCE, Decimal("10"), False, Decimal("3"))
    assert _get(db, "2026-11-27", "US_STK_SYNA", "Schwab_CSV") == newest_before
    assert _check_superseded_rows_not_repriced(db).passed


def test_cny_fund_row_uses_close_within_window_and_keeps_rate(db):
    _row(db, "2026-03-31", "CN_FUND_SYN1", "CN_Fund_Excel", 100, 2.5, "2026-07-03", currency="CNY",
         shadow=True)
    _row(db, "2026-06-30", "CN_FUND_SYN1", "CN_Fund_Excel", 100, 2.5, "2026-07-03", currency="CNY")
    _close(db, "SYN1", "2026-03-27", 2.0)
    _close(db, "SYN1", "2026-07-03", 2.5)

    assert reprice_superseded_rows(db)[:2] == (1, 0)
    assert _get(db, "2026-03-31", "CN_FUND_SYN1", "CN_Fund_Excel")[:8] == (
        Decimal("2"), Decimal("200.00"), Decimal("200.00"), Decimal("1"), None, date(2026, 3, 27),
        PRICE_SOURCE, Decimal("100"))
    assert _get(db, "2026-06-30", "CN_FUND_SYN1", "CN_Fund_Excel")[6] == "file"      # newest untouched


def test_rows_left_legacy_healthy_untouched_and_second_run_is_a_no_op(db):
    # no close within 7 days of the older snapshot
    _row(db, "2026-03-02", "US_STK_SYNB", "Broker_IBKR", 5, 30, "2026-07-03")
    _row(db, "2026-06-01", "US_STK_SYNB", "Broker_IBKR", 5, 30, "2026-07-03")
    _close(db, "SYNB", "2026-02-20", 25)
    _close(db, "SYNB", "2026-07-03", 30)
    # legacy PIS rows with the same signature
    _row(db, "2026-03-02", "US_STK_SYNC", "PIS", 4, 40, "2026-07-03", shadow=True)
    _row(db, "2026-05-04", "US_STK_SYNC", "PIS", 4, 40, "2026-07-03", shadow=True)
    _close(db, "SYNC", "2026-03-02", 35)
    # healthy superseded row: priced on its own snapshot
    _row(db, "2026-03-31", "CN_FUND_SYN2", "CN_Fund_Excel", 40, 1.5, "2026-03-31", currency="CNY",
         shadow=True)
    _row(db, "2026-06-30", "CN_FUND_SYN2", "CN_Fund_Excel", 40, 1.8, "2026-06-30", currency="CNY")
    _close(db, "SYN2", "2026-03-31", 1.4)
    # one repriceable row so the transaction writes
    _row(db, "2026-04-01", "US_STK_SYND", "Schwab_CSV", 2, 9, "2026-06-05", shadow=True)
    _row(db, "2026-06-01", "US_STK_SYND", "Schwab_CSV", 2, 9, "2026-06-05")
    _close(db, "SYND", "2026-04-01", 8)
    _rate(db, "2026-04-01", 7.0)
    before = {r[0]: r for r in _all(db)}

    repriced, left, notes = reprice_superseded_rows(db)

    assert (repriced, left) == (1, 1)
    assert notes == ["US_STK_SYNB Broker_IBKR 2026-03-02: no_close"]
    after = {r[0]: r for r in _all(db)}
    changed = [hid for hid in before if before[hid] != after[hid]]
    assert len(changed) == 1
    assert _get(db, "2026-04-01", "US_STK_SYND", "Schwab_CSV")[6] == PRICE_SOURCE
    cols = [d[0] for d in db.execute("SELECT * EXCLUDE (updated_at) FROM holdings LIMIT 0").description]
    for name in ("quantity", "is_shadow", "snapshot_date", "cost_price_unit", "asset_id", "source_system"):
        i = cols.index(name)
        assert all(before[h][i] == after[h][i] for h in before), name

    assert reprice_superseded_rows(db) == (0, 1, notes)            # second run changes nothing
    assert {r[0]: r for r in _all(db)} == after
    assert [r.reason for r in plan_superseded_reprice(db)] == ["no_close"]


def test_hint_from_earliest_repriced_month_and_an_earlier_pending_hint_wins(db):
    _row(db, "2026-04-14", "US_STK_SYND", "Schwab_CSV", 2, 9, "2026-08-05", shadow=True)
    _row(db, "2026-06-15", "US_STK_SYND", "Schwab_CSV", 2, 9, "2026-08-05", shadow=True)
    _row(db, "2026-08-03", "US_STK_SYND", "Schwab_CSV", 2, 9, "2026-08-05")
    for day, close in (("2026-04-14", 7), ("2026-06-15", 8), ("2026-08-05", 9)):
        _close(db, "SYND", day, close)
    _rate(db, "2026-04-14", 7.0)
    _rate(db, "2026-06-15", 7.1)

    assert reprice_superseded_rows(db)[0] == 2
    assert '"from": "2026-04-01"' in _hint(db)
    assert '"by": "superseded_reprice"' in _hint(db)
    assert attribution._recompute_from_hint(db) == date(2026, 4, 1)

    # an earlier pending hint is kept
    db.execute("UPDATE sync_state SET value = '{\"from\": \"2026-02-01\"}' WHERE key = ?",
               [attribution.RECOMPUTE_FROM_KEY])
    _row(db, "2026-09-01", "US_STK_SYNE", "Schwab_CSV", 1, 5, "2026-09-20", shadow=True)
    _row(db, "2026-09-15", "US_STK_SYNE", "Schwab_CSV", 1, 5, "2026-09-20")
    _close(db, "SYNE", "2026-09-01", 4)
    _rate(db, "2026-09-01", 7.2)
    assert reprice_superseded_rows(db)[0] == 1
    assert '"from": "2026-02-01"' in _hint(db)


def test_no_repair_no_hint(db):
    _row(db, "2026-03-31", "CN_FUND_SYN2", "CN_Fund_Excel", 40, 1.5, "2026-03-31", currency="CNY",
         shadow=True)
    _row(db, "2026-06-30", "CN_FUND_SYN2", "CN_Fund_Excel", 40, 1.8, "2026-06-30", currency="CNY")
    assert reprice_superseded_rows(db) == (0, 0, [])
    assert _hint(db) is None


def test_phase2_reprices_before_the_rsu_restatement(db, monkeypatch):
    from src.sync import orchestrator
    from src.sync.orchestrator import SyncResult
    from src.sync.phases import rsu_restate

    _refresh_then_earlier_reader_row(db)
    db.execute("DELETE FROM holdings WHERE snapshot_date = '2026-11-27'")    # the reader writes it below

    def readers(conn, _config, _result):
        _row(conn, "2026-11-27", "US_STK_SYNA", "Schwab_CSV", 12, 55)
        return 1, 0

    seen = []

    def restate(conn):
        seen.append(_get(conn, "2026-11-20", "US_STK_SYNA", "Schwab_CSV")[6])
        return [], None, []

    monkeypatch.setattr(orchestrator, "_dispatch_phase2_readers", readers)
    monkeypatch.setattr(orchestrator, "sync_approved_import_adapters", lambda *_a: {})
    monkeypatch.setattr(orchestrator, "_auto_register_new_assets", lambda *_a: 0)
    monkeypatch.setattr(rsu_restate, "restate_rsu_holdings", restate)
    result = SyncResult(success=True)

    orchestrator._run_phase2_ingest(db, {"source_registry": {}}, True, result)

    assert seen == [PRICE_SOURCE]                     # the restatement saw the repaired price
    assert any("Superseded snapshots repriced" in m and "1 rows (0 left" in m for m in result.info_messages)
    assert not any("reprice" in w for w in result.warnings)


def test_phase2_step_failure_is_a_warning(db, monkeypatch):
    from src.sync import orchestrator
    from src.sync.orchestrator import SyncResult
    from src.sync.phases import superseded_reprice

    def boom(_conn):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(orchestrator, "_dispatch_phase2_readers", lambda *_a: (0, 0))
    monkeypatch.setattr(orchestrator, "sync_approved_import_adapters", lambda *_a: {})
    monkeypatch.setattr(orchestrator, "_auto_register_new_assets", lambda *_a: 0)
    monkeypatch.setattr(superseded_reprice, "reprice_superseded_rows", boom)
    result = SyncResult(success=True)

    orchestrator._run_phase2_ingest(db, {"source_registry": {}}, True, result)

    assert any("Superseded snapshot reprice error" in w for w in result.warnings)
    assert not any("Superseded snapshots repriced" in m for m in result.info_messages)
