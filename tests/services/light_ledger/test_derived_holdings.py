"""Holdings after a web entry: quantity, FIFO cost, price, stored rate, shadow flags and back-dated days
(docs/api-specs/light-web-ledger.md §3.3 item 3)."""
from __future__ import annotations

from datetime import date

import pytest

from src.services.portfolio_helpers import fifo_remaining_position
from src.sync.phases._shadow import _shadow_stale_non_tradable_holdings
from src.validation import data_integrity_gate as gate
from tests.services.light_ledger import _ledgers as L
from tests.services.light_ledger._fixture import RATE, TODAY


@pytest.fixture
def web(db):
    L.seed_ledgers(db)
    L.to_web(db, L.GOLD, L.RSU)
    return db


def today_row(db, asset):
    names = ("quantity", "cost_price_unit", "market_price_unit", "market_value", "market_value_native", "fx_rate",
             "fx_date", "price_source", "price_updated_at", "is_shadow", "account", "unit")
    row = db.execute(f"SELECT {', '.join(names)} FROM holdings WHERE asset_id = ? AND snapshot_date = ?",
                     [asset, TODAY]).fetchone()
    return row and {n: float(v) if n in names[:6] and v is not None else v for n, v in zip(names, row)}


def check_six(db):
    return gate._check_shadow_mutual_exclusion(db).passed


# ── one row for today ────────────────────────────────────────────────────────

def test_a_buy_gives_todays_row_and_hides_the_older_one(web):
    out = L.post(web, L.gold("2026-06-05", qty=8, price=600))
    row = today_row(web, L.PAPER)
    # 70 g of the first lot are left at 500, 2 g came as interest, 8 g cost 600.
    assert out["position"] == {"asset_id": L.PAPER, "quantity": 80, "currency": "CNY",
                               "unit_cost": pytest.approx(row["cost_price_unit"])}
    assert row["cost_price_unit"] == pytest.approx((70 * 500 + 0 * 2 + 8 * 600) / 80)
    assert (row["quantity"], row["market_price_unit"], row["market_value"], row["fx_rate"]) == (80, 600, 48000, 1)
    assert (row["price_source"], row["price_updated_at"].date(), row["account"], row["unit"]) == (
        "web_ledger", date(2026, 6, 5), "Sample account", "克")
    assert [r[3] for r in L.rows(web, L.GOLD, L.PAPER)] == [False, True, True]


def test_cost_per_unit_is_the_shared_fifo_result(web):
    L.post(web, L.rsu("2026-06-05", qty=10, price=130))
    quantity, cost = fifo_remaining_position(web, L.DEMO)
    row = today_row(web, L.DEMO)
    assert (row["quantity"], row["cost_price_unit"]) == (35, pytest.approx(cost / quantity))
    assert cost / quantity == pytest.approx((25 * 100 + 10 * 130) / 35)


def test_the_market_close_is_used_when_there_is_one(web):
    L.close(web, "DEMO", "2026-06-12", 140)
    L.close(web, "DEMO", "2026-06-11", 135)
    L.post(web, L.rsu("2026-06-05"))
    row = today_row(web, L.DEMO)
    assert (row["market_price_unit"], row["price_source"], row["price_updated_at"].date()) == (
        140, "market_daily", date(2026, 6, 12))
    assert (row["market_value_native"], row["market_value"], row["fx_rate"], row["fx_date"]) == (
        35 * 140, 35 * 140 * RATE, RATE, TODAY)


def test_a_close_dated_after_the_owners_day_counts_as_today(web):
    L.close(web, "Gold", "2026-06-16", 620)
    L.post(web, L.gold("2026-06-05"))
    assert today_row(web, L.PAPER)["price_updated_at"].date() == TODAY


def test_the_rate_comes_from_the_database_only(web, monkeypatch):
    from src.services.money import fx, run_rates

    def network(*_args, **_kwargs):
        raise AssertionError("a live rate lookup inside a web write")

    monkeypatch.setattr(fx, "resolve_run_rates", network)
    monkeypatch.setattr(run_rates, "ensure_run_rates", network)
    L.post(web, L.rsu("2026-06-05"))
    web.execute("UPDATE fx_daily SET pair = 'XXXCNY'")
    L.post(web, L.rsu("2026-06-06"))                        # no stored rate at all: the configured one, undated
    row = today_row(web, L.DEMO)
    assert row["fx_rate"] > 1 and row["fx_date"] is None


def test_the_other_tickers_of_the_source_stay_visible(web):
    """The sweep hides every row older than the source's newest one, so each ticker gets a row on the same day."""
    L.post(web, L.rsu("2026-06-05", asset="RSU_NEW"))
    assert _shadow_stale_non_tradable_holdings(web) == 0
    assert today_row(web, L.DEMO)["quantity"] == 25 and today_row(web, "RSU_NEW")["quantity"] == 10
    assert check_six(web)


def test_a_holding_without_any_trade_keeps_its_figures(web):
    L.holding(web, L.RSU, "RSU_GIFT", "2026-06-10", 3, 20, 15)
    L.post(web, L.rsu("2026-06-05"))
    row = today_row(web, "RSU_GIFT")
    assert (row["quantity"], row["market_value"], row["cost_price_unit"]) == (3, 3 * 20 * RATE, 15)


