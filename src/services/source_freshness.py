"""Per-source data freshness and configurable staleness thresholds (A4).

Pure domain service — zero imports from ``src.api`` or ``fastapi``.
Spec: ``docs/api-specs/month-end-intake.md`` §3.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from typing import Any, Dict, Optional, Tuple

from src.financial_analysis.twr import _month_end, _to_date
from src.services.light_ledger.authority import web_readers
from src.sources.registry import get_registry

logger = logging.getLogger(__name__)

# Aligns with the 15-day month-end grace window: Nov 30 + 31d (Dec 31) + 15d grace (Jan 15)
# -> turns stale on Jan 16 (age_days = 47 > 46). Insurance is reviewed annually.
DEFAULT_THRESHOLD_DAYS: Dict[str, int] = {
    "schwab": 46,
    "ibkr": 46,
    "cn_fund": 46,
    "financial_summary": 46,
    "gold": 46,
    "rsu": 46,
    "insurance": 365,
}
DEFAULT_FALLBACK_THRESHOLD = 46
MIN_THRESHOLD_DAYS = 1
MAX_THRESHOLD_DAYS = 3650

# These three readers stamp sync date or file mtime onto holdings rather than data date;
# measure freshness from max(latest transaction date, latest valid upload/intake date).
UPLOAD_BASED_READERS = frozenset({"rsu", "gold", "insurance"})


class UnknownReaderError(KeyError):
    """Raised when a freshness update names a reader not in the registry."""


class InvalidFreshnessError(ValueError):
    """Raised when threshold_days or exempt fails strict validation."""


@dataclass(frozen=True)
class SourceFreshness:
    reader_key: str
    data_through: Optional[str]
    age_days: Optional[int]
    threshold_days: int
    default_threshold_days: int
    custom_threshold_days: Optional[int]
    freshness_exempt: bool
    stale_status: str  # "disabled" | "exempt" | "unknown" | "stale" | "aging" | "fresh"
    file_stale: bool
    web_managed: bool = False  # kept on the web ledger: there is no file to upload

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _as_iso_date(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    return text[:10] if len(text) >= 10 else None


def _table_exists(db: Any, table_name: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_name = ?",
        [table_name],
    ).fetchone()
    return row is not None


def _table_columns(db: Any, table_name: str) -> set[str]:
    rows = db.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = ?",
        [table_name],
    ).fetchall()
    return {str(r[0]) for r in rows}


def compute_data_through_by_reader(db: Any) -> Dict[str, str]:
    """Newest real data date (YYYY-MM-DD) per reader_key.

    Fail-closed: when ``db`` is provided, query failures propagate instead of
    silently returning ``{}`` (which would fake ``"unknown"`` and silence alerts).
    """
    if db is None:
        return {}

    reg = get_registry()
    known_readers = reg.key_known_list()
    key_to_sys = reg.key_to_system()

    # 1. Latest transaction date per source_system (used by all readers including rsu/gold/insurance)
    txn_rows = db.execute(
        "SELECT source_system, MAX(transaction_date) FROM transactions GROUP BY source_system"
    ).fetchall()
    txn_latest: Dict[str, str] = {}
    for sys_name, day in txn_rows:
        iso = _as_iso_date(day)
        if sys_name and iso:
            txn_latest[str(sys_name)] = iso

    # 2. Latest non-tombstone holdings snapshot per source_system (for broker & CN fund readers)
    hold_rows = db.execute(
        """
        SELECT source_system, MAX(snapshot_date)
        FROM holdings
        WHERE NOT (is_shadow AND COALESCE(quantity, 0) = 0)
        GROUP BY source_system
        """
    ).fetchall()
    hold_latest: Dict[str, str] = {}
    for sys_name, day in hold_rows:
        iso = _as_iso_date(day)
        if sys_name and iso:
            hold_latest[str(sys_name)] = iso

    # 3. Financial Summary: month-end of latest balance_sheet_monthly row
    fs_date: Optional[str] = None
    if _table_exists(db, "balance_sheet_monthly"):
        fs_row = db.execute("SELECT MAX(snapshot_date) FROM balance_sheet_monthly").fetchone()
        if fs_row and fs_row[0] is not None:
            fs_date = _month_end(_to_date(fs_row[0])).isoformat()

    # 4. Latest valid upload/intake date per reader (for rsu, gold, insurance)
    upload_latest: Dict[str, str] = {}
    if _table_exists(db, "source_upload_history"):
        cols = _table_columns(db, "source_upload_history")
        if "origin" in cols:
            up_rows = db.execute(
                """
                SELECT reader, MAX(CAST(uploaded_at AS DATE))
                FROM source_upload_history
                WHERE is_valid = TRUE
                  AND COALESCE(origin, 'upload') IN ('upload', 'intake_batch')
                GROUP BY reader
                """
            ).fetchall()
        else:
            up_rows = db.execute(
                """
                SELECT reader, MAX(CAST(uploaded_at AS DATE))
                FROM source_upload_history
                WHERE is_valid = TRUE
                GROUP BY reader
                """
            ).fetchall()
        for reader, day in up_rows:
            iso = _as_iso_date(day)
            if reader and iso:
                upload_latest[str(reader)] = iso

    web = web_readers(db)
    out: Dict[str, str] = {}
    for reader_key in known_readers:
        if reader_key in web:  # known through the cut-over, and through the last trade after it
            out[reader_key] = max(txn_latest.get(key_to_sys.get(reader_key, ""), ""), web[reader_key].isoformat())
            continue
        if reader_key == "financial_summary":
            if fs_date:
                out[reader_key] = fs_date
            continue
        sys_name = key_to_sys.get(reader_key, "")
        if reader_key in UPLOAD_BASED_READERS:
            candidates = [d for d in (txn_latest.get(sys_name), upload_latest.get(reader_key)) if d]
        else:
            candidates = [d for d in (txn_latest.get(sys_name), hold_latest.get(sys_name)) if d]
        if candidates:
            out[reader_key] = max(candidates)
    return out


def load_freshness_overrides(db: Any) -> Dict[str, Tuple[Optional[int], bool]]:
    """Return ``{reader_key: (custom_threshold_days, exempt)}`` from ``source_freshness_settings``."""
    if db is None:
        return {}
    if not _table_exists(db, "source_freshness_settings"):
        return {}
    rows = db.execute(
        "SELECT reader_key, threshold_days, exempt FROM source_freshness_settings"
    ).fetchall()
    return {
        str(r[0]): (int(r[1]) if r[1] is not None else None, bool(r[2]))
        for r in rows
        if r[0]
    }


def _classify_status(
    *,
    enabled: bool,
    exempt: bool,
    age_days: Optional[int],
    threshold_days: int,
) -> str:
    if not enabled:
        return "disabled"
    if exempt:
        return "exempt"
    if age_days is None:
        return "unknown"
    if age_days > threshold_days:
        return "stale"
    if age_days >= int(threshold_days * 0.8):
        return "aging"
    return "fresh"


def get_sources_freshness(
    db: Any,
    settings: Optional[Dict[str, Any]],
    *,
    today: Optional[date] = None,
) -> Dict[str, SourceFreshness]:
    """Compute per-reader freshness and staleness status across all known readers."""
    as_of = today if today is not None else date.today()
    reg = get_registry()
    known_readers = reg.key_known_list()
    source_registry = (settings or {}).get("source_registry") or {}

    data_through_map = compute_data_through_by_reader(db)
    overrides = load_freshness_overrides(db)
    web = web_readers(db)

    result: Dict[str, SourceFreshness] = {}
    for reader_key in known_readers:
        cfg = source_registry.get(reader_key) or {}
        enabled = bool(cfg.get("enabled", True))
        default_thr = DEFAULT_THRESHOLD_DAYS.get(reader_key, DEFAULT_FALLBACK_THRESHOLD)
        custom_thr, exempt = overrides.get(reader_key, (None, False))
        threshold_days = custom_thr if custom_thr is not None else default_thr

        dt_str = data_through_map.get(reader_key)
        age_days: Optional[int] = None
        if dt_str:
            age_days = max(0, (as_of - date.fromisoformat(dt_str)).days)

        stale_status = _classify_status(
            enabled=enabled or reader_key in web,
            exempt=exempt or reader_key in web,
            age_days=age_days,
            threshold_days=threshold_days,
        )
        result[reader_key] = SourceFreshness(
            reader_key=reader_key,
            data_through=dt_str,
            age_days=age_days,
            threshold_days=threshold_days,
            default_threshold_days=default_thr,
            custom_threshold_days=custom_thr,
            freshness_exempt=exempt,
            stale_status=stale_status,
            file_stale=(stale_status == "stale"),
            web_managed=reader_key in web,
        )
    return result


def validate_freshness_input(
    reader_key: str,
    threshold_days: Any,
    exempt: Any,
) -> Tuple[Optional[int], bool]:
    """Strict input validation for ``PUT /settings/sources/{reader}/freshness``."""
    known = get_registry().key_known_list()
    if reader_key not in known:
        raise UnknownReaderError(f"Unknown reader: {reader_key}")

    if not isinstance(exempt, bool):
        raise InvalidFreshnessError("exempt must be a boolean")

    if threshold_days is None:
        clean_days: Optional[int] = None
    elif isinstance(threshold_days, bool) or not isinstance(threshold_days, int):
        raise InvalidFreshnessError("threshold_days must be an integer between 1 and 3650 or null")
    elif not (MIN_THRESHOLD_DAYS <= threshold_days <= MAX_THRESHOLD_DAYS):
        raise InvalidFreshnessError(
            f"threshold_days must be between {MIN_THRESHOLD_DAYS} and {MAX_THRESHOLD_DAYS}"
        )
    else:
        clean_days = threshold_days
    return clean_days, exempt


def save_source_freshness(
    db: Any,
    reader_key: str,
    *,
    threshold_days: Any,
    exempt: Any,
    settings: Optional[Dict[str, Any]],
    today: Optional[date] = None,
) -> SourceFreshness:
    """Validate and persist a reader's freshness override, returning updated freshness."""
    clean_days, clean_exempt = validate_freshness_input(reader_key, threshold_days, exempt)
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    db.execute(
        """
        INSERT INTO source_freshness_settings (reader_key, threshold_days, exempt, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (reader_key) DO UPDATE SET
            threshold_days = EXCLUDED.threshold_days,
            exempt = EXCLUDED.exempt,
            updated_at = EXCLUDED.updated_at
        """,
        [reader_key, clean_days, clean_exempt, now_utc],
    )
    return get_sources_freshness(db, settings, today=today)[reader_key]
