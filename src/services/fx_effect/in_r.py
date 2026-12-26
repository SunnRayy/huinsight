"""The currency effect in the reporting currency R (docs/api-specs/fx-effect.md A10.1, A10.2, A10.8).

- ``listed_groups``: a response for R lists the groups whose exposure currency is not R. A
  position with E = R has no currency effect by definition (ADR-030 §3). The CNY view lists the
  ``accounts`` groups (Phase 1, unchanged); the USD view lists ``hkd_deposit`` and the
  ``cny_accounts`` groups.
- ``exposure_rates``: one entry per exposure currency listed, in units of R per 1 unit of it.
- ``unassigned``: the coverage check. A current non-zero row whose exposure currency is not R,
  in no listed group and not a not-included fund, is unassigned (``unassigned_exposure``).
- ``end_rate_problem``: in the USD view, u1 (the rate the current USD rows carry) must be the
  envelope's today rate, else ``mixed_valuation_rates``.

Rates into R themselves are ``groups.rate_in_r`` / ``dated_rate_in_r`` (A10.2).
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence

from src.services.fx_effect.groups import rate_in_r
from src.services.fx_effect.inputs import RATE_MATCH, Inputs
from src.services.fx_effect.not_included import not_included_values
from src.services.money.fx import CURRENCY_PAIR

RECONCILIATION_CNY_ONLY = "reconciliation_cny_only"
UNASSIGNED = "unassigned"
UNASSIGNED_EXPOSURE = "unassigned_exposure"


def served(ctx) -> str:
    return str(getattr(ctx, "currency", None) or "CNY")


def listed_groups(cfg, r: str) -> list:
    """The groups whose exposure currency is not R, ``accounts`` first (file order)."""
    return [g for g in cfg.all_groups() if g.currency != r]


def config_problems(cfg, groups: Sequence) -> List[str]:
    """Config problems as ``code:group``. A ``cny_accounts`` group's problems show only in a view
    that lists it, so the CNY body keeps the Phase 1 problems exactly."""
    listed = {g.key for g in groups}
    return [f"{p.code}:{p.group}" if p.group else p.code for p in cfg.problems
            if p.group is None or p.group in cfg.groups or p.group in listed]


def legs(currency: str, r: str) -> List[str]:
    if r == "CNY":
        return [CURRENCY_PAIR[currency]]
    return ["USDCNY"] if currency == "CNY" else [CURRENCY_PAIR[currency], "USDCNY"]


def _iso(ref) -> Optional[str]:
    day = getattr(ref, "date", None) if ref is not None else None
    return day.isoformat() if day else None


def exposure_rates(inputs: Inputs, groups: Sequence, points) -> Dict[str, dict]:
    """``{E: {start, end, start_date, end_date, change_pct, legs}}`` (A10.8), E ≠ R."""
    out: Dict[str, dict] = {}
    for currency in dict.fromkeys(g.currency for g in groups):
        start = rate_in_r(inputs, currency, points[0]) if points else None
        end = rate_in_r(inputs, currency, points[1]) if points else None
        change = None
        if start is not None and end is not None and start.rate:
            change = round((end.rate / start.rate - 1.0) * 100.0, 2)
        out[currency] = {
            "start": round(start.rate, 10) if start is not None else None,
            "end": round(end.rate, 10) if end is not None else None,
            "start_date": _iso(start), "end_date": _iso(end),
            "change_pct": change, "legs": legs(currency, inputs.r)}
    return out


def _in_group(row, groups) -> bool:
    for group in groups:
        if group.method == "exact" or group.value_source:  # A10.14: held by source, no assets
            if row.source in group.holdings_sources and row.currency == group.currency:
                return True
        elif any(a.asset_id == row.asset_id for a in group.assets):
            return True
    return False


def unassigned(inputs: Inputs, groups: Sequence) -> List[str]:
    """Asset ids of the current non-zero rows nobody configured for R (A10.8 coverage)."""
    excluded = set(not_included_values(inputs))
    found = []
    for row in inputs.current_rows():
        if not (row.market_value or row.native) or row.asset_id in excluded:
            continue
        if inputs.cfg.exposure_currency(row.asset_id, row.currency) == inputs.r:
            continue
        if not _in_group(row, groups):
            found.append(row.asset_id)
    return sorted(set(found))


def apply_coverage(inputs: Inputs, groups: Sequence, total: Optional[dict] = None) -> bool:
    """Flag an unassigned exposure on the problems and, in a non-CNY view, on the total
    (``complete: false``, ``"unassigned"`` in ``missing``). The CNY total keeps its Phase 1
    value: there the problem code is the only change (the Phase 1 tests hold a USD position in
    no group with a complete total). True when an unassigned row exists."""
    if not unassigned(inputs, groups):
        return False
    inputs.problem(UNASSIGNED_EXPOSURE)
    if total is not None and inputs.r != "CNY":
        total["complete"] = False
        if UNASSIGNED not in total["missing"]:
            total["missing"] = [*total["missing"], UNASSIGNED]
    return True


def end_rate_problem(inputs: Inputs, ctx) -> None:
    """USD view: u1 ≠ the envelope's today rate → ``mixed_valuation_rates`` (A10.2)."""
    if inputs.r == "CNY" or ctx is None:
        return
    end = inputs.end_rate("USDCNY")
    today = ctx.today_rate("USDCNY").rate
    if end is None or today is None or abs(end.rate - today) > RATE_MATCH:
        inputs.problem("mixed_valuation_rates")

