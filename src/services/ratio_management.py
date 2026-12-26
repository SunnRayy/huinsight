"""Emergency fund denominator and asset-group ratios: the one service (docs/api-specs/ratio-management.md).

``get_ratio_management_status`` is the only place an investable denominator, a group share, a band status or an
action amount comes from. The pages, the Valuation list and later the MCP tools all read it.

Every amount is held twice (``Money``): in CNY, which alone decides percentages and verdicts, and in the served
currency, native first, which is what is shown. An unknown amount is None with a reason, never 0.

No FastAPI here. Results are plain JSON types. Bad input raises the ``RatioRequestError`` family.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set, Tuple

from src.database.connector import DatabaseConnector
from src.services import ratio_store as store
from src.services.freshness import is_cash_like
from src.services.money.convert import cross_rate
from src.services.money.holdings_value import value_in_r
from src.services.money.reporting import ENVELOPE_PAIR, ReportingContext, ensure_context, with_envelope
from src.services.ratio_engine import (
    CENT, MAX_GROUPS, MODE_FIXED, MODE_LINKED, MODE_UNSET, UNKNOWN_BAND, ZERO, DenominatorSettings, RatioConflictError,
    RatioGroup, RatioNotFoundError, check_group_limit, evaluate_band, share_of, validate_denominator, validate_group,
)
from src.services.rebalanceable_holdings import ActiveHolding, fetch_active_holdings, load_rebalanceable_scope
from src.services.verification_config import load_verification_config

INVALID_REFERENCES = "invalid_match_references"


@dataclass(frozen=True)
class Money:
    """One amount twice. ``reason`` says why ``cny`` (then ``shown`` too) or ``shown`` alone is None."""

    cny: Optional[Decimal]
    shown: Optional[Decimal]
    reason: Optional[str] = None


@dataclass(frozen=True)
class _Position:
    asset_id: str
    name: str
    asset_class: Optional[str]
    top_class: str
    snapshot_date: date
    value: Money
    investable: bool               # inside the rebalanceable scope

    def is_in(self, classes: Iterable[str]) -> bool:
        """Its own class or the parent of it. An asset without a class is in none."""
        if self.asset_class is None:
            return False
        return self.asset_class.strip() in classes or self.top_class.strip() in classes


@dataclass(frozen=True)
class _Fund:
    status: str                    # configured | partial | not_set | unknown
    value: Optional[Money]         # None: not set
    reason: Optional[str]
    unmatched: Tuple[str, ...] = ()


@dataclass(frozen=True)
class _Book:
    """What every group is measured against."""

    positions: List[_Position]
    reserved_ids: Set[str]             # linked as emergency fund: outside every group
    known_ids: Set[str]                # registered or held
    known_classes: Set[str]
    denominator: Money
    cny_per_unit: Optional[Decimal]    # of the served currency


# ── Status ───────────────────────────────────────────────────────────────────

def get_ratio_management_status(db: DatabaseConnector, *, ctx: Optional[ReportingContext] = None) -> Dict[str, Any]:
    """The denominator and every group (A2), in the currency of ``ctx`` (CNY without one)."""
    ctx = ensure_context(db, ctx)
    ctx.today_rate(ENVELOPE_PAIR)      # the envelope reports it, also for a caller without a request
    names = store.load_asset_names(db)
    positions = _positions(db, ctx, names)
    settings = store.load_denominator(db).settings
    investable = _total(p.value for p in positions if p.investable)
    fund = _emergency_fund(ctx, settings, positions)
    effective = _effective(investable, fund)
    book = _Book(positions, set(settings.linked_asset_ids), set(names) | {p.asset_id for p in positions},
                 {c.name for c in store.load_classes(db)}, effective, _cny_per(ctx, ctx.currency))
    groups = [_evaluate(stored.group, book) for stored in store.load_groups(db)]
    days = [p.snapshot_date for p in positions if p.investable]
    return with_envelope({
        "as_of_date": _day(max(days, default=None)),
        "oldest_snapshot_date": _day(min(days, default=None)),
        "excludes_pending_trades": True,
        "denominator": _denominator(settings, investable, _total(p.value for p in positions), fund, effective),
        "groups": groups,
        "overlap_warnings": _overlaps(groups),
    }, ctx)


def investable_asset_shares(db: DatabaseConnector, status: Mapping[str, Any]) -> Dict[str, float]:
    """asset_id -> percent of the effective denominator of ``status``, for the assets counted in it.

    For a page that lists assets no group covers. ``status`` must be a CNY one, because CNY decides percentages.
    Empty when the denominator is unknown. Emergency fund assets are not in the denominator, so not here.
    """
    if status["reporting_currency"] != "CNY":
        raise ValueError("asset shares need a CNY status")
    denominator = status["denominator"]
    if denominator["effective_denominator"] is None:
        return {}
    total, reserved = Decimal(str(denominator["effective_denominator"])), denominator["emergency_fund_linked_asset_ids"]
    return {p.asset_id: float(share_of(p.value.cny, total)) for p in _positions(db, ensure_context(db), {})
            if p.investable and p.asset_id not in reserved and p.value.cny is not None}


def _positions(db: DatabaseConnector, ctx: ReportingContext, names: Mapping[str, str]) -> List[_Position]:
    """What is held now. A sold asset keeps an active row at value 0: it adds nothing, and its old date would
    pass for the oldest snapshot, so it is left out."""
    scope = load_rebalanceable_scope(db)
    return [_Position(h.asset_id, names.get(h.asset_id) or h.asset_id, h.asset_class, h.top_class, h.snapshot_date,
                      _value(ctx, h), scope.includes(h.asset_id, h.top_class, h.sub_class))
            for h in fetch_active_holdings(db, ctx) if h.value_cny is None or h.value_cny != 0]


def _value(ctx: ReportingContext, holding: ActiveHolding) -> Money:
    if holding.value_cny is None:
        return Money(None, None, "missing_value")
    shown = value_in_r(ctx, holding.value_cny, holding.sums)
    return Money(_decimal(holding.value_cny), _decimal(shown.value) if shown.known else None, shown.reason)


def _total(parts: Iterable[Money]) -> Money:
    """An unknown part makes the sum unknown, in the same currency only."""
    parts = list(parts)
    no_cny = [p.reason for p in parts if p.cny is None]
    not_shown = [p.reason for p in parts if p.shown is None]
    return Money(None if no_cny else sum((p.cny for p in parts), ZERO),
                 None if not_shown else sum((p.shown for p in parts), ZERO), next(iter(no_cny + not_shown), None))


def _cny_per(ctx: ReportingContext, currency: str) -> Optional[Decimal]:
    """CNY per 1 unit at the request's one rate. None without a stored rate: the fallback never converts."""
    if currency == "CNY":
        return Decimal(1)
    return _decimal(cross_rate(ctx.db, currency, "CNY", None, ctx=ctx).amount)


