"""The currency-effect arithmetic (ADR-030 §3; docs/api-specs/fx-effect.md Section C 1, 2, 4, 5).

Pure functions, synthetic numbers.
"""
from __future__ import annotations

import random

import pytest

from src.services.fx_effect.methods import (
    BALANCE_ONLY, MISSING_NATIVE, MISSING_RATE, NOT_CONFIGURED, Calc, add_calcs, estimate, exact,
    subtract, total_of,
)
from src.services.fx_effect.periods import (
    PeriodError, month_ends_between, months_before, resolve_period, validate_months,
)
from datetime import date


def test_worked_example_exact():
    """$10,000 bought at 7.30, price unchanged, now 6.60 → price 0, currency −7,000 (§C 1)."""
    calc = exact(0.0, None, 10_000.0, 6.60, [(10_000.0, 7.30)])
    assert (calc.currency_effect, calc.price_effect, calc.total_change) == (-7000.0, 0.0, -7000.0)
    assert calc.method == "exact" and calc.reason is None
    assert calc.value_end == 66_000.0 and calc.net_flows_native == 10_000.0


def test_nothing_held_is_zero_without_rates():
    calc = exact(0.0, None, 0.0, None, [])
    assert (calc.currency_effect, calc.price_effect, calc.total_change) == (0.0, 0.0, 0.0)


def test_identity_price_plus_currency_is_the_change_net_of_flows():
    """price + currency = total exactly, and total = V1·r1 − V0·r0 − Σ F·r_i to the cent."""
    rng = random.Random(30)
    for _ in range(500):
        v0, v1 = rng.uniform(0, 1e6), rng.uniform(0, 1e6)
        r0, r1 = rng.uniform(6, 8), rng.uniform(6, 8)
        flows = [(rng.uniform(-5e4, 5e4), rng.uniform(6, 8)) for _ in range(rng.randint(0, 6))]
        calc = exact(v0, r0, v1, r1, flows)
        assert calc.total_change == round(calc.currency_effect + calc.price_effect, 2)
        change = v1 * r1 - v0 * r0 - sum(f * r for f, r in flows)
        assert calc.total_change == pytest.approx(change, abs=0.011)


def test_estimate_example():
    """Balance 1,000 → 1,200, rate 7.0 → 6.9: 1,000·(−0.1) + 200·(−0.1)/2 = −110 (§C 4)."""
    calc = estimate([(1000.0, 7.0), (1200.0, 6.9)])
    assert calc.currency_effect == -110.0
    assert calc.method == "estimate" and calc.reason is None and calc.known


def test_estimate_reports_the_currency_effect_only():
    """A9.16: balances cannot separate a price move from money paid in, so no price split."""
    for points in ([(1000.0, 7.0), (1200.0, 6.9)], [], [(1000.0, 7.0), (None, 6.9)],
                   [(1000.0, None), (1000.0, 6.9)]):
        calc = estimate(points)
        assert calc.price_effect is None and calc.total_change is None, points
        assert calc.price_reason == BALANCE_ONLY
        assert calc.as_effect()["price_reason"] == BALANCE_ONLY


def test_estimate_balance_closed_needs_no_end_rate():
    """Balance gone by the end: the last segment holds nothing, so its rate is not needed."""
    calc = estimate([(1000.0, 7.0), (0.0, 6.9), (0.0, None)])
    assert calc.currency_effect == pytest.approx(1000 * -0.1 + (-1000) * -0.1 / 2)


def test_estimate_skips_rates_where_no_balance_is_held():
    calc = estimate([(0.0, None), (0.0, None), (0.0, 7.0), (500.0, 7.0), (500.0, 7.1)])
    assert calc.currency_effect == 50.0


def test_unknown_inputs_give_reasons_not_numbers():
    assert exact(0.0, None, 100.0, 6.6, [(100.0, None)]).reason == MISSING_RATE
    assert exact(50.0, None, 100.0, 6.6, []).reason == MISSING_RATE
    assert exact(None, 7.0, 100.0, 6.6, []).reason == MISSING_NATIVE
    assert exact(0.0, None, 100.0, 6.6, [(None, 7.0)]).reason == MISSING_NATIVE
    unknown = exact(0.0, None, 100.0, None, [(100.0, 7.0)])
    assert unknown.reason == MISSING_RATE and unknown.currency_effect is None
    assert estimate([(1000.0, 7.0), (None, 6.9)]).reason == MISSING_NATIVE
    assert estimate([(1000.0, None), (1000.0, 6.9)]).reason == MISSING_RATE


def test_remainder_makes_rows_add_up_to_the_group():
    group = exact(0.0, None, 12_000.0, 6.6, [(10_000.0, 7.3), (2_000.0, 7.1)])
    asset = exact(0.0, None, 9_000.0, 6.6, [(9_000.0, 7.2)])
    rest = subtract(group, [asset])
    assert asset.currency_effect + rest.currency_effect == pytest.approx(group.currency_effect, abs=1e-9)
    assert asset.price_effect + rest.price_effect == pytest.approx(group.price_effect, abs=1e-9)
    assert rest.total_change == round(rest.currency_effect + rest.price_effect, 2)
    assert rest.native_end == 3_000.0
    assert subtract(group, [exact(None, None, 1.0, 6.6, [])]).reason == MISSING_NATIVE


