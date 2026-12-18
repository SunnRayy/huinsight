"""Goals with their own currency, evaluated in it and shown in R (goals-target-currency.md G2-G4).

A goal's ``target_currency`` G is the currency its ``target_amount`` was typed in (V218, ADR-030
D6). Whether a goal is reached is a question in G, so every goal-bound figure (progress,
probability, years, required CAGR) is computed **once, in G**, on inputs in G, and does not move
with the reporting-currency toggle. Money that a goal-bound block shows is that G figure converted
to the served currency R at the request's today rate: one computation, one conversion of its
result, never a second computation in R that could disagree (G4).

- ``goal_context(ctx, G)``: ``ctx`` itself when G = R, else a context for G on the same
  connection and the same today rate; None when G = USD has no stored rate (``missing_rate``).
- ``liquid_net_worth(db, ctx=)``: the goal principal P0 in ``ctx``'s currency (G4.1): the
  Performance asset set, latest row per asset, native first through ``money/holdings_value``.
- ``to_view(ctx, amount, G)``: a G amount → R at today's rate (identity when G = R); the display
  conversion of every goal-bound money figure (5d-5's glide path and levers use it too).
- ``progress(...)``, ``goal_item(...)``, ``goal_probability(...)``: the ``/analytics/goals`` item
  keys of G2/G3 and the probability of G4.
- ``goal_inputs(db, ctx, goal)``, ``to_goal``, ``shown``, ``stated``: the North Star goal's inputs
  in G for the glide path and the levers (G4, G7), a request amount R → G (G8), a G output → R,
  and the keys a goal-bound block states.

No writes; the pipeline never uses this module (AGENTS.md Rule 2).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from src.services.money.holdings_value import RValue, r_sums_sql, value_in_r
from src.services.money.reporting import (
    CurrencyChoice,
    ReportingContext,
    build_context,
    ensure_context,
)

MISSING_RATE = "missing_rate"
_SHARED_RATE_KEYS = ("latest", "today")
_RATE_PAIRS = ("USDCNY", "HKDCNY")


def goal_context(ctx: ReportingContext, currency: str) -> Optional[ReportingContext]:
    """The context a goal in ``currency`` is evaluated in (G4).

    ``ctx`` when the goal's currency is the served one; else a context for it on the same
    connection, the same day and the same today rate (the memoised today-rate rows are shared, so
    a request uses one rate however many contexts it builds). None when the goal is in USD and no
    stored USDCNY row exists: its goal-bound figures are then unknown (``missing_rate``).
    """
    code = str(currency or "CNY").strip().upper() or "CNY"
    if code == ctx.currency:
        return ctx
    gctx = build_context(ctx.db, CurrencyChoice(code, "query"), usd_ready=True, today=ctx.today)
    if gctx.currency != code:
        return None
    for kind in _SHARED_RATE_KEYS:
        for pair in _RATE_PAIRS:
            if (kind, pair) in ctx._memo:
                gctx._memo[(kind, pair)] = ctx._memo[(kind, pair)]
    return gctx


def liquid_net_worth(db, *, ctx=None) -> RValue:
    """Liquid net worth (the goal principal) in ``ctx``'s currency (G4.1); CNY without ``ctx``.

    The asset set of ``north_star_glide._default_net_worth`` (the Performance filter: property,
    insurance and pension excluded), the latest non-shadow row per asset. In the CNY view the sum of
    ``market_value`` exactly as before; in USD each USD row at ``market_value_native`` and the rest
    at its CNY value → USD at today's rate. A USD row without a native amount → None with
    ``missing_native``; no today rate → ``missing_rate``. No asset → 0.0.
    """
    from src.api.routes.performance import LATEST_SNAPSHOT_CTE, fetch_included_asset_ids

    ctx = ensure_context(db, ctx)
    include_ids = fetch_included_asset_ids(db, start_date=None)
    if not include_ids:
        return RValue(0.0)
    placeholders = ", ".join("?" for _ in include_ids)
    row = db.execute(
        f"""
        {LATEST_SNAPSHOT_CTE}
        SELECT SUM(h.market_value){r_sums_sql(ctx)}
        FROM holdings h
        JOIN latest_per_asset lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
        WHERE h.is_shadow = FALSE
          AND h.asset_id IN ({placeholders})
        """,
        list(include_ids),
    ).fetchone()
    total = float(row[0]) if row and row[0] is not None else 0.0
    return value_in_r(ctx, total, row[1:] if row else ())


def to_view(ctx: ReportingContext, amount, currency: str) -> RValue:
    """A goal-bound amount in G → R at today's rate (G4: ``amounts_rate_basis 'today'``).

    Identity (the same object) when G = R; unknown amount stays unknown with ``missing_native``.
    """
    if amount is None:
        return RValue(None, "missing_native")
    converted = ctx.to_r(amount, currency)
    return RValue(converted.amount, converted.reason)


def _round2(value) -> Optional[float]:
    return None if value is None else round(value, 2)


def stated(currency: str) -> dict:
    """The keys a goal-bound block states (G4, G7): evaluated in G, amounts in R at today's rate."""
    return {"target_currency": currency, "evaluation_currency": currency,
            "amounts_rate_basis": "today", "return_currency": currency}


