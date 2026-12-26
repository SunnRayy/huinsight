"""Shared types, validators, clock, transaction, and read helpers for Phase 2A watchers."""
from __future__ import annotations

import logging
import math
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Collection, Dict, Iterator, List, Optional, Tuple

from src.database.connector import DatabaseConnector
from src.services.light_ledger.clock import app_today

logger = logging.getLogger(__name__)

VALID_RULE_BUCKETS = frozenset({"compliance", "value", "ratio", "liquidity"})
ZERO = Decimal("0")
CENT = Decimal("0.01")
QTY_TOL = Decimal("0.000001")
MAX_DECIMAL_AMOUNT = Decimal("999999999999.99")
MAX_DECIMAL_QTY = Decimal("100000000000")
_ISO_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class WatcherError(Exception):
    """Base domain error for watcher services; ``code`` maps to Section A8."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class WatcherValidationError(WatcherError):
    """HTTP 422 domain validation failure."""


class WatcherNotFoundError(WatcherError):
    """HTTP 404 missing record."""


class WatcherConflictError(WatcherError):
    """HTTP 409 invalid state transition or lifecycle conflict."""


@dataclass(frozen=True)
class Money:
    """One amount held in base CNY (comparisons) and served currency R (display)."""

    cny: Optional[Decimal]
    shown: Optional[Decimal]
    reason: Optional[str] = None


def utc_now() -> datetime:
    """Explicit UTC naive timestamp matching Phase 1A/1B TIMESTAMP storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def iso_day(value: Optional[date]) -> Optional[str]:
    return None if value is None else value.isoformat()


def iso_utc(value: Optional[datetime]) -> Optional[str]:
    if value is None or isinstance(value, str):
        return value
    return value.replace(tzinfo=timezone.utc).isoformat()


def as_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()[:10]
    if not _ISO_DAY_RE.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def as_decimal(value: Any) -> Optional[Decimal]:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value if value.is_finite() else None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return dec if dec.is_finite() else None


def round_money(value: Optional[Decimal], quant: Decimal = CENT) -> Optional[float]:
    if value is None:
        return None
    return float(value.quantize(quant, rounding=ROUND_HALF_UP)) + 0.0


def sum_money(parts: List[Money]) -> Money:
    no_cny = [p.reason for p in parts if p.cny is None]
    no_shown = [p.reason for p in parts if p.shown is None]
    return Money(
        None if no_cny else sum((p.cny for p in parts if p.cny is not None), ZERO),
        None if no_shown else sum((p.shown for p in parts if p.shown is not None), ZERO),
        next(iter(no_cny + no_shown), None),
    )


def table_exists(db: Any, table_name: str) -> bool:
    row = db.execute(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = ?", [table_name]
    ).fetchone()
    return bool(row and int(row[0]) > 0)


@contextmanager
def transaction(db: DatabaseConnector) -> Iterator[None]:
    """Explicit BEGIN/COMMIT with ROLLBACK on exception for multi-statement writes."""
    db.execute("BEGIN")
    try:
        yield
    except Exception:
        try:
            db.execute("ROLLBACK")
        except Exception:
            logger.warning("Rollback failed after transaction error", exc_info=True)
        raise
    else:
        db.execute("COMMIT")


# ── Validators ───────────────────────────────────────────────────────────────

def check_text(
    value: Any, code: str, *, min_len: int = 1, max_len: int = 120, optional: bool = False
) -> Optional[str]:
    if value is None:
        if optional:
            return None
        raise WatcherValidationError(code)
    if not isinstance(value, str):
        raise WatcherValidationError(code)
    cleaned = value.strip()
    if not cleaned:
        if optional:
            return None
        raise WatcherValidationError(code)
    if len(cleaned) < min_len or len(cleaned) > max_len:
        raise WatcherValidationError(code)
    return cleaned


def check_notes(value: Any, *, max_len: int = 1000) -> Optional[str]:
    return check_text(value, "notes_too_long", min_len=1, max_len=max_len, optional=True)


def check_day(value: Any, code: str, *, optional: bool = False) -> Optional[date]:
    if value is None or (isinstance(value, str) and not value.strip()):
        if optional:
            return None
        raise WatcherValidationError(code)
    if isinstance(value, (bool, datetime)):
        raise WatcherValidationError(code)
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        raise WatcherValidationError(code)
    text = value.strip()
    if not _ISO_DAY_RE.fullmatch(text):
        raise WatcherValidationError(code)
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise WatcherValidationError(code) from exc


def check_int(
    value: Any, code: str, *, low: int, high: int, optional: bool = False, default: Optional[int] = None
) -> Optional[int]:
    if value is None:
        if default is not None:
            return default
        if optional:
            return None
        raise WatcherValidationError(code)
    if isinstance(value, bool) or not isinstance(value, int) or value < low or value > high:
        raise WatcherValidationError(code)
    return value


def check_optional_int_id(value: Any, code: str) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise WatcherValidationError(code)
    return value


