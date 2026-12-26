import os
from pathlib import Path
from typing import Callable, Generator, Optional, Tuple
from fastapi import Depends, HTTPException, Query, Response

from src.database.connector import (
    DatabaseConnector,
    connect_readonly_with_retry,
    is_transient_conflict,
    resolve_db_path,
)
from src.services.money import reporting
from src.services.money.reporting import CurrencyChoice, ReportingContext

REQUIRED_CORE_TABLES = ("holdings", "transactions", "sync_audit_reports")
DEFAULT_MIN_FILE_BYTES = 1_000_000


class DatabaseConfigurationError(RuntimeError):
    """Raised when API database is missing expected runtime prerequisites."""


def _min_file_size_bytes() -> int:
    raw = os.getenv("UIS_DB_MIN_FILE_BYTES")
    if raw is None:
        return DEFAULT_MIN_FILE_BYTES
    try:
        return max(0, int(raw))
    except ValueError:
        return DEFAULT_MIN_FILE_BYTES


def validate_operational_database(
    conn: DatabaseConnector,
    min_file_size_bytes: Optional[int] = None,
    required_tables: Tuple[str, ...] = REQUIRED_CORE_TABLES,
) -> None:
    """Ensure API runtime DB points to a healthy database."""
    min_size = _min_file_size_bytes() if min_file_size_bytes is None else max(0, min_file_size_bytes)

    if conn.db_path != ":memory:" and min_size > 0:
        db_file = Path(conn.db_path)
        if not db_file.exists():
            raise DatabaseConfigurationError(
                f"database file does not exist: {db_file}"
            )
        file_size = db_file.stat().st_size
        if file_size < min_size:
            raise DatabaseConfigurationError(
                f"database file too small ({file_size} bytes, expected >= {min_size}): {db_file}"
            )

    try:
        table_rows = conn.execute("SHOW TABLES").fetchall()
    except Exception as exc:
        raise DatabaseConfigurationError(
            f"unable to inspect database tables for {conn.db_path}: {exc}"
        ) from exc

    existing_tables = {row[0] for row in table_rows}
    missing_tables = [name for name in required_tables if name not in existing_tables]
    if missing_tables:
        missing = ", ".join(missing_tables)
        raise DatabaseConfigurationError(
            f"database missing required tables ({missing}): {conn.db_path}"
        )

def get_writable_db() -> Generator[DatabaseConnector, None, None]:
    """
    Dependency to yield a writable DatabaseConnector instance.
    Use this for mutation endpoints (POST, DELETE, PUT) that need to write to the DB.
    Opens the database in read-write mode.
    """
    db_path = resolve_db_path()
    conn: Optional[DatabaseConnector] = None
    try:
        conn = DatabaseConnector(db_path, read_only=False)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Database not ready: unable to open writable database at {db_path}: {exc}",
        ) from exc

    try:
        validate_operational_database(conn)
        yield conn
    except DatabaseConfigurationError as exc:
        raise HTTPException(status_code=500, detail=f"Database not ready: {exc}") from exc
    finally:
        conn.close()


def get_db_path() -> str:
    """Path only, for a route that must not hold a connection while it waits (request body, network)."""
    return resolve_db_path()


def get_db() -> Generator[DatabaseConnector, None, None]:
    """
    Dependency to yield a DatabaseConnector instance.
    Ensures connection is closed after request.
    Opens database in read-only mode to allow concurrent API access.
    """
    db_path = resolve_db_path()
    conn: Optional[DatabaseConnector] = None
    # Open READ-ONLY with retry. A writer (GCS flush CHECKPOINT or a write request)
    # briefly holds a read-write connection; DuckDB forbids mixing read-only and
    # read-write opens to one file in a single process. All read paths share this
    # helper so they stay read-only and only ever contend briefly with real writers.
    try:
        conn = connect_readonly_with_retry(db_path)
    except Exception as exc:
        if is_transient_conflict(exc):
            # A writer held the lock for the whole retry budget — temporarily
            # unavailable, not a hard error. 503 + Retry-After lets the client retry.
            raise HTTPException(
                status_code=503,
                detail="Database temporarily busy (write in progress); please retry.",
                headers={"Retry-After": "1"},
            ) from exc
        raise HTTPException(
            status_code=500,
            detail=f"Database not ready: unable to open database at {db_path}: {exc}",
        ) from exc

    try:
        validate_operational_database(conn)
        yield conn
    except DatabaseConfigurationError as exc:
        raise HTTPException(status_code=500, detail=f"Database not ready: {exc}") from exc
    finally:
        conn.close()