# ── sold out ─────────────────────────────────────────────────────────────────

def test_selling_everything_on_the_day_of_another_entry_keeps_check_six_green(web):
    """The first write of the day hides yesterday's row. Selling out the same day must show it again, or the
    newest row with units is a hidden one and the gate blocks the sync."""
    L.post(web, L.gold("2026-06-14", qty=8))
    assert L.rows(web, L.GOLD, L.PAPER)[1][3] is True
    L.post(web, L.gold("2026-06-15", "sell", 80, 620))
    row = today_row(web, L.PAPER)
    assert (row["quantity"], row["market_value"], row["market_value_native"], row["fx_rate"], row["fx_date"],
            row["price_updated_at"], row["is_shadow"]) == (0, 0, 0, 1, None, None, False)
    assert [(r[0], r[3]) for r in L.rows(web, L.GOLD, L.PAPER)[1:]] == [(L.READER_DAY, False), (date(2026, 6, 9), True)]
    assert check_six(web)
    _shadow_stale_non_tradable_holdings(web)
    assert check_six(web)


def test_an_rsu_sold_out_leaves_the_rate_unknown(web):
    L.post(web, L.rsu("2026-06-12", "sell", 25, 130))
    row = today_row(web, L.DEMO)
    assert (row["quantity"], row["market_value"], row["fx_rate"]) == (0, 0, None)
    assert check_six(web)


def test_buying_again_hides_the_older_rows(web):
    L.post(web, L.gold("2026-06-12", "sell", 72, 620))
    L.post(web, L.gold("2026-06-14", qty=5))
    assert [r[3] for r in L.rows(web, L.GOLD, L.PAPER)] == [False, True, True]
    assert today_row(web, L.PAPER)["quantity"] == 5 and check_six(web)


# ── back-dated entries ───────────────────────────────────────────────────────

@pytest.mark.parametrize("source, asset, body, before, after", [
    (L.GOLD, L.PAPER, L.gold("2026-06-10", qty=8), 72, 80),
    (L.RSU, L.DEMO, L.rsu("2026-06-10"), 25, 35),
])
def test_a_back_dated_entry_restates_the_days_from_its_date_on(web, source, asset, body, before, after):
    L.post(web, body)
    held = {r[0]: r[1:3] for r in L.rows(web, source, asset)}
    price, rate = (610, 1) if source == L.GOLD else (125, RATE)
    assert held[date(2026, 6, 9)] == (before, before * price * rate)
    assert held[date(2026, 6, 10)] == (after, after * price * rate)
    hint = web.execute("SELECT value FROM sync_state WHERE key = 'attribution_recompute_from'").fetchone()
    assert hint and '"2026-06-01"' in hint[0]


def test_the_days_up_to_the_cut_over_are_never_restated(web):
    web.execute("UPDATE holdings SET quantity = 99 WHERE asset_id = ? AND snapshot_date = '2026-06-09'", [L.PAPER])
    L.holding(web, L.GOLD, L.PAPER, "2026-05-15", 99, 600, 500, shadow=True)
    L.post(web, L.gold("2026-06-01", qty=8))
    held = {r[0]: r[1] for r in L.rows(web, L.GOLD, L.PAPER)}
    assert (held[date(2026, 5, 15)], held[date(2026, 6, 9)]) == (99, 80)


def test_a_sale_that_is_taken_back_prices_its_days_again(web):
    """The day was zero, so it has neither price nor rate of its own."""
    L.close(web, "DEMO", "2026-06-11", 135)
    sold = L.post(web, L.rsu("2026-06-09", "sell", 25, 130))["entry"]["id"]
    web.execute("UPDATE holdings SET snapshot_date = '2026-06-12' WHERE asset_id = ? AND snapshot_date = ?",
                [L.DEMO, TODAY])
    L.remove(web, sold)
    held = {r[0]: r[1:] for r in L.rows(web, L.RSU, L.DEMO)}
    assert held[date(2026, 6, 12)] == (25, 25 * 135 * RATE, True)
    assert today_row(web, L.DEMO)["quantity"] == 25 and check_six(web)


def test_removing_the_only_entry_of_a_ticker_empties_all_its_days(web):
    entry = L.post(web, L.rsu("2026-06-05", asset="RSU_TYPO"))["entry"]["id"]
    web.execute("UPDATE holdings SET snapshot_date = '2026-06-12' WHERE asset_id = 'RSU_TYPO'")
    L.remove(web, entry)
    assert [r[1:3] for r in L.rows(web, L.RSU, "RSU_TYPO")] == [(0, 0), (0, 0)]
    assert check_six(web)


def test_a_first_entry_moved_later_empties_the_days_before_it(web):
    entry = L.post(web, L.rsu("2026-06-05", asset="RSU_NEW"))["entry"]["id"]
    web.execute("UPDATE holdings SET snapshot_date = '2026-06-08' WHERE asset_id = 'RSU_NEW'")
    L.put(web, entry, L.rsu("2026-06-11", asset="RSU_NEW"))
    assert [(r[0], r[1]) for r in L.rows(web, L.RSU, "RSU_NEW")] == [(TODAY, 10), (date(2026, 6, 8), 0)]