def shown(ctx: ReportingContext, amount, currency: str):
    """A goal-bound G amount as served in R (G4): the amount itself (the same object) when G = R,
    so the CNY view is unchanged; else → R at today's rate, rounded to the cent; None when unknown."""
    if amount is None:
        return None
    if str(currency).upper() == ctx.currency:
        return amount
    return _round2(ctx.to_r(amount, currency).amount)


def to_goal(inputs: "GoalInputs", amount):
    """A request amount in R (G8) → G at today's rate; the amount itself when G = R; None unknown."""
    if amount is None or inputs.gctx is None:
        return None
    if inputs.gctx is inputs.ctx:
        return amount
    return inputs.gctx.to_r(amount, inputs.ctx.currency).amount


def unavailable_basis(reason: str) -> dict:
    """``forecast_basis``'s keys when the goal's currency has no rate: no figure, the reason kept."""
    return dict(expected_return=None, volatility=None, return_basis="unavailable", window_start=None,
                window_end=None, month_count=0, return_unknown_reason=reason)


@dataclass
class GoalInputs:
    """The North Star goal's inputs, all in its currency G (G4)."""
    currency: str                       # G
    ctx: ReportingContext               # the request's (R)
    gctx: Optional[ReportingContext]    # G's; None when G = USD has no stored rate
    current_nw: Optional[float]         # P0 in G; None when unknown
    current_nw_reason: Optional[str]
    basis: dict                         # forecast_basis in G terms (``unavailable`` passes through)
    run_rate: Optional[float]           # the contribution run-rate in G
    run_rate_status: str


def goal_inputs(db, ctx: ReportingContext, goal: dict, *, current_nw=None) -> GoalInputs:
    """P0, the forecast basis and the run-rate of ``goal`` in its currency G (G4, G4.1, G5.4).

    Through ``north_star_glide``'s own functions (the same figures as before in a CNY goal's CNY
    view). An explicit ``current_nw`` is in G. No rate for a USD goal → every input unknown,
    ``missing_rate``; a USD-terms return unknown → the basis says ``unavailable`` with its reason.
    """
    from src.financial_analysis.projection_defaults import forecast_basis
    from src.services import north_star_glide as nsg

    code = str(goal.get("target_currency") or "CNY").strip().upper() or "CNY"
    gctx = goal_context(ctx, code)
    if gctx is None:
        return GoalInputs(code, ctx, None, current_nw, None if current_nw is not None else MISSING_RATE,
                          unavailable_basis(MISSING_RATE), None, MISSING_RATE)
    reason = None
    if current_nw is None:  # one read: the value and, when unknown, its reason
        p0 = liquid_net_worth(db, ctx=gctx)
        current_nw, reason = p0.value, p0.reason
    basis = forecast_basis(db, ctx=gctx)
    run_rate, status = nsg._contribution_run_rate(db, ctx=gctx)
    return GoalInputs(code, ctx, gctx, current_nw, reason, basis, run_rate, status)


def show_glide(inputs: GoalInputs, result: dict) -> dict:
    """The glide path computed in G (``north_star_glide.glide_path``) as served in R (G7).

    Years, the CAGR grid and every percentage stay as computed; ``current_nw``, ``target``, the
    run-rate and the headline contribution are G → R at today's rate; the scenario contribution is
    the request's own R amount, echoed. ``assumptions`` states the G4 keys.
    """
    ctx, code = inputs.ctx, inputs.currency
    assumptions = result["assumptions"]
    for key in ("current_nw", "target", "current_run_rate_monthly"):
        assumptions[key] = shown(ctx, assumptions[key], code)
    if inputs.current_nw_reason is not None:
        assumptions["current_nw_reason"] = inputs.current_nw_reason
    assumptions.update(stated(code))
    result["run_rate_monthly"] = shown(ctx, result["run_rate_monthly"], code)
    result["headline"]["contribution_monthly"] = shown(ctx, result["headline"]["contribution_monthly"], code)
    return result


