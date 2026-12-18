"""One definition of a decision and one hit rate (Program RVW D3).

Synthetic rows only, on an in-memory database. Covers:
  - hit_rate(): neutral beside the rate, never in it; None (not 0) with no decisive verdict
  - the scope predicate, leg by leg, including the importer patterns it must exclude
  - schema adaptation for older/minimal databases
  - the former hit-rate call sites agree on one dataset
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import decision_definitions as dd
from src.services.decision_definitions import (
    VERDICT_DECISIVE,
    HitRate,
    decision_scope_for,
    decision_scope_sql,
    decision_summary,
    decision_verdict_counts,
    hit_rate,
)

AUTO = "auto: price-based verdict at +30d"


# ── hit_rate ────────────────────────────────────────────────────────────────


def test_hit_rate_excludes_neutral_from_the_denominator():
    hr = hit_rate({"good_call": 1, "regret": 1, "neutral": 8})
    assert hr == HitRate(good_calls=1, decisive=2, neutral=8, rate=50.0)


def test_hit_rate_is_none_not_zero_without_decisive_verdicts():
    assert hit_rate({}).rate is None
    assert hit_rate({"neutral": 5}).rate is None
    assert hit_rate({"good_call": None, "regret": 0}).rate is None


def test_hit_rate_counts_all_four_decisive_verdicts():
    hr = hit_rate({"good_call": 1, "regret": 1, "missed_opportunity": 1, "bullet_dodged": 3})
    assert hr.decisive == 6
    assert hr.rate == 16.7


def test_hit_rate_zero_is_a_real_zero():
    """Decisive verdicts but no good call: 0.0 is a measurement, not missing data."""
    assert hit_rate({"regret": 2}).rate == 0.0


def test_as_dict_shape():
    assert hit_rate({"good_call": 1, "neutral": 1}).as_dict() == {
        "rate": 100.0, "good_calls": 1, "decisive": 1, "neutral": 1,
    }


def test_verdict_vocabulary_matches_the_writers():
    """The verdict strings are the ones decision_scorer writes and /verify accepts."""
    from src.api.routes.ai_advisor import _VALID_VERDICTS
    from src.services import decision_scorer as ds

    assert set(VERDICT_DECISIVE) == {
        ds.VERDICT_GOOD_CALL, ds.VERDICT_REGRET, ds.VERDICT_MISSED_OPPORTUNITY, ds.VERDICT_BULLET_DODGED,
    }
    assert set(dd.VERDICTS_ALL) == set(_VALID_VERDICTS)
    assert dd.VERDICT_NEUTRAL == ds.VERDICT_NEUTRAL


def test_auto_marker_matches_the_scorer():
    import inspect

    from src.services import decision_scorer as ds

    assert f"verification_result = '{AUTO}'" in inspect.getsource(ds.score_all_trades)
    assert AUTO.startswith(dd.AUTO_VERDICT_PREFIX)


# ── Scope predicate ─────────────────────────────────────────────────────────


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    # Added by DatabaseConnector.run_migrations on real databases.
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS linked_memo_id INTEGER")
    yield conn
    conn.close()


_next_tx = iter(range(1000, 2000))


def _tx(db, memo: str) -> int:
    tx_id = next(_next_tx)
    db.execute(
        """
        INSERT INTO transactions (id, transaction_date, asset_id, transaction_type, quantity,
                                  price_unit, amount_gross, amount_net, currency, source_system, memo)
        VALUES (?, DATE '2026-05-01', 'US_STK_SYN', 'Buy', 1, 10, 10, -10, 'USD', 'SYN', ?)
        """,
        [tx_id, memo],
    )
    return tx_id


def _trade(db, label: str, *, log_date: date = date(2026, 5, 1), **cols) -> None:
    cols = {"asset_id": "US_STK_SYN", "action": "Buy", "asset_name": label, **cols}
    names = ["log_date", *cols]
    db.execute(
        f"INSERT INTO trade_logs ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
        [log_date, *cols.values()],
    )


def _in_scope(db) -> set[str]:
    rows = db.execute(f"SELECT asset_name FROM trade_logs t WHERE {decision_scope_for(db, 't')}").fetchall()
    return {r[0] for r in rows}


def test_scope_cases(db):
    _trade(db, "imported_fill_nothing", linked_transaction_id=_tx(db, ""), verification_status="verified")
    _trade(db, "memo_linked", linked_memo_id=7, suggestion_source="manual")
    _trade(db, "owner_reasoned", suggestion_source="manual", decision_reason="trim after the target was met")
    _trade(db, "owner_verdict", verdict="regret", verification_result="sold too early",
           verification_status="verified")
    _trade(db, "owner_narrative_label_pending", verification_result="judged in words",
           verification_status="pending_window")
    _trade(db, "auto_neutral_only", verdict="neutral", verification_result=AUTO, verification_status="verified")
    _trade(db, "auto_neutral_with_memo", verdict="neutral", verification_result=AUTO, linked_memo_id=8)
    _trade(db, "auto_neutral_with_reason", verdict="neutral", verification_result=AUTO,
           suggestion_source="manual", decision_reason="monthly plan buy")
    _trade(db, "importer_placeholder_imported", suggestion_source="imported",
           decision_reason="SYN BROKER DESC", linked_transaction_id=_tx(db, "SYN BROKER DESC"))
    _trade(db, "importer_placeholder_relabelled", suggestion_source="memo",
           decision_reason="SYN LEDGER MEMO", linked_transaction_id=_tx(db, "SYN LEDGER MEMO"))
    _trade(db, "imported_unlinked_reason", suggestion_source="imported", decision_reason="SYN LEDGER MEMO")
    _trade(db, "owner_reason_on_linked_trade", suggestion_source="memo",
           decision_reason="owner typed a different reason", linked_transaction_id=_tx(db, "SYN BROKER DESC"))
    _trade(db, "blank_reason", suggestion_source="manual", decision_reason="   ")

    assert _in_scope(db) == {
        "memo_linked",
        "owner_reasoned",
        "owner_verdict",
        "owner_narrative_label_pending",
        "auto_neutral_with_memo",
        "auto_neutral_with_reason",
        "owner_reason_on_linked_trade",
    }


def test_scope_adapts_to_a_minimal_schema():
    """No linked_memo_id column and no transactions table: the predicate still runs."""
    conn = DatabaseConnector(":memory:")
    conn.execute(
        """
        CREATE TABLE trade_logs (
            id INTEGER, log_date DATE, asset_id VARCHAR, action VARCHAR, asset_name VARCHAR,
            decision_reason TEXT, suggestion_source VARCHAR, verification_result VARCHAR,
            verdict VARCHAR
        )
        """
    )
    conn.execute("INSERT INTO trade_logs VALUES (1, DATE '2026-05-01', 'X', 'Buy', 'a', 'why', 'manual', NULL, NULL)")
    conn.execute("INSERT INTO trade_logs VALUES (2, DATE '2026-05-01', 'X', 'Buy', 'b', NULL, NULL, 'auto: x', 'neutral')")

    scope = decision_scope_for(conn, "t")
    assert "linked_memo_id" not in scope and "transactions" not in scope
    assert conn.execute(f"SELECT asset_name FROM trade_logs t WHERE {scope}").fetchall() == [("a",)]
    conn.close()


def test_full_predicate_names_every_leg():
    sql = decision_scope_sql("tl")
    assert "tl.linked_memo_id IS NOT NULL" in sql
    assert "transactions" in sql and "tl.decision_reason" in sql
    assert "'auto:%'" in sql


def test_verdict_counts_respect_the_window(db):
    _trade(db, "in", log_date=date(2026, 5, 1), verdict="good_call", verification_result="ok")
    _trade(db, "before", log_date=date(2026, 1, 1), verdict="regret", verification_result="bad")
    _trade(db, "unjudged", log_date=date(2026, 5, 2), suggestion_source="manual", decision_reason="r")
    _trade(db, "not_a_decision", log_date=date(2026, 5, 3), verdict="regret", verification_result=AUTO)

    window = decision_verdict_counts(db, start=date(2026, 4, 1), end=date(2026, 6, 1))
    assert window["decisions"] == 2
    assert window["unjudged"] == 1
    assert window["good_call"] == 1 and window["regret"] == 0

    everything = decision_verdict_counts(db)
    assert everything["decisions"] == 3
    assert hit_rate(everything).rate == 50.0


# ── Same data, same hit rate on every surface ───────────────────────────────


def test_former_hit_rate_call_sites_agree(db):
    """The verification report, the funnel (backend block and the frontend's own
    formula from its counts), the leaderboard, decision_summary and the Decisions log
    report one rate. Before RVW they gave 3 different numbers for this data."""
    from fastapi.testclient import TestClient

    from src.api.dependencies import get_db
    from src.api.main import app
    from src.services.decision_scorer import compute_adoption_funnel, compute_leaderboard
    from src.services.verification_service import compute_verification_report

    db.execute(
        "INSERT INTO strategy_memos (memo_date, title, strategic_bias, key_directives, source_file) "
        "VALUES (DATE '2026-04-20', 'SYN plan', 'neutral', '[\"buy SYN on dips\"]', 'syn.md')"
    )
    # Decisions, all attributed to the memo (one leaderboard source).
    for verdict in ("good_call", "good_call", "regret", "bullet_dodged", "neutral", "neutral", "neutral"):
        _trade(db, verdict, suggestion_source="memo", decision_reason="per the SYN plan",
               verdict=verdict, verification_result="owner review")
    # Not decisions: imported fills with auto verdicts. Counting them would move every rate.
    for verdict in ("regret", "regret", "missed_opportunity", "neutral"):
        _trade(db, f"auto_{verdict}", verdict=verdict, verification_result=AUTO,
               linked_transaction_id=_tx(db, ""))

    expected = {"rate": 50.0, "good_calls": 2, "decisive": 4, "neutral": 3}

    report = compute_verification_report(db, persist=False)
    assert report["decision_hit_rate"] == expected
    assert report["verdict_hit_rate"] == 50.0
    assert (report["good_calls"], report["total_scored"]) == (2, 4)

    funnel = compute_adoption_funnel(db)
    assert funnel["decision_hit_rate"] == expected
    frontend_decisive = funnel["good_call"] + funnel["regret"] + funnel["missed_opportunity"] + funnel["bullet_dodged"]
    assert round(funnel["good_call"] / frontend_decisive * 100, 1) == 50.0

    leaderboard = compute_leaderboard(db)
    assert len(leaderboard) == 1
    assert leaderboard[0]["hit_rate"] == 50.0
    assert (leaderboard[0]["decisive"], leaderboard[0]["neutral"]) == (4, 3)

    # GET /decisions/stats (removed in Program RVW WS-8) served decision_summary();
    # the Decisions log serves the same block.
    summary = decision_summary(db)
    assert summary["decision_hit_rate"] == expected
    assert summary["decision_count"] == 7
    app.dependency_overrides[get_db] = lambda: db
    try:
        log = TestClient(app).get("/advisor/decisions").json()
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert log["summary"]["hit_rate"] == expected
    assert log["total"] == 7


def test_scope_is_shared_by_the_breakdown_and_the_decision_count(db):
    this_month = date.today().replace(day=1)
    _trade(db, "d1", log_date=this_month, verdict="good_call", verification_result="ok")
    _trade(db, "auto", log_date=this_month, verdict="regret", verification_result=AUTO)
    _trade(db, "old", log_date=this_month - timedelta(days=500), verdict="regret", verification_result="bad")

    from src.services.verification_service import compute_verification_report

    report = compute_verification_report(db, persist=False)
    assert report["decision_count"] == 2
    assert len(report["verdict_breakdown"]) == 1
    assert report["verdict_breakdown"][0]["total_scored"] == 1
