"""decision_definitions helpers added for the Decisions log and Reviews scoreboard (Program RVW WS-3/4).

Synthetic rows only, on an in-memory database:
  - the verdict window (maturity) rule, its SQL cutoff form, and that the writers use the same 30 days
  - who judged a trade (verdict_by_sql) agrees with owner_verdict_sql
  - decision_verdict_queue counts awaiting / due over the decision scope only
  - owner_reason_for keeps the importer exclusions of the scope's reason leg
"""
from __future__ import annotations

import inspect
from datetime import date, timedelta

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import decision_definitions as dd

AUTO = "auto: price-based verdict at +30d"


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS linked_memo_id INTEGER")
    yield conn
    conn.close()


def _trade(db, label: str, *, log_date: date = date(2026, 5, 1), **cols) -> None:
    cols = {"asset_id": "110020", "action": "Buy", "asset_name": label, **cols}
    names = ["log_date", *cols]
    db.execute(
        f"INSERT INTO trade_logs ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
        [log_date, *cols.values()],
    )


# ── Verdict window ──────────────────────────────────────────────────────────


def test_window_passes_on_day_thirty():
    traded = date(2026, 5, 1)
    assert dd.verdict_window_passed(traded, traded + timedelta(days=29)) is False
    assert dd.verdict_window_passed(traded, traded + timedelta(days=30)) is True
    assert dd.verdict_window_passed(traded, traded + timedelta(days=400)) is True


@pytest.mark.parametrize("age", [0, 1, 29, 30, 31, 365])
def test_sql_cutoff_is_the_same_rule(age):
    today = date(2026, 6, 15)
    traded = today - timedelta(days=age)
    assert (traded <= dd.verdict_due_cutoff(today)) == dd.verdict_window_passed(traded, today)


def test_writers_use_the_same_window():
    """The scorer's maturity gate and the pending-verification list use these 30 days,
    read from the one constant (BACKLOG P7 item 3): no second hard-coded window."""
    from src.api.routes import ai_advisor
    from src.services import decision_scorer as ds

    assert dd.VERDICT_WINDOW_DAYS == 30
    assert ds.VERDICT_WINDOW_DAYS is dd.VERDICT_WINDOW_DAYS
    all_src = inspect.getsource(ds.score_all_trades)
    single_src = inspect.getsource(ds.score_single_trade)
    assert "INTERVAL '{VERDICT_WINDOW_DAYS}' DAY" in all_src
    assert "days < VERDICT_WINDOW_DAYS" in single_src
    for src in (all_src, single_src):
        assert "INTERVAL '30'" not in src and "< 30" not in src
    assert "verdict_window_passed(" in inspect.getsource(ai_advisor.list_pending_verification)


# ── Who judged ──────────────────────────────────────────────────────────────


def test_verdict_by(db):
    _trade(db, "owner_label", verdict="regret", verification_result="sold too early")
    _trade(db, "owner_words_label_pending", verification_result="judged in words")
    _trade(db, "auto_marker", verdict="neutral", verification_result=AUTO)
    _trade(db, "legacy_label_no_text", verdict="good_call")
    _trade(db, "nothing")
    _trade(db, "blank_text", verification_result="   ")
    rows = dict(db.execute(f"SELECT asset_name, {dd.verdict_by_sql('t')} FROM trade_logs t").fetchall())
    assert rows == {
        "owner_label": "owner",
        "owner_words_label_pending": "owner",
        "auto_marker": "auto",
        "legacy_label_no_text": "auto",
        "nothing": None,
        "blank_text": None,
    }
    owner = {
        r[0] for r in db.execute(
            f"SELECT asset_name FROM trade_logs t WHERE {dd.owner_verdict_sql('t')}"
        ).fetchall()
    }
    assert owner == {k for k, v in rows.items() if v == dd.VERDICT_BY_OWNER}


# ── Queue counts ────────────────────────────────────────────────────────────


def test_verdict_queue_counts_decisions_only(db):
    today = date(2026, 6, 10)
    old, fresh = today - timedelta(days=45), today - timedelta(days=5)
    _trade(db, "due", log_date=old, suggestion_source="manual", decision_reason="trim on target")
    _trade(db, "awaiting", log_date=fresh, linked_memo_id=3)
    _trade(db, "judged", log_date=old, linked_memo_id=3, verdict="neutral", verification_result=AUTO)
    _trade(db, "words_only_due", log_date=old, verification_result="judged in words")
    _trade(db, "imported_fill_not_a_decision", log_date=old, suggestion_source="imported",
           decision_reason="SYN BROKER DESC")
    assert dd.decision_verdict_queue(db, today) == {
        "awaiting_verdict": 3, "due_for_verdict": 2, "due_not_verifiable": 0}
    # Same population as decision_verdict_counts' unjudged.
    assert dd.decision_verdict_counts(db)["unjudged"] == 3


def test_verdict_queue_on_an_empty_database(db):
    assert dd.decision_verdict_queue(db, date(2026, 6, 10)) == {
        "awaiting_verdict": 0, "due_for_verdict": 0, "due_not_verifiable": 0}


def test_owner_reason_for_matches_the_scope_leg(db):
    db.execute(
        "INSERT INTO transactions (id, transaction_date, asset_id, transaction_type, quantity, price_unit, "
        "amount_gross, amount_net, currency, source_system, memo) VALUES "
        "(9001, DATE '2026-05-01', '110020', 'Buy', 1, 10, 10, -10, 'CNY', 'SYN', 'SYN LEDGER MEMO')"
    )
    _trade(db, "typed", suggestion_source="manual", decision_reason="rebalance into bonds")
    _trade(db, "relabelled_importer", suggestion_source="memo", decision_reason="SYN LEDGER MEMO",
           linked_transaction_id=9001)
    _trade(db, "imported", suggestion_source="imported", decision_reason="anything")
    got = {
        r[0] for r in db.execute(
            f"SELECT asset_name FROM trade_logs t WHERE {dd.owner_reason_for(db, 't')}"
        ).fetchall()
    }
    assert got == {"typed"}


def test_due_counts_only_what_the_verify_form_accepts(db):
    """"Ready now" must be deliverable: unmatched decisions are verifiable directly,
    while verification_blocked rows are counted apart until reopened."""
    today = date(2026, 6, 10)
    old = today - timedelta(days=45)
    _trade(db, "ready", log_date=old, linked_memo_id=3, verification_status="pending")
    _trade(db, "ready_window", log_date=old, linked_memo_id=3, verification_status="pending_window")
    _trade(db, "unmatched", log_date=old, linked_memo_id=3, verification_status="unmatched")
    _trade(db, "blocked", log_date=old, linked_memo_id=3, verification_status="verification_blocked")
    assert dd.decision_verdict_queue(db, today) == {
        "awaiting_verdict": 4, "due_for_verdict": 3, "due_not_verifiable": 1}
