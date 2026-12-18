"""B33 (option a): RSU_Excel holdings history is restated from the current ledger.

Temp-file DuckDB with the project schema and migrations; synthetic assets and figures only.
"""
from datetime import date
from pathlib import Path

import pytest

from src.database.connector import DatabaseConnector
from src.services import attribution
from src.sync.phases.rsu_restate import plan_restatement, restate_rsu_holdings

RSU = "RSU_Excel"


@pytest.fixture
def db(tmp_path):
    with DatabaseConnector(str(tmp_path / "restate.duckdb")) as conn:
        conn.execute(Path("src/database/schema.sql").read_text())
        conn.run_migrations()
        yield conn


def _tx(db, day, asset, ttype, qty, source=RSU):
    db.execute("INSERT INTO transactions (transaction_date, asset_id, transaction_type, quantity, "
               "currency, source_system) VALUES (?, ?, ?, ?, 'USD', ?)", [day, asset, ttype, qty, source])


def _row(db, day, asset, qty, price=100.0, fx=7.0, shadow=True, source=RSU):
    native = None if price is None else round(qty * price, 2)
    value = None if native is None or fx is None else round(native * fx, 2)
    if qty == 0:
        native, value = 0.0, 0.0
    db.execute("INSERT INTO holdings (snapshot_date, asset_id, quantity, market_price_unit, market_value, "
               "market_value_native, fx_rate, currency, source_system, is_shadow) "
               "VALUES (?, ?, ?, ?, ?, ?, ?, 'USD', ?, ?)",
               [day, asset, qty, price, value, native, fx, source, shadow])


def _get(db, day, asset, source=RSU):
    r = db.execute("SELECT quantity, market_value_native, market_value, market_price_unit, fx_rate, "
                   "is_shadow FROM holdings WHERE snapshot_date = ? AND asset_id = ? AND source_system = ?",
                   [day, asset, source]).fetchone()
    return tuple(None if v is None else (v if isinstance(v, bool) else float(v)) for v in r)


def _hint(db):
    row = db.execute("SELECT value FROM sync_state WHERE key = ?", [attribution.RECOMPUTE_FROM_KEY]).fetchone()
    return row[0] if row else None


def test_late_sell_restates_rows_between_trade_and_entry(db):
    _tx(db, "2026-03-16", "RSU_X", "vest", 100)
    _tx(db, "2026-06-12", "RSU_X", "sell", -26)      # entered late: rows 06-26..07-25 kept 100
    for d in ("2026-06-01", "2026-06-26", "2026-07-25"):
        _row(db, d, "RSU_X", 100)
    _row(db, "2026-08-01", "RSU_X", 74, shadow=False)   # written from the complete ledger

    changed, first, notes = restate_rsu_holdings(db)

    assert [(r.snapshot_date, r.old_quantity, r.new_quantity) for r in changed] == [
        (date(2026, 6, 26), 100, 74), (date(2026, 7, 25), 100, 74)]
    assert _get(db, "2026-06-01", "RSU_X")[0] == 100            # before the trade: untouched
    assert _get(db, "2026-06-26", "RSU_X")[:3] == (74, 7400.0, 51800.0)
    assert _get(db, "2026-08-01", "RSU_X")[0] == 74
    assert first == date(2026, 6, 1)
    assert notes == []


def test_late_vest_restates_and_keeps_price_and_rate(db):
    _tx(db, "2026-06-25", "RSU_G", "vest", 12.0)
    _tx(db, "2026-06-25", "RSU_G", "sell", -5.0)
    _tx(db, "2026-09-25", "RSU_G", "vest", 6.0)   # entered after the 09-29 and 10-08 syncs
    _tx(db, "2026-09-25", "RSU_G", "sell", -2.5)
    _row(db, "2026-09-29", "RSU_G", 7.0, price=300.0, fx=7.0)
    _row(db, "2026-10-08", "RSU_G", 7.0, price=310.0, fx=7.1)
    _row(db, "2026-10-19", "RSU_G", 10.5, price=305.0, fx=7.05, shadow=False)

    changed, first, _ = restate_rsu_holdings(db)

    assert len(changed) == 2 and first == date(2026, 9, 1)
    q, native, value, price, fx, _s = _get(db, "2026-09-29", "RSU_G")
    assert q == pytest.approx(10.5)
    assert (price, fx) == (300.0, 7.0)
    assert native == round(10.5 * 300.0, 2)
    assert value == round(native * 7.0, 2)


def test_sign_error_row_is_fixed_by_the_corrected_ledger(db):
    _tx(db, "2026-10-25", "RSU_G", "vest", 20.0)
    _tx(db, "2026-10-25", "RSU_G", "sell", -3.0)   # the row below was written while it read +3.0
    _row(db, "2026-11-06", "RSU_G", 23.0)
    _row(db, "2026-11-08", "RSU_G", 17.0, shadow=False)

    changed, first, _ = restate_rsu_holdings(db)

    assert [(r.old_quantity, r.new_quantity) for r in changed] == [(23.0, 17.0)]
    assert _get(db, "2026-11-06", "RSU_G")[0] == pytest.approx(17.0)
    assert first == date(2026, 11, 1)


