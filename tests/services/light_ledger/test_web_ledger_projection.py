"""Web entries as ledger rows, on the real DuckDB rules: indexed columns, foreign keys, decision-log links
(docs/api-specs/light-web-ledger.md §3.3 item 2)."""
from __future__ import annotations

from datetime import date

import pytest

from src.services.light_ledger import derived_holdings, projection
from tests.services.light_ledger import _ledgers as L


@pytest.fixture
def web(db):
    L.seed_ledgers(db)
    L.to_web(db, L.GOLD, L.RSU)
    return db


def test_a_gold_sale_is_stored_as_magnitudes_and_an_rsu_sale_as_negative(web):
    sold = L.post(web, L.gold("2026-06-05", "sell", 12, 650, commission_fee=8))["entry"]["id"]
    assert L.tx(web, sold)[1:] == (date(2026, 6, 5), "sell", 12, 650, 7800, 7792, 8)
    sold = L.post(web, L.rsu("2026-06-05", "sell", 5, 130, commission_fee=2))["entry"]["id"]
    assert L.tx(web, sold)[1:] == (date(2026, 6, 5), "sell", -5, 130, -650, -648, 2)


def test_a_vest_keeps_its_withheld_shares_and_bank_receipt(web):
    entry = L.post(web, L.rsu("2026-06-05", tax_withheld_shares=4, bank_receipt=0, memo="Q2"))["entry"]
    assert (entry["tax_withheld_shares"], entry["memo"]) == (4, "Q2")
    assert web.execute("SELECT CAST(tax_withheld_shares AS DOUBLE), memo, currency, account FROM transactions "
                       "WHERE source_event_key = ?", [f"web:{entry['id']}"]).fetchone() == (4, "Q2", "USD", "RSU")


def test_posting_leaves_every_other_ledger_row_alone(web):
    before = web.execute("SELECT * FROM transactions ORDER BY id").fetchall()
    L.post(web, L.gold("2026-06-05"))
    after = web.execute("SELECT * FROM transactions ORDER BY id").fetchall()
    assert after[:len(before)] == before and len(after) == len(before) + 1


def test_a_change_on_the_same_day_keeps_the_row_and_its_links(web):
    """Setting an indexed column of a linked row fails in DuckDB 1.4.3, so the update leaves both out."""
    entry = L.post(web, L.gold("2026-06-05"))["entry"]["id"]
    tx_id = L.tx(web, entry)[0]
    made, own = L.log(web, tx_id), L.log(web, tx_id, source="manual", user_notes="my reason")
    L.put(web, entry, L.gold("2026-06-05", qty=11))
    assert L.tx(web, entry)[:5] == (tx_id, date(2026, 6, 5), "buy", 11, 600)
    assert L.one_log(web, made) == (tx_id, date(2026, 6, 5), "verified", 11, "Buy")
    assert L.one_log(web, own) == (tx_id, date(2026, 6, 5), "verified", 10, "Buy")      # the owner's words stay


def test_a_new_date_moves_the_row_and_links_the_logs_again(web):
    entry = L.post(web, L.gold("2026-06-05"))["entry"]["id"]
    tx_id = L.tx(web, entry)[0]
    made, own = L.log(web, tx_id), L.log(web, tx_id, source="manual")
    web.execute("UPDATE holdings SET derived_from_transaction_id = ? WHERE asset_id = ?", [tx_id, L.PAPER])
    L.put(web, entry, L.gold("2026-06-08", qty=12))
    assert L.tx(web, entry)[:4] == (tx_id, date(2026, 6, 8), "buy", 12)
    assert L.one_log(web, made) == (tx_id, date(2026, 6, 8), "verified", 12, "Buy")
    assert L.one_log(web, own) == (tx_id, date(2026, 6, 5), "verified", 10, "Buy")
    assert web.execute("SELECT COUNT(*) FROM holdings WHERE derived_from_transaction_id IS NOT NULL").fetchone()[0] == 0


