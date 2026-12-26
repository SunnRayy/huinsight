"""Tests for P20-1 Option B: guarded atomic takeover of clean imported placeholder rows.

Covers:
  - Happy takeover path (candidate flag, atomic delete + link, metadata preservation, mark_dirty)
  - Exhaustive guardrail rejections (every non-pristine field + child-table references -> 409, zero writes)
  - Transactional rollback safety when the target UPDATE fails after placeholder DELETE
"""
from __future__ import annotations

from datetime import date, datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector, connect_readonly_with_retry
from src.database.schema import initialize_schema
from src.services import trade_matching as service


def _prepare(conn: DatabaseConnector) -> None:
    initialize_schema(conn)
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS currency VARCHAR(10)")
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS linked_memo_id INTEGER")
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS verification_status VARCHAR(20) DEFAULT 'pending'")
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP")


def _insert_tx(
    conn: DatabaseConnector, *, tx_date: date = date(2026, 5, 11), asset_id: str = "US_STK_ACME",
    tx_type: str = "BUY", currency: str | None = "USD", memo: str | None = "ACME fill",
) -> int:
    return int(conn.execute(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, "
        "quantity, price_unit, amount_gross, amount_net, currency, source_system, account, memo, is_provisional) "
        "VALUES (?, ?, 'ACME Corp', ?, 10.0, 100.0, 1000.0, -1000.0, ?, 'Schwab_CSV', 'SYN-1', ?, FALSE) RETURNING id",
        [tx_date, asset_id, tx_type, currency, memo],
    ).fetchone()[0])


def _insert_decision(
    conn: DatabaseConnector, *, log_date: date = date(2026, 5, 10), asset_id: str = "US_STK_ACME",
    currency: str | None = None, decision_reason: str = "Owner thesis on ACME",
    user_notes: str | None = "Keep through earnings", linked_memo_id: int | None = 7,
    verification_status: str = "unmatched",
) -> int:
    return int(conn.execute(
        "INSERT INTO trade_logs (log_date, asset_id, asset_name, action, amount, currency, "
        "decision_reason, user_notes, linked_memo_id, suggestion_source, verification_status) "
        "VALUES (?, ?, 'ACME Corp', 'Buy', 1000.0, ?, ?, ?, ?, 'manual', ?) RETURNING id",
        [log_date, asset_id, currency, decision_reason, user_notes, linked_memo_id, verification_status],
    ).fetchone()[0])


def _insert_placeholder(
    conn: DatabaseConnector, *, tx_id: int, log_date: date = date(2026, 5, 11),
    asset_id: str = "US_STK_ACME", suggestion_source: str | None = "imported",
    decision_reason: str | None = "ACME fill", currency: str | None = "USD",
    verification_status: str = "pending_window", extra: dict | None = None,
) -> int:
    cols = [
        "log_date", "asset_id", "asset_name", "action", "price", "quantity", "amount",
        "currency", "decision_reason", "suggestion_source", "verification_status", "linked_transaction_id",
    ]
    vals: list = [
        log_date, asset_id, "ACME Corp", "Buy", 100.0, 10.0, 1000.0,
        currency, decision_reason, suggestion_source, verification_status, tx_id,
    ]
    for k, v in (extra or {}).items():
        cols.append(k)
        vals.append(v)
    return int(conn.execute(
        f"INSERT INTO trade_logs ({', '.join(cols)}) VALUES ({', '.join('?' for _ in vals)}) RETURNING id",
        vals,
    ).fetchone()[0])


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "takeover.duckdb")
    conn = DatabaseConnector(path)
    _prepare(conn)
    conn.close()
    return path


@pytest.fixture
def client(db_path):
    def _override():
        conn = connect_readonly_with_retry(db_path)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = _override
    yield TestClient(app)
    app.dependency_overrides.clear()


# ── Happy path: atomic takeover ─────────────────────────────────────────────


