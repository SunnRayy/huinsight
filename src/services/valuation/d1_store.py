"""All SQL of the four D1 tables (V231, docs/api-specs/valuation-d1-engine.md F6).

Every function borrows the caller's connection. Timestamps are stored in UTC without a zone; dates and
decimals come back as ``date`` and ``float``/``Decimal`` and are turned into JSON types by the callers.
"""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from src.database.connector import DatabaseConnector
from src.services.valuation.d1_engine import ReadingStats, SeriesPoint, near_decision_lines

logger = logging.getLogger(__name__)

SNAPSHOT_VALUE_COLUMNS = (
    "as_of_date", "window_start", "window_end", "pe_ttm", "percentile", "count_le", "sample_count",
    "actual_years", "first_date", "near_decision_lines_json", "calendar_diagnostics_json", "data_source",
    "latest_point_source", "gap_missing_days", "unusable_reason", "fetched_at",
)
SNAPSHOT_ATTEMPT_COLUMNS = ("status", "error_code", "attempted_at")
ANCHOR_SETTING_COLUMNS = (
    "invalidation_threshold", "recovery_threshold", "historical_median", "manual_denominator",
    "denominator_as_of", "notes",
)
ANCHOR_AUTO_COLUMNS = (
    "auto_price", "auto_price_date", "auto_currency", "auto_financial_currency", "auto_denominator",
    "auto_denominator_as_of", "auto_share_class_ratio", "auto_sec_check", "auto_fetched_at",
)
ANCHOR_ATTEMPT_COLUMNS = ("auto_status", "auto_error_code", "auto_attempted_at")
OVERRIDE_COLUMNS = ("source_key", "as_of_date", "pe_ttm", "percentile", "source_label", "notes",
                    "created_at", "updated_at")


def utc_now() -> datetime:
    """UTC, without a zone: the form the TIMESTAMP columns hold."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


@contextmanager
def transaction(db: DatabaseConnector) -> Iterator[None]:
    db.execute("BEGIN TRANSACTION")
    try:
        yield
    except BaseException:
        try:
            db.execute("ROLLBACK")
        except Exception:
            logger.warning("D1 rollback failed", exc_info=True)
        raise
    db.execute("COMMIT")


def _rows(db: DatabaseConnector, columns: Sequence[str], sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    return [dict(zip(columns, row)) for row in db.execute(sql, list(params)).fetchall()]


# ── History ──────────────────────────────────────────────────────────────────

def load_series(db: DatabaseConnector, series_key: str) -> Dict[date, float]:
    rows = db.execute("SELECT observed_date, pe_ttm FROM valuation_d1_history WHERE series_key = ?",
                      [series_key]).fetchall()
    return {day: float(value) for day, value in rows}


def load_points(db: DatabaseConnector, series_key: str, start: date, end: date) -> List[SeriesPoint]:
    rows = db.execute(
        "SELECT observed_date, pe_ttm FROM valuation_d1_history "
        "WHERE series_key = ? AND observed_date BETWEEN ? AND ? ORDER BY observed_date",
        [series_key, start, end]).fetchall()
    return [SeriesPoint(day, float(value)) for day, value in rows]


def write_series(db: DatabaseConnector, series_key: str, changed: Sequence[SeriesPoint],
                 removed: Sequence[date], fetched_at: datetime) -> None:
    """One statement each, inside the caller's transaction. The two sets of dates never overlap."""
    if changed:
        db.execute(
            """
            INSERT INTO valuation_d1_history (series_key, observed_date, pe_ttm, fetched_at)
            SELECT ?, unnest(?::DATE[]), unnest(?::DOUBLE[])::DECIMAL(10,2), ?::TIMESTAMP
            ON CONFLICT (series_key, observed_date)
            DO UPDATE SET pe_ttm = EXCLUDED.pe_ttm, fetched_at = EXCLUDED.fetched_at
            """,
            [series_key, [p.day for p in changed], [p.pe for p in changed], fetched_at])
    if removed:
        db.execute(
            "DELETE FROM valuation_d1_history WHERE series_key = ? "
            "AND observed_date IN (SELECT unnest(?::DATE[]))",
            [series_key, list(removed)])


# ── Snapshots ────────────────────────────────────────────────────────────────

