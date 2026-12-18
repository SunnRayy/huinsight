"""Page-load GETs must not fail on a busy writer — and must never even try to write.

2026-11-14 (BACKLOG B8): GET /verification/latest and GET /strategy/alignment closed the
request's read-only connection and opened a read-write one to refresh a cached row.
DuckDB refuses a read-write open while the same process holds any read-only connection
to the file (another request's connection, for one), so two overlapping page loads
produced HTTP 500.

2026-11-15 (Program RVW, RC7): GETs are pure reads. verification_logs rows are persisted
only by sync P9 (d); verdicts are scored only by sync P9 (b) and the AI Advisor
record/verify writes.

2026-11-16 (Program RVW WS-8): /verification/*, /strategy/alignment, /strategy/review,
/strategy/targets and the Decision Hub-only /decisions/* routes were removed with their
pages (tests/api/test_removed_review_routes.py). The guard now covers the /decisions GETs
that remain (the Dashboard and the Brief read them).

Each test uses a temp database FILE (the conflict cannot occur on ``:memory:``).
"""
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.routes import decisions as decisions_module
from src.api.routes import export as export_module
from src.classification.schema import create_classification_tables
from src.database.connector import DatabaseConnector, connect_readonly_with_retry
from src.database.schema import initialize_schema

app = FastAPI()
app.include_router(decisions_module.router)
app.include_router(export_module.router)

_REMAINING_GETS = ["/decisions/timeline", "/decisions/intelligence", "/decisions/alerts"]


def _apply_migrations(conn) -> None:
    for mig in sorted(Path("src/database/migrations").glob("*.sql")):
        lines = [ln for ln in mig.read_text().split("\n") if not ln.strip().startswith("--")]
        for stmt in "\n".join(lines).split(";"):
            if stmt.strip():
                conn.execute(stmt)


@pytest.fixture
def db_file(tmp_path):
    """A schema-complete temp DB file."""
    path = str(tmp_path / "busy.duckdb")
    conn = DatabaseConnector(path)
    initialize_schema(conn)
    create_classification_tables(conn)
    _apply_migrations(conn)
    conn.close()
    return path


@pytest.fixture
def busy_client(db_file):
    """Requests get a read-only connection while another read-only connection is held open."""
    other_request = connect_readonly_with_retry(db_file)
    app.dependency_overrides[get_db] = lambda: connect_readonly_with_retry(db_file)
    yield TestClient(app)
    app.dependency_overrides.clear()
    other_request.close()


def test_the_conflict_this_guards_against_is_real(db_file):
    """Anti-vacuity: with a reader open, a read-write open of the same file really is refused."""
    reader = connect_readonly_with_retry(db_file)
    try:
        with pytest.raises(Exception) as err:
            DatabaseConnector(db_file, read_only=False)
        from src.database.connector import is_transient_conflict
        assert is_transient_conflict(err.value)
    finally:
        reader.close()


@pytest.mark.parametrize("path", _REMAINING_GETS)
def test_get_answers_while_the_writer_is_unavailable(busy_client, path):
    r = busy_client.get(path)
    assert r.status_code == 200, r.text


# ── RC7: these GETs never write ─────────────────────────────────────────────


def _forbid_writer_opens(monkeypatch):
    """Any read-write DatabaseConnector open from the route modules fails the test."""
    real = DatabaseConnector
    attempts = []

    def guarded(db_path=None, read_only=True, **kwargs):
        if read_only is False:
            attempts.append(db_path)
            raise AssertionError("a GET tried to open a read-write connection")
        return real(db_path, read_only=read_only, **kwargs)

    monkeypatch.setattr(decisions_module, "DatabaseConnector", guarded, raising=False)
    return attempts


def _seed_scoreable_decision(path: str) -> None:
    """A matured owner-judged trade with prices on both sides of +30d: exactly what
    score_all_trades would verdict (and what the removed GET /decisions/scorecard did)."""
    conn = DatabaseConnector(path)
    conn.execute(
        """
        INSERT INTO trade_logs (log_date, asset_id, asset_name, action, verification_result,
                                verification_status, suggestion_source)
        VALUES ('2026-01-13', 'US_ETF_SYN', 'SYN', 'Buy', '明智且及时的操作', 'pending', 'manual')
        """
    )
    conn.execute(
        "INSERT INTO market_daily (code, date, close, open) VALUES "
        "('SYN', '2026-01-13', 100, 100), ('SYN', '2026-02-12', 110, 110)"
    )
    conn.close()


def _db_state(path: str) -> tuple:
    conn = connect_readonly_with_retry(path)
    try:
        return (
            conn.execute("SELECT COUNT(*) FROM verification_logs").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM verdict_audit").fetchone()[0],
            conn.execute(
                "SELECT id, verdict, outcome_pct, verification_status, suggestion_source, "
                "verification_result FROM trade_logs ORDER BY id"
            ).fetchall(),
        )
    finally:
        conn.close()


@pytest.mark.parametrize("path", _REMAINING_GETS)
def test_get_never_opens_a_writer_without_contention(db_file, monkeypatch, path):
    """No other reader holds the file, so a writer COULD be taken — it must not be."""
    _seed_scoreable_decision(db_file)
    before = _db_state(db_file)
    attempts = _forbid_writer_opens(monkeypatch)
    app.dependency_overrides[get_db] = lambda: connect_readonly_with_retry(db_file)
    try:
        r = TestClient(app).get(path)
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200, r.text
    assert attempts == []
    assert _db_state(db_file) == before


@pytest.mark.parametrize("path", _REMAINING_GETS)
def test_get_never_writes_through_a_writable_request_connection(db_file, path):
    """Even handed a read-write connection, the GET leaves every table unchanged
    (the removed /verification/latest inserted a log row on each load; the removed
    /decisions/scorecard scored and relabelled trades)."""
    _seed_scoreable_decision(db_file)
    before = _db_state(db_file)
    conn = DatabaseConnector(db_file, read_only=False)
    app.dependency_overrides[get_db] = lambda: conn
    try:
        r = TestClient(app).get(path)
    finally:
        app.dependency_overrides.clear()
        conn.close()
    assert r.status_code == 200, r.text
    assert _db_state(db_file) == before


def test_the_ai_context_download_answers_while_a_reader_is_open(busy_client, monkeypatch):
    """BACKLOG B14: GET /export/ai-context opened a read-write connector with no path (the default,
    production path) for a download, so it failed while any reader was open and held the writer.
    It must read through the request connection, never open one of its own."""
    def refuse(*_args, **_kwargs):
        raise AssertionError("the download opened its own connection")
    monkeypatch.setattr(export_module, "DatabaseConnector", refuse)
    r = busy_client.get("/export/ai-context")
    assert r.status_code == 200, r.text
    assert r.headers["x-reporting-currency"] == "CNY" and r.text.strip()
