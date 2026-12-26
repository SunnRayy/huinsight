"""B55: a gold row changed in the workbook leaves its old copy in the ledger; the sync says so. Synthetic rows."""
from unittest.mock import patch

import pandas as pd
import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.sync import orchestrator as orch
from src.sync.orchestrator import SyncResult

CONFIG = {"source_registry": {"gold": {"enabled": True}}}
ROWS = [
    ("2025-03-01", "buy", 10.0, 500.0, 5000.0),
    ("2025-03-01", "buy", 8.0, 625.0, 5000.0),        # another order, same day and amount
    ("2025-06-01", "interest", 0.5, 510.0, 255.0),
    ("2025-07-01", "buy", 1.0, 520.0, None),          # no recorded amount
]


@pytest.fixture
def db(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "gold.duckdb"))
    initialize_schema(conn)
    conn.run_migrations()
    yield conn
    conn.close()


def _sync(db, rows):
    frame = pd.DataFrame([{
        "transaction_date": pd.Timestamp(day), "asset_id": "GOLD_PAPER_CMB", "asset_name": "Paper gold",
        "transaction_type": kind, "quantity": qty, "price_unit": price, "amount_gross": amount, "amount_net": amount,
        "commission_fee": 0.0, "currency": "CNY", "account": "A", "source_system": "Gold_Excel",
    } for day, kind, qty, price, amount in rows])
    result = SyncResult(success=True)
    with patch.object(orch, "sync_gold", return_value={"holdings": pd.DataFrame(), "transactions": frame}), \
         patch("src.services.reader_mappings.load_id_field_maps", return_value={}):
        orch._run_gold_reader(db, CONFIG, result)
    assert not [w for w in result.warnings if "sync error" in w], result.warnings
    return [w for w in result.warnings if "not in the workbook" in w]


def _count(db):
    return db.execute("SELECT COUNT(*) FROM transactions WHERE source_system = 'Gold_Excel'").fetchone()[0]


def test_the_same_workbook_again_gives_no_warning(db):
    assert _sync(db, ROWS) == []
    assert _sync(db, ROWS) == []
    assert _count(db) == len(ROWS)


@pytest.mark.parametrize("changed", [
    ("2025-04-01", "interest", 0.5, 510.0, 255.0),
    ("2025-06-01", "interest", 0.5, 510.0, 256.0),
])
def test_a_changed_row_is_reported_until_it_is_archived(db, changed):
    _sync(db, ROWS)
    edited = [changed if r[1] == "interest" else r for r in ROWS]
    for _ in range(2):
        (warning,) = _sync(db, edited)
        assert warning.startswith("Gold: 1 stored transaction(s)") and "2025-06-01 interest 0.5" in warning
    assert _count(db) == len(ROWS) + 1


def test_an_empty_read_reports_nothing(db):
    _sync(db, ROWS)
    assert _sync(db, []) == []


def test_other_sources_are_not_reported(db):
    db.execute("INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
               "currency, source_system) VALUES ('2025-01-01', 'US_STK_X', 'X', 'buy', 1, 'USD', 'Schwab_CSV')")
    assert _sync(db, ROWS) == []
