"""Regression tests for BACKLOG H1 (2026-12-04): a sync whose Schwab reader read no file.

The cloud named Schwab uploads ``*_Schwab_Positions.csv`` (settings ``file_patterns``) while the
reader globbed only the YAML's ``Individual-Positions-*.csv``. The first sync after a container
restart read nothing, and two shadow-phase rules then dropped Schwab's SGOV and USD cash:

* the co-authority tombstone took an asset whose row at Schwab's latest file date was shadowed
  by the Consolidated merge as "absent from the latest file" (an ACAT transfer);
* the merge counted only active broker rows, but it had shadowed those rows itself last sync.

Covers ``_with_file_patterns`` / ``sync_config_source``, ``_shadow_coauthority_tombstone``,
``_consolidate_coauthority_holdings`` and integrity check ``consolidated_equals_sum``.
"""
import shutil
from datetime import date
from pathlib import Path

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.sources.base import READ_STATUS_KEY, READ_STATUS_OK, READ_STATUS_SOURCE_MISSING, READ_WARNINGS_KEY
from src.sync.phases._shadow import _consolidate_coauthority_holdings, _shadow_coauthority_tombstone
from src.validation.data_integrity_gate import _check_consolidated_equals_sum, _check_shadow_mutual_exclusion

pytestmark = pytest.mark.pipeline

FIXTURES = Path(__file__).parent.parent / "fixtures" / "readers"
OLD = date(2026, 4, 3)            # an old Schwab snapshot whose rows were never swept
SCHWAB_FILE = date(2026, 10, 19)  # Schwab's latest file
IBKR_FILE = date(2026, 11, 30)    # IBKR's latest file
LAST_MERGE = date(2026, 12, 1)
TODAY = date(2026, 12, 4)
SGOV, CASH, BRK = "US_STK_SGOV", "CASH_USD", "US_STK_BRK-B"


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    yield conn
    conn.close()


def _row(db, day, asset_id, source, qty, value, *, shadow=False, price_source=None):
    db.execute(
        """
        INSERT INTO holdings (snapshot_date, asset_id, asset_name, asset_type, quantity, unit,
                              cost_price_unit, market_price_unit, market_value, currency, account,
                              source_system, price_source, is_shadow)
        VALUES (?, ?, ?, 'ETF', ?, 'share', 0, 1, ?, 'USD', 'Test', ?, ?, ?)
        """,
        (day, asset_id, asset_id, qty, value, source, price_source, shadow),
    )


def _active(db, asset_id):
    return db.execute(
        "SELECT source_system, snapshot_date, quantity FROM holdings "
        "WHERE asset_id = ? AND is_shadow = FALSE ORDER BY snapshot_date, source_system",
        (asset_id,),
    ).fetchall()


def _after_previous_merge(db, *, schwab_holds_sgov=True):
    """The DB as the 12-01 sync left it: broker rows merged and shadowed, Consolidated active."""
    _row(db, OLD, SGOV, "Schwab_CSV", 310, 200_000)            # never swept, still active
    _row(db, SCHWAB_FILE, BRK, "Schwab_CSV", 40, 160_000)
    if schwab_holds_sgov:
        _row(db, SCHWAB_FILE, SGOV, "Schwab_CSV", 300, 200_000, shadow=True)
        _row(db, SCHWAB_FILE, CASH, "Schwab_CSV", 1, 1_000, shadow=True)
    else:
        _row(db, date(2026, 9, 18), SGOV, "Schwab_CSV", 300, 200_000, shadow=True)
    _row(db, IBKR_FILE, SGOV, "Broker_IBKR", 500, 333_000, shadow=True)
    _row(db, IBKR_FILE, CASH, "Broker_IBKR", 1, 3_000, shadow=True)
    _row(db, LAST_MERGE, SGOV, "Consolidated", 800 if schwab_holds_sgov else 500,
         533_000 if schwab_holds_sgov else 333_000)
    _row(db, LAST_MERGE, CASH, "Consolidated", 1, 4_000 if schwab_holds_sgov else 3_000)