def snapshot_values(stats: ReadingStats, *, data_source: str, latest_point_source: str, fetched_at: Optional[datetime],
                    gap_missing_days: int = 0, unusable_reason: Optional[str] = None,
                    calendar: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The value columns of one reading. An ``end_date`` read builds the same dict without storing it."""
    return {
        "as_of_date": stats.as_of, "window_start": stats.window_start, "window_end": stats.window_end,
        "pe_ttm": stats.pe, "percentile": stats.percentile, "count_le": stats.count_le,
        "sample_count": stats.sample_count, "actual_years": stats.actual_years, "first_date": stats.first_date,
        "near_decision_lines_json": json.dumps(near_decision_lines(stats.count_le, stats.sample_count)),
        "calendar_diagnostics_json": json.dumps(calendar) if calendar else None,
        "data_source": data_source, "latest_point_source": latest_point_source,
        "gap_missing_days": gap_missing_days, "unusable_reason": unusable_reason, "fetched_at": fetched_at,
    }


def load_snapshots(db: DatabaseConnector) -> Dict[str, Dict[str, Any]]:
    columns = ("series_key",) + SNAPSHOT_VALUE_COLUMNS + SNAPSHOT_ATTEMPT_COLUMNS
    rows = _rows(db, columns, f"SELECT {', '.join(columns)} FROM valuation_d1_snapshots")
    return {row["series_key"]: parse_snapshot(row) for row in rows}


def parse_snapshot(row: Dict[str, Any]) -> Dict[str, Any]:
    parsed = dict(row)
    parsed["near_decision_lines"] = json.loads(parsed.pop("near_decision_lines_json") or "[]")
    parsed["calendar"] = json.loads(parsed.pop("calendar_diagnostics_json") or "null")
    return parsed


def _upsert(db: DatabaseConnector, table: str, keys: Dict[str, Any], values: Dict[str, Any],
            insert_only: Optional[Dict[str, Any]] = None) -> None:
    row = {**keys, **values, **(insert_only or {})}
    updates = ", ".join(f"{name} = EXCLUDED.{name}" for name in values)
    db.execute(
        f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))}) "
        f"ON CONFLICT ({', '.join(keys)}) DO UPDATE SET {updates}",
        list(row.values()))


def write_snapshot(db: DatabaseConnector, series_key: str, values: Dict[str, Any], *, status: str,
                   error_code: Optional[str], attempted_at: datetime) -> None:
    """Only the columns in ``values`` change. A failed attempt passes none, so the last good value stays."""
    unknown = set(values) - set(SNAPSHOT_VALUE_COLUMNS)
    if unknown:
        raise ValueError(f"unknown snapshot columns: {sorted(unknown)}")
    _upsert(db, "valuation_d1_snapshots", {"series_key": series_key},
            {**values, "status": status, "error_code": error_code, "attempted_at": attempted_at})


# ── Manual values ────────────────────────────────────────────────────────────

def latest_override(db: DatabaseConnector, source_key: str, on_or_before: date) -> Optional[Dict[str, Any]]:
    rows = _rows(db, OVERRIDE_COLUMNS,
                 f"SELECT {', '.join(OVERRIDE_COLUMNS)} FROM valuation_d1_manual_overrides "
                 "WHERE source_key = ? AND as_of_date <= ? ORDER BY as_of_date DESC LIMIT 1",
                 [source_key, on_or_before])
    return rows[0] if rows else None


def write_override(db: DatabaseConnector, source_key: str, as_of_date: date, values: Dict[str, Any],
                   now: datetime) -> None:
    _upsert(db, "valuation_d1_manual_overrides", {"source_key": source_key, "as_of_date": as_of_date},
            {**values, "updated_at": now}, insert_only={"created_at": now})


def clear_overrides(db: DatabaseConnector, source_key: str, *, latest_only: bool) -> Tuple[int, int]:
    """(removed, remaining)."""
    count = "SELECT COUNT(*) FROM valuation_d1_manual_overrides WHERE source_key = ?"
    before = db.execute(count, [source_key]).fetchone()[0]
    sql = "DELETE FROM valuation_d1_manual_overrides WHERE source_key = ?"
    params: List[Any] = [source_key]
    if latest_only:
        sql += (" AND as_of_date = (SELECT MAX(as_of_date) FROM valuation_d1_manual_overrides "
                "WHERE source_key = ?)")
        params.append(source_key)
    db.execute(sql, params)
    remaining = db.execute(count, [source_key]).fetchone()[0]
    return before - remaining, remaining


# ── Anchors ──────────────────────────────────────────────────────────────────

def load_anchors(db: DatabaseConnector, ticker: Optional[str] = None,
                 metric: Optional[str] = None) -> List[Dict[str, Any]]:
    columns = ("ticker", "metric") + ANCHOR_SETTING_COLUMNS + ANCHOR_AUTO_COLUMNS + ANCHOR_ATTEMPT_COLUMNS
    where, params = "", []
    if ticker is not None:
        where, params = " WHERE ticker = ? AND metric = ?", [ticker, metric]
    return _rows(db, columns,
                 f"SELECT {', '.join(columns)} FROM valuation_anchors{where} ORDER BY ticker, metric", params)


def write_anchor_settings(db: DatabaseConnector, ticker: str, metric: str, settings: Dict[str, Any],
                          now: datetime) -> None:
    """Settings only: what the refresh observed (``auto_*``) stays."""
    values = {name: settings.get(name) for name in ANCHOR_SETTING_COLUMNS}
    _upsert(db, "valuation_anchors", {"ticker": ticker, "metric": metric},
            {**values, "updated_at": now}, insert_only={"created_at": now})


def write_anchor_observation(db: DatabaseConnector, ticker: str, metric: str, values: Dict[str, Any], *,
                             status: str, error_code: Optional[str], attempted_at: datetime) -> None:
    """Observations only. An anchor deleted while the run was fetching is not created again."""
    unknown = set(values) - set(ANCHOR_AUTO_COLUMNS)
    if unknown:
        raise ValueError(f"unknown anchor columns: {sorted(unknown)}")
    row = {**values, "auto_status": status, "auto_error_code": error_code, "auto_attempted_at": attempted_at}
    db.execute(f"UPDATE valuation_anchors SET {', '.join(f'{name} = ?' for name in row)} "
               "WHERE ticker = ? AND metric = ?", list(row.values()) + [ticker, metric])


def delete_anchor(db: DatabaseConnector, ticker: str, metric: str) -> bool:
    found = db.execute("SELECT 1 FROM valuation_anchors WHERE ticker = ? AND metric = ?",
                       [ticker, metric]).fetchone()
    db.execute("DELETE FROM valuation_anchors WHERE ticker = ? AND metric = ?", [ticker, metric])
    return found is not None


def latest_close(db: DatabaseConnector, ticker: str) -> Optional[Tuple[date, Any]]:
    """(date, close) of the ticker's own latest day in ``market_daily``; native listing currency."""
    return db.execute("SELECT date, close FROM market_daily WHERE code = ? AND close > 0 "
                      "ORDER BY date DESC LIMIT 1", [ticker]).fetchone()
