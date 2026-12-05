"""The mistakes log's cost in the reporting currency (text-outputs-currency.md T6, T17 item 6; the owner's ruling O2).

In-memory DB, synthetic rates: USDCNY 7.10 on 2026-06-30, today 2026-11-20 at 6.60.
"""
from __future__ import annotations

from datetime import date

import pytest

from src.services.mistakes_in_r import with_cost_in_view
from src.services.mistakes_log import create_unforced_error, list_unforced_errors, update_unforced_error
from src.services.money.reporting import CurrencyChoice, build_context, cny_context
from tests.services._loss_review_helpers import make_db
from tests.services.money._fx_helpers import seed_rate_path

TODAY = date(2026, 11, 20)


@pytest.fixture
def db():
    conn = make_db()
    seed_rate_path(conn, {"2026-06-30": 7.10, "2026-11-20": 6.60})
    yield conn
    conn.close()


def _usd(db):
    return build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=TODAY)


def test_the_t6_example_converts_at_the_mistakes_date_not_today(db):
    create_unforced_error(db, "2026-06-30", "Sold on a signal", est_cost_cny=7100.0)
    [item] = list_unforced_errors(db, ctx=_usd(db))
    assert item["est_cost_cny"] == 7100.0                   # as typed, never rewritten
    assert item["est_cost_in_view"] == 1000.00              # not 7,100 / 6.60 = 1,075.76
    assert item["est_cost_in_view_reason"] is None


def test_the_cny_view_is_the_stored_figure(db):
    create_unforced_error(db, "2026-06-30", "Sold on a signal", est_cost_cny=7100.0)
    for ctx in (None, cny_context(db, today=TODAY)):
        [item] = list_unforced_errors(db, ctx=ctx)
        assert item["est_cost_in_view"] == 7100.0 and item["est_cost_in_view_reason"] is None


def test_no_cost_entered_stays_null_without_a_reason(db):
    create_unforced_error(db, "2026-06-30", "Missed a window")
    [item] = list_unforced_errors(db, ctx=_usd(db))
    assert item["est_cost_cny"] is None
    assert item["est_cost_in_view"] is None and item["est_cost_in_view_reason"] is None


def test_no_rate_near_the_date_is_missing_rate_never_zero(db):
    create_unforced_error(db, "2024-06-01", "Bought on a headline", est_cost_cny=1500.0)
    [item] = list_unforced_errors(db, ctx=_usd(db))
    assert item["est_cost_cny"] == 1500.0
    assert item["est_cost_in_view"] is None and item["est_cost_in_view_reason"] == "missing_rate"


def test_a_future_date_is_capped_at_today(db):
    create_unforced_error(db, "2027-03-01", "Dated ahead", est_cost_cny=6600.0)
    [item] = list_unforced_errors(db, ctx=_usd(db))
    assert item["est_cost_in_view"] == 1000.00              # today's 6.60


def test_with_cost_in_view_does_not_mutate_its_input(db):
    rows = [{"error_date": "2026-06-30", "est_cost_cny": 7100.0}]
    out = with_cost_in_view(rows, _usd(db))
    assert "est_cost_in_view" not in rows[0] and out[0]["est_cost_in_view"] == 1000.00


def test_write_responses_carry_the_cny_view(db):
    created = create_unforced_error(db, "2026-06-30", "Sold on a signal", est_cost_cny=7100.0)
    assert created["est_cost_in_view"] == 7100.0 and created["est_cost_in_view_reason"] is None
    edited = update_unforced_error(db, created["id"], {"est_cost_cny": 8000.0})
    assert edited["est_cost_cny"] == 8000.0 and edited["est_cost_in_view"] == 8000.0
