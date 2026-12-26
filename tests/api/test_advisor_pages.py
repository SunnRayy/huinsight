"""GET /advisor/decisions and GET /advisor/reviews/scoreboard (Program RVW WS-3/4).

Contract: docs/api-specs/advisor-decisions-reviews.md, Section C backend items 1-8.
Synthetic rows only (persona-style ids, invented names and amounts), on in-memory or
temp-file databases. The clock is injected through the router's ``get_today``.
"""
from __future__ import annotations

from datetime import date

import duckdb
import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.api.routes.advisor_pages import get_today
from src.database.connector import DatabaseConnector, connect_readonly_with_retry
from src.database.schema import initialize_schema
from src.services import advisor_pages as service
from src.services.decision_definitions import VERDICTS_ALL, decision_summary, hit_rate

AUTO = "auto: price-based verdict at +30d"
TODAY = date(2026, 6, 15)


def _prepare(conn) -> None:
    initialize_schema(conn)
    # Added by DatabaseConnector.run_migrations on real databases.
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS linked_memo_id INTEGER")
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS currency VARCHAR(10)")


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    _prepare(conn)
    yield conn
    conn.close()


class _Clock:
    def __init__(self, today: date):
        self.today = today

    def __call__(self) -> date:
        return self.today


@pytest.fixture
def clock():
    return _Clock(TODAY)


@pytest.fixture
def client(db, clock):
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_today] = clock
    yield TestClient(app)
    app.dependency_overrides.clear()


_next_tx = iter(range(5000, 6000))


def _tx(db, memo: str) -> int:
    tx_id = next(_next_tx)
    db.execute("INSERT INTO transactions (id, transaction_date, asset_id, transaction_type, quantity, price_unit, "
               "amount_gross, amount_net, currency, source_system, memo) "
               "VALUES (?, DATE '2026-03-02', '000198', 'Buy', 1, 1, 100, -100, 'CNY', 'SYN', ?)", [tx_id, memo])
    return tx_id


def _trade(db, log_date: date, **cols) -> int:
    cols = {"asset_id": "110020", "asset_name": "Synthetic Bond Fund", "action": "Buy", **cols}
    names = ["log_date", *cols]
    return db.execute(f"INSERT INTO trade_logs ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)}) RETURNING id",
                      [log_date, *cols.values()]).fetchone()[0]


def _memo(db, title: str = "Synthetic plan: shorten duration", memo_date: date = date(2026, 1, 5)) -> int:
    return db.execute("INSERT INTO strategy_memos (memo_date, title) VALUES (?, ?) RETURNING id",
                      [memo_date, title]).fetchone()[0]


def _seed(db) -> dict[str, int]:
    """Three decisions (one per leg) plus two imported fills that are not decisions."""
    memo_id = _memo(db)
    ids = {
        "memo": _trade(db, date(2026, 3, 2), linked_memo_id=memo_id, suggestion_source="manual",
                       amount=1200.5, currency="CNY", verification_status="pending"),
        "reason": _trade(db, date(2026, 6, 1), asset_id="000198", asset_name="Synthetic Money Fund",
                         suggestion_source="manual", decision_reason="park cash before the trip",
                         amount=0, verification_status="pending"),
        "verdict": _trade(db, date(2026, 2, 3), action="Sell", verdict="regret",
                          verification_result="sold before the rebound", verification_date=date(2026, 3, 10),
                          outcome_pct=4.25, verification_status="verified"),
    }
    _trade(db, date(2026, 3, 2), asset_id="000198", suggestion_source="imported",
           decision_reason="SYN BROKER DESC", linked_transaction_id=_tx(db, "SYN BROKER DESC"),
           verification_status="verified")
    _trade(db, date(2026, 1, 20), suggestion_source="memo", decision_reason="SYN LEDGER MEMO",
           linked_transaction_id=_tx(db, "SYN LEDGER MEMO"), verdict="neutral", verification_result=AUTO,
           verification_status="verified")
    ids["memo_id"] = memo_id
    return ids


def _by_id(body: dict) -> dict[int, dict]:
    return {d["id"]: d for d in body["decisions"]}


# ── 1. The list is the decision scope ──────────────────────────────────────


