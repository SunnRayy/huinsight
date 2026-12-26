"""Symmetric high-valuation required decisions lifecycle (docs/api-specs/rules-and-watchers.md A6, R5)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Mapping, Optional, Tuple

from src.database.connector import DatabaseConnector
from src.services.loss_review_rules import effective_next_review_date, latest_review_ids
from src.services.watchers._common import (
    CENT, WatcherConflictError, WatcherNotFoundError, WatcherValidationError, app_today, as_date,
    as_decimal, check_day, check_decimal, check_enum, check_text, iso_day, iso_utc, round_money,
    transaction, utc_now,
)
from src.services.watchers._valuation_eval import HoldingInfo, LiveEval, evaluate_universe

DEFAULT_RECHECK_DAYS = 60
DEFAULT_RECHECK_STEP = Decimal("5.00")
VALID_RULINGS = frozenset({"hold_overvalued", "pause_buying", "start_trim_review"})
VALUATION_REVIEWS_LINK = "/advisor/reviews?tab=valuation-reviews"

_VAL_QUANT = Decimal("0.0001")
_STATUS_ORDER = {"open": 0, "pending_scan": 1, "ruled": 2, "resolved_cooled": 3, "resolved_sold": 4}
_COLS = (
    "id, asset_id, asset_name, trigger_source, trigger_metric, trigger_value, trigger_percentile, "
    "ruled_metric, ruled_value, ruled_percentile, status, ruling, rationale, next_review_date, "
    "recheck_percentile_step, opened_at, refreshed_at, last_reviewed_at, resolved_at"
)


@dataclass(frozen=True)
class _ReviewRow:
    id: int
    asset_id: str
    asset_name: Optional[str]
    trigger_source: str
    trigger_metric: Optional[str]
    trigger_value: Optional[Decimal]
    trigger_percentile: Optional[Decimal]
    ruled_metric: Optional[str]
    ruled_value: Optional[Decimal]
    ruled_percentile: Optional[Decimal]
    status: str
    ruling: Optional[str]
    rationale: Optional[str]
    next_review_date: Optional[date]
    recheck_percentile_step: Decimal
    opened_at: datetime
    refreshed_at: Optional[datetime]
    last_reviewed_at: Optional[datetime]
    resolved_at: Optional[datetime]


def _from_tuple(r: tuple) -> _ReviewRow:
    return _ReviewRow(
        int(r[0]), str(r[1]), str(r[2]) if r[2] is not None else None, str(r[3]),
        str(r[4]) if r[4] is not None else None, as_decimal(r[5]), as_decimal(r[6]),
        str(r[7]) if r[7] is not None else None, as_decimal(r[8]), as_decimal(r[9]),
        str(r[10]), str(r[11]) if r[11] is not None else None,
        str(r[12]) if r[12] is not None else None, as_date(r[13]),
        as_decimal(r[14]) or DEFAULT_RECHECK_STEP, r[15], r[16], r[17], r[18],
    )


def _load_persisted(db: Any) -> List[_ReviewRow]:
    return [_from_tuple(r) for r in db.execute(f"SELECT {_COLS} FROM valuation_reviews ORDER BY id DESC").fetchall()]


def _to_dec(value: Optional[float], quant: Decimal) -> Optional[Decimal]:
    dec = as_decimal(value)
    return None if dec is None else dec.quantize(quant)


def _compute_recheck(
    row: _ReviewRow, ev: Optional[LiveEval], *, is_latest: bool, is_held: bool, today: date
) -> Tuple[bool, Optional[str]]:
    if row.status != "ruled" or not is_latest or not is_held or ev is None or ev.live_state != "triggered":
        return False, None
    if row.trigger_source == "valuation_high" and ev.trigger_source == "anchor_invalidated":
        return True, "anchor_escalated"
    due = effective_next_review_date(row.next_review_date, row.last_reviewed_at, DEFAULT_RECHECK_DAYS)
    if due is not None and today >= due:
        return True, "date_arrived"
    if (
        row.ruled_percentile is not None and ev.current_percentile is not None
        and row.ruled_metric is not None and row.ruled_metric == ev.trigger_metric
        and ev.current_percentile >= float(row.ruled_percentile) + float(row.recheck_percentile_step)
    ):
        return True, "percentile_escalated"
    return False, None


def _serialize_row(
    row: _ReviewRow, *, held_all: Mapping[str, HoldingInfo], eligible: Mapping[str, HoldingInfo],
    live: Mapping[str, LiveEval], theses: Mapping[str, Tuple[str, str, Optional[str]]],
    is_latest: bool, today: date,
) -> Dict[str, Any]:
    h = held_all.get(row.asset_id)
    is_held, ev = h is not None, live.get(row.asset_id)
    fallback_state = "unknown" if is_held and row.asset_id in eligible else "not_held"
    live_state = ev.live_state if ev is not None else fallback_state
    recheck_due, recheck_reason = _compute_recheck(row, ev, is_latest=is_latest, is_held=is_held, today=today)
    needs = (
        live_state in ("triggered", "unknown") if row.status == "open"
        else (recheck_due if row.status == "ruled" else False)
    )
    thesis = theses.get(row.asset_id)
    return {
        "id": row.id, "asset_id": row.asset_id, "asset_name": h.asset_name if h else row.asset_name,
        "asset_class": h.asset_class if h else None, "asset_class_cn": h.asset_class_cn if h else None,
        "is_held": is_held, "is_latest": is_latest or row.status == "open", "live_state": live_state,
        "trigger_source": row.trigger_source, "trigger_metric": row.trigger_metric,
        "trigger_value": float(row.trigger_value) if row.trigger_value is not None else None,
        "trigger_percentile": round_money(row.trigger_percentile), "ruled_metric": row.ruled_metric,
        "ruled_value": float(row.ruled_value) if row.ruled_value is not None else None,
        "ruled_percentile": round_money(row.ruled_percentile),
        "current_metric": ev.trigger_metric if ev is not None else None,
        "current_value": ev.current_value if ev is not None else None,
        "current_percentile": ev.current_percentile if ev is not None else None,
        "status": row.status, "ruling": row.ruling, "rationale": row.rationale,
        "next_review_date": iso_day(row.next_review_date),
        "recheck_percentile_step": round_money(row.recheck_percentile_step),
        "recheck_due": recheck_due, "recheck_reason": recheck_reason, "needs_decision": needs,
        "thesis_summary": thesis[0] if thesis else None, "invalidation_criteria": thesis[1] if thesis else None,
        "opened_at": iso_utc(row.opened_at), "last_reviewed_at": iso_utc(row.last_reviewed_at),
        "resolved_at": iso_utc(row.resolved_at),
    }


def list_valuation_reviews(db: Any, *, today: Optional[date] = None) -> Dict[str, Any]:
    on = today or app_today()
    held_all, eligible, live, theses = evaluate_universe(db, on)
    persisted = _load_persisted(db)
    latest_ids = latest_review_ids([(r.id, r.asset_id, r.opened_at) for r in persisted])
    open_assets = {r.asset_id for r in persisted if r.status == "open"}
    latest_by_asset = {r.asset_id: r for r in persisted if r.id in latest_ids}

    items: List[Dict[str, Any]] = []
    unruled_high = due_for_recheck = ruled_active = resolved = 0
    for row in persisted:
        is_latest = row.id in latest_ids
        item = _serialize_row(
            row, held_all=held_all, eligible=eligible, live=live, theses=theses, is_latest=is_latest, today=on
        )
        items.append(item)
        if row.status == "open":
            if item["live_state"] in ("triggered", "unknown"):
                unruled_high += 1
        elif row.status == "ruled" and is_latest and item["is_held"]:
            if item["recheck_due"]:
                due_for_recheck += 1
            else:
                ruled_active += 1
        else:
            resolved += 1

    for aid, ev in live.items():
        if ev.live_state != "triggered" or aid in open_assets:
            continue
        latest_row = latest_by_asset.get(aid)
        if latest_row is not None and latest_row.status == "ruled":
            continue
        h, thesis = eligible[aid], theses.get(aid)
        items.append({
            "id": None, "asset_id": aid, "asset_name": h.asset_name, "asset_class": h.asset_class,
            "asset_class_cn": h.asset_class_cn, "is_held": True, "is_latest": True, "live_state": "triggered",
            "trigger_source": ev.trigger_source, "trigger_metric": ev.trigger_metric,
            "trigger_value": ev.current_value, "trigger_percentile": ev.current_percentile,
            "ruled_metric": None, "ruled_value": None, "ruled_percentile": None,
            "current_metric": ev.trigger_metric, "current_value": ev.current_value,
            "current_percentile": ev.current_percentile,
            "status": "pending_scan", "ruling": None, "rationale": None, "next_review_date": None,
            "recheck_percentile_step": float(DEFAULT_RECHECK_STEP), "recheck_due": False,
            "recheck_reason": None, "needs_decision": True,
            "thesis_summary": thesis[0] if thesis else None,
            "invalidation_criteria": thesis[1] if thesis else None,
            "opened_at": None, "last_reviewed_at": None, "resolved_at": None,
        })
        unruled_high += 1

    not_assessed = sum(1 for ev in live.values() if ev.live_state == "unknown")
    items.sort(key=lambda x: (not x["needs_decision"], _STATUS_ORDER[x["status"]], x["asset_id"], -(x["id"] or 0)))
    return {
        "as_of": on.isoformat(),
        "counts": {
            "needs_decision": unruled_high + due_for_recheck, "unruled_high": unruled_high,
            "due_for_recheck": due_for_recheck, "ruled_active": ruled_active,
            "resolved": resolved, "not_assessed": not_assessed,
        },
        "reviews": items,
    }


def valuation_review_counts(db: Any, *, today: Optional[date] = None) -> Dict[str, int]:
    return list_valuation_reviews(db, today=today)["counts"]


def scan_valuation_reviews(db: DatabaseConnector, *, today: Optional[date] = None) -> Dict[str, Any]:
    on = today or app_today()
    held_all, eligible, live, _theses = evaluate_universe(db, on)
    not_assessed = sum(1 for ev in live.values() if ev.live_state == "unknown")
    if not held_all:
        return {"as_of": on.isoformat(), "scanned": 0, "opened": 0, "refreshed": 0,
                "resolved_cooled": 0, "resolved_sold": 0, "not_assessed": 0}

    now, opened, refreshed, resolved_cooled, resolved_sold = utc_now(), 0, 0, 0, 0
    with transaction(db):
        persisted = _load_persisted(db)
        latest_ids = latest_review_ids([(r.id, r.asset_id, r.opened_at) for r in persisted])
        open_by_asset: Dict[str, _ReviewRow] = {}
        latest_by_asset: Dict[str, _ReviewRow] = {}
        for row in persisted:
            if row.asset_id not in held_all:
                if row.status in ("open", "ruled"):
                    db.execute("UPDATE valuation_reviews SET status='resolved_sold', resolved_at=? "
                               "WHERE id=? AND status IN ('open', 'ruled')", [now, row.id])
                    resolved_sold += 1
                continue
            if row.asset_id not in eligible:
                if row.status == "open":
                    db.execute("UPDATE valuation_reviews SET status='resolved_cooled', resolved_at=? "
                               "WHERE id=? AND status='open'", [now, row.id])
                    resolved_cooled += 1
                continue
            if row.status == "open":
                open_by_asset[row.asset_id] = row
            if row.id in latest_ids:
                latest_by_asset[row.asset_id] = row

        for aid, ev in live.items():
            open_row = open_by_asset.get(aid)
            if ev.live_state == "unknown":
                continue
            if ev.live_state == "clear":
                if open_row is not None:
                    db.execute("UPDATE valuation_reviews SET status='resolved_cooled', resolved_at=? "
                               "WHERE id=? AND status='open'", [now, open_row.id])
                    resolved_cooled += 1
                continue
            h = eligible[aid]
            if open_row is not None:
                db.execute(
                    "UPDATE valuation_reviews SET asset_name=?, trigger_source=?, trigger_metric=?, "
                    "trigger_value=?, trigger_percentile=?, refreshed_at=? WHERE id=? AND status='open'",
                    [h.asset_name, ev.trigger_source, ev.trigger_metric,
                     _to_dec(ev.current_value, _VAL_QUANT), _to_dec(ev.current_percentile, CENT), now, open_row.id],
                )
                refreshed += 1
                continue
            latest_row = latest_by_asset.get(aid)
            if latest_row is not None and latest_row.status == "ruled":
                if not _compute_recheck(latest_row, ev, is_latest=True, is_held=True, today=on)[0]:
                    continue
            db.execute(
                "INSERT INTO valuation_reviews (asset_id, asset_name, trigger_source, trigger_metric, "
                "trigger_value, trigger_percentile, status, opened_at, refreshed_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?)",
                [aid, h.asset_name, ev.trigger_source, ev.trigger_metric,
                 _to_dec(ev.current_value, _VAL_QUANT), _to_dec(ev.current_percentile, CENT), now, now],
            )
            opened += 1

    return {
        "as_of": on.isoformat(), "scanned": len(live), "opened": opened, "refreshed": refreshed,
        "resolved_cooled": resolved_cooled, "resolved_sold": resolved_sold, "not_assessed": not_assessed,
    }


def record_valuation_ruling(
    db: DatabaseConnector, raw: Mapping[str, Any], *, today: Optional[date] = None
) -> Dict[str, Any]:
    on = today or app_today()
    raw_id, raw_asset = raw.get("review_id"), raw.get("asset_id")
    review_id: Optional[int] = None
    if raw_id is not None:
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
            raise WatcherValidationError("valuation_review_target_required")
        review_id = raw_id
    asset_id = check_text(raw_asset, "valuation_review_target_required", min_len=1, max_len=80, optional=True)
    if review_id is None and asset_id is None:
        raise WatcherValidationError("valuation_review_target_required")

    ruling = check_enum(raw.get("ruling"), VALID_RULINGS, "valuation_ruling_invalid")
    rationale = check_text(raw.get("rationale"), "valuation_rationale_invalid", min_len=5, max_len=1000)
    if raw.get("next_review_date") is None:
        next_date = on + timedelta(days=DEFAULT_RECHECK_DAYS)
    else:
        next_date = check_day(raw.get("next_review_date"), "valuation_review_date_invalid")
        assert next_date is not None
        if next_date <= on:
            raise WatcherValidationError("valuation_review_date_invalid")
    step = check_decimal(
        raw.get("recheck_percentile_step"), "valuation_recheck_step_invalid",
        low=Decimal("1"), high=Decimal("30"), optional=True, quant=CENT,
    ) or DEFAULT_RECHECK_STEP

    held_all, eligible, live, theses = evaluate_universe(db, on)
    now = utc_now()

    def _rule_open(open_row: _ReviewRow) -> int:
        ev = live.get(open_row.asset_id)
        if ev is not None and ev.live_state == "triggered":
            t_src, t_met = ev.trigger_source, ev.trigger_metric
            t_val, t_pct = _to_dec(ev.current_value, _VAL_QUANT), _to_dec(ev.current_percentile, CENT)
        else:
            t_src, t_met = open_row.trigger_source, open_row.trigger_metric
            t_val, t_pct = open_row.trigger_value, open_row.trigger_percentile
        db.execute(
            "UPDATE valuation_reviews SET trigger_source=?, trigger_metric=?, trigger_value=?, "
            "trigger_percentile=?, ruled_metric=?, ruled_value=?, ruled_percentile=?, status='ruled', "
            "ruling=?, rationale=?, next_review_date=?, recheck_percentile_step=?, last_reviewed_at=? WHERE id=?",
            [t_src, t_met, t_val, t_pct, t_met, t_val, t_pct, ruling, rationale, next_date, step, now, open_row.id],
        )
        return open_row.id

    def _insert_ruled(aid: str, ev: LiveEval) -> int:
        h = held_all.get(aid)
        t_val, t_pct = _to_dec(ev.current_value, _VAL_QUANT), _to_dec(ev.current_percentile, CENT)
        return int(db.execute(
            "INSERT INTO valuation_reviews (asset_id, asset_name, trigger_source, trigger_metric, trigger_value, "
            "trigger_percentile, ruled_metric, ruled_value, ruled_percentile, status, ruling, rationale, "
            "next_review_date, recheck_percentile_step, opened_at, refreshed_at, last_reviewed_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'ruled', ?, ?, ?, ?, ?, ?, ?) RETURNING id",
            [aid, h.asset_name if h else aid, ev.trigger_source, ev.trigger_metric, t_val, t_pct,
             ev.trigger_metric, t_val, t_pct, ruling, rationale, next_date, step, now, now, now],
        ).fetchone()[0])

    with transaction(db):
        persisted = _load_persisted(db)
        latest_ids = latest_review_ids([(r.id, r.asset_id, r.opened_at) for r in persisted])
        by_id = {r.id: r for r in persisted}
        open_by_asset = {r.asset_id: r for r in persisted if r.status == "open"}
        latest_by_asset = {r.asset_id: r for r in persisted if r.id in latest_ids}

        if review_id is not None:
            row = by_id.get(review_id)
            if row is None:
                raise WatcherNotFoundError("valuation_review_not_found")
            if asset_id is not None and row.asset_id != asset_id:
                raise WatcherValidationError("valuation_review_target_required")
            if row.status in ("resolved_sold", "resolved_cooled"):
                raise WatcherConflictError("valuation_review_already_resolved")
            if row.status == "open":
                target_id = _rule_open(row)
            else:
                ev = live.get(row.asset_id)
                due = _compute_recheck(
                    row, ev, is_latest=(row.id in latest_ids), is_held=(row.asset_id in held_all), today=on
                )[0]
                if not due or ev is None:
                    raise WatcherConflictError("valuation_review_not_due")
                target_id = _insert_ruled(row.asset_id, ev)
        else:
            assert asset_id is not None
            if asset_id in open_by_asset:
                target_id = _rule_open(open_by_asset[asset_id])
            else:
                ev = live.get(asset_id)
                if asset_id not in held_all or ev is None or ev.live_state != "triggered":
                    raise WatcherConflictError("valuation_review_not_triggered")
                latest_row = latest_by_asset.get(asset_id)
                if latest_row is not None and latest_row.status == "ruled":
                    if not _compute_recheck(latest_row, ev, is_latest=True, is_held=True, today=on)[0]:
                        raise WatcherConflictError("valuation_review_not_due")
                target_id = _insert_ruled(asset_id, ev)

    updated = _load_persisted(db)
    new_latest = latest_review_ids([(r.id, r.asset_id, r.opened_at) for r in updated])
    saved = next(r for r in updated if r.id == target_id)
    return _serialize_row(
        saved, held_all=held_all, eligible=eligible, live=live, theses=theses,
        is_latest=(saved.id in new_latest), today=on,
    )


def valuation_review_alerts(db: Any, *, today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Check #8: unruled high-valuation positions (high) and rulings due for re-check (medium)."""
    counts = valuation_review_counts(db, today=today)
    out: List[Dict[str, Any]] = []
    if counts["unruled_high"] > 0:
        n = counts["unruled_high"]
        out.append({
            "category": "valuation_review", "priority": "high",
            "title": f"{n} high-valuation position{'s' if n != 1 else ''} need ruling",
            "message": "Held positions at high valuation or breached anchor thresholds need a recorded decision.",
            "data": {"kind": "unruled_high", "count": n, "link": VALUATION_REVIEWS_LINK},
        })
    if counts["due_for_recheck"] > 0:
        n = counts["due_for_recheck"]
        out.append({
            "category": "valuation_review", "priority": "medium",
            "title": f"{n} valuation ruling{'s' if n != 1 else ''} due for re-check",
            "message": "A valuation review date arrived or valuation escalated further while still held.",
            "data": {"kind": "recheck", "count": n, "link": VALUATION_REVIEWS_LINK},
        })
    return out
