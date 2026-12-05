"""Shared fixed-boundary investment-account return result assembly.

In the reporting currency R (returns-in-usd.md A1.3): the CNY view calls the CNY wrappers as
before (the identity); another view loads the same qualified windows, converts them point by
point (``returns_in_r.inputs_in_r``, one ``ctx`` for every window) and runs the same maths.
"""
from datetime import date

from src.financial_analysis.twr import (
    CNY_KEYS, calculate_portfolio_twr, investment_twr_unavailable_reason, load_investment_return_inputs,
    twr_from_inputs,
)
from src.financial_analysis.xirr import calculate_investment_account_xirr, xirr_from_inputs
from src.services.money.reporting import ensure_context
from src.services.returns_in_r import inputs_in_r

_NEUTRAL = {cny: neutral for neutral, cny in CNY_KEYS.items()}


def _window(db, ctx, kind, start_date=None):
    """``(result with neutral keys | None, InputsInR | None)``; the second is set only when the
    qualified window is unknown in R (``missing_rate`` / ``missing_native``)."""
    if ctx.currency == "CNY":
        wrapper = calculate_portfolio_twr if kind == "twr" else calculate_investment_account_xirr
        result = wrapper(db, start_date=start_date)
        return (None if result is None else {_NEUTRAL.get(k, k): v for k, v in result.items()}), None
    inputs = load_investment_return_inputs(db, start_date, require_monthly_values=kind == "twr")
    if inputs is None:
        return None, None
    converted = inputs_in_r(db, inputs, ctx)
    if converted.inputs is None:
        return None, converted
    return (twr_from_inputs if kind == "twr" else xirr_from_inputs)(converted.inputs), None


def build_investment_returns(db, period: str = "all_time", *, ctx=None) -> dict:
    """Assemble existing account calculations in the API's percentage units, in R."""
    ctx = ensure_context(db, ctx)
    # Both metrics share the investment boundary; XIRR needs only endpoint values.
    twr_source, twr_unknown = _window(db, ctx, "twr")
    mwr_source, mwr_unknown = _window(db, ctx, "xirr")
    # A window unknown in R keeps the qualified dates, states and fingerprint of the CNY view.
    unknown = twr_unknown or mwr_unknown
    source = twr_source or mwr_source or (unknown.meta if unknown else None)
    qualified_end = date.fromisoformat(source['as_of']) if source else None
    window_start = None
    if qualified_end and period in ("last_12m", "last_36m"):
        years = 1 if period == "last_12m" else 3
        # March 1 selects the preceding February month-end in leap-year windows.
        try:
            window_start = qualified_end.replace(year=qualified_end.year - years).isoformat()
        except ValueError:
            window_start = date(qualified_end.year - years, 3, 1).isoformat()
    twr_result, twr_unknown = (_window(db, ctx, "twr", window_start)
                               if window_start else (twr_source, twr_unknown))
    twr = twr_result["cumulative"] if twr_result else None
    twr_annualized = twr_result["annualized"] if twr_result else None
    mwr_result, mwr_unknown = (_window(db, ctx, "xirr", window_start)
                               if window_start else (mwr_source, mwr_unknown))
    mwr = mwr_result['annualized'] if mwr_result else None

    today = date.today()
    twr_ytd_result = _window(
        db, ctx, "twr", date(today.year, 1, 1).isoformat(),
    )[0] if qualified_end and qualified_end.year == today.year else None
    twr_ytd = twr_ytd_result["cumulative"] if twr_ytd_result else None
    if qualified_end:
        try:
            one_year_start = qualified_end.replace(year=qualified_end.year - 1).isoformat()
        except ValueError:
            one_year_start = date(qualified_end.year - 1, 3, 1).isoformat()
        twr_1y_result = _window(db, ctx, "twr", one_year_start)[0]
    else:
        twr_1y_result = None
    twr_1y = twr_1y_result["cumulative"] if twr_1y_result else None

    account_series = []
    investment_bridge = None
    if twr_result:
        investment_bridge = {
            'period_start': twr_result['period_start'],
            'period_end': twr_result['as_of'],
            'opening_value': twr_result['start_value'],
            'net_external_flow': twr_result['net_external_flow'],
            'investment_gain': twr_result['investment_gain'],
            'closing_value': twr_result['end_value'],
        }

        inputs = inputs_in_r(db, load_investment_return_inputs(
            db, twr_result['period_start'], twr_result['as_of']), ctx).inputs
        if inputs:
            invested = inputs['snapshots'][0]['value']
            flows = iter(inputs['cashflows'])
            flow = next(flows, None)
            for point in inputs['snapshots']:
                while flow is not None and flow['date'] <= point['date']:
                    invested += flow['amount']
                    flow = next(flows, None)
                account_series.append(dict(date=point['date'].isoformat(),
                                           value=point['value'], invested=invested))

    result = {
        "account_series": account_series,
        "history_changed_since_review": bool(source and source.get("history_changed_since_review")),
        "scope": "investment_accounts",
        "currency": ctx.currency,
        "period": period,
        "input_fingerprint": source.get('input_fingerprint') if source else None,
        "mwr_method": mwr_result.get('method', 'dated_external_flow_xirr') if mwr_result else None,
        "mwr_unavailable_reason": (None if mwr is not None else mwr_unknown.reason if mwr_unknown else
            mwr_result['solver_status'] if mwr_result else 'coverage_or_endpoint_unavailable'),
        "twr_cumulative": round(twr * 100, 2) if twr is not None else None,
        "twr_annualized": twr_annualized * 100 if twr_annualized is not None else None,
        "twr_ytd": round(twr_ytd * 100, 2) if twr_ytd is not None else None,
        "twr_1y": round(twr_1y * 100, 2) if twr_1y is not None else None,
        "twr_quality": "estimated" if twr_result else "unavailable",
        "twr_review_state": twr_result['review_state'] if twr_result else None,
        "twr_unavailable_reason": (None if twr_result else twr_unknown.reason if twr_unknown
                                   else investment_twr_unavailable_reason(db)),
        "investment_bridge": investment_bridge,
        "twr_scope": "investment_accounts" if twr_result else None,
        "twr_as_of": qualified_end.isoformat() if qualified_end else None,
        "twr_period_start": twr_result['period_start'] if twr_result else None,
        "twr_ytd_start": twr_ytd_result['period_start'] if twr_ytd_result else None,
        "twr_1y_start": twr_1y_result['period_start'] if twr_1y_result else None,
        "twr_method": twr_result['method'] if twr_result else None,
        "mwr_xirr": round(mwr * 100, 2) if mwr is not None else None,
        "mwr_quality": "estimated" if mwr is not None else "unavailable",
        "mwr_scope": mwr_result['scope'] if mwr_result else None,
        "mwr_period_start": mwr_result['period_start'] if mwr_result else None,
        "mwr_as_of": mwr_result['as_of'] if mwr_result else None,
        "mwr_review_state": mwr_result['review_state'] if mwr_result else None,
        "mwr_solver_status": mwr_result['solver_status'] if mwr_result else None,
    }
    if ctx.currency != "CNY":  # A1.4: the earliest date of the window without a rate
        gaps = [u.missing_rate_from for u in (twr_unknown, mwr_unknown) if u and u.missing_rate_from]
        result["missing_rate_from"] = min(gaps).isoformat() if gaps else None
    return result