def test_a_removed_entry_takes_the_sync_made_log_and_leaves_the_owners(web):
    entry = L.post(web, L.gold("2026-06-05"))["entry"]["id"]
    tx_id = L.tx(web, entry)[0]
    made, own = L.log(web, tx_id), L.log(web, tx_id, source="manual")
    noted = L.log(web, tx_id, user_notes="kept because I wrote this")
    web.execute("INSERT INTO insight_trade_links (insight_id, trade_id, link_type) VALUES (1, ?, 'auto_source')", [made])
    L.remove(web, entry)
    assert L.tx(web, entry) is None and L.one_log(web, made) is None
    for kept in (own, noted):
        assert L.one_log(web, kept)[0] is None and L.one_log(web, kept)[2] == "pending"
    assert web.execute("SELECT COUNT(*) FROM insight_trade_links WHERE trade_id = ?", [made]).fetchone()[0] == 0
    assert web.execute("SELECT action FROM web_ledger_audit WHERE entry_id = ? ORDER BY id",
                       [entry]).fetchall() == [("create",), ("delete",)]


def _link_and_status(db, log_id: int) -> tuple:
    row = L.one_log(db, log_id)
    return row[0], row[2]


def _overlay(db) -> set:
    """The logs Compass counts as trades still on their way (compass_allocation.py, its own filter)."""
    return {r[0] for r in db.execute("SELECT id FROM trade_logs WHERE linked_transaction_id IS NULL "
                                     "AND verification_status IN ('pending', 'pending_window')").fetchall()}


def test_a_removed_entry_leaves_a_judged_decision_verified_and_an_open_one_pending(web):
    """`pending` with a verdict is in neither review queue, and Compass would count the removed trade again."""
    entry = L.post(web, L.gold("2026-06-05"))["entry"]["id"]
    tx_id = L.tx(web, entry)[0]
    judged = L.log(web, tx_id, source="manual", verdict="good_call", verification_result="bought the dip")
    scored = L.log(web, tx_id, source="manual", verdict="regret", verification_result="auto: price-based verdict")
    unjudged = L.log(web, tx_id, source="manual", verification_status="pending_window")
    L.remove(web, entry)
    assert [_link_and_status(web, i) for i in (judged, scored)] == [(None, "verified")] * 2
    assert _link_and_status(web, unjudged) == (None, "pending")
    assert _overlay(web) == {unjudged}


@pytest.mark.parametrize("correct", [
    lambda db, entry: L.remove(db, entry),
    lambda db, entry: L.put(db, entry, L.gold("2026-06-05", "interest", 10)),
], ids=["removed", "corrected-to-interest"])
def test_a_verdict_makes_a_sync_made_log_the_owners(web, correct):
    """The owner judged an imported gold trade under /verify and filled nothing else; the scorer judged the other."""
    entry = L.post(web, L.gold("2026-06-05"))["entry"]["id"]
    tx_id = L.tx(web, entry)[0]
    judged = L.log(web, tx_id, verdict="good_call", verification_result="added below my target weight")
    worded = L.log(web, tx_id, verification_result="too early to say", verification_status="pending_window")
    scored = L.log(web, tx_id, verdict="regret", verification_result="auto: price-based verdict at +30d")
    for log_id in (judged, scored):
        web.execute("INSERT INTO verdict_audit (trade_id, final_verdict) VALUES (?, 'good_call')", [log_id])
    correct(web, entry)
    assert _link_and_status(web, judged) == (None, "verified")
    assert web.execute("SELECT verdict, verification_result FROM trade_logs WHERE id = ?", [judged]).fetchone() == (
        "good_call", "added below my target weight")
    assert _link_and_status(web, worded) == (None, "pending")
    assert L.one_log(web, scored) is None
    assert web.execute("SELECT trade_id FROM verdict_audit").fetchall() == [(judged,)]


def test_a_buy_corrected_to_interest_drops_its_sync_made_log(web):
    entry = L.post(web, L.gold("2026-06-05"))["entry"]["id"]
    made = L.log(web, L.tx(web, entry)[0])
    L.put(web, entry, L.gold("2026-06-05", "interest", 10))
    assert L.one_log(web, made) is None and L.tx(web, entry)[2:5] == ("interest", 10, 0)