def check_decimal(
    value: Any, code: str, *, above: Optional[Decimal] = None, low: Optional[Decimal] = None,
    high: Optional[Decimal] = MAX_DECIMAL_AMOUNT, optional: bool = False, quant: Optional[Decimal] = None,
) -> Optional[Decimal]:
    if value is None:
        if optional:
            return None
        raise WatcherValidationError(code)
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise WatcherValidationError(code)
    if isinstance(value, float) and not math.isfinite(value):
        raise WatcherValidationError(code)
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise WatcherValidationError(code) from exc
    if (not dec.is_finite() or (above is not None and dec <= above)
            or (low is not None and dec < low) or (high is not None and dec > high)):
        raise WatcherValidationError(code)
    if quant is not None:
        dec = dec.quantize(quant, rounding=ROUND_HALF_UP)
        if (above is not None and dec <= above) or (high is not None and dec > high):
            raise WatcherValidationError(code)
    return dec


def check_enum(
    value: Any, allowed: Collection[str], code: str, *, optional: bool = False, default: Optional[str] = None
) -> Optional[str]:
    if value is None:
        if default is not None:
            return default
        if optional:
            return None
        raise WatcherValidationError(code)
    if not isinstance(value, str):
        raise WatcherValidationError(code)
    cleaned = value.strip()
    if not cleaned:
        if default is not None:
            return default
        if optional:
            return None
        raise WatcherValidationError(code)
    if cleaned not in allowed:
        raise WatcherValidationError(code)
    return cleaned


def check_bool(value: Any, code: str, *, default: Optional[bool] = None) -> bool:
    if value is None:
        if default is not None:
            return default
        raise WatcherValidationError(code)
    if not isinstance(value, bool):
        raise WatcherValidationError(code)
    return value


# ── Shared DB Reads ──────────────────────────────────────────────────────────

def load_asset_names(db: Any) -> Dict[str, str]:
    rows = db.execute("SELECT canonical_id, display_name FROM asset_registry").fetchall()
    return {str(r[0]): str(r[1]) for r in rows if r and r[0] is not None and r[1] is not None}


def load_class_cn_map(db: Any) -> Dict[str, Optional[str]]:
    rows = db.execute("SELECT name, name_cn FROM taxonomy_classes").fetchall()
    return {str(r[0]): r[1] for r in rows if r and r[0] is not None}


def load_asset_meta(db: Any) -> Dict[str, Dict[str, Optional[str]]]:
    rows = db.execute(
        """
        SELECT r.canonical_id, r.display_name, r.asset_class, tc.name_cn,
               COALESCE(parent_tc.name, tc.name, r.asset_class),
               COALESCE(parent_tc.name_cn, tc.name_cn)
        FROM asset_registry r
        LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
        LEFT JOIN taxonomy_classes parent_tc ON tc.parent_id = parent_tc.id
        """
    ).fetchall()
    return {
        str(r[0]): {"asset_name": r[1], "asset_class": r[2], "asset_class_cn": r[3],
                    "top_class": r[4], "top_class_cn": r[5]}
        for r in rows if r and r[0] is not None
    }


def load_active_holding_quantities(db: Any) -> Dict[str, Tuple[Decimal, Optional[str], Optional[str]]]:
    """Per-asset latest non-shadow SUM(quantity), currency, and asset_name (Rule 3)."""
    rows = db.execute(
        """
        WITH latest_per_asset AS (
            SELECT asset_id, MAX(snapshot_date) AS latest_date
            FROM holdings WHERE is_shadow = FALSE GROUP BY asset_id
        )
        SELECT h.asset_id, SUM(COALESCE(h.quantity, 0)), MAX(h.currency), MAX(h.asset_name)
        FROM holdings h
        JOIN latest_per_asset lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
        WHERE h.is_shadow = FALSE
        GROUP BY h.asset_id
        """
    ).fetchall()
    return {
        str(aid): (as_decimal(qty) or ZERO, str(cur) if cur else None, str(nm) if nm else None)
        for aid, qty, cur, nm in rows if aid is not None
    }


def load_top_level_rebalanceable_classes(db: Any) -> List[Dict[str, Optional[str]]]:
    rows = db.execute(
        "SELECT name, name_cn FROM taxonomy_classes "
        "WHERE parent_id IS NULL AND COALESCE(level, 0) = 0 AND is_rebalanceable = TRUE "
        "ORDER BY sort_order, name"
    ).fetchall()
    return [{"name": str(r[0]), "name_cn": r[1]} for r in rows if r and r[0] is not None]


__all__ = [
    "CENT", "MAX_DECIMAL_AMOUNT", "MAX_DECIMAL_QTY", "QTY_TOL", "VALID_RULE_BUCKETS", "ZERO",
    "Money", "WatcherConflictError",
    "WatcherError", "WatcherNotFoundError", "WatcherValidationError", "app_today", "as_date",
    "as_decimal", "check_bool", "check_day", "check_decimal", "check_enum", "check_int",
    "check_notes", "check_optional_int_id", "check_text", "iso_day", "iso_utc",
    "load_active_holding_quantities", "load_asset_meta", "load_asset_names",
    "load_class_cn_map", "load_top_level_rebalanceable_classes", "round_money", "sum_money",
    "table_exists", "transaction", "utc_now",
]