def test_takeover_clean_imported_placeholder_atomically_and_preserves_decision_metadata(client, db_path):
    conn = DatabaseConnector(db_path)
    tx_id = _insert_tx(conn, memo="ACME broker memo", currency="USD")
    decision_id = _insert_decision(
        conn,
        currency=None,
        decision_reason="My manual thesis",
        user_notes="Hold 12m",
        linked_memo_id=42,
    )
    placeholder_id = _insert_placeholder(
        conn,
        tx_id=tx_id,
        decision_reason="ACME broker memo",
        currency="USD",
        verification_status="pending_window",
    )
    conn.close()

    # Candidate listing marks the transaction as takeover-eligible
    cands = client.get(f"/ai-advisor/trades/{decision_id}/match-candidates").json()["candidates"]
    assert len(cands) == 1
    assert cands[0]["already_linked_trade_id"] == placeholder_id
    assert cands[0]["can_takeover_linked_trade"] is True

    with patch("src.services.db_write.mark_dirty") as mock_md:
        r = client.post(f"/ai-advisor/trades/{decision_id}/match", json={"transaction_id": tx_id})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == decision_id
    assert body["linked_transaction_id"] == tx_id
    assert body["verification_status"] == "pending_window"
    assert body["currency"] == "USD"
    assert body["replaced_trade_id"] == placeholder_id
    mock_md.assert_called_once()

    # Verify DB state: placeholder deleted, decision metadata intact, no duplicate links
    check = connect_readonly_with_retry(db_path)
    try:
        assert check.execute("SELECT 1 FROM trade_logs WHERE id = ?", [placeholder_id]).fetchone() is None
        linked = check.execute(
            "SELECT id, decision_reason, user_notes, linked_memo_id, suggestion_source, currency, verification_status "
            "FROM trade_logs WHERE linked_transaction_id = ?",
            [tx_id],
        ).fetchall()
    finally:
        check.close()
    assert linked == [(decision_id, "My manual thesis", "Hold 12m", 42, "manual", "USD", "pending_window")]


def test_takeover_pre_review_cutoff_verified_unjudged_placeholder_with_blank_reason(client, db_path):
    """Pre-2026-05-01 imported rows have verification_status='verified' with verdict=NULL."""
    conn = DatabaseConnector(db_path)
    tx_id = _insert_tx(conn, tx_date=date(2026, 3, 15), memo=None, currency="HKD")
    decision_id = _insert_decision(conn, log_date=date(2026, 3, 14))
    placeholder_id = _insert_placeholder(
        conn,
        tx_id=tx_id,
        log_date=date(2026, 3, 15),
        decision_reason=None,
        currency=None,
        verification_status="verified",
    )
    conn.close()

    r = client.post(f"/ai-advisor/trades/{decision_id}/match", json={"transaction_id": tx_id})
    assert r.status_code == 200, r.text
    assert r.json()["replaced_trade_id"] == placeholder_id
    assert r.json()["linked_transaction_id"] == tx_id
    assert r.json()["currency"] == "HKD"


def test_normal_match_without_placeholder_returns_replaced_trade_id_none(client, db_path):
    conn = DatabaseConnector(db_path)
    tx_id = _insert_tx(conn)
    decision_id = _insert_decision(conn)
    conn.close()

    r = client.post(f"/ai-advisor/trades/{decision_id}/match", json={"transaction_id": tx_id})
    assert r.status_code == 200, r.text
    assert r.json()["replaced_trade_id"] is None


# ── Guardrail rejections: every non-pristine case returns 409, zero writes ──


