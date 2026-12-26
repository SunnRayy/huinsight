"""What a gold or RSU entry must satisfy, and that a refusal stores nothing (docs/api-specs/light-web-ledger.md §3.1)."""
from __future__ import annotations

import pytest

from src.services.light_ledger import web_ledger
from src.services.light_ledger.errors import LedgerError
from tests.services.light_ledger import _ledgers as L

TABLES = ("transactions", "holdings", "web_ledger_entries", "web_ledger_audit", "trade_logs", "asset_registry",
          "sync_state")


@pytest.fixture
def web(db):
    L.seed_ledgers(db)
    L.to_web(db, L.GOLD, L.RSU)
    return db


def everything(db):
    return {t: db.execute(f"SELECT * FROM {t} ORDER BY ALL").fetchall() for t in TABLES}


def refused(db, call, *args):
    before = everything(db)
    with pytest.raises(LedgerError) as caught:
        call(db, *args)
    assert everything(db) == before, "a refused request wrote something"
    return caught.value.status, caught.value.code


@pytest.mark.parametrize("body, status, code", [
    (L.gold("2026-06-16"), 422, "ERR_FUTURE_DATE"),
    (L.gold("2026-05-31"), 422, "ERR_BEFORE_CUTOVER_DATE"),
    (L.gold("16 June"), 422, "ERR_INVALID_DATE"),
    (L.gold("2026-06-05", source_system="Schwab_CSV"), 422, "ERR_INVALID_SOURCE"),
    (L.gold("2026-06-05", asset_id="GOLD_BAR"), 422, "ERR_INVALID_ASSET"),
    (L.gold("2026-06-05", "vest"), 422, "ERR_INVALID_TRANSACTION_TYPE"),
    (L.gold("2026-06-05", currency="USD"), 422, "ERR_INVALID_CURRENCY"),
    (L.gold("2026-06-05", qty=0), 422, "ERR_INVALID_AMOUNT"),
    (L.gold("2026-06-05", price=0), 422, "ERR_INVALID_AMOUNT"),
    (L.gold("2026-06-05", gross_amount=6061), 422, "ERR_AMOUNT_PRICE_MISMATCH"),      # more than 1% away
    (L.gold("2026-06-05", "sell", 1, 600, commission_fee=601), 422, "ERR_INVALID_AMOUNT"),
    (L.gold("2026-06-05", "interest", 1, gross_amount=5), 422, "ERR_INVALID_AMOUNT"),
    (L.gold("2026-06-05", "interest", 1, commission_fee=5), 422, "ERR_INVALID_AMOUNT"),
    (L.gold("2026-06-05", "sell", 72.01, 600), 422, "ERR_INSUFFICIENT_QUANTITY"),
    (L.gold("2026-06-05", tax_withheld_shares=1), 422, "ERR_INVALID_AMOUNT"),
    (L.rsu("2026-06-05", asset="US_STK_DEMO"), 422, "ERR_INVALID_ASSET"),
    (L.rsu("2026-06-05", asset="RSU_demo"), 422, "ERR_INVALID_ASSET"),
    (L.rsu("2026-06-05", asset="RSU_RSU_DEMO"), 422, "ERR_INVALID_ASSET"),
    (L.rsu("2026-06-05", "interest"), 422, "ERR_INVALID_TRANSACTION_TYPE"),
    (L.rsu("2026-06-05", tax_withheld_shares=10.5), 422, "ERR_INVALID_AMOUNT"),
    (L.rsu("2026-06-05", tax_withheld_shares=-1), 422, "ERR_INVALID_AMOUNT"),
    (L.rsu("2026-06-05", "sell", 5, tax_withheld_shares=0), 422, "ERR_INVALID_AMOUNT"),
    (L.rsu("2026-06-05", "sell", 5, commission_fee=651), 422, "ERR_INVALID_AMOUNT"),
    (L.rsu("2026-06-05", "sell", 26), 422, "ERR_INSUFFICIENT_QUANTITY"),
    (L.rsu("2026-06-05", memo="x" * 501), 422, "ERR_TEXT_TOO_LONG"),
])
def test_what_is_refused(web, body, status, code):
    assert refused(web, L.post, body) == (status, code)


