"""Fixed-boundary account risk from cash-flow-adjusted monthly estimates.

In the reporting currency R (returns-in-usd.md A4.1) the same maths runs on the account inputs
converted to R (``returns_in_r.inputs_in_r``); no figure is converted from the CNY one. The risk-free
rate is one fixed annual assumption in every view (owner ruling, C9 question 3).
"""
import calendar
import math
import statistics

from src.financial_analysis.metrics import max_drawdown
from src.financial_analysis.twr import calculate_twr_from_snapshots, load_investment_return_inputs
from src.services.investment_returns import build_investment_returns
from src.services.money.reporting import ensure_context
from src.services.returns_in_r import MISSING_RATE, inputs_in_r
from src.services.money.holdings_value import MISSING_NATIVE

_METRICS = ('sharpe_ratio', 'sortino_ratio', 'max_drawdown', 'calmar_ratio',
            'volatility_annual', 'total_return')


def risk_from_inputs(inputs, annual_risk_free_rate=0.03, *, currency='CNY'):
    """Percent units for returns/volatility/drawdown; dimensionless ratios.

    Risk-free rate is an explicit fixed annual decimal assumption, not a dated
    feed. Monthly rate compounds to that annual assumption. Annual statistics
    require twelve consecutive monthly returns; drawdown uses observed months.
    """
    result = {key: None for key in _METRICS}
    result.update(scope='investment_accounts', currency=currency, sampling='monthly',
                  periods_per_year=12, data_points=0, min_annual_return_points=12,
                  quality='unavailable', reason='account_window_unavailable',
                  drawdown_basis='month_end_observed',
                  risk_free={'annual_rate_decimal': annual_risk_free_rate,
                             'source': 'fixed_assumption', 'as_of': None})
    if not math.isfinite(annual_risk_free_rate) or annual_risk_free_rate <= -1:
        raise ValueError('Invalid annual risk-free assumption')
    if not inputs:
        return result
    for key in ('period_start', 'as_of', 'input_fingerprint', 'review_state'):
        result[key] = inputs.get(key)
    points, flows = inputs['snapshots'], inputs['cashflows']
    if any(p['date'].day != calendar.monthrange(p['date'].year, p['date'].month)[1] for p in points):
        result['reason'] = 'monthly_series_incomplete'
        return result
    returns = []
    for start, end in zip(points, points[1:]):
        if end['date'].year * 12 + end['date'].month - (
            start['date'].year * 12 + start['date'].month) != 1:
            result['reason'] = 'monthly_series_incomplete'
            return result
        rate = calculate_twr_from_snapshots([start, end], flows)
        if rate is None or not math.isfinite(rate) or rate <= -1:
            result['reason'] = 'monthly_return_invalid'
            return result
        returns.append(rate)
    if not returns:
        return result
    index = [1.0]
    for rate in returns:
        index.append(index[-1] * (1 + rate))
    dd = max_drawdown(index)
    result.update(total_return=(index[-1] - 1) * 100, max_drawdown=dd * 100,
                  data_points=len(returns), observation_count=len(points),
                  quality='estimated', reason='fewer_than_12_monthly_returns')
    if len(returns) < 12:
        return result
    mean, deviation = statistics.mean(returns), statistics.stdev(returns)
    monthly_rf = (1 + annual_risk_free_rate) ** (1 / 12) - 1
    downside = math.sqrt(sum(min(r - monthly_rf, 0) ** 2 for r in returns) / len(returns))
    days = (points[-1]['date'] - points[0]['date']).days
    result.update(
        volatility_annual=deviation * math.sqrt(12) * 100,
        sharpe_ratio=(mean - monthly_rf) / deviation * math.sqrt(12) if deviation else None,
        sortino_ratio=(mean - monthly_rf) / downside * math.sqrt(12) if downside else None,
        calmar_ratio=(index[-1] ** (365 / days) - 1) / dd if dd and days >= 365 else None,
        reason=None,
    )
    return result


def build_investment_risk(db, period='all_time', account_result=None, *, ctx=None):
    """Anchor risk to the same qualified account window as the Returns bridge, in R.

    ``account_result`` must come from the same ``ctx`` (the fingerprint and window checks compare
    it); unknown R inputs answer the unavailable shape with ``missing_rate`` / ``missing_native``.
    """
    ctx = ensure_context(db, ctx)
    account = (account_result if account_result is not None
               else build_investment_returns(db, period, ctx=ctx))
    bridge = account.get('investment_bridge')
    if not bridge:
        result = risk_from_inputs(None, currency=ctx.currency)
        if account.get('twr_unavailable_reason') in (MISSING_RATE, MISSING_NATIVE):
            result['reason'] = account['twr_unavailable_reason']
        return result
    inputs = load_investment_return_inputs(db, bridge['period_start'], bridge['period_end'])
    if inputs is not None and (inputs['input_fingerprint'] != account.get('input_fingerprint')
                              or inputs['scope'] != account.get('scope')
                              or inputs['period_start'] != bridge['period_start']
                              or inputs['as_of'] != bridge['period_end']):
        return risk_from_inputs(None, currency=ctx.currency)
    converted = inputs_in_r(db, inputs, ctx)
    if inputs is not None and converted.inputs is None:
        result = risk_from_inputs(None, currency=ctx.currency)
        result['reason'] = converted.reason
        return result
    return risk_from_inputs(converted.inputs, currency=ctx.currency)