def _fixed_fund(ctx: ReportingContext, settings: DenominatorSettings) -> Money:
    rate, shown_rate = _cny_per(ctx, settings.fixed_currency), _cny_per(ctx, ctx.currency)
    if rate is None or shown_rate is None:
        return Money(None, None, "missing_rate")
    cny = settings.fixed_amount * rate
    return Money(cny, settings.fixed_amount if settings.fixed_currency == ctx.currency else cny / shown_rate)


def _emergency_fund(ctx: ReportingContext, settings: DenominatorSettings, positions: List[_Position]) -> _Fund:
    """F3 rules 2 and 3. ``unknown`` never falls back to the gross figure."""
    if settings.mode == MODE_UNSET:
        return _Fund("not_set", None, "not_set")
    if settings.mode == MODE_FIXED:
        value = _fixed_fund(ctx, settings)
        return _Fund("unknown" if value.cny is None else "configured", value, value.reason)
    if settings.mode != MODE_LINKED:
        raise ValueError("unknown denominator mode in portfolio_denominator_settings")
    held = {p.asset_id: p.value for p in positions if p.investable}
    unmatched = tuple(a for a in settings.linked_asset_ids if a not in held)
    value = _total(held[a] for a in settings.linked_asset_ids if a in held)
    if value.cny is not None and value.cny <= 0:       # also when nothing matched
        value = Money(None, None, "no_matching_assets")
    if value.cny is None:
        return _Fund("unknown", value, value.reason, unmatched)
    if unmatched:
        return _Fund("partial", value, value.reason or "partial_unmatched_assets", unmatched)
    return _Fund("configured", value, value.reason)


def _effective(investable: Money, fund: _Fund) -> Money:
    """Investable net worth minus the emergency fund, or None with the reason (F3 rules 1 to 3)."""
    if investable.cny is None:
        return Money(None, None, investable.reason)
    if investable.cny <= 0:
        return Money(None, None, "investable_net_worth_zero")
    if fund.value is None:
        return investable
    if fund.value.cny is None:
        return Money(None, None, fund.reason)
    if fund.value.cny >= investable.cny:
        return Money(None, None, "emergency_fund_exceeds_portfolio")
    shown = None if investable.shown is None or fund.value.shown is None else investable.shown - fund.value.shown
    return Money(investable.cny - fund.value.cny, shown, investable.reason or fund.value.reason)