def test_an_rsu_sale_corrected_to_vest_cleans_decision_logs(web):
    entry = L.post(web, L.rsu("2026-06-05", "sell", 5, 130))["entry"]["id"]
    tx_id = L.tx(web, entry)[0]
    made = L.log(web, tx_id, action="Sell")
    own = L.log(web, tx_id, action="Sell", source="manual", user_notes="trimming")
    L.put(web, entry, L.rsu("2026-06-05", "vest", 5, 130))
    assert L.one_log(web, made) is None
    assert L.one_log(web, own)[0] is None and L.one_log(web, own)[2] == "pending"


def test_cn_fund_same_day_transfer_out_orders_after_buy(db):
    from src.services.portfolio_helpers import calculate_realized_pnl, fifo_remaining_position

    aid = "CN_FUND_CONV"
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, 'CN Equity')",
               [aid, "Sample Fund"])
    # Insert transfer_out BEFORE same-day buy so rowid order alone would oversell.
    db.execute(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, price_unit, "
        "amount_gross, amount_net, commission_fee, currency, source_system) VALUES "
        "(DATE '2026-03-10', ?, 'Sample Fund', 'transfer_out', 100, 1.2, 120, 120, 0, 'CNY', 'CN_Fund_Excel'), "
        "(DATE '2026-03-10', ?, 'Sample Fund', 'buy', 100, 1.0, 100, 100, 0, 'CNY', 'CN_Fund_Excel')",
        [aid, aid],
    )
    realized, currency = calculate_realized_pnl(db, aid)
    assert (currency, realized) == ("CNY", pytest.approx(20.0))
    remaining = fifo_remaining_position(db, aid)
    assert remaining is not None and remaining == (pytest.approx(0.0), pytest.approx(0.0))


def test_links_come_back_when_the_second_step_fails(web, monkeypatch):
    entry = L.post(web, L.gold("2026-06-05"))["entry"]["id"]
    tx_id = L.tx(web, entry)[0]
    made = L.log(web, tx_id)

    def broken(*_args, **_kwargs):
        raise RuntimeError("no room on disk")

    monkeypatch.setattr(derived_holdings, "derive_holdings", broken)
    with pytest.raises(RuntimeError):
        L.put(web, entry, L.gold("2026-06-08"))
    assert L.tx(web, entry)[:2] == (tx_id, date(2026, 6, 5))
    assert L.one_log(web, made)[:2] == (tx_id, date(2026, 6, 5))
    assert web.execute("SELECT transaction_date FROM web_ledger_entries WHERE id = ?",
                       [entry]).fetchone()[0] == date(2026, 6, 5)


def test_the_sync_repairs_only_what_differs(web):
    kept = L.post(web, L.gold("2026-06-02"))["entry"]["id"]
    wrong = L.post(web, L.gold("2026-06-05", qty=5))["entry"]["id"]
    lost = L.post(web, L.gold("2026-06-08", qty=7))["entry"]["id"]
    kept_id = L.tx(web, kept)[0]
    assert projection.project_source_to_pipeline(web, L.GOLD) == 0
    web.execute("UPDATE transactions SET quantity = 6 WHERE source_event_key = ?", [f"web:{wrong}"])
    web.execute("UPDATE transactions SET source_event_key = 'web:999' WHERE source_event_key = ?", [f"web:{lost}"])
    assert projection.project_source_to_pipeline(web, L.GOLD) == 3
    assert L.tx(web, kept)[0] == kept_id
    assert (L.tx(web, wrong)[3], L.tx(web, lost)[3], L.tx(web, 999)) == (5, 7, None)
    assert projection.project_source_to_pipeline(web, L.GOLD) == 0


def test_the_sync_writes_nothing_when_the_ledger_agrees(web):
    L.post(web, L.gold("2026-06-05"))
    before = web.execute("SELECT * FROM holdings ORDER BY id").fetchall()
    projection.project_source_to_pipeline(web, L.GOLD)
    assert web.execute("SELECT * FROM holdings ORDER BY id").fetchall() == before


def test_a_new_ticker_is_registered(web):
    L.post(web, L.rsu("2026-06-05", asset="RSU_NEW.B"))
    assert web.execute("SELECT base_currency, is_pending FROM asset_registry WHERE canonical_id = 'RSU_NEW.B'"
                       ).fetchone()[0] == "USD"
    assert web.execute("SELECT source_system FROM asset_source_mappings WHERE source_id = 'RSU_NEW.B'"
                       ).fetchall() == [(L.RSU,)]