def progress(db, ctx: ReportingContext, currency: str, target_amount: float,
             cache: Optional[Dict[str, Any]] = None) -> Tuple[Optional[float], Optional[str]]:
    """``progress_pct = 100 × P0_G ÷ target_amount`` (G3), independent of R; not clamped.

    ``cache`` holds one P0 per goal currency for a list request. Unknown P0 → (None, reason).
    """
    cache = {} if cache is None else cache
    code = str(currency or "CNY").upper()
    if code not in cache:
        gctx = goal_context(ctx, code)
        cache[code] = RValue(None, MISSING_RATE) if gctx is None else liquid_net_worth(db, ctx=gctx)
    p0 = cache[code]
    if p0.reason is not None:
        return None, p0.reason
    if not target_amount or target_amount <= 0:
        return None, "invalid_target"
    return round(100.0 * p0.value / float(target_amount), 2), None


def goal_item(db, ctx: ReportingContext, goal, cache: Dict[str, Any]) -> dict:
    """The G2 keys a ``/analytics/goals`` item gains: currency, target in R, progress."""
    target = to_view(ctx, float(goal.target_amount), goal.target_currency)
    pct, reason = progress(db, ctx, goal.target_currency, float(goal.target_amount), cache)
    return {
        "target_currency": goal.target_currency,
        "target_in_view": _round2(target.value),
        "target_in_view_reason": target.reason,
        "progress_pct": pct,
        "progress_reason": reason,
    }


def live_block(db, ctx: ReportingContext, cache: Optional[Dict[str, Any]] = None) -> dict:
    """The portfolio-level ``live`` block in R (G2): liquid net worth and the run-rate.

    Same keys as the CNY view; ``current_amount_reason`` only when ``current_amount`` is unknown.
    ``cache`` (``progress``'s) receives the R principal, so a goal in R reuses it.
    """
    from src.services.north_star_glide import _contribution_run_rate

    current = liquid_net_worth(db, ctx=ctx)
    if cache is not None:
        cache[ctx.currency] = current
    monthly, status = _contribution_run_rate(db, ctx=ctx)
    block = {
        "current_amount": _round2(current.value),
        "monthly_contribution": round(monthly, 2) if monthly is not None else None,
        "run_rate_status": status,
    }
    if current.reason is not None:
        block["current_amount_reason"] = current.reason
    return block


def goal_probability(db, ctx: ReportingContext, goal, *, annual_return=None,
                     annual_volatility=None) -> dict:
    """``GET /analytics/goals/{id}/probability`` evaluated in the goal's currency G (G4).

    P0, the contribution run-rate and the return/volatility basis are all in G (a USD goal uses
    the USD-terms account return); the probability is therefore the same in both views. An input
    unknown in G makes the probability unavailable with that reason (never a CNY fallback).
    Explicit ``annual_return`` / ``annual_volatility`` (decimals) still override the basis.
    """
    from src.financial_analysis.goals import calculate_goal_probability

    inputs = goal_inputs(db, ctx, {"target_currency": goal.target_currency})
    code = inputs.currency
    stated = {"target_currency": code, "evaluation_currency": code}
    if inputs.gctx is None:
        return {"goal_id": goal.id, "probability": None, "status": "unavailable",
                "reason": MISSING_RATE, **stated}

    p0_value, p0_reason = inputs.current_nw, inputs.current_nw_reason
    run_rate_monthly, run_rate_status = inputs.run_rate, inputs.run_rate_status
    basis = inputs.basis
    if annual_return is None:
        annual_return = basis["expected_return"]
    if annual_volatility is None:
        annual_volatility = basis["volatility"]

    if p0_reason is not None or annual_return is None or annual_volatility is None \
            or run_rate_monthly is None:
        unknown_basis = basis.get("return_unknown_reason")
        reason = (
            p0_reason if p0_reason is not None else
            (unknown_basis or "expected return unavailable") if annual_return is None else
            (unknown_basis or "volatility unavailable") if annual_volatility is None else
            run_rate_status
        )
        return {"goal_id": goal.id, "probability": None, "status": "unavailable", "reason": reason,
                **stated}

    prob = calculate_goal_probability(
        current_amount=p0_value,
        target_amount=goal.target_amount,
        years=goal.months_remaining / 12,
        monthly_contribution=run_rate_monthly,
        annual_return=annual_return,
        annual_volatility=annual_volatility,
    )
    return {"goal_id": goal.id, "probability": prob, **basis, **stated}
