"""compute_verification_report values on a fully migrated schema.

Until 2026-11-16 these went through GET /verification/latest. That route and the rest of
/verification/* were removed with the Review Center page (Program RVW WS-8,
tests/api/test_removed_review_routes.py). The report is still computed and persisted by sync
step P9 (d), so its values keep their tests, now calling the service directly. The
/verification/history tests went with the route (they only exercised its SELECT).

The file keeps its path because tools/release/patch_staging.py rewrites the benchmark proxy
codes below on public export (step 6a7).
"""
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.verification_service import compute_verification_report


def execute_migration(conn, migration_path: Path):
    """Execute SQL migration, stripping comment lines properly."""
    migration_sql = migration_path.read_text()
    lines = [line for line in migration_sql.split('\n') if not line.strip().startswith('--')]
    clean_sql = '\n'.join(lines)
    for stmt in clean_sql.split(';'):
        stmt = stmt.strip()
        if stmt:
            conn.execute(stmt)


@pytest.fixture
def conn():
    """In-memory database with schema.sql and every migration file applied."""
    test_conn = DatabaseConnector(":memory:")
    initialize_schema(test_conn)
    for mig in sorted(Path("src/database/migrations").glob("*.sql")):
        execute_migration(test_conn, mig)
    yield test_conn
    test_conn.close()


def _fixed_today(today: date):
    mock_date = MagicMock(spec=date, wraps=date)
    mock_date.today.return_value = today
    return patch("src.services.verification_service.date", mock_date)


def test_report_has_its_fields_on_an_empty_database(conn):
    data = compute_verification_report(conn, persist=False)
    for key in ("adoption_rate", "max_drift", "total_insights", "verdict_hit_rate", "adoption_history"):
        assert key in data


def test_report_excludes_lessons_from_adoption_rate(conn):
    conn.execute(
        """
        INSERT INTO insights (
            insight_date, insight_type, category, content, adopted, created_at, title
        ) VALUES
          ('2026-03-01', 'recommendation', 'recommendation', 'Keep SGOV core', 1, '2026-03-01 10:00:00', 'Keep SGOV core'),
          ('2026-03-02', 'lesson', 'lesson', 'Learned discipline', NULL, '2026-03-02 10:00:00', 'Learned discipline')
        """
    )
    data = compute_verification_report(conn, persist=False)
    assert data["total_insights"] == 1
    assert data["adoption_rate"] == 100.0


def test_report_returns_portfolio_and_benchmark_when_market_data_exists(conn):
    today = date(2025, 6, 15)    # fixed mid-month — never equals month_start
    month_start = date(2025, 6, 1)
    conn.execute(
        """
        INSERT INTO holdings (
            snapshot_date, asset_id, source_system, market_value, is_shadow, authority_source
        ) VALUES
          (?, 'US_STK_SGOV', 'Schwab_CSV', 1000, FALSE, 'reader'),
          (?, 'US_STK_SGOV', 'Schwab_CSV', 1100, FALSE, 'reader')
        """,
        (str(month_start), str(today)),
    )
    conn.execute(
        """
        INSERT INTO market_daily (code, date, close)
        VALUES ('000300', ?, 100), ('000300', ?, 105)
        """,
        (str(month_start), str(today)),
    )
    with _fixed_today(today):
        data = compute_verification_report(conn, persist=False)
    assert data["portfolio_return"] == 10.0
    assert data["benchmark_return"] == 5.0
    assert data["alpha"] == 5.0


def test_report_uses_balance_sheet_history_and_benchmark_proxy_when_primary_code_missing(conn):
    today = date(2025, 6, 15)
    month_start = date(2025, 6, 1)
    prior_month_end = month_start - timedelta(days=1)
    conn.execute(
        """
        INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload)
        VALUES (?, ?, '{"合计总资产": 1000.0}')
        """,
        (f"bs_{prior_month_end.isoformat()}", str(prior_month_end)),
    )
    conn.execute(
        """
        INSERT INTO holdings (
            snapshot_date, asset_id, source_system, market_value, is_shadow, authority_source
        ) VALUES
          (?, 'US_STK_SGOV', 'Schwab_CSV', 900, TRUE, 'reader'),
          (?, 'US_STK_SGOV', 'Schwab_CSV', 1100, FALSE, 'reader')
        """,
        (str(month_start), str(today)),
    )
    conn.execute(
        """
        INSERT INTO market_daily (code, date, close)
        VALUES ('000300', ?, 100), ('000300', ?, 108)
        """,
        (str(prior_month_end), str(today)),
    )
    # Pin the proxy list rather than inheriting it from whatever config is on disk:
    # the subject is the fallback behaviour (the configured code has no data, so the
    # proxies are tried), not which codes a given machine's settings.yaml lists.
    with patch(
        "src.verification.monthly_verifier.get_benchmark_proxy_codes",
        return_value=("000300", "CSI300", "000300", "CSI300", "SPY", "^GSPC"),
    ), _fixed_today(today):
        data = compute_verification_report(conn, persist=False)
    assert data["portfolio_return"] == 10.0
    assert data["benchmark_return"] == 8.0
    assert data["alpha"] == 2.0


def test_compute_persists_portfolio_benchmark_alpha_to_db(conn):
    """The sync P9 (d) path: persist=True stores the return columns in verification_logs."""
    today = date(2025, 6, 15)
    month_start = date(2025, 6, 1)
    conn.execute(
        """
        INSERT INTO holdings (
            snapshot_date, asset_id, source_system, market_value, is_shadow, authority_source
        ) VALUES
          (?, 'US_STK_SGOV', 'Schwab_CSV', 1000, FALSE, 'reader'),
          (?, 'US_STK_SGOV', 'Schwab_CSV', 1100, FALSE, 'reader')
        """,
        (str(month_start), str(today)),
    )
    conn.execute(
        """
        INSERT INTO market_daily (code, date, close)
        VALUES ('000300', ?, 100), ('000300', ?, 105)
        """,
        (str(month_start), str(today)),
    )
    with _fixed_today(today):
        compute_verification_report(conn)

    row = conn.execute(
        """
        SELECT portfolio_return, benchmark_return, alpha
        FROM verification_logs
        WHERE verification_type = 'monthly'
        ORDER BY created_at DESC
        LIMIT 1
        """
    ).fetchone()
    assert row is not None, "verification_logs row was not inserted"
    assert float(row[0]) == pytest.approx(10.0)
    assert float(row[1]) == pytest.approx(5.0)
    assert float(row[2]) == pytest.approx(5.0)
