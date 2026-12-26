"""Loss-review loop routes (docs/api-specs/loss-review-loop.md A2/A5/A6, Section C 7 and 10).

In-memory DuckDB from schema.sql behind a get_db override; synthetic persona funds only.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from tests.services._loss_review_helpers import (
    FUND_A, FUND_B, FUND_C, days_ago, full_row, insert_holding, insert_review, make_db,
    patch_fx,
)

BASE = "/reviews/value-trap"
ANSWERS = ("Index thesis intact.", "A tracking error above 1% would break it.", "Yes, at this price.")
NEW_RULING = {
    "thesis_restated": "Re-checked: still intact.",
    "falsification_check": "Tracking error still under 0.3%.",
    "would_buy_today": "Yes.",
    "ruling": "hold_with_thesis",
    "next_review_date": days_ago(-60).isoformat(),
    "linkage_ack": True,
}


@pytest.fixture
def client(monkeypatch):
    patch_fx(monkeypatch)
    conn = make_db()
    app.dependency_overrides[get_db] = lambda: conn
    yield TestClient(app), conn
    app.dependency_overrides.clear()
    conn.close()


def _ruled(conn, asset_id=FUND_A, **kw):
    return insert_review(conn, asset_id, ruling="trim", answers=ANSWERS,
                         ruled_at=datetime.now() - timedelta(days=70), return_pct=-31.0, **kw)


# ── A2: scan runs ───────────────────────────────────────────────────────────


def test_latest_scan_is_null_until_a_scan_runs_then_returns_it(client):
    tc, conn = client
    assert tc.get(f"{BASE}/scans/latest").json() is None
    insert_holding(conn, FUND_A, -30.0)
    body = tc.post(f"{BASE}/scan").json()
    assert body["opened"] == 1 and isinstance(body["scan_id"], int)
    latest = tc.get(f"{BASE}/scans/latest").json()
    assert (latest["id"], latest["trigger"], latest["evaluated"], latest["opened"]) == (
        body["scan_id"], "manual", 1, 1)
    assert latest["error"] is None and latest["started_at"] and latest["finished_at"]


def test_status_vocabulary(client):
    tc, _ = client
    for status in ("open", "ruled", "resolved", "due", "all"):
        assert tc.get(BASE, params={"status": status}).status_code == 200
    assert tc.get(BASE, params={"status": "closed"}).status_code == 422


# ── C7: readable rulings, re-rule never overwrites ──────────────────────────


def test_detail_returns_the_three_answers(client):
    tc, conn = client
    insert_holding(conn, FUND_A, -30.0)
    review_id = _ruled(conn)
    body = tc.get(f"{BASE}/{review_id}").json()
    assert (body["thesis_restated"], body["falsification_check"], body["would_buy_today"]) == ANSWERS
    assert body["ruling"] == "trim" and body["recheck_due"] is True
    assert tc.get(f"{BASE}/999999").status_code == 404


def test_put_on_a_ruled_review_is_refused_and_leaves_it_byte_identical(client):
    tc, conn = client
    insert_holding(conn, FUND_A, -30.0)
    review_id = _ruled(conn)
    before = full_row(conn, review_id)
    resp = tc.put(f"{BASE}/{review_id}", json=NEW_RULING)
    assert resp.status_code == 409
    assert full_row(conn, review_id) == before


def test_rerule_creates_a_new_row_and_the_old_one_is_byte_identical(client):
    tc, conn = client
    insert_holding(conn, FUND_A, -28.0)
    old_id = _ruled(conn)
    before = full_row(conn, old_id)

    resp = tc.post(f"{BASE}/{old_id}/rerule", json=NEW_RULING)
    assert resp.status_code == 200, resp.text
    new = resp.json()
    assert new["id"] != old_id
    assert (new["status"], new["ruling"], new["thesis_restated"]) == (
        "ruled", "hold_with_thesis", NEW_RULING["thesis_restated"])
    assert new["unrealized_return_pct"] == pytest.approx(-28.0)   # return at this ruling
    assert new["next_trigger_threshold_pct"] == pytest.approx(-35.0)
    assert new["since_ruling"]["trades_since"] == 0
    assert full_row(conn, old_id) == before
    assert conn.execute("SELECT COUNT(*) FROM value_trap_reviews").fetchone()[0] == 2
    # The old ruling is superseded: no longer due, and cannot be re-ruled again.
    assert tc.get(f"{BASE}/{old_id}").json()["recheck_due"] is False
    assert tc.post(f"{BASE}/{old_id}/rerule", json=NEW_RULING).status_code == 409


def test_rerule_refuses_open_and_no_longer_held(client):
    tc, conn = client
    insert_holding(conn, FUND_A, -30.0)
    open_id = insert_review(conn, FUND_A)
    gone_id = _ruled(conn, FUND_B)          # FUND_B has no holding
    assert tc.post(f"{BASE}/{open_id}/rerule", json=NEW_RULING).status_code == 409
    assert tc.post(f"{BASE}/{gone_id}/rerule", json=NEW_RULING).status_code == 409
    assert tc.post(f"{BASE}/999999/rerule", json=NEW_RULING).status_code == 404


def test_put_on_an_open_review_still_rules_it(client):
    tc, conn = client
    insert_holding(conn, FUND_A, -30.0)
    review_id = insert_review(conn, FUND_A)
    body = tc.put(f"{BASE}/{review_id}", json=NEW_RULING).json()
    assert (body["id"], body["status"], body["ruling"]) == (review_id, "ruled", "hold_with_thesis")
    assert body["since_ruling"]["return_at_ruling_pct"] == pytest.approx(-30.0)


# ── A6: stale price ─────────────────────────────────────────────────────────


def test_stale_refusal_names_the_last_price_date(client):
    tc, conn = client
    stale_on = days_ago(20)
    insert_holding(conn, FUND_A, -30.0, snapshot=stale_on)
    review_id = insert_review(conn, FUND_A)
    resp = tc.put(f"{BASE}/{review_id}", json=NEW_RULING)
    assert resp.status_code == 422
    assert stale_on.isoformat() in resp.json()["detail"]
    assert "stale" in resp.json()["detail"]
    assert full_row(conn, review_id)[3] == "open"


# ── C10: no GET writes ──────────────────────────────────────────────────────

_WATCHED = ("value_trap_reviews", "value_trap_scans", "data_fixes", "ruling_deferred_events",
            "holdings", "transactions")


def _snapshot(conn):
    return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in _WATCHED}


def test_no_get_writes(client):
    tc, conn = client
    insert_holding(conn, FUND_A, -40.0)
    insert_holding(conn, FUND_B, -40.0, snapshot=days_ago(30))   # stale: a scan would log it
    insert_holding(conn, FUND_C, -5.0)                            # recovered: a scan would resolve
    open_id = insert_review(conn, FUND_A, opened_at=datetime.now() - timedelta(days=20))
    insert_review(conn, FUND_C)
    ruled_id = _ruled(conn, FUND_B)
    conn.execute(
        "INSERT INTO value_trap_scans (started_at, finished_at, trigger) "
        "VALUES (CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, 'sync')"
    )
    before = _snapshot(conn)

    urls = [f"{BASE}?status={s}" for s in ("open", "ruled", "resolved", "due", "all")] + [
        f"{BASE}/{open_id}", f"{BASE}/{ruled_id}", f"{BASE}/scans/latest",
        f"{BASE}/pending-count", f"{BASE}/{open_id}/context",
        "/advisor/reviews/scoreboard", "/decisions/alerts",
    ]
    for url in urls:
        assert tc.get(url).status_code == 200, url
    assert _snapshot(conn) == before
    assert tc.get(f"{BASE}/pending-count").json() == {"open": 2, "overdue": 1}
