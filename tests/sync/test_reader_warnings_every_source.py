"""BACKLOG B19: every reader's format-check / missing-file warnings reach the sync result (U3 was CN Fund only)."""
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from src.sources.base import READ_WARNINGS_KEY
from src.sync import orchestrator as orch
from src.sync.orchestrator import SyncResult

WARNING = "format check failed: header row moved"
RUNNERS = [
    ("_run_gold_reader", "sync_gold", "gold", "Gold"),
    ("_run_insurance_reader", "sync_insurance", "insurance", "Insurance"),
    ("_run_rsu_reader", "sync_rsu", "rsu", "RSU"),
    ("_run_ibkr_reader", "sync_ibkr", "ibkr", "IBKR"),
    ("_run_schwab_reader", "sync_schwab", "schwab", "Schwab"),
    ("_run_cn_fund_reader", "sync_cn_fund", "cn_fund", "CN Fund"),
]


@pytest.mark.parametrize("runner, reader, key, label", RUNNERS)
def test_a_reader_warning_reaches_the_sync_result(runner, reader, key, label):
    config = {"source_registry": {key: {"enabled": True}}}
    answer = {"holdings": pd.DataFrame(), "transactions": pd.DataFrame(), READ_WARNINGS_KEY: [WARNING]}
    result = SyncResult(success=True)
    with patch.object(orch, reader, return_value=answer), \
         patch("src.services.reader_mappings.load_id_field_maps", return_value={}), \
         patch("src.services.reader_mappings.load_reader_mappings", return_value={}):
        getattr(orch, runner)(MagicMock(), config, result)
    assert f"{label}: {WARNING}" in result.warnings, result.warnings


def test_a_reader_without_warnings_adds_none():
    result = SyncResult(success=True)
    orch._show_read_warnings(result, "Gold", {"holdings": pd.DataFrame()})
    orch._show_read_warnings(result, "Gold", None)
    assert result.warnings == []