@pytest.mark.parametrize(
    "case_name,kwargs",
    [
        ("non_imported_manual", {"suggestion_source": "manual"}),
        ("non_imported_memo", {"suggestion_source": "memo"}),
        ("non_imported_model", {"suggestion_source": "gemini"}),
        ("non_imported_null", {"suggestion_source": None}),
        ("verdict_set", {"extra": {"verdict": "good_call"}}),
        ("verdict_archived_set", {"extra": {"verdict_archived": "regret"}}),
        ("verification_result_owner", {"extra": {"verification_result": "Good entry"}}),
        ("verification_result_auto", {"extra": {"verification_result": "auto: price-based verdict at +30d"}}),
        ("verification_date_set", {"extra": {"verification_date": date(2026, 6, 15)}}),
        ("verification_block_reason", {"extra": {"verification_block_reason": "missing price"}}),
        ("verification_blocked_status", {"verification_status": "verification_blocked"}),
        ("decision_grade_set", {"extra": {"decision_grade": "A"}}),
        ("outcome_pct_set", {"extra": {"outcome_pct": 4.25}}),
        ("pnl_pct_set", {"extra": {"pnl_pct": 3.1}}),
        ("pnl_amount_set", {"extra": {"pnl_amount": 31.0}}),
        ("user_notes_set", {"extra": {"user_notes": "Owner note"}}),
        ("ai_suggestion_set", {"extra": {"ai_suggestion": "Buy on dip"}}),
        ("vote_breakdown_set", {"extra": {"vote_breakdown": '{"bull": 2}'}}),
        ("linked_memo_id_set", {"extra": {"linked_memo_id": 5}}),
        ("memo_id_set", {"extra": {"memo_id": "2026-Q1-901"}}),
        ("custom_decision_reason", {"decision_reason": "Edited custom thesis"}),
        ("patched_currency", {"currency": "EUR"}),
        ("process_authorized_set", {"extra": {"process_authorized": True}}),
        ("process_params_ok_set", {"extra": {"process_params_ok": False}}),
        ("process_data_verified_set", {"extra": {"process_data_verified": True}}),
        ("process_checked_at_set", {"extra": {"process_checked_at": datetime(2026, 5, 12, 9, 0, 0)}}),
        ("process_notes_set", {"extra": {"process_notes": "Checked"}}),
    ],
)
def test_takeover_blocked_on_any_non_pristine_field(client, db_path, case_name, kwargs):
    conn = DatabaseConnector(db_path)
    tx_id = _insert_tx(conn, memo="ACME fill", currency="USD")
    decision_id = _insert_decision(conn)
    placeholder_id = _insert_placeholder(conn, tx_id=tx_id, **kwargs)
    conn.close()

    # Candidate endpoint must also report can_takeover_linked_trade=False
    cands = client.get(f"/ai-advisor/trades/{decision_id}/match-candidates").json()["candidates"]
    assert cands[0]["already_linked_trade_id"] == placeholder_id
    assert cands[0]["can_takeover_linked_trade"] is False, case_name

    with patch("src.services.db_write.mark_dirty") as mock_md:
        r = client.post(f"/ai-advisor/trades/{decision_id}/match", json={"transaction_id": tx_id})
    assert r.status_code == 409, f"{case_name}: expected 409, got {r.status_code} {r.text}"
    assert r.json()["error"]["code"] == "transaction_already_linked"
    assert r.json()["error"]["linked_trade_id"] == placeholder_id
    mock_md.assert_not_called()

    # Zero mutations in DB
    check = connect_readonly_with_retry(db_path)
    try:
        p_link = check.execute("SELECT linked_transaction_id FROM trade_logs WHERE id = ?", [placeholder_id]).fetchone()
        d_link = check.execute("SELECT linked_transaction_id FROM trade_logs WHERE id = ?", [decision_id]).fetchone()
    finally:
        check.close()
    assert p_link == (tx_id,), case_name
    assert d_link == (None,), case_name


@pytest.mark.parametrize("ref_table", ["insight_trade_links", "verdict_audit", "ai_report_trades"])
def test_takeover_blocked_when_child_table_references_placeholder(client, db_path, ref_table):
    conn = DatabaseConnector(db_path)
    tx_id = _insert_tx(conn)
    decision_id = _insert_decision(conn)
    placeholder_id = _insert_placeholder(conn, tx_id=tx_id)

    if ref_table == "insight_trade_links":
        conn.execute(
            "INSERT INTO insight_trade_links (insight_id, trade_id, link_type, confidence) "
            "VALUES (101, ?, 'manual', 1.0)",
            [placeholder_id],
        )
    elif ref_table == "verdict_audit":
        conn.execute(
            "INSERT INTO verdict_audit (trade_id, final_verdict, mismatch) VALUES (?, 'good_call', FALSE)",
            [placeholder_id],
        )
    elif ref_table == "ai_report_trades":
        conn.execute(
            "INSERT INTO ai_report_trades (report_id, trade_id) VALUES (55, ?)",
            [placeholder_id],
        )
    conn.close()

    cands = client.get(f"/ai-advisor/trades/{decision_id}/match-candidates").json()["candidates"]
    assert cands[0]["can_takeover_linked_trade"] is False

    with patch("src.services.db_write.mark_dirty") as mock_md:
        r = client.post(f"/ai-advisor/trades/{decision_id}/match", json={"transaction_id": tx_id})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "transaction_already_linked"
    mock_md.assert_not_called()

    check = connect_readonly_with_retry(db_path)
    try:
        assert check.execute("SELECT 1 FROM trade_logs WHERE id = ?", [placeholder_id]).fetchone() is not None
        assert check.execute("SELECT linked_transaction_id FROM trade_logs WHERE id = ?", [decision_id]).fetchone() == (None,)
    finally:
        check.close()