def test_list_is_exactly_the_decision_scope(client, db):
    ids = _seed(db)
    body = client.get("/advisor/decisions").json()
    assert [d["id"] for d in body["decisions"]] == [ids["reason"], ids["memo"], ids["verdict"]]  # newest first
    assert body["total"] == 3 and body["summary"]["decision_count"] == 3

    rows = _by_id(body)
    memo_row = rows[ids["memo"]]
    assert memo_row["why"] == {
        "reason": None,
        "memo": {"id": ids["memo_id"], "title": "Synthetic plan: shorten duration", "date": "2026-01-05"},
        "source": "manual",
    }
    assert memo_row["amount"] == 1200.5 and memo_row["currency"] == "CNY"
    reason_row = rows[ids["reason"]]
    assert reason_row["why"]["reason"] == "park cash before the trip"
    assert reason_row["why"]["memo"] is None
    assert reason_row["amount"] == 0.0  # a stored 0 stays 0
    assert reason_row["currency"] is None  # not recorded → null, never ""
    verdict_row = rows[ids["verdict"]]
    assert verdict_row["action"] == "Sell" and verdict_row["amount"] is None
    assert verdict_row["links"] == {"verify": False, "can_match": False, "transaction_id": None, "review_ids": []}


# ── 2. summary ignores filters and paging; total respects them ─────────────


def test_summary_ignores_filters_total_respects_them(client, db):
    ids = _seed(db)
    full = client.get("/advisor/decisions").json()["summary"]
    for query, total, returned in [
        ("status=judged", 1, [ids["verdict"]]),
        ("status=awaiting", 2, [ids["reason"], ids["memo"]]),
        (f"memo_id={ids['memo_id']}", 1, [ids["memo"]]),
        ("asset_id=000198", 1, [ids["reason"]]),
        ("limit=1&offset=1", 3, [ids["memo"]]),
        ("memo_id=99999", 0, []),
    ]:
        body = client.get(f"/advisor/decisions?{query}").json()
        assert body["summary"] == full, query
        assert body["total"] == total, query
        assert [d["id"] for d in body["decisions"]] == returned, query


@pytest.mark.parametrize("path", ["/advisor/decisions?status=due", "/advisor/decisions?limit=201",
                                  "/advisor/reviews/scoreboard?months=37", "/advisor/reviews/scoreboard?months=0"])
def test_invalid_query_values_are_rejected(client, path):
    assert client.get(path).status_code == 422


# ── 3. verdict.by ───────────────────────────────────────────────────────────


def test_verdict_by_owner_auto_or_null(client, db):
    memo_id = _memo(db)
    owner = _trade(db, date(2026, 2, 1), verdict="good_call", verification_result="held through the dip")
    auto = _trade(db, date(2026, 2, 2), linked_memo_id=memo_id, verdict="neutral", verification_result=AUTO)
    none = _trade(db, date(2026, 2, 3), linked_memo_id=memo_id)
    rows = _by_id(client.get("/advisor/decisions").json())
    assert (rows[owner]["verdict"]["by"], rows[owner]["verdict"]["narrative"]) == ("owner", "held through the dip")
    assert (rows[auto]["verdict"]["by"], rows[auto]["verdict"]["narrative"]) == ("auto", None)
    assert rows[none]["verdict"]["by"] is None
    assert rows[none]["verdict"]["label"] is None and rows[none]["verdict"]["outcome_pct"] is None


# ── 4. status: awaiting → due → judged ─────────────────────────────────────


def test_status_transitions_with_the_clock(client, db, clock):
    memo_id = _memo(db)
    trade = _trade(db, date(2026, 5, 1), linked_memo_id=memo_id, verification_status="pending")

    def state():
        body = client.get("/advisor/decisions").json()
        row, s = _by_id(body)[trade], body["summary"]
        return row["verdict"]["status"], row["links"]["verify"], s["awaiting_verdict"], s["due_for_verdict"]

    clock.today = date(2026, 5, 30)  # day 29
    assert state() == ("awaiting", True, 1, 0)
    clock.today = date(2026, 5, 31)  # day 30: the window has passed
    assert state() == ("due", True, 1, 1)
    db.execute(
        "UPDATE trade_logs SET verdict = 'good_call', verification_result = 'right call', "
        "verification_status = 'verified' WHERE id = ?", [trade],
    )
    assert state() == ("judged", False, 0, 0)


def test_verify_link_only_where_the_verify_form_accepts_the_trade(client, db):
    """POST /ai-advisor/trades/{id}/verify accepts pending, pending_window, and unmatched."""
    memo_id = _memo(db)
    pending = _trade(db, date(2026, 1, 5), linked_memo_id=memo_id, verification_status="pending")
    window = _trade(db, date(2026, 1, 6), verification_result="judged in words",
                    verification_status="pending_window")
    unmatched = _trade(db, date(2026, 1, 7), linked_memo_id=memo_id, verification_status="unmatched")
    blocked = _trade(db, date(2026, 1, 8), linked_memo_id=memo_id, verification_status="verification_blocked")
    rows = _by_id(client.get("/advisor/decisions").json())
    assert {i: (rows[i]["verdict"]["status"], rows[i]["links"]["verify"], rows[i]["links"]["can_match"])
            for i in (pending, window, unmatched, blocked)} == {
        pending: ("due", True, True),
        window: ("due", True, False),
        unmatched: ("due", True, True),
        blocked: ("due", False, False),
    }
    assert rows[unmatched]["verification_status"] == "unmatched"
    assert rows[window]["verdict"]["by"] == "owner"  # judged in words, label still pending


