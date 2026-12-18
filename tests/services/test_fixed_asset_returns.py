"""The WealthOS XIRR follows the non-rebalanceable toggle (returns-in-usd.md A8, BACKLOG C2).

Synthetic persona only. The account window is the one of ``tests/api/_returns_fixture.py``:
13 month ends, 2025-10-31 to 2026-10-31. The house costs ¥320,000, first recorded 2026-02, worth
¥300,000 at the end, unless a test says otherwise.
"""
from __future__ import annotations

from datetime import date

import pytest

from src.database.connector import DatabaseConnector
from src.financial_analysis.twr import load_investment_return_inputs
from src.financial_analysis.xirr import calculate_xirr
from src.services.fixed_asset_returns import ACCOUNTS, COST_UNKNOWN, WITH_FIXED, wealth_return
from src.services.investment_returns import build_investment_returns
from src.services.money.reporting import CurrencyChoice, build_context
from tests.api import _money_fixture as fx
from tests.api import _returns_fixture as rf

HOUSE, POLICY = "Property_HOUSE_B", "INS_PolicyA"
COST, FIRST = 320_000.0, date(2026, 2, 1)
TODAY = date(2026, 11, 20)


def _row(db, asset, day, value, cost, source="Financial_Summary_Excel", shadow=False):
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, market_price_unit, "
        "market_value, market_value_native, currency, account, source_system, is_shadow) "
        "VALUES (?, ?, ?, 1, ?, ?, ?, ?, 'CNY', 'T', ?, ?)",
        [day, asset, asset, cost, value, value, value, source, shadow])


def _register(db, asset, asset_class):
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
               [asset, asset, asset_class])


def _house(db, first=FIRST, cost=COST):
    _register(db, HOUSE, "Property")
    _row(db, HOUSE, first, 310_000.0, cost, shadow=True)
    _row(db, HOUSE, date(2026, 10, 1), 300_000.0, cost)


@pytest.fixture
def make(tmp_path, monkeypatch):
    opened = []

    def build(*extra):
        def seed(db, *, with_rates):
            rf.seed_returns(db, with_rates=with_rates)
            db.execute("UPDATE holdings SET quantity = 0, market_value = 0, market_value_native = 0 "
                       "WHERE asset_id LIKE 'Property%' OR asset_id LIKE 'INS%'")  # the persona's own
            for step in extra:
                step(db)

        path = rf.build_db(tmp_path, seed=seed)
        rf.isolate(monkeypatch, path)
        db = DatabaseConnector(str(path))
        opened.append(db)
        return db

    yield build
    for db in opened:
        db.close()


def _run(db, include, currency="CNY"):
    ctx = build_context(db, CurrencyChoice(currency, "query"), usd_ready=True, today=TODAY)
    accounts = build_investment_returns(db, ctx=ctx)
    return accounts, wealth_return(db, ctx, accounts, include_fixed=include)


def _by_hand(snapshots, flows):
    first, last = snapshots[0], snapshots[-1]
    vector = [(first["date"], -first["value"])] + [(f["date"], -f["amount"]) for f in flows]
    return round(calculate_xirr(sorted(vector + [(last["date"], last["value"])])) * 100, 2)


def test_toggle_off_is_the_account_figure(make):
    accounts, got = _run(make(_house), include=False)
    assert got.xirr_pct == accounts["mwr_xirr"] is not None
    assert (got.scope, got.reason) == (ACCOUNTS, None)


def test_toggle_on_adds_the_house_at_its_entered_cost(make):
    db = make(_house)
    accounts, got = _run(db, include=True)
    inputs = load_investment_return_inputs(db, require_monthly_values=False)
    snaps = [dict(s) for s in inputs["snapshots"]]
    snaps[-1]["value"] += 300_000.0
    flows = [*inputs["cashflows"], {"date": date(2026, 2, 28), "amount": COST}]
    assert got.xirr_pct == _by_hand(snaps, flows)
    assert got.scope == WITH_FIXED and got.xirr_pct < accounts["mwr_xirr"]
    assert accounts == _run(db, include=False)[0]           # the shared account result is untouched


def test_house_in_usd_uses_each_days_rate(make):
    db = make(_house)
    _accounts, got = _run(db, include=True, currency="USD")
    end, bought = rf.month_end(rf.LABELS[-1]), date(2026, 2, 28)
    snaps = [{"date": rf.month_end(label),
              "value": rf.FUND_CNY[k] / fx.path_rate(rf.month_end(label)) + rf.BROKER_USD[k] + rf.RSU_USD[k]}
             for k, label in enumerate(rf.LABELS)]
    snaps[-1]["value"] += 300_000.0 / fx.path_rate(end)
    flows = [{"date": day, "amount": amount / fx.path_rate(day) if code == "CNY" else amount}
             for _id, day, _source, code, amount in rf.FLOWS]
    flows.append({"date": bought, "amount": COST / fx.path_rate(bought)})
    assert got.xirr_pct == _by_hand(snaps, flows)


def test_house_held_before_the_window_opens_with_its_value(make):
    db = make(lambda d: _house(d, first=date(2025, 3, 1)))
    _accounts, got = _run(db, include=True)
    inputs = load_investment_return_inputs(db, require_monthly_values=False)
    snaps = [dict(s) for s in inputs["snapshots"]]
    snaps[0]["value"] += 310_000.0
    snaps[-1]["value"] += 300_000.0
    assert got.xirr_pct == _by_hand(snaps, inputs["cashflows"])


def test_without_a_house_on_equals_off(make):
    accounts, got = _run(make(), include=True)
    assert (got.xirr_pct, got.scope) == (accounts["mwr_xirr"], ACCOUNTS)


def test_insurance_adds_no_gain_or_loss(make):
    def policy(db):
        _register(db, POLICY, "Insurance")
        _row(db, POLICY, date(2026, 10, 1), 20_000.0, 20_000.0, source="Insurance_Excel")

    accounts, got = _run(make(policy), include=True)
    assert (got.xirr_pct, got.scope) == (accounts["mwr_xirr"], ACCOUNTS)


def test_house_without_a_cost_is_unknown_never_a_guess(make):
    _accounts, got = _run(make(lambda d: _house(d, cost=None)), include=True)
    assert (got.xirr_pct, got.scope, got.reason) == (None, WITH_FIXED, COST_UNKNOWN)
