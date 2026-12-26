"""Mistakes-log proposals (docs/api-specs/mistakes-log.md "Proposals", Section D 5).

Rule ``hold_then_deeper_loss``: a hold ruling whose position is, at a fresh price, at least one
loss rung (escalation_step_pp, 10 pp in the pinned config) below the return at the ruling.
In-memory DuckDB from schema.sql; synthetic persona funds and invented returns only.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from src.services.mistakes_proposals import (
    RULE_HOLD_THEN_DEEPER_LOSS,
    dismiss_proposal,
    list_proposals,
    loss_review_candidates,
    restore_proposal,
)
from src.services.north_star import create_unforced_error, soft_delete_unforced_error
from tests.services._loss_review_helpers import (
    CFG, FUND_A, FUND_B, FUND_C, FUND_D, days_ago, insert_holding, insert_review, make_db,
    patch_fx,
)

RULED_AT = datetime.now() - timedelta(days=40)


@pytest.fixture
def db(monkeypatch):
    patch_fx(monkeypatch)
    conn = make_db()
    yield conn
    conn.close()


def _hold(db, fund, *, at_ruling=-30.0, now=-42.0, ruled_at=RULED_AT, ruling="hold_with_thesis",
          snapshot=None):
    insert_holding(db, fund, now, snapshot=snapshot)
    return insert_review(db, fund, ruling=ruling, ruled_at=ruled_at, return_pct=at_ruling)


def _keys(db):
    return [p["source_key"] for p in list_proposals(db, cfg=CFG)["proposals"]]


def test_hold_with_a_loss_one_rung_deeper_is_proposed_with_its_facts(db):
    review_id = _hold(db, FUND_A, at_ruling=-30.0, now=-42.0)
    body = list_proposals(db, cfg=CFG)
    assert body["sources"] == {
        "loss_review": {"rule": RULE_HOLD_THEN_DEEPER_LOSS, "min_further_drop_pp": 10.0},
        "ai_review": {"rule": "review_mistake_item", "reviews_read": 0},
    }
    [p] = body["proposals"]
    assert (p["source_type"], p["source_id"], p["source_key"], p["rule"], p["text"]) == (
        "loss_review", review_id, str(review_id), RULE_HOLD_THEN_DEEPER_LOSS, None)
    assert p["suggested_date"] == RULED_AT.date().isoformat()
    lr = p["loss_review"]
    assert (lr["review_id"], lr["asset_id"], lr["ruling"], lr["return_at_ruling_pct"]) == (
        review_id, FUND_A, "hold_with_thesis", -30.0)
    assert lr["return_now_pct"] == pytest.approx(-42.0, abs=0.01)


def test_rule_is_conservative(db):
    _hold(db, FUND_A, at_ruling=-30.0, now=-35.0)                 # only 5 pp deeper
    _hold(db, FUND_B, at_ruling=-30.0, now=-45.0, ruling="trim")  # owner acted on it
    _hold(db, FUND_C, at_ruling=-30.0, now=-45.0, snapshot=days_ago(30))  # stale price
    insert_review(db, FUND_D, ruling="hold_with_thesis", ruled_at=RULED_AT, return_pct=-30.0)
    # FUND_D: no holding left → not held → return now unknown
    assert _keys(db) == []


def test_a_later_trim_ruling_supersedes_the_hold(db):
    _hold(db, FUND_A, at_ruling=-30.0, now=-45.0, ruled_at=RULED_AT)
    insert_review(db, FUND_A, ruling="trim", ruled_at=RULED_AT + timedelta(days=20),
                  return_pct=-40.0, opened_at=RULED_AT + timedelta(days=19))
    assert _keys(db) == []


def test_only_the_newest_hold_per_asset_is_proposed(db):
    old = _hold(db, FUND_A, at_ruling=-26.0, now=-48.0, ruled_at=RULED_AT)
    new = insert_review(db, FUND_A, ruling="hold_with_thesis",
                        ruled_at=RULED_AT + timedelta(days=10), return_pct=-36.0,
                        opened_at=RULED_AT + timedelta(days=9))
    assert _keys(db) == [str(new)]
    assert str(old) not in _keys(db)


def test_accepted_proposals_disappear_even_after_the_entry_is_deleted(db):
    review_id = _hold(db, FUND_A)
    assert _keys(db) == [str(review_id)]
    entry = create_unforced_error(db, error_date=RULED_AT.date().isoformat(),
                                  description="Held through a deeper loss",
                                  source_type="loss_review", source_id=review_id)
    assert (entry["source_type"], entry["source_id"]) == ("loss_review", review_id)
    assert _keys(db) == []
    soft_delete_unforced_error(db, entry["id"])
    assert _keys(db) == []


def test_dismissed_proposals_stay_gone_and_dismiss_is_idempotent(db):
    review_id = _hold(db, FUND_A)
    first = dismiss_proposal(db, "loss_review", str(review_id))
    again = dismiss_proposal(db, "loss_review", f" {review_id} ")
    assert first["dismissed_at"] == again["dismissed_at"]
    assert db.execute("SELECT COUNT(*) FROM unforced_error_dismissals").fetchone()[0] == 1
    assert _keys(db) == []
    for bad in (("chat", "1"), ("loss_review", "  "), ("loss_review", "k" * 101)):
        with pytest.raises(ValueError):
            dismiss_proposal(db, *bad)


def test_restoring_a_dismissal_offers_the_proposal_again_and_is_idempotent(db):
    review_id = _hold(db, FUND_A)
    dismiss_proposal(db, "loss_review", str(review_id))
    assert _keys(db) == []

    key = {"source_type": "loss_review", "source_key": str(review_id)}
    assert restore_proposal(db, "loss_review", f" {review_id} ") == {**key, "restored": True}
    assert _keys(db) == [str(review_id)]
    assert list_proposals(db, cfg=CFG)["dismissed"] == []
    assert restore_proposal(db, "loss_review", str(review_id)) == {**key, "restored": False}


def test_restore_removes_only_its_own_dismissal(db):
    _hold(db, FUND_A)
    for source_type, key in (("loss_review", "7"), ("loss_review", "8"), ("ai_review", "7")):
        dismiss_proposal(db, source_type, key)
    restore_proposal(db, "loss_review", "7")
    left = {(d["source_type"], d["source_key"]) for d in list_proposals(db, cfg=CFG)["dismissed"]}
    assert left == {("loss_review", "8"), ("ai_review", "7")}


@pytest.mark.parametrize("bad", [("chat", "1"), (None, "1"), ("loss_review", "  "),
                                 ("loss_review", None), ("ai_review", "k" * 101)])
def test_restore_rejects_what_dismiss_rejects(db, bad):
    for call in (dismiss_proposal, restore_proposal):
        with pytest.raises(ValueError):
            call(db, *bad)


def test_dismissed_list_carries_the_hidden_proposal_newest_first(db):
    first, second = _hold(db, FUND_A), _hold(db, FUND_B, now=-50.0)
    offered = {p["source_key"]: p for p in list_proposals(db, cfg=CFG)["proposals"]}
    for i, review_id in enumerate((first, second)):
        dismiss_proposal(db, "loss_review", str(review_id))
        db.execute("UPDATE unforced_error_dismissals SET dismissed_at = ? WHERE source_key = ?",
                   [datetime(2026, 11, 1 + i, 9), str(review_id)])
    body = list_proposals(db, cfg=CFG)
    assert body["proposals"] == []
    assert body["dismissed"] == [
        {"source_type": "loss_review", "source_id": i, "source_key": str(i), "dismissed_at": at,
         "still_eligible": True, "proposal": offered[str(i)]}
        for i, at in ((second, "2026-11-02 09:00:00"), (first, "2026-11-01 09:00:00"))
    ]


def test_a_dismissal_whose_rule_no_longer_holds_stays_listed_without_a_proposal(db):
    recovered = _hold(db, FUND_A, at_ruling=-30.0, now=-31.0)
    dismiss_proposal(db, "loss_review", str(recovered))
    dismiss_proposal(db, "loss_review", "not-a-number")
    dismiss_proposal(db, "ai_review", "41:0123456789ab")   # that review is not in the database
    rows = {d["source_key"]: d for d in list_proposals(db, cfg=CFG)["dismissed"]}
    assert {k: d["source_id"] for k, d in rows.items()} == {
        str(recovered): recovered, "not-a-number": None, "41:0123456789ab": 41}
    assert all(d["proposal"] is None and d["still_eligible"] is False for d in rows.values())
    restore_proposal(db, "loss_review", str(recovered))
    assert _keys(db) == []


def test_a_dismissed_proposal_logged_by_another_route_is_not_eligible(db):
    review_id = _hold(db, FUND_A)
    dismiss_proposal(db, "loss_review", str(review_id))
    create_unforced_error(db, error_date=RULED_AT.date().isoformat(), description="Logged from the ruling",
                          source_type="loss_review", source_id=review_id)
    [row] = list_proposals(db, cfg=CFG)["dismissed"]
    assert row["still_eligible"] is False and row["proposal"]["source_id"] == review_id
    restore_proposal(db, "loss_review", str(review_id))
    assert _keys(db) == []


def test_proposals_read_only(db):
    dismiss_proposal(db, "loss_review", str(_hold(db, FUND_B)))
    _hold(db, FUND_A)
    tables = ("unforced_errors", "unforced_error_dismissals", "value_trap_reviews",
              "value_trap_scans", "holdings")
    before = {t: db.execute(f"SELECT * FROM {t} ORDER BY ALL").fetchall() for t in tables}
    list_proposals(db, cfg=CFG)
    assert {t: db.execute(f"SELECT * FROM {t} ORDER BY ALL").fetchall() for t in tables} == before


def test_pure_rule_boundary_and_order():
    def row(i, asset, then, now, ruled_at):
        return {"id": i, "asset_id": asset, "asset_name": f"Fund {asset[-6:]}", "status": "ruled",
                "ruling": "hold_with_thesis", "ruled_at": ruled_at,
                "since_ruling": {"return_at_ruling_pct": then, "return_now_pct": now}}
    rows = [
        row(1, FUND_A, -30.0, -40.0, "2026-09-01 10:00:00"),   # exactly one rung: proposed
        row(2, FUND_B, -30.0, -39.99, "2026-10-01 10:00:00"),  # just short: not proposed
        row(3, FUND_C, None, -50.0, "2026-10-02 10:00:00"),    # return at ruling unknown
        row(4, FUND_D, -27.0, -45.0, "2026-10-05 10:00:00"),
    ]
    out = loss_review_candidates(rows, 10.0)
    assert [p["source_id"] for p in out] == [4, 1]  # newest ruling first


# --- AI reviews: rule review_mistake_item -------------------------------------------------

def _reviews_table(db):
    """ai_reports comes from migration 008, not schema.sql: the columns the proposals read."""
    db.execute("CREATE TABLE IF NOT EXISTS ai_reports (id INTEGER PRIMARY KEY, "
               "report_type VARCHAR NOT NULL, title VARCHAR, content_json VARCHAR NOT NULL, "
               "period_start DATE, period_end DATE, created_at TIMESTAMP)")


def _review(db, report_id, mistakes, *, report_type="review", created="2026-10-31 09:00:00"):
    import json
    content = {"lessons_learned": {"narrative": "n", "lessons": ["a lesson"], "mistakes": mistakes}}
    db.execute("INSERT INTO ai_reports VALUES (?, ?, 'Persona review', ?, '2026-10-01', "
               "'2026-10-31', ?)", [report_id, report_type, json.dumps(content), created])


def _ai(db):
    return [p for p in list_proposals(db, cfg=CFG)["proposals"] if p["source_type"] == "ai_review"]


def test_review_mistake_items_are_proposed_with_their_text_date_and_review(db):
    _reviews_table(db)
    _review(db, 41, [
        {"text": "Added to Persona Fund A above the memo's position cap", "date": "2026-10-14",
         "assets": [FUND_A]},
        "Skipped the pre-trade checklist",          # plain string, no date
        {"text": "  "}, 7,                          # empty and malformed items are ignored
    ])
    _review(db, 42, [{"text": "A brief is not a review"}], report_type="brief")
    body = list_proposals(db, cfg=CFG)
    assert body["sources"]["ai_review"] == {"rule": "review_mistake_item", "reviews_read": 1}
    first, second = _ai(db)
    assert (first["source_id"], first["rule"], first["text"], first["suggested_date"]) == (
        41, "review_mistake_item", "Added to Persona Fund A above the memo's position cap",
        "2026-10-14")
    assert first["source_key"].startswith("41:") and first["source_key"] != second["source_key"]
    assert first["ai_review"] == {"report_id": 41, "period_start": "2026-10-01",
                                  "period_end": "2026-10-31", "assets": [FUND_A]}
    assert first["loss_review"] is None
    assert second["suggested_date"] == "2026-10-31"     # no date given: the period end


def test_review_without_a_mistakes_list_proposes_nothing(db):
    _reviews_table(db)
    db.execute("INSERT INTO ai_reports VALUES (43, 'review', 'Old review', "
               "'{\"lessons_learned\": {\"lessons\": [\"x\"]}}', NULL, NULL, NULL), "
               "(44, 'review', 'Unreadable', 'not json', NULL, NULL, NULL)")
    assert _ai(db) == []


def test_accepted_or_dismissed_review_mistakes_are_not_proposed_again(db):
    _reviews_table(db)
    _review(db, 45, [{"text": "Sold on a headline"}, {"text": "Bought without a thesis"}])
    sold, bought = _ai(db)
    create_unforced_error(db, error_date="2026-10-20", description=sold["text"],
                          source_type="ai_review", source_id=45, source_key=sold["source_key"])
    dismiss_proposal(db, "ai_review", bought["source_key"])
    assert _ai(db) == []
    [row] = list_proposals(db, cfg=CFG)["dismissed"]
    assert (row["source_id"], row["still_eligible"], row["proposal"]) == (45, True, bought)
    restore_proposal(db, "ai_review", bought["source_key"])
    assert _ai(db) == [bought]


def test_only_the_newest_reviews_are_read(db):
    from src.services.mistakes_proposals import AI_REVIEW_SCAN_LIMIT
    _reviews_table(db)
    for i in range(AI_REVIEW_SCAN_LIMIT + 1):
        _review(db, 100 + i, [{"text": f"Mistake {i}"}], created=f"2026-09-{i + 1:02d} 09:00:00")
    texts = [p["text"] for p in _ai(db)]
    assert len(texts) == AI_REVIEW_SCAN_LIMIT and "Mistake 0" not in texts
    assert texts[0] == f"Mistake {AI_REVIEW_SCAN_LIMIT}"
