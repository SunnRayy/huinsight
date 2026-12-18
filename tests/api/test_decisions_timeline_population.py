"""Who appears on the Dashboard's Recent Activity feed (GET /decisions/timeline).

Program RVW D3 (2026-11-15): a decision is a trade with a memo link, a reason the
owner typed, or the owner's own verdict (`src/services/decision_definitions.py`).
Broker/ledger fills brought in by the importer are not decisions.

Formerly tests/api/test_decisions_stats_match_timeline.py, which pinned the Decision
Hub's headline tile (GET /decisions/stats) to this list. The tile, the route and its
counter (`count_timeline_decisions`) were removed with the Decision Hub in Program RVW
WS-8 (2026-11-16); the population rules they checked on the timeline stay here.
"""

from fastapi.testclient import TestClient
import pytest

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector
from src.database.schema import bootstrap_database


@pytest.fixture
def db(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "decisions.duckdb"))
    bootstrap_database(conn)
    yield conn
    conn.close()


@pytest.fixture
def client(db):
    app.dependency_overrides[get_db] = lambda: db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


def _seed_owner_trades(db, n=3):
    """Owner-recorded trades with a typed reason and no AI attribution — the
    exact population the old tile missed."""
    for i in range(n):
        db.execute(
            """
            INSERT INTO trade_logs
                (id, log_date, asset_id, action, quantity, price, amount,
                 suggestion_source, decision_reason)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'manual', ?)
            """,
            [
                100 + i,
                f"2026-08-{10 + i:02d}",
                "US_STK_VTI",
                "Buy",
                10,
                250.0,
                2500.0,
                f"owner reason {i}",
            ],
        )


def _seed_imported_fills(db, n=3):
    """What the trade linker's backfill writes: a transaction, and a trade_logs
    row labelled 'imported' that copies the transaction memo as its reason."""
    for i in range(n):
        db.execute(
            """
            INSERT INTO transactions
                (id, transaction_date, asset_id, transaction_type,
                 quantity, price_unit, amount_gross, amount_net, currency, source_system, memo)
            VALUES (?, ?, 'US_STK_VTI', 'Buy', 10, 250.0, 2500.0, -2500.0, 'USD', 'SYN', ?)
            """,
            [500 + i, f"2026-08-{10 + i:02d}", f"SYN BROKER DESC {i}"],
        )
        db.execute(
            """
            INSERT INTO trade_logs
                (id, log_date, asset_id, action, quantity, price, amount,
                 suggestion_source, decision_reason, linked_transaction_id)
            VALUES (?, ?, 'US_STK_VTI', 'Buy', 10, 250.0, 2500.0, 'imported', ?, ?)
            """,
            [300 + i, f"2026-08-{10 + i:02d}", f"SYN BROKER DESC {i}", 500 + i],
        )


def test_owner_trades_are_on_the_timeline(client, db):
    """Trades with no AI attribution are real decisions; they are simply not the AI's."""
    _seed_owner_trades(db, n=4)
    items = client.get("/decisions/timeline?type=trade").json()["items"]
    assert [i["origin_ref"] for i in items] == [f"trade_logs:{100 + i}" for i in (3, 2, 1, 0)]


def test_imported_fills_are_not_decisions(client, db):
    """D3: a fill the importer wrote — reason copied from the transaction memo — is not listed."""
    _seed_imported_fills(db, n=5)
    assert client.get("/decisions/timeline?type=trade").json()["items"] == []


def test_drift_alerts_are_listed(client, db):
    db.execute(
        """
        INSERT INTO deviation_actions
            (id, detected_date, created_at, asset_class, deviation_pct,
             tolerance_pct, status)
        VALUES (1, '2026-08-20', '2026-08-20', 'Equity', 7.5, 5.0, 'open')
        """
    )
    items = client.get("/decisions/timeline").json()["items"]
    assert [i["id"] for i in items] == ["drift_1"]


def test_empty_database_is_an_empty_list(client):
    assert client.get("/decisions/timeline").json()["items"] == []


def test_limit_is_a_page_size(client, db):
    _seed_owner_trades(db, n=12)
    assert len(client.get("/decisions/timeline?limit=5").json()["items"]) == 5