def _denominator(settings: DenominatorSettings, investable: Money, total: Money, fund: _Fund,
                 effective: Money) -> Dict[str, Any]:
    basis = ("unavailable" if effective.cny is None
             else "gross_investable_ef_unset" if fund.status == "not_set" else "net_of_emergency_fund")
    return {
        "mode": settings.mode, "basis": basis,
        "investable_net_worth": _number(investable.shown), "investable_net_worth_reason": investable.reason,
        "total_net_worth": _number(total.shown), "total_net_worth_reason": total.reason,
        "emergency_fund_status": fund.status,
        "emergency_fund_amount": _number(fund.value.shown) if fund.value else None,
        "emergency_fund_reason": fund.reason,
        "emergency_fund_fixed_amount": _number(settings.fixed_amount),
        "emergency_fund_fixed_currency": settings.fixed_currency,
        "emergency_fund_linked_asset_ids": list(settings.linked_asset_ids),
        "emergency_fund_unmatched_asset_ids": list(fund.unmatched),
        "emergency_fund_notes": settings.notes,
        "effective_denominator": _number(effective.shown), "effective_denominator_reason": effective.reason,
    }


def _evaluate(group: RatioGroup, book: _Book) -> Dict[str, Any]:
    """One group (F3 rules 4 and 5). Each asset counts once, however many references match it."""
    classes = [c.strip() for c in group.match_classes if c.strip() in book.known_classes]
    invalid = ([a for a in group.match_asset_ids if a not in book.known_ids]
               + [c for c in group.match_classes if c.strip() not in book.known_classes])
    matched = [p for p in book.positions if p.asset_id in group.match_asset_ids or p.is_in(classes)]
    counted = [p for p in matched if p.investable and p.asset_id not in book.reserved_ids]
    counted.sort(key=lambda p: (-(p.value.cny or ZERO), p.asset_id))
    value = _total(p.value for p in counted)
    if len(invalid) == len(group.match_asset_ids) + len(group.match_classes):
        value = Money(None, None, INVALID_REFERENCES)
    denominator = book.denominator.cny
    unknown = value.reason if value.cny is None else book.denominator.reason if denominator is None else None
    band = UNKNOWN_BAND if unknown else evaluate_band(group, value.cny, denominator, book.cny_per_unit)
    return {
        **_group_fields(group),
        "matched_assets": [{
            "asset_id": p.asset_id, "asset_name": p.name, "asset_class": p.asset_class,
            "snapshot_date": _day(p.snapshot_date),
            "market_value": _number(p.value.shown), "market_value_reason": p.value.reason,
            "share_pct": None if denominator is None or p.value.cny is None
            else _number(share_of(p.value.cny, denominator)),
        } for p in counted],
        "oldest_snapshot_date": _day(min((p.snapshot_date for p in counted), default=None)),
        "excluded_emergency_fund_asset_ids": sorted(
            p.asset_id for p in matched if p.investable and p.asset_id in book.reserved_ids),
        "excluded_non_rebalanceable_asset_ids": sorted(p.asset_id for p in matched if not p.investable),
        "invalid_match_references": invalid,
        "group_value": _number(value.shown), "group_value_reason": value.reason,
        "current_pct": _number(band.current_pct), "current_pct_reason": unknown,
        "drift_from_target_pct": _number(band.drift_from_target_pct),
        "status": band.status, "status_reason": unknown,
        "action_direction": band.action_direction, "action_reason": band.action_reason,
        "action_target_pct": _number(band.action_target_pct),
        "raw_action_amount": _number(band.raw_action_amount), "action_amount": _number(band.action_amount),
        "requires_exception_review": band.requires_exception_review,
    }


