"""One writer at a time: from the workbook to the web and back (docs/api-specs/light-web-ledger.md §3.2)."""
from __future__ import annotations

import json
from datetime import date

import pytest

from src.services.light_ledger import cutover, web_ledger
from src.services.light_ledger.authority import cutover_date, web_cutovers, web_readers
from src.services.light_ledger.errors import LedgerError
from tests.services.light_ledger import _ledgers as L
from tests.services.light_ledger._fixture import TODAY, before_v234


@pytest.fixture
def books(db):
    L.seed_ledgers(db)
    return db


def cut(db, source=L.GOLD, day="2026-05-31", syncing=L.never_syncing, **body):
    return cutover.cut_over(db, source, {"cutover_date": day, **body}, syncing)


def back(db, source=L.GOLD, syncing=L.never_syncing, **body):
    return cutover.revert(db, source, body, syncing)


def code(call, *args, **kwargs):
    with pytest.raises(LedgerError) as caught:
        call(*args, **kwargs)
    return caught.value.status, caught.value.code


def status(db, source):
    return next(s for s in cutover.authority_status(db)["sources"] if s["source_system"] == source)


# ── status ───────────────────────────────────────────────────────────────────

def test_status_before_any_cut_over(books):
    assert status(books, L.RSU) == {
        "source_system": L.RSU, "mode": "excel", "cutover_date": None, "cutover_at": None, "note": None,
        "historical_tx_count": 4, "web_entry_count": 0, "latest_historical_tx_date": "2026-05-20",
        "ledger_qty": 25, "current_holding_qty": 25, "qty_mismatch": False, "unsynced_upload_exists": False,
        "current_holding_asset_ids": [L.DEMO],
        "assets": [{"asset_id": L.DEMO, "ledger_qty": 25, "current_holding_qty": 25, "difference": 0,
                    "qty_mismatch": False},
                   {"asset_id": L.GONE, "ledger_qty": 0, "current_holding_qty": 0, "difference": 0,
                    "qty_mismatch": False}]}


def test_status_before_v234(books):
    before_v234(books)
    assert status(books, L.GOLD)["mode"] == "excel"
    assert (web_cutovers(books), web_readers(books), web_ledger.list_entries(books)) == ({}, {}, [])


# ── to the web ───────────────────────────────────────────────────────────────

def test_cut_over_writes_the_mode_and_an_audit_row_only(books):
    before = books.execute("SELECT * FROM transactions ORDER BY id").fetchall(), \
        books.execute("SELECT * FROM holdings ORDER BY id").fetchall()
    out = cut(books, note="from June on")
    assert (out["mode"], out["cutover_date"], out["note"]) == ("web", "2026-05-31", "from June on")
    assert cutover_date(books, L.GOLD) == date(2026, 5, 31) and web_readers(books) == {"gold": date(2026, 5, 31)}
    action, new = books.execute("SELECT action, new_value FROM web_ledger_audit").fetchone()
    assert action == "cutover_to_web" and json.loads(new)["acknowledged_mismatch"] is False
    assert before == (books.execute("SELECT * FROM transactions ORDER BY id").fetchall(),
                      books.execute("SELECT * FROM holdings ORDER BY id").fetchall())
    assert code(cut, books) == (409, "ERR_ALREADY_IN_WEB_MODE")


@pytest.mark.parametrize("source, day, status_code, name", [
    ("Schwab_CSV", "2026-05-31", 404, "ERR_SOURCE_NOT_FOUND"),
    (L.RSU, "2026-05-19", 422, "ERR_INVALID_CUTOVER_DATE"),            # the workbook has a trade on 2026-05-20
    (L.RSU, "2026-06-16", 422, "ERR_INVALID_CUTOVER_DATE"),            # tomorrow
    (L.RSU, None, 422, "ERR_INVALID_DATE"),
])
def test_cut_over_refusals(books, source, day, status_code, name):
    assert code(cut, books, source, day) == (status_code, name)
    assert web_cutovers(books) == {}


@pytest.mark.parametrize("day", ["2026-05-20", str(TODAY)])
def test_the_last_trade_date_and_today_are_both_allowed(books, day):
    assert cut(books, L.RSU, day)["cutover_date"] == day


@pytest.mark.parametrize("source, asset, gap, refused", [
    (L.GOLD, L.PAPER, 0.01, True), (L.GOLD, L.PAPER, 0.009, False),
    (L.RSU, L.DEMO, 0.000001, True), (L.RSU, L.DEMO, 0.0000009, False)])
def test_ledger_and_holdings_must_agree(books, source, asset, gap, refused):
    books.execute("UPDATE holdings SET quantity = quantity + ? WHERE asset_id = ? AND NOT is_shadow", [gap, asset])
    if not refused:
        assert cut(books, source)["mode"] == "web"
        return
    with pytest.raises(LedgerError) as caught:
        cut(books, source)
    assert (caught.value.status, caught.value.code) == (422, "ERR_CUTOVER_QTY_MISMATCH")
    detail = caught.value.detail
    assert detail["current_holding_qty"] == pytest.approx(detail["ledger_qty"] + gap)
    assert [a["asset_id"] for a in detail["assets"]] == [asset]
    assert cut(books, source, acknowledge_mismatch=True)["mode"] == "web"


