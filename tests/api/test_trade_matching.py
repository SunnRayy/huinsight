"""Tests for manual trade-to-transaction matching and currency patching (P7).

Uses a file-backed temporary DuckDB (``tmp_path``) with ``app.dependency_overrides[get_db]``
so ``write_in_thread`` exercises the real read→writable handoff and ``mark_dirty()`` hook.
Synthetic fixtures only (ACME).
"""
from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector, connect_readonly_with_retry
from src.database.schema import initialize_schema


def _prepare(conn: DatabaseConnector) -> None:
    initialize_schema(conn)
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS currency VARCHAR(10)")
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS verification_status VARCHAR(20) DEFAULT 'pending'")
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP")


def _insert_trade(conn, *, log_date: date, asset_id: str = "US_STK_ACME", action: str = "Buy",
                  amount: float = 1000.0, currency: str | None = None,
                  verification_status: str = "unmatched", verdict: str | None = None,
                  linked_transaction_id: int | None = None) -> int:
    return int(conn.execute(
        """
        INSERT INTO trade_logs (
            log_date, asset_id, asset_name, action, amount, currency,
            decision_reason, suggestion_source, verification_status,
            verdict, linked_transaction_id
        ) VALUES (?, ?, 'ACME Corp', ?, ?, ?, 'synthetic thesis', 'manual', ?, ?, ?)
        RETURNING id
        """,
        [log_date, asset_id, action, amount, currency, verification_status, verdict, linked_transaction_id],
    ).fetchone()[0])