def test_tombstone_keeps_an_asset_the_merge_superseded(db):
    _after_previous_merge(db)

    assert _shadow_coauthority_tombstone(db, as_of_date=TODAY) == 0
    assert ("Schwab_CSV", OLD, 310) in [(s, d, float(q)) for s, d, q in _active(db, SGOV)]
    tombstones = db.execute(
        "SELECT COUNT(*) FROM holdings WHERE price_source = 'coauthority_tombstone'").fetchone()[0]
    assert tombstones == 0


def test_merge_without_reread_keeps_both_brokers(db):
    """Neither broker reader brought rows this sync: the merge still sums both."""
    _after_previous_merge(db)

    _shadow_coauthority_tombstone(db, as_of_date=TODAY)
    _consolidate_coauthority_holdings(db, as_of_date=TODAY)

    sgov = db.execute(
        "SELECT quantity FROM holdings WHERE asset_id = ? AND source_system = 'Consolidated' "
        "AND is_shadow = FALSE AND snapshot_date = ?", (SGOV, TODAY)).fetchall()
    assert [float(q) for (q,) in sgov] == [pytest.approx(800)]
    assert _check_consolidated_equals_sum(db).passed
    assert _check_shadow_mutual_exclusion(db).passed


def test_merge_restores_the_last_broker_holding_the_asset(db):
    """Schwab's latest file no longer lists SGOV: IBKR's row (shadowed by the last merge) comes back."""
    _after_previous_merge(db, schwab_holds_sgov=False)

    _shadow_coauthority_tombstone(db, as_of_date=TODAY)   # P4 order: tombstone, then merge
    _consolidate_coauthority_holdings(db, as_of_date=TODAY)

    active_sgov = [(s, d, float(q)) for s, d, q in _active(db, SGOV)]
    assert ("Broker_IBKR", IBKR_FILE, 500) in active_sgov
    assert not any(s == "Consolidated" for s, _, _ in active_sgov)
    assert not any(s == "Schwab_CSV" and d > OLD for s, d, _ in active_sgov)
    assert _check_shadow_mutual_exclusion(db).passed


def test_check_ignores_a_zero_tombstone_dated_after_the_broker_file(db):
    """The bad 12-04 tombstone postdates Schwab's next real file (dated by its own as-of date)."""
    _row(db, LAST_MERGE, SGOV, "Schwab_CSV", 300, 200_000, shadow=True)
    _row(db, TODAY, SGOV, "Schwab_CSV", 0, 0, shadow=True, price_source="coauthority_tombstone")
    _row(db, IBKR_FILE, SGOV, "Broker_IBKR", 500, 333_000, shadow=True)
    _row(db, TODAY, SGOV, "Consolidated", 800, 533_000)

    result = _check_consolidated_equals_sum(db)

    assert result.passed, result.details


def _schwab_config(data_dir, positions, transactions):
    return {"source_registry": {"schwab": {
        "enabled": True, "data_dir": str(data_dir),
        "file_patterns": {"positions": positions, "transactions": transactions},
    }}}


def test_reader_reads_files_named_by_settings_patterns(tmp_path):
    shutil.copy(FIXTURES / "Individual-Positions-2026-05-23-060406.csv", tmp_path / "2026-05-23_Schwab_Positions.csv")
    shutil.copy(FIXTURES / "Individual_XXX342_Transactions_20260523-060417.csv",
                tmp_path / "2026-05-23_Schwab_Transactions.csv")
    from src.sync.schwab_sync import sync_schwab

    result = sync_schwab(_schwab_config(tmp_path, "*_Schwab_Positions.csv", "*_Schwab_Transactions.csv"))

    assert result[READ_STATUS_KEY] == READ_STATUS_OK
    assert not result["holdings"].empty
    assert not result["transactions"].empty
    assert (result["holdings"]["snapshot_date"].astype(str).str.startswith("2026-05-23")).all()


def test_reader_without_a_matching_file_says_so(tmp_path):
    shutil.copy(FIXTURES / "Individual-Positions-2026-05-23-060406.csv", tmp_path)
    from src.sync.schwab_sync import sync_schwab

    result = sync_schwab(_schwab_config(tmp_path, "*_Schwab_Positions.csv", "*_Schwab_Transactions.csv"))

    assert result["holdings"].empty
    assert result[READ_STATUS_KEY] == READ_STATUS_SOURCE_MISSING
    assert any("*_Schwab_Positions.csv" in w for w in result[READ_WARNINGS_KEY])