def test_takeover_blocked_when_multiple_rows_linked_to_transaction(client, db_path):
    conn = DatabaseConnector(db_path)
    tx_id = _insert_tx(conn)
    decision_id = _insert_decision(conn)
    p1 = _insert_placeholder(conn, tx_id=tx_id)
    p2 = _insert_placeholder(conn, tx_id=tx_id)
    conn.close()

    cands = client.get(f"/ai-advisor/trades/{decision_id}/match-candidates").json()["candidates"]
    assert cands[0]["can_takeover_linked_trade"] is False

    with patch("src.services.db_write.mark_dirty") as mock_md:
        r = client.post(f"/ai-advisor/trades/{decision_id}/match", json={"transaction_id": tx_id})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "transaction_already_linked"
    mock_md.assert_not_called()

    check = connect_readonly_with_retry(db_path)
    try:
        remaining = [
            r[0] for r in check.execute(
                "SELECT id FROM trade_logs WHERE linked_transaction_id = ? ORDER BY id", [tx_id]
            ).fetchall()
        ]
    finally:
        check.close()
    assert remaining == [p1, p2]


# ── Atomicity & concurrency guards ──────────────────────────────────────────


def test_takeover_stale_updated_at_returns_412_and_preserves_placeholder(client, db_path):
    conn = DatabaseConnector(db_path)
    tx_id = _insert_tx(conn)
    decision_id = _insert_decision(conn)
    placeholder_id = _insert_placeholder(conn, tx_id=tx_id)
    conn.close()

    with patch("src.services.db_write.mark_dirty") as mock_md:
        r = client.post(
            f"/ai-advisor/trades/{decision_id}/match",
            json={"transaction_id": tx_id, "expected_updated_at": "1999-01-01T00:00:00.000000"},
        )
    assert r.status_code == 412
    assert r.json()["error"]["code"] == "stale_updated_at"
    mock_md.assert_not_called()

    check = connect_readonly_with_retry(db_path)
    try:
        assert check.execute("SELECT 1 FROM trade_logs WHERE id = ?", [placeholder_id]).fetchone() is not None
    finally:
        check.close()


def test_atomic_rollback_restores_placeholder_when_update_fails(db_path):
    """If the target trade_logs UPDATE fails after deleting the placeholder, ROLLBACK restores it."""
    conn = DatabaseConnector(db_path)
    try:
        tx_id = _insert_tx(conn)
        decision_id = _insert_decision(conn)
        placeholder_id = _insert_placeholder(conn, tx_id=tx_id)

        # Call execute_atomic_match directly with an impossible WHERE predicate to force UPDATE miss
        updated_ok, replaced_id, conflict_id = service.execute_atomic_match(
            conn,
            takeover_id=placeholder_id,
            transaction_id=tx_id,
            set_clauses=["linked_transaction_id = ?"],
            where_clauses=["id = ?", "1 = 0"],
            params=[tx_id, decision_id],
        )
        assert updated_ok is False
        assert replaced_id is None
        assert conflict_id is None

        # Placeholder MUST still exist (rolled back) and decision MUST remain unlinked
        assert conn.execute(
            "SELECT linked_transaction_id FROM trade_logs WHERE id = ?", [placeholder_id]
        ).fetchone() == (tx_id,)
        assert conn.execute(
            "SELECT linked_transaction_id FROM trade_logs WHERE id = ?", [decision_id]
        ).fetchone() == (None,)
    finally:
        conn.close()