def _insert_tx(conn, *, tx_date: date, asset_id: str = "US_STK_ACME", tx_type: str = "BUY",
               qty: float = 10.0, price: float = 100.0, gross: float = 1000.0, net: float = -1000.0,
               currency: str = "USD", source: str = "Schwab_CSV", account: str = "SYN-1",
               memo: str = "ACME fill", is_provisional: bool = False) -> int:
    return int(conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, amount_net, currency,
            source_system, account, memo, is_provisional
        ) VALUES (?, ?, 'ACME Corp', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        RETURNING id
        """,
        [tx_date, asset_id, tx_type, qty, price, gross, net, currency, source, account, memo, is_provisional],
    ).fetchone()[0])


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "trade_matching.duckdb")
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


# ── GET /ai-advisor/trades/{trade_id}/match-candidates ──────────────────────


def test_match_candidates_sorting_linked_flag_and_provisional_exclusion(client, db_path):
    conn = DatabaseConnector(db_path)
    target_trade = _insert_trade(conn, log_date=date(2026, 5, 10), action="Buy", amount=1000.0)
    other_trade = _insert_trade(conn, log_date=date(2026, 5, 10), action="Buy", amount=500.0)

    # Best: same direction, 1 day diff, exact amount
    tx_best = _insert_tx(conn, tx_date=date(2026, 5, 11), tx_type="BUY", gross=1000.0, net=-1000.0)
    # Second: same direction, 1 day diff, farther amount (linked to another trade)
    tx_linked = _insert_tx(conn, tx_date=date(2026, 5, 9), tx_type="dca", gross=1800.0, net=-1800.0)
    conn.execute("UPDATE trade_logs SET linked_transaction_id = ? WHERE id = ?", [tx_linked, other_trade])
    # Third: opposite direction, same day (should sort after same-direction rows)
    tx_sell = _insert_tx(conn, tx_date=date(2026, 5, 10), tx_type="SELL", gross=1000.0, net=1000.0)
    # Excluded: provisional transaction, outside window, different asset
    _insert_tx(conn, tx_date=date(2026, 5, 10), tx_type="BUY", is_provisional=True)
    _insert_tx(conn, tx_date=date(2026, 2, 1), tx_type="BUY")
    _insert_tx(conn, tx_date=date(2026, 5, 10), asset_id="US_STK_OTHER", tx_type="BUY")
    conn.close()

    r = client.get(f"/ai-advisor/trades/{target_trade}/match-candidates?window_days=30")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["trade_id"] == target_trade
    assert body["window_days"] == 30
    cands = body["candidates"]
    assert [c["id"] for c in cands] == [tx_best, tx_linked, tx_sell]
    assert cands[0]["direction_matches"] is True and cands[0]["day_diff"] == 1
    assert cands[0]["already_linked_trade_id"] is None
    assert cands[1]["direction_matches"] is True and cands[1]["already_linked_trade_id"] == other_trade
    assert cands[2]["direction_matches"] is False and cands[2]["day_diff"] == 0

    # Also reachable under /api prefix
    r_api = client.get(f"/api/ai-advisor/trades/{target_trade}/match-candidates?window_days=30")
    assert r_api.status_code == 200 and r_api.json() == body


def test_match_candidates_404_and_422(client, db_path):
    assert client.get("/ai-advisor/trades/99999/match-candidates").status_code == 404
    conn = DatabaseConnector(db_path)
    tid = _insert_trade(conn, log_date=date(2026, 5, 10))
    conn.close()
    assert client.get(f"/ai-advisor/trades/{tid}/match-candidates?window_days=0").status_code == 422
    assert client.get(f"/ai-advisor/trades/{tid}/match-candidates?window_days=91").status_code == 422


# ── POST /ai-advisor/trades/{trade_id}/match ────────────────────────────────


def test_match_trade_happy_path_backfills_currency_and_marks_dirty(client, db_path):
    conn = DatabaseConnector(db_path)
    tid = _insert_trade(conn, log_date=date(2026, 5, 10), currency=None, verification_status="unmatched")
    tx_id = _insert_tx(conn, tx_date=date(2026, 5, 11), currency="hkd")
    ts = conn.execute("SELECT updated_at FROM trade_logs WHERE id = ?", [tid]).fetchone()[0]
    expected_ts = ts.isoformat(timespec="microseconds")
    conn.close()

    with patch("src.services.db_write.mark_dirty") as mock_md:
        r = client.post(
            f"/ai-advisor/trades/{tid}/match",
            json={"transaction_id": tx_id, "expected_updated_at": expected_ts},
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == tid
    assert body["linked_transaction_id"] == tx_id
    assert body["verification_status"] == "pending_window"
    assert body["currency"] == "HKD"
    assert body["updated_at"] is not None
    mock_md.assert_called_once()


def test_match_trade_preserves_existing_currency_and_verified_when_verdict_set(client, db_path):
    conn = DatabaseConnector(db_path)
    tid = _insert_trade(conn, log_date=date(2026, 5, 10), currency="EUR",
                        verification_status="unmatched", verdict="good_call")
    tx_id = _insert_tx(conn, tx_date=date(2026, 5, 10), currency="USD")
    conn.close()

    r = client.post(f"/ai-advisor/trades/{tid}/match", json={"transaction_id": tx_id})
    assert r.status_code == 200, r.text
    assert r.json()["currency"] == "EUR"
    assert r.json()["verification_status"] == "verified"


def test_match_trade_error_codes_404_409_412_422_do_not_mark_dirty(client, db_path):
    conn = DatabaseConnector(db_path)
    t1 = _insert_trade(conn, log_date=date(2026, 5, 10), asset_id="US_STK_ACME")
    t2 = _insert_trade(conn, log_date=date(2026, 5, 10), asset_id="US_STK_ACME")
    tx_ok = _insert_tx(conn, tx_date=date(2026, 5, 10), asset_id="US_STK_ACME")
    tx_free = _insert_tx(conn, tx_date=date(2026, 5, 11), asset_id="US_STK_ACME")
    tx_other_asset = _insert_tx(conn, tx_date=date(2026, 5, 10), asset_id="US_STK_DIFF")
    tx_prov = _insert_tx(conn, tx_date=date(2026, 5, 10), asset_id="US_STK_ACME", is_provisional=True)
    conn.execute("UPDATE trade_logs SET linked_transaction_id = ? WHERE id = ?", [tx_ok, t2])
    conn.close()

    with patch("src.services.db_write.mark_dirty") as mock_md:
        # 404 missing trade & missing tx
        assert client.post("/ai-advisor/trades/99999/match", json={"transaction_id": tx_ok}).status_code == 404
        assert client.post(f"/ai-advisor/trades/{t1}/match", json={"transaction_id": 99999}).status_code == 404
        # 409 transaction already linked to another trade
        r_409 = client.post(f"/ai-advisor/trades/{t1}/match", json={"transaction_id": tx_ok})
        assert r_409.status_code == 409 and r_409.json()["error"]["code"] == "transaction_already_linked"
        # 409 trade already linked to a different transaction (NB #2)
        r_trade_linked = client.post(f"/ai-advisor/trades/{t2}/match", json={"transaction_id": tx_free})
        assert r_trade_linked.status_code == 409 and r_trade_linked.json()["error"]["code"] == "trade_already_linked"
        # 412 stale expected_updated_at
        r_412 = client.post(f"/ai-advisor/trades/{t1}/match", json={
            "transaction_id": tx_ok, "expected_updated_at": "1999-01-01T00:00:00.000000",
        })
        assert r_412.status_code == 412 and r_412.json()["error"]["code"] == "stale_updated_at"
        # 422 asset mismatch & provisional tx
        r_asset = client.post(f"/ai-advisor/trades/{t1}/match", json={"transaction_id": tx_other_asset})
        assert r_asset.status_code == 422 and r_asset.json()["error"]["code"] == "asset_mismatch"
        r_prov = client.post(f"/ai-advisor/trades/{t1}/match", json={"transaction_id": tx_prov})
        assert r_prov.status_code == 422 and r_prov.json()["error"]["code"] == "provisional_transaction"
        mock_md.assert_not_called()


# ── PATCH /ai-advisor/trades/{trade_id} ─────────────────────────────────────


def test_patch_trade_currency_updates_normalizes_and_marks_dirty(client, db_path):
    conn = DatabaseConnector(db_path)
    tid = _insert_trade(conn, log_date=date(2026, 5, 10), currency=None)
    conn.close()

    with patch("src.services.db_write.mark_dirty") as mock_md:
        r = client.patch(f"/ai-advisor/trades/{tid}", json={"currency": " cny "})
    assert r.status_code == 200, r.text
    assert r.json()["id"] == tid and r.json()["currency"] == "CNY"
    mock_md.assert_called_once()

    # Persisted on disk
    check = connect_readonly_with_retry(db_path)
    try:
        stored = check.execute("SELECT currency FROM trade_logs WHERE id = ?", [tid]).fetchone()[0]
    finally:
        check.close()
    assert stored == "CNY"


@pytest.mark.parametrize("bad", ["", "   ", "US", "EURO", "12A", "C$Y", "XYZ"])
def test_patch_trade_currency_rejects_invalid_codes_with_422(client, db_path, bad):
    conn = DatabaseConnector(db_path)
    tid = _insert_trade(conn, log_date=date(2026, 5, 10))
    conn.close()

    with patch("src.services.db_write.mark_dirty") as mock_md:
        r = client.patch(f"/ai-advisor/trades/{tid}", json={"currency": bad})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "invalid_currency"
    mock_md.assert_not_called()


def test_patch_trade_currency_404_on_missing_trade(client):
    with patch("src.services.db_write.mark_dirty") as mock_md:
        r = client.patch("/ai-advisor/trades/99999", json={"currency": "USD"})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "trade_not_found"
    mock_md.assert_not_called()


def test_match_candidates_rule12_error_envelope_on_db_failure():
    def _failing_db():
        conn = MagicMock(spec=DatabaseConnector)
        conn.execute.side_effect = RuntimeError("forced db failure /secret/path")
        yield conn

    app.dependency_overrides[get_db] = _failing_db
    try:
        r = TestClient(app).get("/ai-advisor/trades/1/match-candidates")
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 500
    body = r.json()
    assert "error" in body and body["error"]["code"] == "ERR_TRADE_MATCHING"
    assert "/secret/path" not in body["error"]["message"]


def test_holdings_currency_beats_default_cny_registry_on_decisions_and_trades(client, db_path, monkeypatch):
    """B4: when asset_registry.base_currency is default 'CNY' but holdings.currency is 'USD',
    both /advisor/decisions and /ai-advisor/trades must resolve 'USD' (never false 'CNY')."""
    from pathlib import Path
    from src.api.routes import ai_advisor as ai_advisor_routes

    conn = DatabaseConnector(db_path)
    conn.execute(
        "INSERT INTO asset_registry (canonical_id, display_name, asset_class, base_currency) "
        "VALUES ('US_STK_DEF', 'Default Reg US', 'US Equity', 'CNY')"
    )
    conn.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, currency, source_system, is_shadow) "
        "VALUES (DATE '2026-05-01', 'US_STK_DEF', 'Default Reg US', 10, 7200, 'USD', 'Schwab_CSV', FALSE)"
    )
    tid = _insert_trade(conn, log_date=date(2026, 5, 10), asset_id="US_STK_DEF", currency=None)
    conn.close()

    monkeypatch.setattr(ai_advisor_routes, "_DB_PATH", Path(db_path))

    dec_rows = client.get("/advisor/decisions").json()["decisions"]
    dec = next(d for d in dec_rows if d["id"] == tid)
    assert dec["currency"] == "USD"

    trade_rows = client.get("/ai-advisor/trades").json()["trades"]
    tr = next(t for t in trade_rows if t["id"] == tid)
    assert tr["currency"] == "USD"
