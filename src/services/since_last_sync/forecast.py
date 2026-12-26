"""The forecast part of "since last sync" (docs/api-specs/since-last-sync.md A3.3, D5).

Each sync's ``metrics.forecast_base`` (A3.1) holds the base scenario in the goal currency G. The
years come from ``forecast_levers._years_to_target``. The steps swap one input from before to after
in a fixed order, each from the previous step's result, so they add up to the total change. Years
in two different goal currencies are never compared.
"""
from __future__ import annotations

from datetime import date
from typing import Optional, Tuple

STEPS = ("net_worth", "contribution", "return", "target")
MISSING_RATE = "missing_rate"


def contribution_status(run_rate_status: Optional[str]) -> str:
    if run_rate_status == "available":
        return "available"
    if run_rate_status == MISSING_RATE:
        return "unavailable"
    return "assumed"


def _inputs(base: dict) -> dict:
    return {"current_nw": base.get("current_nw"),
            "monthly_contribution": base.get("monthly_contribution") or 0.0,
            "contribution_status": contribution_status(base.get("run_rate_status")),
            "expected_return": base.get("expected_return"), "volatility": base.get("volatility"),
            "return_basis": base.get("return_basis") or "unavailable", "target": base.get("target")}


def _years(state: dict) -> Optional[float]:
    from src.services.forecast_levers import _years_to_target
    if state["target"] is None:
        return None
    return _years_to_target(state["current_nw"], state["monthly_contribution"],
                            state["expected_return"], state["volatility"], state["target"])


def _crossing_year(base: dict, as_of: date) -> Optional[int]:
    p50 = ((base.get("crossing_years") or {}).get("p50"))
    return None if p50 is None else int(as_of.year + as_of.timetuple().tm_yday / 365.25 + float(p50))


def forecast_change(start, end) -> Tuple[Optional[dict], Optional[str]]:
    """``(ForecastChange, reason)``; one of the two is None."""
    b0, b1 = start.metrics.get("forecast_base"), end.metrics.get("forecast_base")
    if not isinstance(b0, dict) or not isinstance(b1, dict):
        return None, "forecast_not_recorded"
    g0, g1 = b0.get("evaluation_currency"), b1.get("evaluation_currency")
    if g0 != g1:
        return None, "evaluation_currency_changed"
    before, after = _inputs(b0), _inputs(b1)
    swaps = {"net_worth": ("current_nw",), "contribution": ("monthly_contribution",),
             "return": ("expected_return", "volatility"), "target": ("target",)}
    state = dict(before)
    previous = _years(state)
    steps, broken = [], previous is None
    for key in STEPS:
        for name in swaps[key]:
            state[name] = after[name]
        years = None if broken else _years(state)
        if years is None or previous is None:
            broken = True
            steps.append({"key": key, "change": None, "reason": "unreachable"})
        else:
            steps.append({"key": key, "change": round(years - previous, 2), "reason": None})
        previous = years
    years_before, years_after = _years(before), _years(after)
    return {
        "evaluation_currency": g1,
        "years_before": years_before, "years_after": years_after,
        "change": (round(years_after - years_before, 2)
                   if years_before is not None and years_after is not None else None),
        "crossing_year_before": _crossing_year(b0, start.as_of),
        "crossing_year_after": _crossing_year(b1, end.as_of),
        "steps": steps, "inputs_before": before, "inputs_after": after,
    }, None
