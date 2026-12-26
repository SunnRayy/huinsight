"""Loss-review loop — rows, since-ruling, counts, alerts, Brief line
(docs/api-specs/loss-review-loop.md A5/A7, Section C 6 and 8).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytest

from src.services.advisor_pages import scoreboard
from src.services.ai_advisor.context_builder import ContextBuilder
from src.services.alert_generator import generate_alerts, loss_review_alerts
from src.services.loss_review_loop import list_review_rows
from src.services.loss_review_rules import loss_review_counts
from tests.services._loss_review_helpers import (
    CFG, FUND_A, FUND_B, FUND_C, FUND_D, days_ago, insert_holding, insert_review, insert_tx,
    make_db, patch_fx,
)

RULED_AT = datetime.now() - timedelta(days=5)


@pytest.fixture
def db(monkeypatch):
    patch_fx(monkeypatch)
    conn = make_db()
    yield conn
    conn.close()


def _row(rows, asset_id):
    return next(r for r in rows if r["asset_id"] == asset_id)


# ── C6: since ruling ────────────────────────────────────────────────────────


def test_since_ruling_unchanged_reduced_increased_closed(db):
    for fund in (FUND_A, FUND_B, FUND_C):
        insert_holding(db, fund, -20.0)
        insert_tx(db, fund, days_ago(400), "buy", 1000.0)
        insert_tx(db, fund, days_ago(30), "buy", 50.0)      # before the ruling: not counted
        insert_review(db, fund, ruling="trim", ruled_at=RULED_AT, return_pct=-31.5)
    insert_tx(db, FUND_B, RULED_AT.date(), "sell", 200.0)  # ruling day counts as "since"
    insert_tx(db, FUND_B, days_ago(1), "buy", 50.0)
    insert_tx(db, FUND_C, days_ago(2), "buy", 300.0)
    insert_review(db, FUND_D, ruling="liquidate", ruled_at=RULED_AT, return_pct=-40.0)
    insert_tx(db, FUND_D, days_ago(3), "sell", 1000.0)     # no holding left → closed

    rows = list_review_rows(db, "ruled", cfg=CFG)
    a, b, c, d = (_row(rows, f)["since_ruling"] for f in (FUND_A, FUND_B, FUND_C, FUND_D))
    assert a == {"return_at_ruling_pct": -31.5, "return_now_pct": pytest.approx(-20.0),
                 "position_change": "unchanged", "trades_since": 0}
    assert (b["position_change"], b["trades_since"]) == ("reduced", 2)
    assert (c["position_change"], c["trades_since"]) == ("increased", 1)
    assert d == {"return_at_ruling_pct": -40.0, "return_now_pct": None,
                 "position_change": "closed", "trades_since": 1}


def test_since_ruling_return_now_is_null_when_price_is_stale(db):
    insert_holding(db, FUND_A, -20.0, snapshot=days_ago(20))
    insert_review(db, FUND_A, ruling="hold_with_thesis", ruled_at=RULED_AT, next_trigger=-35.0,
                  next_review_date=days_ago(-30))
    since = list_review_rows(db, "ruled", cfg=CFG)[0]["since_ruling"]
    assert since["return_now_pct"] is None
    assert since["position_change"] == "unchanged"


def test_rows_carry_ruling_fields_and_open_rows_have_no_since_ruling(db):
    insert_holding(db, FUND_A, -30.0)
    insert_holding(db, FUND_B, -30.0)
    open_id = insert_review(db, FUND_A)
    insert_review(db, FUND_B, ruling="trim", ruled_at=RULED_AT)   # no date → +60 days
    rows = list_review_rows(db, "all", cfg=CFG)
    open_row, ruled_row = _row(rows, FUND_A), _row(rows, FUND_B)
    assert open_row["id"] == open_id
    assert (open_row["ruling"], open_row["ruled_at"], open_row["since_ruling"]) == (None, None, None)
    assert ruled_row["ruling"] == "trim"
    assert ruled_row["ruled_at"] == str(RULED_AT)
    assert ruled_row["next_review_date"] == (RULED_AT.date() + timedelta(days=60)).isoformat()
    assert ruled_row["recheck_due"] is False
    assert ruled_row["escalation_step_pp"] == 10.0
    assert {"resolved_at", "resolved_return_pct"} <= set(ruled_row)


def test_status_filters_and_due(db):
    for fund in (FUND_A, FUND_B, FUND_C):
        insert_holding(db, fund, -30.0)
    overdue = insert_review(db, FUND_A, opened_at=datetime.now() - timedelta(days=20))
    due = insert_review(db, FUND_B, ruling="trim", next_review_date=days_ago(1))
    insert_review(db, FUND_C, ruling="hold_with_thesis", next_review_date=days_ago(-5))
    sold = insert_review(db, FUND_D, status="resolved_sold")

    def ids(status):
        return {r["id"] for r in list_review_rows(db, status, cfg=CFG)}

    assert ids("due") == {overdue, due}
    assert ids("resolved") == {sold}
    assert len(ids("ruled")) == 2 and len(ids("open")) == 1 and len(ids("all")) == 4


def test_superseded_ruling_is_not_due(db):
    insert_holding(db, FUND_A, -40.0)
    old = insert_review(db, FUND_A, ruling="trim", next_review_date=days_ago(3),
                        opened_at=datetime.now() - timedelta(days=30))
    insert_review(db, FUND_A, threshold=-35.0)   # newer open review for the same asset
    assert _row([r for r in list_review_rows(db, "all", cfg=CFG) if r["id"] == old],
                FUND_A)["recheck_due"] is False
    assert loss_review_counts(db, cfg=CFG)["due_for_recheck"] == 0


# ── C8: alerts, and one set of numbers everywhere ───────────────────────────


def _seed_due(db):
    insert_holding(db, FUND_A, -30.0)
    insert_holding(db, FUND_B, -30.0)
    insert_review(db, FUND_A, opened_at=datetime.now() - timedelta(days=20))   # overdue
    insert_review(db, FUND_B, ruling="trim", next_review_date=days_ago(1))      # re-check due
    insert_review(db, FUND_C, ruling="liquidate", next_review_date=days_ago(1))  # sold: not due


def test_no_loss_review_alerts_when_nothing_is_due(db):
    insert_holding(db, FUND_A, -30.0)
    insert_review(db, FUND_A)  # open, 3 days old
    assert loss_review_alerts(db) == []
    assert [a for a in generate_alerts(db) if a["category"] == "loss_review"] == []


def test_one_alert_per_category_when_due_with_links(db):
    _seed_due(db)
    alerts = [a for a in generate_alerts(db) if a["category"] == "loss_review"]
    assert [(a["priority"], a["data"]["kind"], a["data"]["count"]) for a in alerts] == [
        ("high", "overdue", 1), ("medium", "recheck", 1),
    ]
    assert {a["data"]["link"] for a in alerts} == {"/advisor/reviews?tab=loss-reviews"}
    text = " ".join(a["title"] + a["message"] for a in alerts)
    assert "110020" not in text and "900001" not in text   # counts only, no asset names


def test_scoreboard_alerts_and_counts_agree(db):
    _seed_due(db)
    counts = loss_review_counts(db)
    assert counts == {"open": 1, "overdue": 1, "due_for_recheck": 1}
    assert scoreboard(db, today=date.today())["loss_reviews"] == counts


# ── A7: AI Brief line ───────────────────────────────────────────────────────


def _portfolio_context(db, language):
    cb = ContextBuilder.__new__(ContextBuilder)
    cb._db, cb._aia, cb._language = db, {}, language
    with patch("src.services.ai_advisor.context_builder.build_context_allocation",
               return_value={"top": [], "excluded": []}), \
         patch.object(ContextBuilder, "_build_performance_context", return_value=""):
        return cb.build_portfolio_context(detail="summary")


def test_brief_line_only_when_something_is_due(db):
    assert "Loss reviews" not in _portfolio_context(db, "en")
    _seed_due(db)
    text = _portfolio_context(db, "en")
    assert "- Loss reviews: 1 open review(s) overdue, 1 ruling(s) due for re-check" in text
    assert "110020" not in text and "900001" not in text
    assert "亏损复盘：1 项逾期未裁决，1 项裁决已到复核日" in _portfolio_context(db, "zh-CN")
