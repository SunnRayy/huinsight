"""Cash earmarks & Phase 1B liquid-cash reconciliation (docs/api-specs/rules-and-watchers.md A3, R3, R8)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Mapping, Optional

from src.database.connector import DatabaseConnector
from src.services import ratio_management, ratio_store
from src.services.freshness import is_cash_like
from src.services.money.convert import cross_rate
from src.services.money.holdings_value import value_in_r
from src.services.money.reporting import ENVELOPE_PAIR, ReportingContext, ensure_context, with_envelope
from src.services.rebalanceable_holdings import ActiveHolding, fetch_active_holdings, load_rebalanceable_scope
from src.services.rule_buckets import classify_asset_bucket
from src.services.verification_config import load_verification_config
from src.services.watchers._common import (
    CENT, MAX_DECIMAL_QTY, QTY_TOL, ZERO, Money, WatcherNotFoundError, WatcherValidationError,
    app_today, as_date, as_decimal, check_day, check_decimal, check_enum, check_notes,
    check_optional_int_id, check_text, iso_day, iso_utc, load_active_holding_quantities,
    load_asset_names, load_class_cn_map, round_money, sum_money, utc_now,
)

EARMARK_CATEGORIES = frozenset({
    "deployment_pool", "standing_order", "tax_reserve", "major_expense", "staging_pool", "other",
})
EARMARK_MODES = frozenset({"fixed_amount", "linked_asset_amount", "linked_asset_shares"})
EARMARK_STATUSES = frozenset({"active", "released", "spent"})
EARMARK_CURRENCIES = frozenset({"CNY", "USD", "HKD"})
LIST_STATUS_FILTERS = frozenset({"active", "all"})
_SHARES_QUANT = Decimal("0.00000001")
_COLS = (
    "id, name, purpose, category, allocation_mode, asset_id, account_label, amount, currency, "
    "shares, status, deadline_date, obligation_id, notes, created_at, updated_at"
)


@dataclass(frozen=True)
class _Row:
    id: int
    name: str
    purpose: str
    category: str
    allocation_mode: str
    asset_id: Optional[str]
    account_label: Optional[str]
    amount: Optional[Decimal]
    currency: Optional[str]
    shares: Optional[Decimal]
    status: str
    deadline_date: Optional[date]
    obligation_id: Optional[int]
    notes: Optional[str]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class _Position:
    asset_id: str
    asset_name: str
    asset_class: Optional[str]
    asset_class_cn: Optional[str]
    currency: Optional[str]
    quantity: Decimal
    value: Money
    investable: bool
    cash_like: bool
    in_liquid: bool


@dataclass(frozen=True)
class _Evaluated:
    row: _Row
    asset_name: Optional[str]
    holding_currency: Optional[str]
    in_liquid_set: bool
    resolved: Money
    holding: Money
    overlaps_ef: bool


def _from_tuple(r: tuple) -> _Row:
    return _Row(
        int(r[0]), str(r[1]), str(r[2]), str(r[3]), str(r[4]),
        str(r[5]) if r[5] is not None else None, str(r[6]) if r[6] is not None else None,
        as_decimal(r[7]), str(r[8]) if r[8] is not None else None, as_decimal(r[9]),
        str(r[10]), as_date(r[11]), int(r[12]) if r[12] is not None else None,
        str(r[13]) if r[13] is not None else None, r[14], r[15],
    )


def _fetch_one(db: DatabaseConnector, earmark_id: int) -> _Row:
    row = db.execute(f"SELECT {_COLS} FROM cash_earmarks WHERE id = ?", [earmark_id]).fetchone()
    if row is None:
        raise WatcherNotFoundError("earmark_not_found")
    return _from_tuple(row)


def _stored_dict(row: _Row) -> Dict[str, Any]:
    return {
        "id": row.id, "name": row.name, "purpose": row.purpose, "category": row.category,
        "allocation_mode": row.allocation_mode, "asset_id": row.asset_id, "account_label": row.account_label,
        "amount": round_money(row.amount), "currency": row.currency,
        "shares": float(row.shares) if row.shares is not None else None, "status": row.status,
        "deadline_date": iso_day(row.deadline_date), "obligation_id": row.obligation_id,
        "notes": row.notes, "created_at": iso_utc(row.created_at), "updated_at": iso_utc(row.updated_at),
    }


def validate_earmark_payload(raw: Mapping[str, Any], *, default_status: str = "active") -> Dict[str, Any]:
    name = check_text(raw.get("name"), "earmark_name_invalid", min_len=1, max_len=100)
    purpose = check_text(raw.get("purpose"), "earmark_purpose_invalid", min_len=1, max_len=300)
    category = check_enum(raw.get("category"), EARMARK_CATEGORIES, "earmark_category_invalid")
    mode = check_enum(raw.get("allocation_mode"), EARMARK_MODES, "earmark_mode_invalid")
    status = check_enum(raw.get("status"), EARMARK_STATUSES, "earmark_status_invalid", default=default_status)
    account_label = check_text(raw.get("account_label"), "notes_too_long", min_len=1, max_len=80, optional=True)
    deadline_date = check_day(raw.get("deadline_date"), "obligation_due_date_invalid", optional=True)
    obligation_id = check_optional_int_id(raw.get("obligation_id"), "earmark_name_invalid")
    notes = check_notes(raw.get("notes"))
    asset_id = check_text(raw.get("asset_id"), "earmark_asset_required", min_len=1, max_len=80, optional=True)

    amount, currency, shares = None, None, None
    if mode == "fixed_amount":
        if asset_id is not None:
            raise WatcherValidationError("earmark_asset_forbidden")
        if raw.get("shares") is not None:
            raise WatcherValidationError("earmark_shares_invalid")
        amount = check_decimal(raw.get("amount"), "earmark_amount_invalid", above=ZERO, quant=CENT)
        currency = check_enum(raw.get("currency"), EARMARK_CURRENCIES, "earmark_currency_invalid")
    elif mode == "linked_asset_amount":
        if asset_id is None:
            raise WatcherValidationError("earmark_asset_required")
        if raw.get("shares") is not None:
            raise WatcherValidationError("earmark_shares_invalid")
        amount = check_decimal(raw.get("amount"), "earmark_amount_invalid", above=ZERO, quant=CENT)
        currency = check_enum(raw.get("currency"), EARMARK_CURRENCIES, "earmark_currency_invalid")
    else:
        if asset_id is None:
            raise WatcherValidationError("earmark_asset_required")
        if raw.get("amount") is not None:
            raise WatcherValidationError("earmark_amount_invalid")
        raw_cur = raw.get("currency")
        if raw_cur is not None and (not isinstance(raw_cur, str) or raw_cur.strip() != ""):
            raise WatcherValidationError("earmark_currency_invalid")
        shares = check_decimal(
            raw.get("shares"), "earmark_shares_invalid", above=ZERO, high=MAX_DECIMAL_QTY, quant=_SHARES_QUANT
        )

    return {
        "name": name, "purpose": purpose, "category": category, "allocation_mode": mode,
        "asset_id": asset_id, "account_label": account_label, "amount": amount, "currency": currency,
        "shares": shares, "status": status, "deadline_date": deadline_date,
        "obligation_id": obligation_id, "notes": notes,
    }


_validate_write = validate_earmark_payload


def _holding_money(ctx: ReportingContext, h: ActiveHolding) -> Money:
    if h.value_cny is None:
        return Money(None, None, "missing_value")
    part = value_in_r(ctx, h.value_cny, h.sums)
    return Money(as_decimal(h.value_cny), as_decimal(part.value) if part.known else None, part.reason)


def _convert_amount(db: DatabaseConnector, ctx: ReportingContext, amount: Decimal, currency: str) -> Money:
    to_r = ctx.to_r(float(amount), currency)
    shown = as_decimal(to_r.amount) if to_r.amount is not None else None
    if currency == "CNY":
        cny: Optional[Decimal] = amount
        cny_reason: Optional[str] = None
    else:
        rate_conv = cross_rate(db, currency, "CNY", None, ctx=ctx)
        cny = None if rate_conv.amount is None else amount * (as_decimal(rate_conv.amount) or ZERO)
        cny_reason = None if rate_conv.amount is not None else (rate_conv.reason or "missing_rate")
    return Money(cny, shown, to_r.reason or cny_reason)


def _build_positions(
    db: DatabaseConnector, ctx: ReportingContext, names: Mapping[str, str], class_cn: Mapping[str, Optional[str]]
) -> List[_Position]:
    scope, cfg = load_rebalanceable_scope(db), load_verification_config()
    qty_map = load_active_holding_quantities(db)
    out: List[_Position] = []
    for h in fetch_active_holdings(db, ctx):
        qty, cur, h_name = qty_map.get(h.asset_id, (ZERO, None, None))
        if qty <= QTY_TOL and h.value_cny is not None and h.value_cny == 0:
            continue
        investable = scope.includes(h.asset_id, h.top_class, h.sub_class)
        cash_like = is_cash_like(h.asset_id, h.asset_class or "", cfg)
        in_liquid = investable and (cash_like or classify_asset_bucket(h.asset_id, cfg=cfg) == "liquidity")
        out.append(_Position(
            h.asset_id, names.get(h.asset_id) or h_name or h.asset_id, h.asset_class,
            class_cn.get(h.asset_class) if h.asset_class else None, cur, qty,
            _holding_money(ctx, h), investable, cash_like, in_liquid,
        ))
    return out


def _evaluate_row(
    db: DatabaseConnector, ctx: ReportingContext, row: _Row, pos_by_id: Mapping[str, _Position],
    names: Mapping[str, str], ef_mode: str, ef_linked: frozenset[str],
) -> _Evaluated:
    overlaps = ef_mode == "linked_assets" and row.asset_id is not None and row.asset_id in ef_linked
    if row.allocation_mode == "fixed_amount":
        assert row.amount is not None and row.currency is not None
        return _Evaluated(
            row, None, None, True, _convert_amount(db, ctx, row.amount, row.currency),
            Money(None, None, None), False,
        )
    assert row.asset_id is not None
    pos = pos_by_id.get(row.asset_id)
    asset_name = names.get(row.asset_id) or (pos.asset_name if pos else None)
    if pos is None or pos.quantity <= QTY_TOL:
        missing = Money(None, None, "asset_not_held")
        return _Evaluated(row, asset_name, None, False, missing, missing, overlaps)
    holding_val = Money(None, None, "missing_price") if pos.value.cny is None or pos.value.cny <= ZERO else pos.value
    if row.allocation_mode == "linked_asset_amount":
        assert row.amount is not None and row.currency is not None
        resolved = _convert_amount(db, ctx, row.amount, row.currency)
    else:
        assert row.shares is not None
        if holding_val.cny is None:
            resolved = Money(None, None, "missing_price")
        else:
            ratio = row.shares / pos.quantity
            resolved = Money(holding_val.cny * ratio,
                             None if holding_val.shown is None else holding_val.shown * ratio, holding_val.reason)
    return _Evaluated(row, asset_name, pos.currency, pos.in_liquid, resolved, holding_val, overlaps)


def _ef_liquid_portion(
    db: DatabaseConnector, ctx: ReportingContext, ef_denom: Mapping[str, Any],
    liquid_by_id: Mapping[str, _Position],
) -> tuple[Money, List[str]]:
    ef_mode, ef_status = str(ef_denom["mode"]), str(ef_denom["emergency_fund_status"])
    ef_linked = list(ef_denom["emergency_fund_linked_asset_ids"])
    if ef_mode == "unset":
        return Money(None, None, "not_set"), []
    if ef_mode == "fixed_amount":
        ef_s = ratio_store.load_denominator(db).settings
        if ef_status == "unknown" or ef_s.fixed_amount is None or ef_s.fixed_currency is None:
            return Money(None, None, ef_denom["emergency_fund_reason"]), []
        return _convert_amount(db, ctx, ef_s.fixed_amount, ef_s.fixed_currency), []
    non_liquid = [aid for aid in ef_linked if aid not in liquid_by_id]
    if ef_status == "unknown":
        return Money(None, None, ef_denom["emergency_fund_reason"]), non_liquid
    return sum_money([liquid_by_id[aid].value for aid in ef_linked if aid in liquid_by_id]), non_liquid


def list_cash_earmarks(
    db: DatabaseConnector, *, status: str = "active", ctx: Optional[ReportingContext] = None,
    today: Optional[date] = None,
) -> Dict[str, Any]:
    if status not in LIST_STATUS_FILTERS:
        raise WatcherValidationError("earmark_status_invalid")
    ctx = ensure_context(db, ctx)
    ctx.today_rate(ENVELOPE_PAIR)
    on = today or app_today()

    names, class_cn = load_asset_names(db), load_class_cn_map(db)
    positions = _build_positions(db, ctx, names, class_cn)
    pos_by_id = {p.asset_id: p for p in positions}
    liquid_by_id = {p.asset_id: p for p in positions if p.in_liquid}

    ef_denom = ratio_management.get_ratio_management_status(db, ctx=ctx)["denominator"]
    ef_mode = str(ef_denom["mode"])
    ef_linked = list(ef_denom["emergency_fund_linked_asset_ids"])
    ef_in_liquid, ef_non_liquid = _ef_liquid_portion(db, ctx, ef_denom, liquid_by_id)

    all_rows = [_from_tuple(r) for r in db.execute(f"SELECT {_COLS} FROM cash_earmarks ORDER BY id ASC").fetchall()]
    evaluated = [_evaluate_row(db, ctx, r, pos_by_id, names, ef_mode, frozenset(ef_linked)) for r in all_rows]
    active_evals = [ev for ev in evaluated if ev.row.status == "active"]

    by_asset: Dict[str, List[_Evaluated]] = {}
    for ev in active_evals:
        if ev.row.asset_id is not None:
            by_asset.setdefault(ev.row.asset_id, []).append(ev)
    exceeds_map: Dict[str, Optional[bool]] = {}
    over_allocated: List[Dict[str, Any]] = []
    for aid, group in sorted(by_asset.items()):
        pos, total = pos_by_id.get(aid), sum_money([ev.resolved for ev in group])
        unpriced = pos is None or pos.quantity <= QTY_TOL or pos.value.cny is None or pos.value.cny <= ZERO
        if unpriced or total.cny is None:
            exceeds_map[aid] = None
        else:
            exceeds = total.cny > pos.value.cny + CENT
            exceeds_map[aid] = exceeds
            if exceeds:
                over_allocated.append({
                    "asset_id": aid, "earmarked_total": round_money(total.shown),
                    "holding_value": round_money(pos.value.shown),
                })

    liquid_cash = sum_money([p.value for p in positions if p.in_liquid])
    active_total = sum_money([ev.resolved for ev in active_evals])
    liquid_earmarks = sum_money([
        ev.resolved for ev in active_evals
        if ev.resolved.reason == "asset_not_held" or (ev.in_liquid_set and not ev.overlaps_ef)
    ])
    non_liquid_earmarks = sum_money([
        ev.resolved for ev in active_evals
        if not ev.in_liquid_set and ev.resolved.reason != "asset_not_held"
    ])
    if ef_mode == "unset":
        if liquid_cash.shown is None or liquid_earmarks.shown is None:
            unenc_val, unenc_reason = None, liquid_cash.reason or liquid_earmarks.reason
        else:
            unenc_val, unenc_reason = liquid_cash.shown - liquid_earmarks.shown, "gross_ef_unset"
    elif liquid_cash.shown is None or ef_in_liquid.shown is None or liquid_earmarks.shown is None:
        unenc_val, unenc_reason = None, liquid_cash.reason or ef_in_liquid.reason or liquid_earmarks.reason
    else:
        unenc_val, unenc_reason = liquid_cash.shown - ef_in_liquid.shown - liquid_earmarks.shown, None

    shown = active_evals if status == "active" else evaluated
    items = [{
        **_stored_dict(ev.row),
        "asset_name": ev.asset_name, "holding_currency": ev.holding_currency,
        "in_liquid_set": ev.in_liquid_set, "resolved_value": round_money(ev.resolved.shown),
        "resolved_value_reason": ev.resolved.reason if ev.resolved.shown is None else None,
        "holding_value": round_money(ev.holding.shown),
        "holding_value_reason": ev.holding.reason if ev.holding.shown is None else None,
        "overlaps_emergency_fund": ev.overlaps_ef,
        "exceeds_holding_value": (
            exceeds_map.get(ev.row.asset_id) if ev.row.status == "active" and ev.row.asset_id else None
        ),
    } for ev in shown]

    candidates = [{
        "asset_id": p.asset_id, "asset_name": p.asset_name, "asset_class": p.asset_class,
        "asset_class_cn": p.asset_class_cn, "currency": p.currency,
        "is_cash_like": p.cash_like, "in_liquid_set": p.in_liquid,
    } for p in sorted((p for p in positions if p.investable), key=lambda p: (p.asset_name, p.asset_id))]

    return with_envelope({
        "as_of": on.isoformat(),
        "reconciliation": {
            "emergency_fund_source": "ratio_management_1b", "emergency_fund_mode": ef_mode,
            "emergency_fund_status": ef_denom["emergency_fund_status"],
            "emergency_fund_amount": ef_denom["emergency_fund_amount"],
            "emergency_fund_reason": ef_denom["emergency_fund_reason"],
            "emergency_fund_in_liquid": round_money(ef_in_liquid.shown),
            "emergency_fund_in_liquid_reason": ef_in_liquid.reason if ef_in_liquid.shown is None else None,
            "emergency_fund_linked_asset_ids": ef_linked,
            "emergency_fund_non_liquid_asset_ids": ef_non_liquid,
            "active_earmarks_count": len(active_evals),
            "active_earmarks_total": round_money(active_total.shown),
            "active_earmarks_reason": active_total.reason if active_total.shown is None else None,
            "liquid_earmarks_total": round_money(liquid_earmarks.shown),
            "liquid_earmarks_reason": liquid_earmarks.reason if liquid_earmarks.shown is None else None,
            "non_liquid_earmarks_total": round_money(non_liquid_earmarks.shown),
            "non_liquid_earmarks_reason": non_liquid_earmarks.reason if non_liquid_earmarks.shown is None else None,
            "liquid_cash_total": round_money(liquid_cash.shown),
            "liquid_cash_reason": liquid_cash.reason if liquid_cash.shown is None else None,
            "unencumbered_cash": round_money(unenc_val), "unencumbered_cash_reason": unenc_reason,
            "overlap_warnings": [
                {"earmark_id": ev.row.id, "earmark_name": ev.row.name, "asset_id": ev.row.asset_id}
                for ev in active_evals if ev.overlaps_ef
            ],
            "over_allocated_assets": over_allocated,
        },
        "earmarks": items,
        "candidate_assets": candidates,
    }, ctx)


def create_cash_earmark(db: DatabaseConnector, raw: Mapping[str, Any]) -> Dict[str, Any]:
    d, now = _validate_write(raw, default_status="active"), utc_now()
    new_id = int(db.execute(
        "INSERT INTO cash_earmarks (name, purpose, category, allocation_mode, asset_id, account_label, "
        "amount, currency, shares, status, deadline_date, obligation_id, notes, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id",
        [d["name"], d["purpose"], d["category"], d["allocation_mode"], d["asset_id"], d["account_label"],
         d["amount"], d["currency"], d["shares"], d["status"], d["deadline_date"], d["obligation_id"],
         d["notes"], now, now],
    ).fetchone()[0])
    return _stored_dict(_fetch_one(db, new_id))


def update_cash_earmark(db: DatabaseConnector, earmark_id: int, raw: Mapping[str, Any]) -> Dict[str, Any]:
    existing = _fetch_one(db, earmark_id)
    d = _validate_write(raw, default_status=existing.status)
    db.execute(
        "UPDATE cash_earmarks SET name=?, purpose=?, category=?, allocation_mode=?, asset_id=?, "
        "account_label=?, amount=?, currency=?, shares=?, status=?, deadline_date=?, obligation_id=?, "
        "notes=?, updated_at=? WHERE id = ?",
        [d["name"], d["purpose"], d["category"], d["allocation_mode"], d["asset_id"], d["account_label"],
         d["amount"], d["currency"], d["shares"], d["status"], d["deadline_date"], d["obligation_id"],
         d["notes"], utc_now(), earmark_id],
    )
    return _stored_dict(_fetch_one(db, earmark_id))


def delete_cash_earmark(db: DatabaseConnector, earmark_id: int) -> Dict[str, Any]:
    _fetch_one(db, earmark_id)
    db.execute("DELETE FROM cash_earmarks WHERE id = ?", [earmark_id])
    return {"id": earmark_id, "deleted": True}