def test_unknown_price_or_rate_keeps_the_value_it_cannot_compute(db):
    _tx(db, "2026-05-01", "RSU_X", "vest", 10)
    _tx(db, "2026-05-02", "RSU_X", "sell", -4)
    _row(db, "2026-05-03", "RSU_X", 10, price=None)
    db.execute("UPDATE holdings SET market_value = 7000, market_value_native = 1000 WHERE snapshot_date = '2026-05-03'")
    _row(db, "2026-05-04", "RSU_X", 10, fx=None)
    db.execute("UPDATE holdings SET market_value = 7000 WHERE snapshot_date = '2026-05-04'")
    _row(db, "2026-05-05", "RSU_X", 6, shadow=False)

    changed, _, notes = restate_rsu_holdings(db)

    assert len(changed) == 2
    assert _get(db, "2026-05-03", "RSU_X")[:3] == (6, 1000.0, 7000.0)     # quantity only
    assert _get(db, "2026-05-04", "RSU_X")[:3] == (6, 600.0, 7000.0)      # native, CNY kept
    assert any("no unit price" in n for n in notes) and any("no fx_rate" in n for n in notes)


def test_liquidation_zero_both_ways(db):
    _tx(db, "2026-01-05", "RSU_A", "vest", 50)
    _tx(db, "2026-09-21", "RSU_A", "sell", -50)       # entered late: the 10-01 row kept 50
    _row(db, "2026-10-01", "RSU_A", 50)
    _row(db, "2026-10-19", "RSU_A", 0, shadow=False)  # liquidation zero, right
    _tx(db, "2026-01-05", "RSU_B", "vest", 8)
    _tx(db, "2026-02-01", "RSU_B", "sell", -8)
    _tx(db, "2026-03-01", "RSU_B", "vest", 5)         # a re-vest the zero row predates the entry of
    _row(db, "2026-03-02", "RSU_B", 0)
    db.execute("UPDATE holdings SET fx_rate = 7.0, market_price_unit = 100 WHERE asset_id = 'RSU_B'")
    _row(db, "2026-03-10", "RSU_B", 5, shadow=False)

    restate_rsu_holdings(db)

    assert _get(db, "2026-10-01", "RSU_A")[:3] == (0, 0.0, 0.0)
    assert _get(db, "2026-10-19", "RSU_A")[:3] == (0, 0.0, 0.0)
    assert _get(db, "2026-03-02", "RSU_B")[:3] == (5, 500.0, 3500.0)


def test_rows_the_ledger_cannot_speak_for_are_left(db):
    _row(db, "2026-04-01", "RSU_NOLEDGER", 9)
    _row(db, "2026-05-01", "RSU_NOLEDGER", 9, shadow=False)
    _tx(db, "2026-06-01", "RSU_LATE", "vest", 3)
    _row(db, "2026-05-15", "RSU_LATE", 7)               # predates the asset's first ledger row
    _row(db, "2026-06-02", "RSU_LATE", 3, shadow=False)
    _tx(db, "2026-06-01", "RSU_NEG", "sell", -5)
    _row(db, "2026-06-02", "RSU_NEG", 2)                # ledger total −5: contradicts, never written
    _row(db, "2026-06-03", "RSU_NEG", 2, shadow=False)
    _tx(db, "2026-06-01", "RSU_OTHER", "vest", 4, source="AIA")   # not the RSU ledger
    _row(db, "2026-06-02", "RSU_OTHER", 1)
    _row(db, "2026-06-03", "RSU_OTHER", 1, shadow=False)

    changed, first, notes = restate_rsu_holdings(db)

    assert changed == [] and first is None and _hint(db) is None
    assert _get(db, "2026-04-01", "RSU_NOLEDGER")[0] == 9
    assert _get(db, "2026-05-15", "RSU_LATE")[0] == 7
    assert _get(db, "2026-06-02", "RSU_NEG")[0] == 2
    assert any("predates the ledger" in n for n in notes)
    assert any("negative" in n for n in notes)


def test_newest_row_is_never_restated(db):
    _tx(db, "2026-11-25", "RSU_G", "vest", 6)
    _tx(db, "2026-12-20", "RSU_G", "vest", 1)          # dated after the newest row
    _row(db, "2026-11-30", "RSU_G", 5)
    _row(db, "2026-12-05", "RSU_G", 7, shadow=False)   # the reader sums the whole ledger

    changed, _, notes = restate_rsu_holdings(db)

    assert [(r.snapshot_date, r.new_quantity) for r in changed] == [(date(2026, 11, 30), 6)]
    assert _get(db, "2026-12-05", "RSU_G")[:3] == (7, 700.0, 4900.0)
    assert any("newest row" in n for n in notes)


