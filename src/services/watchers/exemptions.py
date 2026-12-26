"""By-design allocation deviation exemptions domain service (docs/api-specs/rules-and-watchers.md A5, R4)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Mapping, Optional, Sequence

from src.database.connector import DatabaseConnector
from src.services.watchers._common import (
    CENT,
    ZERO,
    WatcherNotFoundError,
    WatcherValidationError,
    app_today,
    as_date,
    as_decimal,
    check_bool,
    check_day,
    check_decimal,
    check_enum,
    check_optional_int_id,
    check_text,
    iso_day,
    iso_utc,
    load_top_level_rebalanceable_classes,
    round_money,
    table_exists,
    utc_now,
)

EXEMPTION_DIRECTIONS = frozenset({"overweight", "underweight", "any"})
EXEMPTION_REASON_CODES = frozenset({
    "dry_powder_deployment",
    "emergency_fund_scope",
    "compliance_exit_gap",
    "earmarked_staging_pool",
    "strategic_transition",
    "other",
})
EXEMPTIONS_LINK = "/advisor/strategy?tab=watch-desk&section=exemptions"
_MAX_DRIFT = Decimal("100")
_COLS = (
    "id, asset_class, direction, max_exempt_drift_pp, reason_code, reason_note, "
    "expires_on, earmark_id, obligation_id, is_active, created_at, updated_at"
)


@dataclass(frozen=True)
class _Row:
    id: int
    asset_class: str
    direction: str
    max_exempt_drift_pp: Optional[Decimal]
    reason_code: str
    reason_note: str
    expires_on: Optional[date]
    earmark_id: Optional[int]
    obligation_id: Optional[int]
    is_active: bool
    created_at: datetime
    updated_at: datetime


def _from_tuple(raw: tuple) -> _Row:
    return _Row(
        id=int(raw[0]),
        asset_class=str(raw[1]),
        direction=str(raw[2]),
        max_exempt_drift_pp=as_decimal(raw[3]),
        reason_code=str(raw[4]),
        reason_note=str(raw[5]),
        expires_on=as_date(raw[6]),
        earmark_id=int(raw[7]) if raw[7] is not None else None,
        obligation_id=int(raw[8]) if raw[8] is not None else None,
        is_active=bool(raw[9]),
        created_at=raw[10],
        updated_at=raw[11],
    )


def _fetch_one(db: DatabaseConnector, exemption_id: int) -> _Row:
    row = db.execute(f"SELECT {_COLS} FROM deviation_exemptions WHERE id = ?", [exemption_id]).fetchone()
    if row is None:
        raise WatcherNotFoundError("exemption_not_found")
    return _from_tuple(row)


def _load_earmark_statuses(db: Any) -> Dict[int, str]:
    if not table_exists(db, "cash_earmarks"):
        return {}
    rows = db.execute("SELECT id, status FROM cash_earmarks").fetchall()
    return {int(r[0]): str(r[1]) for r in rows if r and r[0] is not None}


def _serialize(
    row: _Row,
    today: date,
    class_cn: Mapping[str, Optional[str]],
    earmark_statuses: Mapping[int, str],
) -> Dict[str, Any]:
    is_expired = row.expires_on is not None and row.expires_on < today
    earmark_lapsed = row.earmark_id is not None and earmark_statuses.get(row.earmark_id) != "active"
    if not row.is_active:
        effective_state = "disabled"
    elif is_expired:
        effective_state = "expired"
    elif earmark_lapsed:
        effective_state = "lapsed_earmark"
    else:
        effective_state = "active"
    return {
        "id": row.id,
        "asset_class": row.asset_class,
        "asset_class_cn": class_cn.get(row.asset_class.lower()),
        "direction": row.direction,
        "max_exempt_drift_pp": round_money(row.max_exempt_drift_pp),
        "reason_code": row.reason_code,
        "reason_note": row.reason_note,
        "expires_on": iso_day(row.expires_on),
        "is_expired": is_expired,
        "earmark_id": row.earmark_id,
        "earmark_lapsed": earmark_lapsed,
        "obligation_id": row.obligation_id,
        "is_active": row.is_active,
        "effective_state": effective_state,
        "created_at": iso_utc(row.created_at),
        "updated_at": iso_utc(row.updated_at),
    }


def validate_exemption_payload(
    db: DatabaseConnector,
    raw: Mapping[str, Any],
    *,
    default_active: bool = True,
) -> Dict[str, Any]:
    """Validate and normalize a deviation exemption payload without writing."""
    candidates = load_top_level_rebalanceable_classes(db)
    canonical_by_lower = {c["name"].lower(): c["name"] for c in candidates if c["name"]}
    raw_class = check_text(raw.get("asset_class"), "exemption_class_invalid", min_len=1, max_len=100)
    assert raw_class is not None
    canonical_class = canonical_by_lower.get(raw_class.lower())
    if canonical_class is None:
        raise WatcherValidationError("exemption_class_invalid")

    direction = check_enum(raw.get("direction"), EXEMPTION_DIRECTIONS, "exemption_direction_invalid")
    max_drift = check_decimal(
        raw.get("max_exempt_drift_pp"),
        "exemption_cap_invalid",
        above=ZERO,
        high=_MAX_DRIFT,
        optional=True,
        quant=CENT,
    )
    reason_code = check_enum(raw.get("reason_code"), EXEMPTION_REASON_CODES, "exemption_reason_invalid")
    reason_note = check_text(raw.get("reason_note"), "exemption_reason_invalid", min_len=1, max_len=300)
    expires_on = check_day(raw.get("expires_on"), "exemption_date_invalid", optional=True)
    if max_drift is None and expires_on is None:
        raise WatcherValidationError("exemption_guard_required")

    earmark_id = check_optional_int_id(raw.get("earmark_id"), "exemption_reason_invalid")
    obligation_id = check_optional_int_id(raw.get("obligation_id"), "exemption_reason_invalid")
    is_active = check_bool(raw.get("is_active"), "exemption_reason_invalid", default=default_active)

    return {
        "asset_class": canonical_class,
        "direction": direction,
        "max_exempt_drift_pp": max_drift,
        "reason_code": reason_code,
        "reason_note": reason_note,
        "expires_on": expires_on,
        "earmark_id": earmark_id,
        "obligation_id": obligation_id,
        "is_active": is_active,
    }


_validate_write = validate_exemption_payload


# ── Pure Matcher ─────────────────────────────────────────────────────────────

def match_deviation_exemption(
    exemptions: Sequence[Mapping[str, Any]],
    asset_class: str,
    signed_drift_pct: float,
    today: Optional[date] = None,
) -> Optional[Dict[str, Any]]:
    """Return the lowest-id active exemption matching ``asset_class`` and signed ``signed_drift_pct``."""
    target_lower = asset_class.strip().lower()
    ordered = sorted(exemptions, key=lambda ex: int(ex["id"]))
    for ex in ordered:
        if ex.get("effective_state") != "active":
            continue
        if today is not None and ex.get("expires_on") is not None:
            exp = as_date(ex["expires_on"])
            if exp is not None and exp < today:
                continue
        if str(ex.get("asset_class", "")).strip().lower() != target_lower:
            continue
        direction = ex.get("direction")
        if direction == "overweight" and signed_drift_pct <= 0:
            continue
        if direction == "underweight" and signed_drift_pct >= 0:
            continue
        cap = ex.get("max_exempt_drift_pp")
        if cap is not None and abs(float(signed_drift_pct)) > float(cap):
            continue
        return dict(ex)
    return None


# ── Public Service API ───────────────────────────────────────────────────────

def list_deviation_exemptions(
    db: Any,
    *,
    active_only: bool = False,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    on = today or app_today()
    candidates = load_top_level_rebalanceable_classes(db)
    class_cn = {c["name"].lower(): c["name_cn"] for c in candidates if c["name"]}
    earmark_statuses = _load_earmark_statuses(db)

    rows = [
        _from_tuple(r)
        for r in db.execute(f"SELECT {_COLS} FROM deviation_exemptions ORDER BY id ASC").fetchall()
    ]
    items = [_serialize(r, on, class_cn, earmark_statuses) for r in rows]
    if active_only:
        items = [item for item in items if item["effective_state"] == "active"]
    return {
        "as_of": on.isoformat(),
        "exemptions": items,
        "candidate_classes": candidates,
    }


def create_deviation_exemption(
    db: DatabaseConnector,
    raw: Mapping[str, Any],
    *,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    on = today or app_today()
    data = _validate_write(db, raw, default_active=True)
    now = utc_now()
    new_id = db.execute(
        """
        INSERT INTO deviation_exemptions (
            asset_class, direction, max_exempt_drift_pp, reason_code, reason_note,
            expires_on, earmark_id, obligation_id, is_active, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        RETURNING id
        """,
        [
            data["asset_class"], data["direction"], data["max_exempt_drift_pp"],
            data["reason_code"], data["reason_note"], data["expires_on"],
            data["earmark_id"], data["obligation_id"], data["is_active"], now, now,
        ],
    ).fetchone()[0]
    candidates = load_top_level_rebalanceable_classes(db)
    class_cn = {c["name"].lower(): c["name_cn"] for c in candidates if c["name"]}
    return _serialize(_fetch_one(db, int(new_id)), on, class_cn, _load_earmark_statuses(db))


def update_deviation_exemption(
    db: DatabaseConnector,
    exemption_id: int,
    raw: Mapping[str, Any],
    *,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    on = today or app_today()
    existing = _fetch_one(db, exemption_id)
    data = _validate_write(db, raw, default_active=existing.is_active)
    now = utc_now()
    db.execute(
        """
        UPDATE deviation_exemptions
        SET asset_class = ?, direction = ?, max_exempt_drift_pp = ?, reason_code = ?,
            reason_note = ?, expires_on = ?, earmark_id = ?, obligation_id = ?,
            is_active = ?, updated_at = ?
        WHERE id = ?
        """,
        [
            data["asset_class"], data["direction"], data["max_exempt_drift_pp"],
            data["reason_code"], data["reason_note"], data["expires_on"],
            data["earmark_id"], data["obligation_id"], data["is_active"], now, exemption_id,
        ],
    )
    candidates = load_top_level_rebalanceable_classes(db)
    class_cn = {c["name"].lower(): c["name_cn"] for c in candidates if c["name"]}
    return _serialize(_fetch_one(db, exemption_id), on, class_cn, _load_earmark_statuses(db))


def delete_deviation_exemption(db: DatabaseConnector, exemption_id: int) -> Dict[str, Any]:
    _fetch_one(db, exemption_id)
    db.execute("DELETE FROM deviation_exemptions WHERE id = ?", [exemption_id])
    return {"id": exemption_id, "deleted": True}


def exemption_alerts(db: Any, *, today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Check #7c: active exemptions that have expired or whose linked earmark lapsed."""
    on = today or app_today()
    items = list_deviation_exemptions(db, today=on)["exemptions"]
    lapsed = [
        item
        for item in items
        if item["is_active"] and item["effective_state"] in ("expired", "lapsed_earmark")
    ]
    if not lapsed:
        return []
    n = len(lapsed)
    return [{
        "category": "exemption",
        "priority": "medium",
        "title": f"{n} by-design exemption{'s' if n != 1 else ''} expired or lapsed",
        "message": "Expired or earmark-lapsed exemptions no longer silence drift alerts.",
        "data": {"kind": "exemption_expired", "count": n, "link": EXEMPTIONS_LINK},
    }]