def format_account_returns(result: dict, *, currency: str = "CNY") -> str:
    """Render safe account facts identically in both AI context paths. In a USD view the first line says
    the returns are "in USD terms" (``build_investment_returns(db, ctx=ctx)``, returns-in-usd.md A1)."""
    unit = "CNY" if currency == "CNY" else f"in {currency} terms"
    lines = [f"Investment-account returns — fixed investment_accounts scope; {unit}.",
             "Includes Schwab, IBKR, TTFund, vested RSU, paper gold and their cash/receivables; excludes household cash, bank investments, pension, insurance and property.",
             "Monthly values and some flow dates are approximate."]
    for label, key, prefix in (("TWR (Cumulative)", "twr_cumulative", "twr"),
                               ("TWR (Annualized)", "twr_annualized", "twr"),
                               ("MWR (XIRR)", "mwr_xirr", "mwr")):
        value = result[key]
        display = (f"{value:.2f}%" if value is not None else
                   f"N/A ({result.get(prefix + '_unavailable_reason') or 'unavailable'})")
        details = ""
        if result.get(prefix + '_period_start') and result.get(prefix + '_as_of'):
            details = (f" (estimated inputs; {result[prefix + '_period_start']} to "
                       f"{result[prefix + '_as_of']}; {result.get(prefix + '_review_state')}; "
                       f"method={result.get(prefix + '_method')})")
        lines.append(f"- {label}: {display}{details}.")
    lines.append(f"- XIRR solver: {result.get('mwr_solver_status') or 'unavailable'}.")
    if result.get('mwr_solver_status') == 'solved_ambiguity_not_ruled_out':
        lines.append("- XIRR warning: finite root scanning cannot rule out ambiguity.")
    return "\n".join(lines)
