"""B56: an insurance premium row changed in the workbook leaves its old copy; the sync names it by amount. Synthetic rows."""
from unittest.mock import patch

import pandas as pd
import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.sync import orchestrator as orch
from src.sync.orchestrator import SyncResult

CONFIG = {"source_registry": {"insurance": {"enabled": True}}}
ROWS = [("2026-03-01", "INS_P1", 100.0), ("2026-04-01", "INS_P1", 100.0), ("2026-04-01", "INS_P2", 2500.0)]


@pytest.fixture
def db(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "ins.duckdb"))
    initialize_schema(conn)
    conn.run_migrations()
    yield conn
    conn.close()


def _sync(db, rows):
    frame = pd.DataFrame([{"payment_date": pd.Timestamp(day), "asset_id": asset, "transaction_type": "premium_payment",
                           "quantity": 0.0, "amount": amount, "currency": "CNY", "account": "Insurance",
                           "source_system": "Insurance_Excel"} for day, asset, amount in rows])
    result = SyncResult(success=True)
    with patch.object(orch, "sync_insurance", return_value={"holdings": pd.DataFrame(), "transactions": frame}), \
         patch("src.services.reader_mappings.load_id_field_maps", return_value={}):
        orch._run_insurance_reader(db, CONFIG, result)
    assert not [w for w in result.warnings if "sync error" in w], result.warnings
    return [w for w in result.warnings if "not in the workbook" in w]


def test_the_same_workbook_again_gives_no_warning(db):
    assert _sync(db, ROWS) == [] and _sync(db, ROWS) == []


def test_a_changed_amount_is_named_with_its_amount(db):
    _sync(db, ROWS)
    (warning,) = _sync(db, [(d, a, 2600.0 if a == "INS_P2" else v) for d, a, v in ROWS])
    assert warning.startswith("Insurance: 1 stored transaction(s)")
    assert "2026-04-01 premium_payment amount 2,500.00" in warning


def test_an_empty_read_reports_nothing(db):
    _sync(db, ROWS)
    assert _sync(db, []) == []
