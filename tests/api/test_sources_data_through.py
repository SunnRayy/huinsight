"""P10 C4: the Data Sources "Data through" column (synthetic in-memory data)."""
from pathlib import Path

import duckdb
import pytest

from src.api.routes.settings import _data_through_all


@pytest.fixture
def db():
    con = duckdb.connect(':memory:')
    con.execute(Path('src/database/schema.sql').read_text())
    yield con
    con.close()


def test_newest_day_per_source_ignores_tombstones(db):
    db.execute("INSERT INTO holdings(snapshot_date, asset_id, source_system, quantity, is_shadow) VALUES "
               "('2026-12-01', 'A', 'Schwab_CSV', 5, FALSE), ('2026-12-04', 'A', 'Schwab_CSV', 0, TRUE), "
               "('2026-11-13', 'G', 'Gold_Excel', 1, FALSE)")
    db.execute("INSERT INTO transactions(id, transaction_date, asset_id, source_system, transaction_type) VALUES "
               "(1, '2026-12-02', 'G', 'Gold_Excel', 'buy')")
    db.execute("INSERT INTO balance_sheet_monthly(record_key, snapshot_date, payload, source_system) "
               "VALUES ('2026-11', '2026-11-01', '{}', 'synthetic')")
    out = _data_through_all(db)
    assert out['Schwab_CSV'] == '2026-12-01'        # the 12-04 zero tombstone is not file data
    assert out['Gold_Excel'] == '2026-12-02'        # transactions count too
    assert out['__financial_summary__'] == '2026-11-30'   # the November row = November month-end


def test_no_db_or_failure_gives_nothing():
    assert _data_through_all(None) == {}
    broken = duckdb.connect(':memory:')
    assert _data_through_all(broken) == {}