def _overlaps(groups: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Assets counted in more than one group."""
    keys: Dict[str, List[str]] = {}
    for group in groups:
        for asset in group["matched_assets"]:
            keys.setdefault(asset["asset_id"], []).append(group["group_key"])
    return [{"asset_id": asset_id, "group_keys": found} for asset_id, found in sorted(keys.items()) if len(found) > 1]


# ── Settings ─────────────────────────────────────────────────────────────────

def get_ratio_settings(db: DatabaseConnector) -> Dict[str, Any]:
    """The stored settings and what can be chosen (A3)."""
    classes = store.load_classes(db)
    class_cn = {c.name: c.name_cn for c in classes}
    scope, config = load_rebalanceable_scope(db), load_verification_config()
    excluded_classes = {name.strip() for name in scope.excluded_classes}
    held = [p for p in _positions(db, ensure_context(db), store.load_asset_names(db)) if p.investable]
    return {
        "denominator": _denominator_fields(store.load_denominator(db)),
        "groups": [_stored_fields(stored) for stored in store.load_groups(db)],
        "candidate_assets": [{
            "asset_id": p.asset_id, "asset_name": p.name, "asset_class": p.asset_class,
            "asset_class_cn": class_cn.get(p.asset_class.strip()) if p.asset_class else None,
            "is_cash_like": is_cash_like(p.asset_id, p.asset_class or "", config),
        } for p in sorted(held, key=lambda p: (p.name, p.asset_id))],
        "candidate_classes": [{"name": c.name, "name_cn": c.name_cn, "parent_name": c.parent_name}
                              for c in classes
                              if c.name not in excluded_classes
                              and (c.parent_name is None or c.parent_name not in excluded_classes)
                              and scope.includes(None, c.parent_name, c.name)],
        "max_groups": MAX_GROUPS,
    }


def update_denominator_settings(db: DatabaseConnector, raw: Mapping[str, Any]) -> Dict[str, Any]:
    """Replace the emergency fund settings (A4). Returns them as stored."""
    store.save_denominator(db, validate_denominator(raw))
    return _denominator_fields(store.load_denominator(db))


def create_ratio_group(db: DatabaseConnector, raw: Mapping[str, Any]) -> Dict[str, Any]:
    group = validate_group(raw.get("group_key"), raw)
    if store.load_group(db, group.group_key) is not None:
        raise RatioConflictError("ratio_group_exists")
    check_group_limit(len(store.load_groups(db)))
    store.insert_group(db, group)
    return _stored_fields(_existing(db, group.group_key))


def update_ratio_group(db: DatabaseConnector, group_key: str, raw: Mapping[str, Any]) -> Dict[str, Any]:
    """Replace every setting of a group. Its key is that of the call, never one in ``raw``."""
    _existing(db, group_key)
    store.replace_group(db, validate_group(group_key, raw))
    return _stored_fields(_existing(db, group_key))


def delete_ratio_group(db: DatabaseConnector, group_key: str) -> Dict[str, Any]:
    _existing(db, group_key)
    store.delete_group(db, group_key)
    return {"group_key": group_key, "deleted": True}


def _existing(db: DatabaseConnector, group_key: str) -> store.StoredGroup:
    found = store.load_group(db, group_key)
    if found is None:
        raise RatioNotFoundError("ratio_group_not_found")
    return found


# ── JSON ─────────────────────────────────────────────────────────────────────

def _decimal(value: Any) -> Optional[Decimal]:
    return value if value is None or isinstance(value, Decimal) else Decimal(str(value))


def _number(value: Optional[Decimal]) -> Optional[float]:
    """2 decimals, half up. Adding 0.0 turns a negative zero into 0."""
    return None if value is None else float(value.quantize(CENT, rounding=ROUND_HALF_UP)) + 0.0


def _day(value: Optional[date]) -> Optional[str]:
    return None if value is None else value.isoformat()


def _utc(value: Any) -> Optional[str]:
    return None if value is None else value.replace(tzinfo=timezone.utc).isoformat()


def _group_fields(group: RatioGroup) -> Dict[str, Any]:
    return {
        "group_key": group.group_key, "name": group.name, "name_cn": group.name_cn,
        "target_pct": _number(group.target_pct), "buy_below_pct": _number(group.buy_below_pct),
        "sell_above_pct": _number(group.sell_above_pct), "exception_low_pct": _number(group.exception_low_pct),
        "exception_high_pct": _number(group.exception_high_pct), "rounding_step": _number(group.rounding_step),
        "funding_source_note": group.funding_source_note, "notes": group.notes,
        "match_asset_ids": list(group.match_asset_ids), "match_classes": list(group.match_classes),
    }


def _stored_fields(stored: store.StoredGroup) -> Dict[str, Any]:
    return {**_group_fields(stored.group), "sort_order": stored.sort_order, "created_at": _utc(stored.created_at),
            "updated_at": _utc(stored.updated_at)}


def _denominator_fields(stored: store.StoredDenominator) -> Dict[str, Any]:
    settings = stored.settings
    return {"mode": settings.mode, "fixed_amount": _number(settings.fixed_amount),
            "fixed_currency": settings.fixed_currency, "linked_asset_ids": list(settings.linked_asset_ids),
            "notes": settings.notes, "updated_at": _utc(stored.updated_at)}
