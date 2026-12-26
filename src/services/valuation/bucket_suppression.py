"""Bucket-aware valuation signal suppression (PRD 2026-07-07 F4.5, Batch B5).

Serving-path transform applied to `GET /valuation/snapshot/latest` rows,
*after* the F4.2 canonical-underlying dedup step
(src/services/valuation/canonical_underlyings.py::apply_canonical_signal_dedup).

- compliance-bucket assets (e.g. RSU_AMZN sells) never display a valuation
  signal — temptation without decision value while under mandatory
  liquidation/deadline machinery. Their row instead carries
  `display_mode='execution_progress'`. No structured quota/deadline-tracking
  table exists yet in this codebase (grepped for 'quota'/'deadline' entities —
  none found beyond `trade_logs.memo_id` free text), so `execution_progress`
  is `None` rather than a fabricated value (Cross-cutting Req 3).
- ratio-bucket assets (gold, IBIT, FBTC) forbid valuation/price judgment by
  rule (same rationale as F2's exclusion in src/services/value_trap.py) and
  instead display `display_mode='band_position'`: the share and band status of
  the ratio group that covers the asset, from src/services/ratio_management.py
  (docs/api-specs/ratio-management.md A6). Which assets are in the bucket stays
  with config/verification.yaml, not with the ratio groups. Percentages are of
  the effective denominator (investable net worth minus the emergency fund).
- everything else keeps `display_mode='signal'` and its existing fields
  unchanged.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from src.database.connector import DatabaseConnector
from src.services.ratio_management import get_ratio_management_status, investable_asset_shares
from src.services.rule_buckets import classify_asset_bucket
from src.services.verification_config import (
    VALUE_BUCKET,
    VerificationConfig,
    load_verification_config,
)

logger = logging.getLogger(__name__)

_SUPPRESSED_BUCKETS = ("compliance", "ratio")

# Fields nulled out for suppressed buckets — the same signal-classification
# fields the F4.2 dedup mirrors (canonical_underlyings.py::_SIGNAL_FIELDS),
# minus canonical_underlying/signal_source_series which are dedup-lineage
# metadata, not signal values themselves.
_SIGNAL_FIELDS_TO_NULL = (
    "valuation_signal",
    "signal_basis",
    "percentile_value",
    "percentile_metric",
    "pct_years",
)


def _resolve_bucket(row: dict[str, Any], cfg: VerificationConfig) -> str:
    """Resolve a valuation row's rule_bucket, trying asset_id then ticker.

    Production rows carry a canonical `asset_id` (e.g. 'RSU_AMZN',
    'US_STK_IBIT') written by the valuation collector from the same
    canonical_id holdings/asset_registry use — bucket_map patterns are
    substrings of that canonical form. `ticker` (the raw instrument symbol,
    e.g. 'AMZN', 'IBIT') is tried as a fallback so a row missing/mismatching
    asset_id still resolves correctly; classify_asset_bucket already does
    case-insensitive substring matching, so this is a direct reuse, not a
    new matching algorithm.
    """
    for candidate in (row.get("asset_id"), row.get("ticker")):
        if not candidate:
            continue
        bucket = classify_asset_bucket(str(candidate), cfg=cfg)
        if bucket != VALUE_BUCKET:
            return bucket
    return VALUE_BUCKET


_RATIO_SERVICE_ERROR: dict[str, Any] = {
    "group_key": None, "group_name": None, "current_pct": None, "asset_pct": None, "denominator_basis": "unavailable",
    "target_band": None, "status": "unknown", "status_reason": "ratio_service_error",
}
_TARGET_BAND_FIELDS = ("target_pct", "buy_below_pct", "sell_above_pct", "exception_low_pct", "exception_high_pct")


def _band_positions(db: DatabaseConnector, asset_ids: list[str]) -> dict[str, dict[str, Any]]:
    """asset_id -> `band_position` (ratio-management.md A6). An asset in two groups shows the first."""
    status = get_ratio_management_status(db)
    denominator = status["denominator"]
    covered: dict[str, dict[str, Any]] = {}
    for group in status["groups"]:
        for asset in group["matched_assets"]:
            covered.setdefault(asset["asset_id"], {
                "group_key": group["group_key"], "group_name": group["name"], "current_pct": group["current_pct"],
                "asset_pct": asset["share_pct"], "denominator_basis": denominator["basis"],
                "target_band": {name: group[name] for name in _TARGET_BAND_FIELDS},
                "status": group["status"], "status_reason": group["status_reason"],
            })
    shares = investable_asset_shares(db, status) if set(asset_ids) - set(covered) else {}

    def alone(asset_id: str) -> dict[str, Any]:
        """No group covers it: its own share, and why there is no verdict."""
        share = shares.get(asset_id)
        reason = "no_ratio_group" if share is not None else denominator["effective_denominator_reason"] or "not_investable"
        return {"group_key": None, "group_name": None, "current_pct": share, "asset_pct": share,
                "denominator_basis": denominator["basis"], "target_band": None, "status": None, "status_reason": reason}

    return {asset_id: covered.get(asset_id) or alone(asset_id) for asset_id in asset_ids}


def apply_bucket_signal_suppression(
    db: DatabaseConnector,
    rows: list[dict[str, Any]],
    config_path: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Return *rows* with compliance/ratio-bucket signal fields suppressed.

    Never raises — matches the canonical-dedup helper's contract (a config or
    bucket-resolution problem degrades a row to display_mode='signal'
    unchanged rather than breaking the endpoint).
    """
    cfg = load_verification_config(config_path) if config_path else load_verification_config()

    ratio_ids = [str(row.get("asset_id") or "") for row in rows if _resolve_bucket(row, cfg) == "ratio"]
    positions: dict[str, dict[str, Any]] = {}
    if ratio_ids:
        try:
            positions = _band_positions(db, ratio_ids)
        except Exception:  # only this field is lost, never the whole Valuation list
            logger.exception("bucket_suppression: the ratio service failed")

    for row in rows:
        try:
            bucket = _resolve_bucket(row, cfg)
        except Exception as exc:  # pragma: no cover — defensive, mirrors dedup helper
            logger.warning("bucket_suppression: failed to resolve bucket for row: %s", exc)
            row.setdefault("display_mode", "signal")
            continue

        if bucket == "compliance":
            for field_name in _SIGNAL_FIELDS_TO_NULL:
                row[field_name] = None
            row["display_mode"] = "execution_progress"
            row["execution_progress"] = None
        elif bucket == "ratio":
            for field_name in _SIGNAL_FIELDS_TO_NULL:
                row[field_name] = None
            row["display_mode"] = "band_position"
            row["band_position"] = positions.get(str(row.get("asset_id") or ""), dict(_RATIO_SERVICE_ERROR))
        else:
            row.setdefault("display_mode", "signal")

    return rows
