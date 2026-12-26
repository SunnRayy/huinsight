"""Mistakes-log routes (docs/api-specs/mistakes-log.md Section A, D 1-3, 5-7).

In-memory DuckDB from schema.sql behind a get_db override for the write paths; the GET
read-only test serves a temp file DB through a READ-ONLY connection, so any write fails.
Synthetic persona funds and invented values only.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector
from src.database.schema import bootstrap_database
from tests.services._loss_review_helpers import (
    FUND_A, FUND_B, insert_holding, insert_review, make_db, patch_fx,
)

BASE = "/north-star/unforced-errors"
RULED_AT = datetime.now() - timedelta(days=40)


@pytest.fixture
def client(monkeypatch):
    patch_fx(monkeypatch)
    monkeypatch.setattr("src.api.routes.north_star.mark_dirty", lambda: None)
    conn = make_db()
    app.dependency_overrides[get_db] = lambda: conn
    yield TestClient(app), conn
    app.dependency_overrides.clear()
    conn.close()


def _post(tc, **kw):
    body = {"error_date": "2026-10-12", "description": "Sold a core fund on a routine signal"}
    body.update(kw)
    return tc.post(BASE, json=body)


def test_create_and_list_every_field(client):
    tc, _ = client
    resp = _post(tc, est_cost_cny=900, root_cause="Skipped the valuation check",
                 linked_rule="Never sell a LOW-valuation core holding")
    assert resp.status_code == 200
    listed = tc.get(BASE).json()
    assert len(listed) == 1
    row = listed[0]
    assert (row["est_cost_cny"], row["root_cause"], row["linked_rule"], row["source_type"],
            row["deleted_at"]) == (900.0, "Skipped the valuation check",
                                   "Never sell a LOW-valuation core holding", None, None)
    assert _post(tc, description=" ").status_code == 422
    assert _post(tc, est_cost_cny=-1).status_code == 422
    assert _post(tc, linked_rule="r" * 201).status_code == 422


def test_patch_edits_only_sent_fields_and_keeps_cost_history(client):
    tc, _ = client
    eid = _post(tc, root_cause="Impulse").json()["id"]
    body = tc.patch(f"{BASE}/{eid}", json={"est_cost_cny": 1500}).json()
    assert body["root_cause"] == "Impulse"  # absent field untouched
    assert [(h["old"], h["new"]) for h in body["cost_edit_history"]] == [(None, 1500.0)]
    body = tc.patch(f"{BASE}/{eid}", json={
        "error_date": "2026-10-13", "description": "Edited", "est_cost_cny": 1500,
        "root_cause": "", "linked_rule": "Rule B",
    }).json()
    assert (body["error_date"], body["description"], body["root_cause"], body["linked_rule"]) == (
        "2026-10-13", "Edited", None, "Rule B")
    assert len(body["cost_edit_history"]) == 1  # unchanged cost: no new entry
    assert tc.patch(f"{BASE}/{eid}", json={"description": None}).status_code == 422
    assert tc.patch(f"{BASE}/99999", json={"est_cost_cny": 1}).status_code == 404


def test_delete_is_soft_hidden_from_list_and_panel_then_restorable(client):
    tc, conn = client
    keep = _post(tc, description="Kept").json()["id"]
    gone = _post(tc, description="Deleted").json()["id"]
    resp = tc.delete(f"{BASE}/{gone}")
    assert resp.status_code == 200 and resp.json()["deleted_at"]
    assert [r["id"] for r in tc.get(BASE).json()] == [keep]
    assert [r["id"] for r in tc.get("/north-star/panel").json()["unforced_errors"]] == [keep]
    assert conn.execute("SELECT COUNT(*) FROM unforced_errors").fetchone()[0] == 2
    assert tc.patch(f"{BASE}/{gone}", json={"description": "x"}).status_code == 404
    assert tc.delete(f"{BASE}/{gone}").status_code == 200  # idempotent
    restored = tc.post(f"{BASE}/{gone}/restore")
    assert restored.status_code == 200 and restored.json()["deleted_at"] is None
    assert {r["id"] for r in tc.get(BASE).json()} == {keep, gone}
    assert tc.delete(f"{BASE}/99999").status_code == 404
    assert tc.post(f"{BASE}/99999/restore").status_code == 404


def test_proposal_accept_records_origin_and_dismiss_hides(client):
    tc, conn = client
    insert_holding(conn, FUND_A, -42.0)
    rid_a = insert_review(conn, FUND_A, ruling="hold_with_thesis", ruled_at=RULED_AT,
                          return_pct=-30.0)
    insert_holding(conn, FUND_B, -45.0)
    rid_b = insert_review(conn, FUND_B, ruling="hold_with_thesis", ruled_at=RULED_AT,
                          return_pct=-31.0)
    body = tc.get(f"{BASE}/proposals").json()
    assert sorted(p["source_id"] for p in body["proposals"]) == sorted([rid_a, rid_b])
    assert body["sources"]["ai_review"] == {"rule": "review_mistake_item", "reviews_read": 0}

    accepted = _post(tc, description="Held through a deeper loss", source_type="loss_review",
                     source_id=rid_a)
    assert accepted.status_code == 200
    assert (accepted.json()["source_type"], accepted.json()["source_id"],
            accepted.json()["source_key"]) == ("loss_review", rid_a, str(rid_a))
    assert _post(tc, source_type="loss_review", source_id=rid_a).status_code == 409

    dismissed = tc.post(f"{BASE}/proposals/dismiss",
                        json={"source_type": "loss_review", "source_key": str(rid_b)})
    assert dismissed.status_code == 200
    assert tc.get(f"{BASE}/proposals").json()["proposals"] == []
    assert tc.post(f"{BASE}/proposals/dismiss",
                   json={"source_type": "nope", "source_key": "1"}).status_code == 422


def test_restore_undoes_a_dismissal_and_flushes(client, monkeypatch):
    tc, conn = client
    insert_holding(conn, FUND_A, -42.0)
    rid = insert_review(conn, FUND_A, ruling="hold_with_thesis", ruled_at=RULED_AT, return_pct=-30.0)
    key = {"source_type": "loss_review", "source_key": str(rid)}
    assert tc.get(f"{BASE}/proposals").json()["dismissed"] == []
    tc.post(f"{BASE}/proposals/dismiss", json=key)
    body = tc.get(f"{BASE}/proposals").json()
    assert body["proposals"] == []
    [hidden] = body["dismissed"]
    assert (hidden["source_id"], hidden["still_eligible"]) == (rid, True)
    assert hidden["dismissed_at"] and hidden["proposal"]["loss_review"]["asset_id"] == FUND_A

    flushed = []
    monkeypatch.setattr("src.api.routes.north_star.mark_dirty", lambda: flushed.append(1))
    # 200 also proves /{error_id}/restore does not take this path
    restored = tc.post(f"{BASE}/proposals/restore", json=key)
    assert (restored.status_code, restored.json()) == (200, {**key, "restored": True})
    assert flushed == [1]
    body = tc.get(f"{BASE}/proposals").json()
    assert [p["source_id"] for p in body["proposals"]] == [rid] and body["dismissed"] == []
    again = tc.post(f"{BASE}/proposals/restore", json=key)
    assert (again.status_code, again.json()["restored"]) == (200, False)


@pytest.mark.parametrize("body", [
    {"source_type": "nope", "source_key": "1"}, {"source_type": "loss_review", "source_key": "  "},
    {"source_type": "ai_review", "source_key": "k" * 101}, {"source_type": "loss_review"},
])
def test_restore_rejects_a_bad_key(client, body):
    tc, _ = client
    assert tc.post(f"{BASE}/proposals/restore", json=body).status_code == 422


def test_restore_failure_is_an_error_envelope(client, monkeypatch):
    def boom(*_args):
        raise RuntimeError("disk")
    monkeypatch.setattr("src.api.routes.north_star.restore_proposal", boom)
    resp = client[0].post(f"{BASE}/proposals/restore",
                          json={"source_type": "loss_review", "source_key": "1"})
    assert resp.status_code >= 500 and resp.json()["error"]


def test_loss_review_source_must_be_a_ruled_review(client):
    tc, conn = client
    open_id = insert_review(conn, FUND_A)
    assert _post(tc, source_type="loss_review", source_id=open_id).status_code == 422
    assert _post(tc, source_type="loss_review").status_code == 422


def test_gets_do_not_write(tmp_path, monkeypatch):
    patch_fx(monkeypatch)
    path = str(tmp_path / "mistakes_ro.duckdb")
    rw = DatabaseConnector(path)
    bootstrap_database(rw)
    insert_holding(rw, FUND_A, -42.0)
    insert_review(rw, FUND_A, ruling="hold_with_thesis", ruled_at=RULED_AT, return_pct=-30.0)
    rw.execute("INSERT INTO unforced_errors (error_date, description) "
               "VALUES ('2026-10-12', 'Persona mistake')")
    rw.execute("INSERT INTO unforced_error_dismissals (source_type, source_key) VALUES ('loss_review', '999')")
    # bootstrap may add the example seed entry ($UIS_SEED_PROFILE in the test session)
    live = rw.execute("SELECT COUNT(*) FROM unforced_errors").fetchone()[0]
    rw.close()

    ro = DatabaseConnector(path, read_only=True)
    app.dependency_overrides[get_db] = lambda: ro
    try:
        tc = TestClient(app)
        listed = tc.get(BASE)
        proposals = tc.get(f"{BASE}/proposals")
        assert listed.status_code == 200 and len(listed.json()) == live
        assert proposals.status_code == 200 and len(proposals.json()["proposals"]) == 1
        assert [d["source_key"] for d in proposals.json()["dismissed"]] == ["999"]
    finally:
        app.dependency_overrides.clear()
        ro.close()