# ── 5. Scoreboard totals and one hit rate ──────────────────────────────────


def _seed_verdicts(db) -> None:
    memo_id = _memo(db, "Synthetic plan: keep the cash buffer", date(2026, 1, 6))
    plan = [
        (date(2026, 6, 2), "good_call", "added on the dip"),
        (date(2026, 6, 9), "neutral", AUTO),
        (date(2026, 4, 14), "regret", "chased the rally"),
        (date(2026, 4, 20), "bullet_dodged", AUTO),
        (date(2026, 4, 28), "good_call", AUTO),
        (date(2026, 1, 8), "missed_opportunity", "sold too soon"),
        (date(2024, 3, 1), "regret", "outside a 12-month window"),
    ]
    for log_date, verdict, text in plan:
        _trade(db, log_date, linked_memo_id=memo_id, verdict=verdict, verification_result=text,
               verification_status="verified")
    _trade(db, date(2026, 5, 5), linked_memo_id=memo_id, verification_status="pending")  # no verdict
    # Not a decision: never counted.
    _trade(db, date(2026, 6, 3), suggestion_source="imported", decision_reason="SYN BROKER DESC",
           verdict="good_call", verification_result=AUTO, verification_status="verified")


def test_scoreboard_totals(client, db):
    _seed_verdicts(db)
    body = client.get("/advisor/reviews/scoreboard").json()
    assert body["window"] == {"from": "2025-07-01", "to": "2026-06-15", "months": 12}
    assert body["by_verdict"] == {"good_call": 2, "regret": 1, "missed_opportunity": 1, "bullet_dodged": 1, "neutral": 1}
    assert [m["month"] for m in body["months"]] == ["2026-06", "2026-04", "2026-01"]  # verdict months only
    for v in VERDICTS_ALL:
        assert sum(m[v] for m in body["months"]) == body["by_verdict"][v]
    assert body["hit_rate"] == hit_rate(body["by_verdict"]).as_dict()
    assert body["hit_rate"] == {"rate": 40.0, "good_calls": 2, "decisive": 5, "neutral": 1}
    assert body["by_who"] == {"owner": 3, "auto": 3}
    # Filled since WS-5 (loss-review-loop A7); this fixture has no loss reviews.
    assert body["loss_reviews"] == {"open": 0, "overdue": 0, "due_for_recheck": 0}


def test_scoreboard_queue_and_rate_match_the_decisions_endpoint(client, db):
    _seed_verdicts(db)
    decisions = client.get("/advisor/decisions").json()["summary"]
    board = client.get("/advisor/reviews/scoreboard?months=36").json()  # covers everything
    assert board["window"]["from"] == "2023-07-01"
    assert board["hit_rate"] == decisions["hit_rate"]
    assert (board["awaiting_verdict"], board["due_for_verdict"]) == (
        decisions["awaiting_verdict"], decisions["due_for_verdict"],
    ) == (1, 1)
    summary = decision_summary(db)
    assert summary["decision_hit_rate"] == decisions["hit_rate"]
    assert summary["decision_count"] == decisions["decision_count"]


def test_empty_database_is_a_200_with_unknowns(client):
    r = client.get("/advisor/decisions")
    empty_rate = {"rate": None, "good_calls": 0, "decisive": 0, "neutral": 0}
    assert r.status_code == 200 and r.json() == {
        "summary": {"decision_count": 0, "awaiting_verdict": 0, "due_for_verdict": 0,
                    "due_not_verifiable": 0, "hit_rate": empty_rate}, "total": 0, "decisions": []}
    r = client.get("/advisor/reviews/scoreboard")
    board = r.json()
    assert r.status_code == 200 and board["months"] == [] and board["hit_rate"]["rate"] is None
    assert board["by_verdict"] == {v: 0 for v in VERDICTS_ALL}


