"""B54: a reinvested dividend is income (not a trade); a policy with an unchanged value is not a source change.
Synthetic figures."""
from datetime import date

import pytest

from src.services import attribution_balance as bal
from src.services.attribution_close import ROLL_IN
from src.services.attribution_fx import asset_effects


class _Rates:
    def get(self, currency, day):
        return 1.0


def _row(qty, value):
    return {"quantity": qty, "market_value": value, "native": value, "fx_rate": 1.0, "currency": "CNY",
            "market_price_unit": value / qty if qty else None}


def _reinvest(qty, price, amount=0.0):
    return {"type": "dividend_reinvest", "quantity": qty, "price_unit": price, "amount_net": amount,
            "currency": "CNY", "date": date(2026, 3, 16), "source_system": "CN_Fund_Excel"}


def _effects(events, start=_row(1000, 1200.0), end=_row(1100, 1210.0)):
    eff = asset_effects(start, end, events, _Rates(), source_transition=False, rate_day=date(2026, 3, 31))
    rest = end["market_value"] - start["market_value"] - eff["price"] - eff["fx"] - eff["trade"] - eff["income"]
    return eff, rest


@pytest.mark.parametrize("amount", [0.0, 110.0])
def test_a_reinvested_dividend_is_income_whether_or_not_an_amount_was_stored(amount):
    # 1,000 units at 1.20 fall to 1.10 on the ex-date; the 100 new units at 1.10 are the dividend.
    eff, rest = _effects([_reinvest(100, 1.10, amount)])
    assert eff["trade"] == 0.0
    assert eff["income"] == pytest.approx(110.0)
    assert eff["price"] == pytest.approx(-100.0)       # 1,000 × (1.10 − 1.20); the new units are not revalued away
    assert rest == pytest.approx(0.0)


def test_without_a_price_the_recorded_amount_is_the_income():
    eff, _ = _effects([dict(_reinvest(100, None, 110.0))])
    assert eff["income"] == pytest.approx(110.0) and eff["trade"] == 0.0


def test_the_roll_forward_counts_reinvested_units():
    assert "dividend_reinvest" in ROLL_IN


def _policy(value, legacy):
    return {"quantity": 1.0, "market_value": value, "is_legacy": legacy}


@pytest.mark.parametrize("start, end, detected, expected", [
    (_policy(18000.0, True), _policy(18000.0, False), True, False),    # same value across a source change
    (_policy(18000.0, True), _policy(19000.0, False), True, True),     # a changed value keeps its guard
    (_policy(0.0, True), _policy(0.0, False), True, False),
    (None, _policy(18000.0, False), False, False),
])
def test_a_policy_is_guarded_only_when_its_value_changed(start, end, detected, expected):
    assert bal.guarded_transition(bal.POLICY, start, end, detected) is expected


def test_other_kinds_keep_their_rule():
    legacy, reader = {"is_legacy": True, "market_value": 5.0}, {"is_legacy": False, "market_value": 5.0}
    assert bal.guarded_transition(bal.BOND, legacy, reader, False) is True        # history floor on one side
    assert bal.guarded_transition(bal.BROKER_CASH, reader, reader, True) is False
    assert bal.guarded_transition(None, legacy, reader, True) is True
    assert bal.guarded_transition(bal.MONEY_FUND, reader, reader, False) is False