# ── Reporting currency (docs/api-specs/reporting-currency.md A3, A5) ─────────

def reporting_currency(
    currency: Optional[str] = Query(None, description="Reporting currency: CNY or USD"),
    db: DatabaseConnector = Depends(get_db),
) -> CurrencyChoice:
    """Requested currency: ``?currency=`` → ``user_profile.reporting_currency`` → CNY.

    An unsupported value raises ``ReportingCurrencyError`` (422 via the handler in main.py).
    The profile is read on the request's own read-only connection (``get_db`` is cached per
    request, so a route declaring ``db`` too shares this one connection).
    """
    return reporting.resolve_choice(db, currency)


def _context_dependency(usd: bool, cny_by_design: bool = False) -> Callable[..., ReportingContext]:
    def dependency(
        response: Response,
        choice: CurrencyChoice = Depends(reporting_currency),
        db: DatabaseConnector = Depends(get_db),
    ) -> ReportingContext:
        ctx = reporting.build_context(db, choice, usd_ready=usd, cny_by_design=cny_by_design)
        ctx.today_rate(reporting.ENVELOPE_PAIR)  # the envelope reports the request's today rate
        response.headers.update(ctx.headers())   # dropped when the route returns an error response
        return ctx

    dependency.__name__ = f"reporting_context_usd_{str(usd).lower()}" + ("_cny_by_design" if cny_by_design else "")
    return dependency


_CONTEXT_DEPENDENCIES = {flag: _context_dependency(flag) for flag in (False, True)}
_CNY_BY_DESIGN_DEPENDENCY = _context_dependency(False, cny_by_design=True)


def reporting_context(usd: bool = False, cny_by_design: bool = False) -> Callable[..., ReportingContext]:
    """Dependency factory: the request's ``ReportingContext``, built once, headers set.

    ``usd=True`` marks an endpoint whose money fields are computed in R (WS-5b onward); with
    the default the endpoint serves CNY whatever was requested. ``cny_by_design=True`` marks a
    stored-audit-record route: CNY in every view, reason ``cny_by_design`` for a USD request
    (text-outputs-currency.md T2). Not for routes on
    ``get_writable_db``: they call ``reporting.build_context`` on their own connection.
    """
    if cny_by_design:
        return _CNY_BY_DESIGN_DEPENDENCY
    return _CONTEXT_DEPENDENCIES[bool(usd)]


def cny_by_design_context(db, raw_currency=None, response: Optional[Response] = None) -> ReportingContext:
    """The context of a stored-audit-record route that opens its own connection
    (text-outputs-currency.md T2): resolved on ``db`` (never a second connection), CNY in every
    view, reason ``cny_by_design`` for a USD request. Sets the envelope headers on ``response``
    when given. ``db`` may be None (a health route whose database is unreadable): the profile
    then reads as unset and the rate as unknown, never an error. ``raw_currency`` that is not a
    string (a route function called directly, whose default is FastAPI's marker) means unset."""
    raw = raw_currency if isinstance(raw_currency, str) else None
    ctx = reporting.build_context(db, reporting.resolve_choice(db, raw), usd_ready=False, cny_by_design=True)
    ctx.today_rate(reporting.ENVELOPE_PAIR)
    if isinstance(response, Response):
        response.headers.update(ctx.headers())
    return ctx