def test_two_gaps_that_cancel_out_are_still_a_mismatch(books):
    books.execute("UPDATE holdings SET quantity = 24 WHERE asset_id = ? AND NOT is_shadow", [L.DEMO])
    books.execute("UPDATE holdings SET quantity = 1 WHERE asset_id = ? AND snapshot_date = ?", [L.GONE, L.READER_DAY])
    assert code(cut, books, L.RSU) == (422, "ERR_CUTOVER_QTY_MISMATCH")


def test_an_upload_the_sync_has_not_read_blocks_the_cut_over(books):
    def upload(at, valid=True):
        books.execute("INSERT INTO source_upload_history (reader, filename, uploaded_at, is_valid) "
                      "VALUES ('gold', 'sample.xlsx', ?, ?)", [at, valid])

    def synced(at):
        books.execute("INSERT INTO sync_audit_logs (sync_timestamp, source_system, conflict_type, target_table, "
                      "record_key) VALUES (?, ?, 'reader_insert', 'holdings', 'x')", [at, L.GOLD])

    upload("2026-06-01 10:00:00")
    assert code(cut, books) == (409, "ERR_UNSYNCED_UPLOAD_EXISTS")
    synced("2026-06-01 11:00:00")
    upload("2026-06-02 10:00:00", valid=False)                      # a refused file changes nothing
    assert status(books, L.GOLD)["unsynced_upload_exists"] is False
    upload("2026-06-03 10:00:00")
    assert code(cut, books) == (409, "ERR_UNSYNCED_UPLOAD_EXISTS")
    synced("2026-06-03 11:00:00")
    assert cut(books)["mode"] == "web"


def test_no_transition_during_a_sync(books):
    assert code(cut, books, syncing=lambda: True) == (409, "ERR_SYNC_IN_PROGRESS")
    cut(books)
    assert code(back, books, syncing=lambda: True) == (409, "ERR_SYNC_IN_PROGRESS")


# ── back to the workbook ─────────────────────────────────────────────────────

def test_revert_needs_a_yes_when_entries_exist(books):
    assert code(back, books) == (409, "ERR_SOURCE_NOT_IN_WEB_MODE")
    assert code(back, books, "Schwab_CSV") == (404, "ERR_SOURCE_NOT_FOUND")
    cut(books)
    L.post(books, L.gold("2026-06-05"))
    assert code(back, books) == (409, "ERR_WEB_ENTRIES_EXIST")
    assert web_cutovers(books) != {}


def test_revert_removes_the_web_rows_and_restores_the_position(books):
    before = books.execute("SELECT * FROM transactions ORDER BY id").fetchall()
    cut(books)
    entry = L.post(books, L.gold("2026-06-05", qty=8))["entry"]["id"]
    L.post(books, L.gold("2026-06-09", "sell", 80, 620))
    made, own = L.log(books, L.tx(books, entry)[0]), L.log(books, L.tx(books, entry)[0], source="manual")
    out = back(books, confirm_drop_web_projection=True)
    assert (out["mode"], out["web_entry_count"], out["archived_entry_count"], out["cutover_date"]) == ("excel", 0, 2, None)
    assert books.execute("SELECT * FROM transactions ORDER BY id").fetchall() == before
    assert books.execute("SELECT COUNT(*) FROM web_ledger_entries WHERE archived_at IS NOT NULL").fetchone()[0] == 2
    assert L.one_log(books, made) is None and L.one_log(books, own)[0] is None
    assert L.rows(books, L.GOLD, L.PAPER)[0][:2] == (TODAY, 72)
    assert [r[1] for r in L.rows(books, L.GOLD, L.PAPER)] == [72, 72, 72]
    assert web_ledger.list_entries(books) == []


def test_revert_without_entries_leaves_the_holdings_alone(books):
    before = books.execute("SELECT * FROM holdings ORDER BY id").fetchall()
    cut(books)
    back(books)
    assert books.execute("SELECT * FROM holdings ORDER BY id").fetchall() == before


def test_a_second_cut_over_does_not_count_old_entries_again(books):
    cut(books)
    L.post(books, L.gold("2026-06-05", qty=8))
    back(books, confirm_drop_web_projection=True)
    L.trade(books, L.GOLD, L.PAPER, "2026-06-05", "buy", 8, 600, 4800, 4800, 0)     # the workbook has it now
    books.execute("UPDATE holdings SET quantity = 80 WHERE asset_id = ? AND NOT is_shadow", [L.PAPER])
    cut(books, day="2026-06-05")
    out = L.post(books, L.gold("2026-06-08", qty=1))
    assert out["position"]["quantity"] == 81
    assert status(books, L.GOLD)["web_entry_count"] == 1
