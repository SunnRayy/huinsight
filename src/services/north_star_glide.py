"""North Star F3.2/F3.4 — time-in-market and glide path (PRD 2026-07-07, Batch B6).
The F3.3 unforced-error log now lives in src/services/mistakes_log.py.

Split out of src/services/north_star.py to keep each file under the 400-line
guideline; north_star.py re-exports everything here and is the intended
import surface for routes/tests.

Time-in-market top-class mapping (F3.2): a holdings row counts toward
"equity + commodities + alternatives" if its resolved top-level taxonomy
class name contains 'Equity', 'Commodit', or 'Alternative' — the canonical
top-class names src/services/portfolio_helpers.py::DISPLAY_MAP documents
('Equity', 'Commodity', 'Alternative'), i.e. the same live allocation engine
F4.1 requires the drift metric to read.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Optional

from src.services.goal_resolver import resolve_north_star_goal
from src.services.verification_config import load_verification_config

logger = logging.getLogger(__name__)

_MAX_HORIZON_YEARS = 60
_EQUITY_LIKE_MARKERS = ("Equity", "Commodit", "Alternative")


# ─────────────────────────────────────────────────────────────────────────
# F3.2 — time in market
# ─────────────────────────────────────────────────────────────────────────

def _equity_like_target_pct(db) -> Optional[float]:
    """Sum of active risk-profile targets for equity-like top classes, read
    from the live Compass allocation engine (see module docstring)."""
    try:
        from src.services.compass_allocation import build_compass_allocation
        alloc = build_compass_allocation(db)
        if not isinstance(alloc, list):
            alloc = alloc.get("allocation", [])
        total = 0.0
        found = False
        for row in alloc:
            if not row.get("is_top_level"):
                continue
            name = str(row.get("asset_class") or "")
            if any(k in name for k in _EQUITY_LIKE_MARKERS):
                total += float(row.get("target_pct") or 0.0)
                found = True
        return total if found else None
    except Exception:
        logger.exception("north_star: failed to resolve equity-like target from compass allocation")
        return None


def time_in_market(db) -> dict:
    """Trailing-N-month ratio of months where equity+commodities+alternatives
    weight >= (target - band_pp), per PRD F3.2. Never fabricates: returns
    {insufficient_data: True} below 3 months of holdings history."""
    cfg = load_verification_config().north_star

    rows = db.execute(
        """
        WITH monthly_latest AS (
            SELECT asset_id, strftime(snapshot_date, '%Y-%m') AS month, MAX(snapshot_date) AS latest_date
            FROM holdings
            WHERE is_shadow = FALSE
            GROUP BY asset_id, strftime(snapshot_date, '%Y-%m')
        )
        SELECT
            ml.month,
            COALESCE(parent_tc.name, tc.name, r.asset_class, 'Unclassified') AS top_class,
            SUM(h.market_value) AS value
        FROM holdings h
        JOIN monthly_latest ml ON h.asset_id = ml.asset_id AND h.snapshot_date = ml.latest_date
        LEFT JOIN asset_registry r ON h.asset_id = r.canonical_id
        LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
        LEFT JOIN taxonomy_classes parent_tc ON tc.parent_id = parent_tc.id
        WHERE h.is_shadow = FALSE
        GROUP BY 1, 2
        """
    ).fetchall()

    by_month: dict[str, dict[str, float]] = defaultdict(lambda: {"equity_like": 0.0, "total": 0.0})
    for month, top_class, value in rows:
        v = float(value or 0.0)
        by_month[month]["total"] += v
        if any(k in str(top_class or "") for k in _EQUITY_LIKE_MARKERS):
            by_month[month]["equity_like"] += v

    months_sorted = sorted(by_month.keys())[-cfg.tim_trailing_months:]
    if len(months_sorted) < 3:
        return {"insufficient_data": True}

    target_pct = _equity_like_target_pct(db)
    if target_pct is None:
        return {"insufficient_data": True, "reason": "no active risk-profile target"}

    band_floor = target_pct - cfg.tim_band_pp
    in_market_months = 0
    monthly_weights = []
    for month in months_sorted:
        total = by_month[month]["total"]
        weight_pct = (by_month[month]["equity_like"] / total * 100.0) if total > 0 else 0.0
        monthly_weights.append({"month": month, "weight_pct": round(weight_pct, 2)})
        if weight_pct >= band_floor:
            in_market_months += 1

    return {
        "insufficient_data": False,
        "ratio": round(in_market_months / len(months_sorted), 4),
        "in_market_months": in_market_months,
        "total_months": len(months_sorted),
        "target_pct": round(target_pct, 2),
        "band_floor_pct": round(band_floor, 2),
        "monthly_weights": monthly_weights,
    }


# F3.3 — the unforced-error (mistakes) log moved to src/services/mistakes_log.py
# (2026-11-16, Program RVW WS-6); src.services.north_star re-exports it.


# ─────────────────────────────────────────────────────────────────────────
# F3.4 — glide path (pure deterministic compounding)
# ─────────────────────────────────────────────────────────────────────────

def _monthly_rate(annual_rate: float) -> float:
    return (1.0 + annual_rate) ** (1.0 / 12.0) - 1.0


def months_to_target(nw: float, monthly_contribution: float, annual_rate: float, target: float) -> Optional[float]:
    """Iterate month-by-month; None if unreachable within _MAX_HORIZON_YEARS
    (never fabricate a number for an unreachable target).

    Returns a fractional month count, linearly interpolated within the
    crossing month, rather than always rounding up to the next whole month —
    a whole-month-only count systematically overstates years-to-target by up
    to ~1 month (e.g. 208 discrete months vs. the true ~207.1-month
    crossing point for an illustrative NW / ~11% TWR / ¥0 contribution
    spreadsheet fixture, which needs years-to-target within ±0.2y).

    Public (promoted 2026-07-25, R-2 forecast-levers workstream): the
    deterministic engine is now also called from
    src.services.forecast_levers, a different module, so it must not be
    imported cross-module as a private name.
    """
    if nw >= target:
        return 0.0
    r_m = _monthly_rate(annual_rate)
    value = nw
    prev_value = value
    for month in range(1, _MAX_HORIZON_YEARS * 12 + 1):
        prev_value = value
        value = value * (1.0 + r_m) + monthly_contribution
        if value >= target:
            span = value - prev_value
            frac = (target - prev_value) / span if span > 0 else 0.0
            return (month - 1) + frac
    return None


def future_value(nw: float, monthly_contribution: float, annual_rate: float, months: int) -> float:
    """Compound nw for `months` months at `annual_rate`, adding
    `monthly_contribution` at the end of every month.

    Public (promoted 2026-07-25, R-2 forecast-levers workstream) — see
    months_to_target docstring.
    """
    r_m = _monthly_rate(annual_rate)
    value = nw
    for _ in range(months):
        value = value * (1.0 + r_m) + monthly_contribution
    return value


def _required_cagr(nw: float, monthly_contribution: float, target: float, horizon_years: int) -> Optional[float]:
    """Bisection on annual rate solving future_value(...) == target.

    None only when bisection cannot bracket a root: the target is unreachable
    even at +500%/yr (reported as None, not a fabricated number). Already
    exceeded at -99%/yr (contribution alone clears it) returns -0.99.
    """
    if nw is None or monthly_contribution is None:  # an input unknown in the goal's currency
        return None
    months = horizon_years * 12
    lo, hi = -0.99, 5.0
    if future_value(nw, monthly_contribution, lo, months) >= target:
        return lo
    if future_value(nw, monthly_contribution, hi, months) < target:
        return None
    for _ in range(80):
        mid = (lo + hi) / 2.0
        if future_value(nw, monthly_contribution, mid, months) < target:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2.0, 6)


def _default_net_worth(db, *, ctx=None) -> Optional[float]:
    """Liquid net worth for the goal principal, using latest-per-asset values.

    Excludes property, insurance and pension via the existing Performance
    filter. The forecast return/volatility basis is measured separately on
    the fixed investment-account boundary. In ``ctx``'s currency (G4.1,
    native first; ``goals_in_r.liquid_net_worth``, which carries the reason when
    unknown): CNY without ``ctx``, unchanged; None only when unknown in R.
    """
    from src.services.goals_in_r import liquid_net_worth

    return liquid_net_worth(db, ctx=ctx).value


def _default_trailing_twr(db, *, ctx=None, basis=None) -> Optional[float]:
    """Qualified investment-account TWR from the shared forecast basis (in ``ctx``'s terms).
    ``basis``: an already computed ``forecast_basis`` for ``ctx`` (no second Returns run)."""
    if basis is not None:
        return basis['expected_return'] if basis['return_basis'] == 'measured' else None
    from src.financial_analysis.projection_defaults import suggested_return_basis

    return suggested_return_basis(db, ctx=ctx)


def _trailing_12m_gross_income(db, *, ctx=None) -> Optional[float]:
    """Trailing-12M gross income, DERIVED from the 月度收支 leaf columns.

    Used for the run-rate sanity guard: if the computed run-rate exceeds 60%
    of trailing gross income, the number is implausible.  Returns None when
    income_expense_monthly has no rows in range (guard skipped).

    Was `Σ payload['总收入合计']`; now `Σ LedgerTotals.gross_income` (income
    leaves + redemptions + the pass-through inflow) via the shared ie_column
    role mapping —
    owner ruling 2026-08-01, no Excel aggregate is a calculation input. The two
    agree to the cent on live data, so the guard's threshold is unchanged
    today; it will differ (correctly) the moment a leaf column falls outside
    the owner's SUM range. In ``ctx``'s currency (G5.4): each month over
    ``ie_ledger_in_r.payload_in_r`` (basis D); a month unknown in R → None (guard skipped).
    """
    from datetime import date, timedelta

    from src.services.ie_ledger import (  # noqa: PLC0415 — lazy, mirrors this module's other imports
        load_ie_column_mapping,
        payload_dict,
        role_totals,
    )
    from src.services.ie_ledger_in_r import LedgerInR  # noqa: PLC0415

    trailing_start = (date.today() - timedelta(days=365)).isoformat()
    try:
        rows = db.execute(
            "SELECT payload, transaction_date FROM income_expense_monthly WHERE transaction_date >= ?",
            [trailing_start],
        ).fetchall()
        if not rows:
            return None
        mapping = load_ie_column_mapping(db)
        ledger = LedgerInR(mapping, ctx, [day for _payload, day in rows])
        total = 0.0
        for payload_raw, day in rows:
            payload, _reason = ledger.payload(payload_dict(payload_raw), day)
            if payload is None:
                return None
            if not payload:
                continue
            total += role_totals(payload, mapping).gross_income
        return total if total > 0 else None
    except Exception:
        logger.exception("north_star: failed to compute trailing_12m_gross_income")
        return None


def _contribution_run_rate(db, *, ctx=None) -> tuple[Optional[float], str]:
    """Monthly run-rate = (net_external_ttm + RSU retained-in-window) / 12.

    Rewired 2026-07-25 (ADR-025 §5.2, owner decision; plan
    2026-07-25-cash-flow-classification-completion.md §3.6). The run-rate
    used to be the trailing-12M average of cash_flow_tags rows tagged
    external_contribution — the plan found that figure to be 100% RSU-vest-
    gross (§3.4), i.e. it double-counted RSU vests already booked as income
    in 月度收支, and undercounted everything the ledger's own 投资理财 columns
    already track as real savings.

    Source is now the two ADR-025 lines, over the SAME trailing window:
    - net_external_ttm from contributions_summary_v2() (月度收支 投资理财,
      src/services/investment_contributions.py) — the ADR-025 authority for
      investment contributions.
    - retained_ttm from rsu_retained_ttm() (src/services/rsu_contributions.py)
      — RSU shares that vested inside that SAME window and are still held, a
      real portfolio inflow the ledger never captures because it books RSU
      vests as income, not investment (plan §3.3).
    Both calls are given contributions_summary_v2's own returned
    window_start_month/window_end_month — never recomputed independently —
    so the two figures can never drift onto different windows.

    NO LONGER GATED by flow_contamination_status / cash_flow_tags
    completeness: this function reads no cash_flow_tags data at all now, so
    tag-classification completeness is irrelevant to it. (cash_flow_tags-
    derived sums — ytd_sum/trailing_12m_sum/by_classification — remain a
    separate, retired-as-contributions figure; see ADR-025 §4.)

    Returns (run_rate_monthly, status) where status is one of:
    - "available"  — run_rate_monthly is the computed value
    - "no contribution data available"  — income_expense_monthly has no rows
      at all (contributions_summary_v2's window is None); run_rate_monthly
      is None
    - "run-rate implausible — check flow tagging"  — sanity guard fired;
      run_rate_monthly is None

    Sanity guard (unchanged): run_rate > 60% of trailing-12M gross income
    (income_expense_monthly 总收入合计). Guard is skipped when income data is
    unavailable.

    In ``ctx``'s currency (goals-target-currency.md G5.4; CNY without ctx): the same figures as
    that view's /north-star/contributions ÷ 12; a window unknown in R → (None, its reason).
    """
    from src.services.investment_contributions import contributions_summary_v2
    from src.services.rsu_contributions import rsu_retained_ttm

    investment = contributions_summary_v2(db, ctx=ctx)
    window_start = investment["window_start_month"]
    window_end = investment["window_end_month"]
    if window_start is None or window_end is None:
        return None, "no contribution data available"
    if investment.get("unavailable_reason"):
        return None, investment["unavailable_reason"]

    net_external_ttm = investment["net_external_ttm"]
    retained = rsu_retained_ttm(db, window_start, window_end, ctx=ctx)
    run_rate = (net_external_ttm + retained["retained"]) / 12.0

    # Sanity guard: run-rate > 60% of trailing gross income is implausible
    gross_income = _trailing_12m_gross_income(db, ctx=ctx)
    if gross_income is not None and gross_income > 0 and run_rate > 0.6 * gross_income:
        return None, "run-rate implausible — check flow tagging"

    return round(run_rate, 2), "available"


def glide_path(
    db, monthly_contribution: float = 0.0,
    current_nw: Optional[float] = None, trailing_twr: Optional[float] = None, *, ctx=None,
) -> dict:
    """PRD F3.4 — deterministic compounding glide path to the target net
    worth resolved by src.services.goal_resolver.resolve_north_star_goal
    (the goals table's active retirement goal, falling back to
    config/verification.yaml only when no such goal exists — see that
    module's docstring). All assumptions are returned in an 'assumptions'
    block, explicitly labeled — never rendered as a forecast (Cross-Cutting
    Req 3).

    TWR/volatility basis: qualified investment-account history, shared with
    projection defaults; configured long-run assumptions below 36 months.
    Principal: liquid (rebalanceable) net worth for the liquid-assets goal.

    Run-rate (rewired 2026-07-25, ADR-025 §5.2): (net_external_ttm + RSU
    retained-in-window) / 12 — see _contribution_run_rate docstring for the
    full derivation. No longer derived from cash_flow_tags at all (that was
    the Fix 5, 2026-07-10 mechanism; it double-counted RSU vests already
    booked as income in 月度收支). If income_expense_monthly has no data, or
    the computed value exceeds 60% of trailing gross income (implausible),
    run_rate_monthly is None and run_rate_status explains why.

    Headline binding rule (Fix 5): the headline years_to_target must come from
    the SAME scenario used in the headline text:
    - If run-rate is available → headline uses the run-rate scenario.
    - Else → headline uses ¥0/mo.
    The 'headline' sub-dict encodes this explicitly so the UI binds correctly.
    'years_to_target' remains the *scenario* (monthly_contribution parameter)
    result for the scenario-input use case.

    Evaluated in the goal's currency G (goals-target-currency.md G4, G7; ``goals_in_r``): P0,
    run-rate and return basis in G, the ``monthly_contribution`` request (in R, G8) → G; years and
    the CAGR grid as computed in G, money shown in R at today's rate. An input unknown in G (no
    rate, a missing native, a USD-terms return ``unavailable``) → the figures it feeds are None.
    """
    from src.services import goals_in_r as gr

    cfg = load_verification_config().north_star
    goal = resolve_north_star_goal(db)
    target = goal["target_amount"]
    inputs = gr.goal_inputs(db, gr.ensure_context(db, ctx), goal, current_nw=current_nw)
    current_nw, basis = inputs.current_nw, inputs.basis
    if trailing_twr is None and inputs.gctx is not None:
        trailing_twr = _default_trailing_twr(db, ctx=inputs.gctx, basis=basis)
    expected_return = trailing_twr if trailing_twr is not None else basis['expected_return']
    return_basis = 'measured' if trailing_twr is not None else (
        'assumption' if expected_return is not None else 'unavailable')
    scenario = gr.to_goal(inputs, monthly_contribution)  # the request's R amount in G
    known = current_nw is not None and expected_return is not None

    # Run-rate (ADR-025 §5.2), in G
    run_rate_monthly, run_rate_status = inputs.run_rate, inputs.run_rate_status

    assumptions = {
        "current_nw": round(current_nw, 2) if current_nw is not None else None,
        "trailing_twr_pct": round(trailing_twr * 100, 2) if trailing_twr is not None else None,
        **basis,
        "expected_return": expected_return,
        "return_basis": return_basis,
        "monthly_contribution": round(monthly_contribution, 2),
        "target": target,
        "goal_source": goal["source"],
        "goal_name": goal["name"],
        "goal_id": goal["goal_id"],
        "note": "deterministic compounding; all inputs are assumptions, not forecasts",
        "twr_basis": ("annualized investment-account TWR, full qualified window" if trailing_twr is not None
                      else "long-run assumption: north_star.long_run_return" if expected_return is not None
                      else None),
        "nw_basis": "liquid (rebalanceable) assets",
        "run_rate_basis": "(月度收支 net_external_ttm + RSU retained-in-window) / 12 (ADR-025 §5.2)",
        "current_run_rate_monthly": run_rate_monthly,  # None when unavailable
        "run_rate_status": run_rate_status,
    }

    # ── Compute years for each scenario ─────────────────────────────────────

    def _years(contribution) -> Optional[float]:  # None: unreachable, or an input unknown in G
        if not known or contribution is None:
            return None
        months = months_to_target(current_nw, contribution, expected_return, target)
        return round(months / 12.0, 2) if months is not None else None

    # Scenario (user-controlled input); ¥0/mo; run-rate (only when available):
    years_scenario = _years(scenario)
    reachable = (years_scenario is not None) if known and scenario is not None else None
    years_zero = _years(0.0)
    years_run_rate = _years(run_rate_monthly)

    # ── Headline binding rule ────────────────────────────────────────────────
    # "if run-rate available → headline = run-rate scenario; else headline = ¥0"
    if run_rate_monthly is not None and years_run_rate is not None:
        headline_years = years_run_rate
        headline_contribution = run_rate_monthly
        headline_scenario_used = "current_run_rate"
    else:
        headline_years = years_zero
        headline_contribution = 0.0
        headline_scenario_used = "zero"

    contribution_levels = {
        "zero": 0.0,
        "current_run_rate": run_rate_monthly if run_rate_monthly is not None else 0.0,
        "scenario": scenario,
    }

    required_cagr_grid = []
    for horizon in cfg.glide_horizons_years:
        by_level = {}
        for level_name, level_contribution in contribution_levels.items():
            rate = _required_cagr(current_nw, level_contribution, target, horizon)
            by_level[level_name] = round(rate * 100, 2) if rate is not None else None
        required_cagr_grid.append({"horizon_years": horizon, "required_cagr_pct": by_level})

    return gr.show_glide(inputs, {
        "reachable": reachable,
        "years_to_target": years_scenario,  # scenario (monthly_contribution param)
        # R2-4: per-scenario years to target (same engine as CAGR grid)
        # scenario is None when monthly_contribution == 0 (same as zero column)
        # run_rate is None when run-rate is unavailable
        "years_to_target_by_scenario": {
            "zero": years_zero,
            "run_rate": years_run_rate,
            "scenario": years_scenario if monthly_contribution > 0 else None,
        },
        # Headline sub-dict: headline number and text must come from the same scenario
        "headline": {
            "years_to_target": headline_years,
            "contribution_monthly": headline_contribution,
            "scenario_used": headline_scenario_used,
        },
        "run_rate_monthly": run_rate_monthly,
        "run_rate_status": run_rate_status,
        "required_cagr_grid": required_cagr_grid,
        "assumptions": assumptions,
    })