def test_small_rounding_between_amount_and_price_is_accepted(web):
    assert L.post(web, L.gold("2026-06-05", gross_amount=6060))["entry"]["gross_amount"] == 6060   # 1% of itself
    assert L.post(web, L.gold("2026-06-06", qty=0.01, price=600, gross_amount=6.05))["entry"]["gross_amount"] == 6.05


def test_shares_vested_today_can_be_sold_today(web):
    """The sale to cover tax shares the vest's date and can be typed first."""
    L.post(web, L.rsu("2026-06-05", qty=10))
    out = L.post(web, L.rsu("2026-06-05", "sell", 35, 130))
    assert out["position"]["quantity"] == 0
    assert refused(web, L.post, L.rsu("2026-06-05", "sell", 0.001, 130)) == (422, "ERR_INSUFFICIENT_QUANTITY")


def test_a_sale_before_a_later_buy_cannot_use_it(web):
    L.post(web, L.gold("2026-06-10", qty=50))
    assert refused(web, L.post, L.gold("2026-06-05", "sell", 100, 600)) == (422, "ERR_INSUFFICIENT_QUANTITY")


def test_a_buy_that_a_later_sale_needs_cannot_go_shrink_or_move(web):
    entry = L.post(web, L.gold("2026-06-05", qty=10))["entry"]["id"]
    L.post(web, L.gold("2026-06-08", "sell", 80, 600))
    code = (422, "ERR_INSUFFICIENT_QUANTITY")
    assert refused(web, L.remove, entry) == code
    assert refused(web, L.put, entry, L.gold("2026-06-05", qty=7)) == code
    assert refused(web, L.put, entry, L.gold("2026-06-09", qty=10)) == code


def test_a_position_without_a_cost_is_refused(web, monkeypatch):
    monkeypatch.setattr(web_ledger, "unit_cost", lambda *_: None)
    assert refused(web, L.post, L.gold("2026-06-05")) == (422, "ERR_FIFO_COST_UNRESOLVABLE")


def test_an_entry_keeps_its_asset_and_source(web):
    entry = L.post(web, L.rsu("2026-06-05"))["entry"]["id"]
    assert refused(web, L.put, entry, L.rsu("2026-06-05", asset="RSU_GONE")) == (422, "ERR_IMMUTABLE_FIELD")
    assert refused(web, L.put, entry, L.gold("2026-06-05")) == (422, "ERR_IMMUTABLE_FIELD")


def test_unknown_entries(web):
    assert refused(web, L.put, 999, L.gold("2026-06-05")) == (404, "ERR_ENTRY_NOT_FOUND")
    assert refused(web, L.remove, 999) == (404, "ERR_ENTRY_NOT_FOUND")


def test_nothing_is_written_while_the_workbook_is_the_source(db):
    L.seed_ledgers(db)
    assert refused(db, L.post, L.gold("2026-06-05")) == (409, "ERR_SOURCE_NOT_IN_WEB_MODE")


def test_nothing_is_written_during_a_sync(web):
    entry = L.post(web, L.gold("2026-06-05"))["entry"]["id"]
    code = (409, "ERR_SYNC_IN_PROGRESS")
    assert refused(web, web_ledger.create_entry, L.gold("2026-06-06"), lambda: True) == code
    assert refused(web, web_ledger.update_entry, entry, L.gold("2026-06-06"), lambda: True) == code
    assert refused(web, web_ledger.delete_entry, entry, lambda: True) == code


def test_the_list_shows_entries_in_force_newest_first(web):
    first = L.post(web, L.gold("2026-06-05"))["entry"]
    second = L.post(web, L.rsu("2026-06-06"))["entry"]
    assert [e["id"] for e in web_ledger.list_entries(web)] == [second["id"], first["id"]]
    assert web_ledger.list_entries(web, source_system=L.GOLD) == [first]
    assert web_ledger.list_entries(web, asset_id=L.DEMO) == [second]
    assert not [k for k in first if k.endswith("_cny")]
