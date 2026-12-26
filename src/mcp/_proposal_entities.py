"""Read-only canonical validation & live-DB diff dispatcher for all 7 V236 proposal entity types.

ZERO SQL write statements live in this module: it only reads live strategy tables to compute
``create`` / ``update`` / ``duplicate_skip`` / ``conflict`` diffs and ``existing_snapshot``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Mapping, Optional

from src.mcp._proposal_watchers import (
    DiffTuple,
    eval_asset_thesis,
    eval_cash_earmark,
    eval_deviation_exemption,
    eval_obligation,
)
from src.services import ratio_engine, ratio_store
from src.services.ratio_engine import DenominatorSettings, RatioGroup, RatioRequestError
from src.services.valuation import anchors as anchors_svc
from src.services.valuation import d1_store
from src.services.valuation.d1_errors import D1ValidationError
from src.services.watchers._common import WatcherError

ENTITY_TYPES = frozenset({
    "emergency_fund",
    "ratio_group",
    "valuation_anchor",
    "obligation",
    "cash_earmark",
    "asset_thesis",
    "deviation_exemption",
})


@dataclass
class EvaluatedProposalItem:
    item_index: int
    entity_type: str
    target_key: Optional[str]
    diff_action: str
    existing_snapshot: Optional[Dict[str, Any]]
    normalized_payload: Dict[str, Any]
    validation_errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    source_excerpt: Optional[str] = None
    selected: bool = True
    schema_valid: bool = True


def _f(value: Optional[Decimal]) -> Optional[float]:
    return None if value is None else float(value) + 0.0


def _check_target_id(raw: Any) -> Optional[int]:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        raise ValueError("proposal_target_id_invalid")
    return raw


def _denom_dict(s: DenominatorSettings) -> Dict[str, Any]:
    return {
        "mode": s.mode,
        "fixed_amount": _f(s.fixed_amount),
        "fixed_currency": s.fixed_currency,
        "linked_asset_ids": list(s.linked_asset_ids),
        "notes": s.notes,
    }


def _group_dict(g: RatioGroup) -> Dict[str, Any]:
    return {
        "group_key": g.group_key,
        "name": g.name,
        "name_cn": g.name_cn,
        "target_pct": _f(g.target_pct),
        "buy_below_pct": _f(g.buy_below_pct),
        "sell_above_pct": _f(g.sell_above_pct),
        "exception_low_pct": _f(g.exception_low_pct),
        "exception_high_pct": _f(g.exception_high_pct),
        "rounding_step": _f(g.rounding_step),
        "match_asset_ids": list(g.match_asset_ids),
        "match_classes": list(g.match_classes),
        "funding_source_note": g.funding_source_note,
        "notes": g.notes,
    }


def _anchor_dict(symbol: str, metric: str, row: Mapping[str, Any]) -> Dict[str, Any]:
    def _dec4(v: Any) -> Optional[float]:
        return None if v is None else float(round(Decimal(str(v)), 4)) + 0.0

    day = row.get("denominator_as_of")
    return {
        "ticker": symbol,
        "metric": metric,
        "invalidation_threshold": _dec4(row.get("invalidation_threshold")),
        "recovery_threshold": _dec4(row.get("recovery_threshold")),
        "historical_median": _dec4(row.get("historical_median")),
        "manual_denominator": _dec4(row.get("manual_denominator")),
        "denominator_as_of": day.isoformat() if isinstance(day, date) else (str(day)[:10] if day else None),
        "notes": row.get("notes"),
    }


def _eval_emergency_fund(db: Any, payload: Mapping[str, Any]) -> DiffTuple:
    clean = ratio_engine.validate_denominator(payload)
    norm = _denom_dict(clean)
    stored = ratio_store.load_denominator(db)
    if stored.updated_at is None:
        action = "duplicate_skip" if (clean.mode == "unset" and clean.notes is None) else "create"
        return "singleton", action, None, norm, []
    snap = _denom_dict(stored.settings)
    action = "duplicate_skip" if norm == snap else "update"
    return "singleton", action, snap, norm, []


def _parse_band_num(value: Any) -> Optional[Decimal]:
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    try:
        dec = Decimal(str(value))
    except Exception:
        return None
    return dec if dec.is_finite() else None


def _diagnose_ratio_group_bands(payload: Mapping[str, Any]) -> str:
    """Turn generic ``ratio_group_bands_invalid`` into an actionable proposal diagnostic."""
    if payload.get("target_pct") is None:
        return "ratio_group_target_required"
    if payload.get("buy_below_pct") is None:
        return "ratio_group_buy_below_required"
    if payload.get("sell_above_pct") is None:
        return "ratio_group_sell_above_required"
    buy = _parse_band_num(payload.get("buy_below_pct"))
    sell = _parse_band_num(payload.get("sell_above_pct"))
    low = _parse_band_num(payload.get("exception_low_pct"))
    high = _parse_band_num(payload.get("exception_high_pct"))
    if sell is not None and high is not None and high < sell:
        return "ratio_group_exception_high_below_sell"
    if buy is not None and low is not None and low > buy:
        return "ratio_group_exception_low_above_buy"
    return "ratio_group_bands_invalid"


def _eval_ratio_group(db: Any, payload: Mapping[str, Any]) -> DiffTuple:
    try:
        clean = ratio_engine.validate_group(payload.get("group_key"), payload)
    except RatioRequestError as exc:
        if exc.code == "ratio_group_bands_invalid":
            raise RatioRequestError(_diagnose_ratio_group_bands(payload)) from exc
        raise
    norm = _group_dict(clean)
    stored = ratio_store.load_group(db, clean.group_key)
    if stored is None:
        return clean.group_key, "create", None, norm, []
    snap = _group_dict(stored.group)
    action = "duplicate_skip" if norm == snap else "update"
    return clean.group_key, action, snap, norm, []


def _eval_valuation_anchor(db: Any, payload: Mapping[str, Any], today: date) -> DiffTuple:
    symbol, metric, clean = anchors_svc.validate_anchor_payload(
        payload.get("ticker"), payload.get("metric"), payload, today=today
    )
    norm = _anchor_dict(symbol, metric, clean)
    key = f"{symbol}:{metric}"
    rows = d1_store.load_anchors(db, symbol, metric)
    if not rows:
        return key, "create", None, norm, []
    snap = _anchor_dict(symbol, metric, rows[0])
    action = "duplicate_skip" if norm == snap else "update"
    return key, action, snap, norm, []


def evaluate_entity_item(
    db: Any,
    *,
    item_index: int,
    raw_item: Any,
    today: date,
) -> EvaluatedProposalItem:
    """Validate one proposal item against live canonical validators and compute its diff."""
    if not isinstance(raw_item, Mapping):
        return EvaluatedProposalItem(
            item_index=item_index, entity_type="", target_key=None, diff_action="conflict",
            existing_snapshot=None, normalized_payload={},
            validation_errors=["proposal_item_invalid"], selected=False, schema_valid=False,
        )
    entity_type = raw_item.get("entity_type")
    payload = raw_item.get("payload")
    excerpt_raw = raw_item.get("source_excerpt")
    excerpt: Optional[str] = None
    if excerpt_raw is not None:
        if not isinstance(excerpt_raw, str) or len(excerpt_raw.strip()) > 500:
            return EvaluatedProposalItem(
                item_index=item_index, entity_type=str(entity_type or ""), target_key=None,
                diff_action="conflict", existing_snapshot=None,
                normalized_payload=dict(payload) if isinstance(payload, Mapping) else {},
                validation_errors=["proposal_excerpt_invalid"],
                selected=False, schema_valid=False,
            )
        excerpt = excerpt_raw.strip() or None

    if not isinstance(entity_type, str) or entity_type not in ENTITY_TYPES:
        return EvaluatedProposalItem(
            item_index=item_index, entity_type=str(entity_type or ""), target_key=None,
            diff_action="conflict", existing_snapshot=None,
            normalized_payload=dict(payload) if isinstance(payload, Mapping) else {},
            validation_errors=["proposal_entity_type_invalid"],
            source_excerpt=excerpt, selected=False, schema_valid=False,
        )
    if not isinstance(payload, Mapping):
        return EvaluatedProposalItem(
            item_index=item_index, entity_type=entity_type, target_key=None,
            diff_action="conflict", existing_snapshot=None, normalized_payload={},
            validation_errors=["proposal_payload_invalid"], source_excerpt=excerpt,
            selected=False, schema_valid=False,
        )

    raw_target_id = raw_item.get("target_id")
    preserved_target_key = (
        f"id:{raw_target_id}"
        if (
            entity_type in ("obligation", "cash_earmark", "deviation_exemption")
            and isinstance(raw_target_id, int)
            and not isinstance(raw_target_id, bool)
            and raw_target_id > 0
        )
        else None
    )

    try:
        target_id = _check_target_id(raw_target_id)
        if entity_type == "emergency_fund":
            key, action, snap, norm, errs = _eval_emergency_fund(db, payload)
        elif entity_type == "ratio_group":
            key, action, snap, norm, errs = _eval_ratio_group(db, payload)
        elif entity_type == "valuation_anchor":
            key, action, snap, norm, errs = _eval_valuation_anchor(db, payload, today)
        elif entity_type == "obligation":
            key, action, snap, norm, errs = eval_obligation(db, payload, target_id, today)
        elif entity_type == "cash_earmark":
            key, action, snap, norm, errs = eval_cash_earmark(db, payload, target_id)
        elif entity_type == "asset_thesis":
            key, action, snap, norm, errs = eval_asset_thesis(db, payload, today)
        else:
            key, action, snap, norm, errs = eval_deviation_exemption(db, payload, target_id)
    except (RatioRequestError, D1ValidationError, WatcherError) as exc:
        return EvaluatedProposalItem(
            item_index=item_index, entity_type=entity_type, target_key=preserved_target_key,
            diff_action="conflict", existing_snapshot=None, normalized_payload=dict(payload),
            validation_errors=[exc.code], source_excerpt=excerpt,
            selected=False, schema_valid=False,
        )
    except ValueError as exc:
        return EvaluatedProposalItem(
            item_index=item_index, entity_type=entity_type, target_key=preserved_target_key,
            diff_action="conflict", existing_snapshot=None, normalized_payload=dict(payload),
            validation_errors=[str(exc) or "proposal_item_invalid"],
            source_excerpt=excerpt, selected=False, schema_valid=False,
        )

    is_ef_downgrade = (
        entity_type == "emergency_fund"
        and isinstance(snap, Mapping)
        and snap.get("mode") not in (None, "unset")
        and norm.get("mode") == "unset"
    )
    warns = ["downgrades_emergency_fund_to_unset"] if is_ef_downgrade else []
    return EvaluatedProposalItem(
        item_index=item_index, entity_type=entity_type, target_key=key, diff_action=action,
        existing_snapshot=snap, normalized_payload=norm,
        validation_errors=errs, warnings=warns, source_excerpt=excerpt,
        selected=(action in ("create", "update") and not errs and not is_ef_downgrade),
        schema_valid=True,
    )