def test_idempotent_shadow_untouched_and_other_sources_untouched(db):
    _tx(db, "2026-03-01", "RSU_X", "vest", 10)
    _tx(db, "2026-04-01", "RSU_X", "sell", -3)
    _row(db, "2026-04-02", "RSU_X", 10, shadow=True)
    _row(db, "2026-04-03", "RSU_X", 10, shadow=False)   # an unshadowed older row stays unshadowed
    _row(db, "2026-04-02", "RSU_X", 10, source="PIS")
    _row(db, "2026-04-10", "RSU_X", 7, shadow=False)

    first_run, _, _ = restate_rsu_holdings(db)
    second_run, second_first, _ = restate_rsu_holdings(db)

    assert len(first_run) == 2
    assert second_run == [] and second_first is None
    assert plan_restatement(db)[0] == []
    assert _get(db, "2026-04-02", "RSU_X")[5] is True
    assert _get(db, "2026-04-03", "RSU_X")[5] is False
    assert _get(db, "2026-04-02", "RSU_X", source="PIS")[0] == 10


def test_attribution_recompute_month_is_returned_and_an_earlier_hint_wins(db):
    _tx(db, "2026-03-01", "RSU_X", "vest", 10)
    _tx(db, "2026-07-01", "RSU_X", "sell", -3)
    _row(db, "2026-07-10", "RSU_X", 10)
    _row(db, "2026-08-01", "RSU_X", 7, shadow=False)

    db.execute("INSERT INTO sync_state (key, value) VALUES (?, '{\"from\": \"2026-05-01\"}')",
               [attribution.RECOMPUTE_FROM_KEY])
    _, first, _ = restate_rsu_holdings(db)

    assert first == date(2026, 5, 1)                    # pending earlier hint kept
    assert '"from": "2026-05-01"' in _hint(db)


@pytest.fixture
def recompute_spy(monkeypatch):
    calls = []
    monkeypatch.setattr(attribution, "compute_range", lambda _db, a, b: calls.append((a, b)) or [{}])
    monkeypatch.setattr(attribution, "_one_time_recompute_due", lambda _db: (False, None))
    monkeypatch.setattr(attribution, "_stale_close_recompute_due", lambda _db: False)
    monkeypatch.setattr("src.services.attribution_in_r.backfill_usd_once", lambda *a, **k: ("", None))
    return calls


def test_recompute_after_sync_starts_at_the_hint_and_clears_it(db, recompute_spy):
    _tx(db, "2026-03-01", "RSU_X", "vest", 10)
    _tx(db, "2026-04-01", "RSU_X", "sell", -3)
    _row(db, "2026-04-02", "RSU_X", 10)
    _row(db, "2026-04-10", "RSU_X", 7, shadow=False)
    restate_rsu_holdings(db)

    info, _ = attribution.recompute_after_sync(db, today=date(2026, 12, 11))
    assert recompute_spy == [(date(2026, 4, 1), date(2026, 12, 1))]
    assert "from 2026-04" in info
    assert _hint(db) is None

    attribution.recompute_after_sync(db, today=date(2026, 12, 11))   # no hint: the usual two months
    assert recompute_spy[-1] == (date(2026, 11, 1), date(2026, 12, 1))


def test_hint_is_clamped_to_the_floor_and_kept_when_the_recompute_fails(db, recompute_spy, monkeypatch):
    db.execute("INSERT INTO sync_state (key, value) VALUES (?, '{\"from\": \"2025-06-01\"}')",
               [attribution.RECOMPUTE_FROM_KEY])
    attribution.recompute_after_sync(db, today=date(2026, 12, 11))
    assert recompute_spy == [(attribution.HISTORY_FLOOR_MONTH, date(2026, 12, 1))]

    db.execute("UPDATE sync_state SET value = '{\"from\": \"2026-06-01\"}' WHERE key = ?",
               [attribution.RECOMPUTE_FROM_KEY])

    def boom(*_a):
        raise RuntimeError("compute failed")
    monkeypatch.setattr(attribution, "compute_range", boom)
    with pytest.raises(RuntimeError):
        attribution.recompute_after_sync(db, today=date(2026, 12, 11))
    assert '"from": "2026-06-01"' in _hint(db)


def test_phase2_runs_the_restatement_after_the_readers(db, monkeypatch):
    from src.sync import orchestrator
    from src.sync.orchestrator import SyncResult

    def readers(conn, _config, _result):
        _tx(conn, "2026-03-01", "RSU_X", "vest", 10)
        _tx(conn, "2026-04-01", "RSU_X", "sell", -3)     # the ledger this sync just read
        return 0, 2

    _row(db, "2026-04-02", "RSU_X", 10)
    _row(db, "2026-04-10", "RSU_X", 7, shadow=False)
    monkeypatch.setattr(orchestrator, "_dispatch_phase2_readers", readers)
    monkeypatch.setattr(orchestrator, "sync_approved_import_adapters", lambda *_a: {})
    monkeypatch.setattr(orchestrator, "_auto_register_new_assets", lambda *_a: 0)
    result = SyncResult(success=True)

    orchestrator._run_phase2_ingest(db, {"source_registry": {}}, True, result)

    assert _get(db, "2026-04-02", "RSU_X")[0] == 7
    assert any("RSU history restated" in m and "2026-04" in m for m in result.info_messages)
    assert not any("restatement" in w for w in result.warnings)