def test_total_of_known_groups_is_flagged_incomplete():
    known = exact(0.0, None, 100.0, 6.6, [(100.0, 7.0)])
    missing = exact(0.0, None, 100.0, 6.6, [(100.0, None)])
    total = total_of([known, missing], ["us_brokers", "rsu"])
    assert total["complete"] is False and total["missing"] == ["rsu"]
    assert total["currency_effect"] == known.currency_effect
    assert total_of([], [])["reason"] == NOT_CONFIGURED
    assert total_of([missing], ["rsu"])["currency_effect"] is None


def test_total_price_effect_covers_the_exact_groups_only():
    """A9.16: currency = Σ all groups; price and total change = Σ exact groups (price_scope)."""
    brokers = exact(0.0, None, 12_000.0, 6.6, [(10_000.0, 7.3), (2_000.0, 7.1)])
    rsu = exact(0.0, None, 1_000.0, 6.6, [(900.0, 7.0)])
    deposits = estimate([(1000.0, 7.0), (1200.0, 6.9)])
    total = total_of([brokers, rsu, deposits], ["us_brokers", "rsu", "usd_deposits"])
    assert total["currency_effect"] == round(
        brokers.currency_effect + rsu.currency_effect + deposits.currency_effect, 2)
    assert total["price_effect"] == round(brokers.price_effect + rsu.price_effect, 2)
    exact_currency = round(brokers.currency_effect + rsu.currency_effect, 2)
    assert total["total_change"] == round(exact_currency + total["price_effect"], 2)
    assert total["price_scope"] == ["us_brokers", "rsu"] and total["price_reason"] is None
    assert total["complete"] is True and total["method"] == "mixed"


def test_total_price_is_unknown_when_an_exact_group_is_or_none_exists():
    known = exact(0.0, None, 100.0, 6.6, [(100.0, 7.0)])
    missing = exact(0.0, None, 100.0, 6.6, [(100.0, None)])
    deposits = estimate([(1000.0, 7.0), (1200.0, 6.9)])
    total = total_of([known, missing, deposits], ["us_brokers", "rsu", "usd_deposits"])
    assert total["currency_effect"] == round(known.currency_effect + deposits.currency_effect, 2)
    assert (total["price_effect"], total["total_change"]) == (None, None)
    assert total["price_reason"] == MISSING_RATE and total["price_scope"] == ["us_brokers", "rsu"]
    only_estimates = total_of([deposits], ["usd_deposits"])
    assert only_estimates["currency_effect"] == -110.0
    assert only_estimates["price_effect"] is None and only_estimates["price_reason"] == BALANCE_ONLY
    assert only_estimates["price_scope"] == []
    # explicit flags win over the calc's method (a snapshot-less exact group is still in scope)
    flagged = total_of([Calc(reason=MISSING_RATE)], ["us_brokers"], [True])
    assert flagged["price_scope"] == ["us_brokers"] and flagged["price_reason"] == MISSING_RATE


def test_add_calcs_is_unknown_when_a_member_is():
    a = exact(0.0, None, 100.0, 6.6, [(100.0, 7.0)])
    assert add_calcs([a, a]).currency_effect == round(2 * a.currency_effect, 2)
    assert add_calcs([a, Calc(reason=MISSING_RATE)]).reason == MISSING_RATE


def test_add_calcs_of_estimates_keeps_balance_only():
    e = estimate([(1000.0, 7.0), (1200.0, 6.9)])
    summed = add_calcs([e, e])
    assert summed.currency_effect == -220.0 and summed.known
    assert summed.price_effect is None and summed.price_reason == BALANCE_ONLY
    assert add_calcs([e, Calc(reason=MISSING_RATE)]).price_reason == BALANCE_ONLY


def test_periods():
    today = date(2026, 11, 17)
    assert resolve_period("this_month", None, None, today).t0 == date(2026, 10, 31)
    assert resolve_period("ytd", None, None, today).t0 == date(2025, 12, 31)
    assert resolve_period("1y", None, None, today).t0 == date(2025, 10, 31)
    assert resolve_period(None, None, None, today).kind == "all"
    custom = resolve_period(None, "2025-12-31", "2026-10-31", today)
    assert (custom.kind, custom.t0, custom.t1) == ("custom", date(2025, 12, 31), date(2026, 10, 31))
    assert months_before(date(2026, 1, 31), 2) == date(2025, 11, 30)
    assert month_ends_between(date(2026, 8, 31), date(2026, 11, 17)) == [
        date(2026, 9, 30), date(2026, 10, 31)]


@pytest.mark.parametrize("args", [
    ("ytd", "2025-12-31", None), (None, "2025-12-30", None), (None, "2025-12-31", "2026-10-30"),
    (None, "2026-10-31", "2026-10-31"), (None, "2026-10-31", "2025-12-31"), (None, None, "2026-10-31"),
    ("weekly", None, None), (None, "not-a-date", None), (None, "2026-10-31", "2026-12-31"),
])
def test_period_refusals(args):
    with pytest.raises(PeriodError):
        resolve_period(*args, date(2026, 11, 17))


def test_series_months_bounds():
    assert validate_months(None) == 12 and validate_months(1) == 1 and validate_months(60) == 60
    for bad in (0, 61, -1):
        with pytest.raises(PeriodError):
            validate_months(bad)