def test_a_failing_query_is_an_error_not_an_empty_200(client, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(service, "list_decisions", boom)
    monkeypatch.setattr(service, "scoreboard", boom)
    for path in ("/advisor/decisions", "/advisor/reviews/scoreboard"):
        r = client.get(path)
        assert r.status_code == 500, path
        assert set(r.json()) == {"error"}, path


# ── 7. Neither endpoint writes ─────────────────────────────────────────────


@pytest.fixture
def db_file(tmp_path):
    path = str(tmp_path / "advisor_pages.duckdb")
    conn = DatabaseConnector(path)
    _prepare(conn)
    _seed(conn)
    _seed_verdicts(conn)
    conn.close()
    return path


def _snapshot(conn) -> dict:
    tables = [r[0] for r in conn.execute("SHOW TABLES").fetchall()]
    state = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    state["trade_logs_rows"] = conn.execute("SELECT * FROM trade_logs ORDER BY id").fetchall()
    return state


PATHS = ["/advisor/decisions", "/advisor/reviews/scoreboard"]


def _record_writer_opens(monkeypatch) -> list:
    """Every read-write duckdb.connect (DatabaseConnector and raw callers go through it)."""
    real_connect = duckdb.connect
    writer_opens: list = []

    def guarded(database=":memory:", read_only=False, **kwargs):
        if not read_only:
            writer_opens.append(database)
        return real_connect(database, read_only=read_only, **kwargs)

    monkeypatch.setattr(duckdb, "connect", guarded)
    return writer_opens


def test_the_writer_guard_sees_a_writer_open(db_file, monkeypatch):
    writer_opens = _record_writer_opens(monkeypatch)
    DatabaseConnector(db_file, read_only=False).close()
    monkeypatch.undo()
    assert writer_opens == [db_file]


@pytest.mark.parametrize("path", PATHS)
def test_get_opens_no_writer_and_works_read_only(db_file, monkeypatch, path):
    reader = connect_readonly_with_retry(db_file)
    before = _snapshot(reader)
    writer_opens = _record_writer_opens(monkeypatch)
    app.dependency_overrides[get_db] = lambda: reader
    app.dependency_overrides[get_today] = _Clock(TODAY)
    try:
        r = TestClient(app).get(path)
    finally:
        app.dependency_overrides.clear()
        monkeypatch.undo()
    assert r.status_code == 200 and writer_opens == [] and _snapshot(reader) == before
    reader.close()


@pytest.mark.parametrize("path", PATHS)
def test_get_leaves_every_table_unchanged_on_a_writable_connection(db_file, path):
    conn = DatabaseConnector(db_file, read_only=False)
    before = _snapshot(conn)
    app.dependency_overrides[get_db] = lambda: conn
    app.dependency_overrides[get_today] = _Clock(TODAY)
    try:
        r = TestClient(app).get(path)
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200 and _snapshot(conn) == before
    conn.close()


@pytest.mark.parametrize("path", PATHS)
def test_reachable_with_and_without_api_prefix(client, db, path):
    _seed(db)
    bare, prefixed = client.get(path), client.get(f"/api{path}")
    assert bare.status_code == 200 and prefixed.status_code == 200 and bare.json() == prefixed.json()


def test_decision_currency_provenance_chain(client, db):
    """Explicit -> linked tx -> asset_registry.base_currency -> latest holdings.currency -> None."""
    memo_id, tx_hkd = _memo(db), next(_next_tx)
    db.execute("INSERT INTO transactions (id, transaction_date, asset_id, transaction_type, quantity, price_unit, "
               "amount_gross, amount_net, currency, source_system) VALUES (?, DATE '2026-03-01', 'HK_ACME', 'Buy', 1, 10, 10, -10, 'HKD', 'SYN')", [tx_hkd])
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, base_currency) VALUES ('US_REG', 'US Reg', 'US Equity', 'USD')")
    db.execute("INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, currency, source_system, is_shadow) "
               "VALUES (DATE '2026-05-01', 'CN_HOLD', 'CN Hold', 1, 100, 'CNY', 'SYN', FALSE)")
    t_exp = _trade(db, date(2026, 4, 1), asset_id="US_REG", linked_memo_id=memo_id, currency="EUR", amount=100)
    t_tx = _trade(db, date(2026, 4, 2), asset_id="HK_ACME", linked_memo_id=memo_id, currency="", linked_transaction_id=tx_hkd, amount=100)
    t_reg = _trade(db, date(2026, 4, 3), asset_id="US_REG", linked_memo_id=memo_id, currency=None, amount=100)
    t_hold = _trade(db, date(2026, 4, 4), asset_id="CN_HOLD", linked_memo_id=memo_id, currency=None, amount=100)
    t_none = _trade(db, date(2026, 4, 5), asset_id="UNKNOWN_X", linked_memo_id=memo_id, currency=None, amount=100)
    rows = _by_id(client.get("/advisor/decisions").json())
    assert {k: rows[k]["currency"] for k in (t_exp, t_tx, t_reg, t_hold, t_none)} == {
        t_exp: "EUR", t_tx: "HKD", t_reg: "USD", t_hold: "CNY", t_none: None,
    }
