"""Shared validation, reconciliation, and period helpers for headline drill-downs."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from src.financial_analysis.twr import (
    calculate_twr_from_snapshots,
    load_investment_return_inputs,
)
from src.financial_analysis.xirr import xirr_from_inputs
from src.services.money.holdings_value import round2, with_reason
from src.services.portfolio_helpers import fetch_non_balanceable_asset_ids
from src.services.returns_in_r import inputs_in_r

VALID_PERIODS = ("all_time", "last_36m", "last_12m")
VALID_SURFACES = ("returns", "dashboard", "wealthos")
RECONCILIATION_TOLERANCE = 0.05


def add_reasons(payload: Dict[str, Any], **parts: Any) -> Dict[str, Any]:
    """Attach ``<field>_reason`` keys to ``payload`` for any unknown RValue/RTotal."""
    for field, part in parts.items():
        if part is not None:
            with_reason(payload, field, part)
    return payload


def sum_optional_rows(values: Iterable[Optional[float]]) -> Optional[float]:
    """Sum exact unrounded numeric values and round once; returns None if any entry is None."""
    total = 0.0
    for val in values:
        if val is None:
            return None
        total += float(val)
    return round2(total)


def uncosted_reason_code(asset: Any) -> str:
    """Normalize raw cost-unavailable reason prose into a stable i18n code."""
    if getattr(asset, "cost_unavailable_reason", None):
        return "ledger_incomplete"
    treatment = getattr(asset, "treatment", None)
    if getattr(treatment, "value", treatment) == "balance_only":
        return "balance_only"
    return "no_cost_basis"


def validate_period(period: str) -> str:
    """Validate period query parameter; raises ValueError on unknown value."""
    normalized = (period or "").strip().lower()
    if normalized not in VALID_PERIODS:
        raise ValueError(f"Unsupported period; expected one of {', '.join(VALID_PERIODS)}")
    return normalized


def validate_surface(surface: str) -> str:
    """Validate surface query parameter; raises ValueError on unknown value."""
    normalized = (surface or "").strip().lower()
    if normalized not in VALID_SURFACES:
        raise ValueError(f"Unsupported surface; expected one of {', '.join(VALID_SURFACES)}")
    return normalized


def period_start_date(period: str, today: Optional[date] = None) -> Optional[str]:
    """Match /performance/summary period -> start_date calculation exactly."""
    day = today or date.today()
    if period == "last_36m":
        return (day - timedelta(days=365 * 3)).isoformat()
    if period == "last_12m":
        return (day - timedelta(days=365)).isoformat()
    return None


def get_excluded_ids(db: Any, include_non_rebalanceable: bool) -> frozenset:
    """Return non-rebalanceable asset ids to exclude when the toggle is off."""
    if include_non_rebalanceable:
        return frozenset()
    return frozenset(fetch_non_balanceable_asset_ids(db))


def reconciliation_block(
    parts_sum: Optional[float],
    headline_val: Optional[float],
    *,
    parts_key: str = "assets_sum",
) -> Dict[str, Any]:
    """Build standard reconciliation dict with <= 0.05 tolerance."""
    if parts_sum is None or headline_val is None:
        return {
            parts_key: round2(parts_sum),
            "headline_amount": round2(headline_val),
            "difference": None,
            "reconciled": False,
        }
    diff = round(parts_sum - headline_val, 2)
    return {
        parts_key: round2(parts_sum),
        "headline_amount": round2(headline_val),
        "difference": diff,
        "reconciled": abs(parts_sum - headline_val) <= RECONCILIATION_TOLERANCE,
    }


def _returns_window_start(db: Any, period: str) -> Optional[str]:
    """Match build_investment_returns window_start calculation from qualified_end."""
    if period not in ("last_12m", "last_36m"):
        return None
    full_inputs = load_investment_return_inputs(db, require_monthly_values=True)
    if full_inputs is None:
        return None
    qualified_end = date.fromisoformat(full_inputs["as_of"])
    years = 1 if period == "last_12m" else 3
    try:
        return qualified_end.replace(year=qualified_end.year - years).isoformat()
    except ValueError:
        return date(qualified_end.year - years, 3, 1).isoformat()


def _pct_or_none(decimal_val: Optional[float]) -> Optional[float]:
    return None if decimal_val is None else round(decimal_val * 100.0, 2)


def build_yearly_investment_periods(
    db: Any,
    period: str,
    ctx: Any,
    *,
    period_start: Optional[str] = None,
    period_end: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """Group monthly investment-account snapshots & flows into calendar-year rows.

    Returns ``(years, unavailable_reason)``. Sum of ``investment_gain`` and
    ``net_external_flow`` across returned years matches the investment bridge
    exactly because flows are partitioned over consecutive snapshot pairs.
    """
    start_arg = period_start if period_start is not None else _returns_window_start(db, period)
    raw_inputs = load_investment_return_inputs(
        db,
        start_date=start_arg,
        end_date=period_end,
        require_monthly_values=True,
    )
    if raw_inputs is None:
        return [], "no_monthly_inputs"

    converted = inputs_in_r(db, raw_inputs, ctx)
    if converted.inputs is None:
        return [], converted.reason or "missing_rate"

    snapshots = sorted(converted.inputs["snapshots"], key=lambda s: s["date"])
    cashflows = sorted(converted.inputs["cashflows"], key=lambda f: f["date"])
    if len(snapshots) < 2:
        return [], "insufficient_snapshots"

    by_year: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for prev_pt, curr_pt in zip(snapshots, snapshots[1:]):
        sub_flows = [f for f in cashflows if prev_pt["date"] < f["date"] <= curr_pt["date"]]
        opening = float(prev_pt["value"])
        closing = float(curr_pt["value"])
        net_flow = sum(float(f["amount"]) for f in sub_flows)
        gain = closing - opening - net_flow
        sub_twr = calculate_twr_from_snapshots([prev_pt, curr_pt], sub_flows)
        by_year[curr_pt["date"].year].append({
            "prev": prev_pt,
            "curr": curr_pt,
            "flows": sub_flows,
            "month": curr_pt["date"].strftime("%Y-%m"),
            "opening": opening,
            "closing": closing,
            "net_flow": net_flow,
            "gain": gain,
            "twr_pct": _pct_or_none(sub_twr),
        })

    years: List[Dict[str, Any]] = []
    for year in sorted(by_year):
        items = by_year[year]
        year_snapshots = [items[0]["prev"]] + [it["curr"] for it in items]
        year_flows = [f for it in items for f in it["flows"]]
        year_opening = items[0]["opening"]
        year_closing = items[-1]["closing"]
        year_net_flow = sum(it["net_flow"] for it in items)
        year_gain = sum(it["gain"] for it in items)
        year_twr = calculate_twr_from_snapshots(year_snapshots, year_flows)
        year_xirr_res = xirr_from_inputs({"snapshots": year_snapshots, "cashflows": year_flows})
        year_xirr = year_xirr_res.get("annualized") if isinstance(year_xirr_res, dict) else None

        years.append({
            "year": year,
            "start_date": items[0]["prev"]["date"].isoformat(),
            "end_date": items[-1]["curr"]["date"].isoformat(),
            "opening_value": round2(year_opening),
            "net_external_flow": round2(year_net_flow),
            "investment_gain": round2(year_gain),
            "closing_value": round2(year_closing),
            "twr_pct": _pct_or_none(year_twr),
            "xirr_pct": _pct_or_none(year_xirr),
            "flow_count": len(year_flows),
            "month_count": len(items),
            "months": [
                {
                    "month": it["month"],
                    "opening_value": round2(it["opening"]),
                    "net_external_flow": round2(it["net_flow"]),
                    "investment_gain": round2(it["gain"]),
                    "closing_value": round2(it["closing"]),
                    "twr_pct": it["twr_pct"],
                }
                for it in items
            ],
        })
    return years, None
