"""Which assets the cash-flow form offers and the currency it starts with (light-web-ledger.md §2.1, §5)."""
from __future__ import annotations

import pytest

from src.services.light_ledger.manual_flows import is_eligible
from src.services.light_ledger.manual_flows_view import manual_flows_payload
from src.services.money.exposure import parse_exposure
from tests.services.light_ledger import _fixture as f
from tests.services.light_ledger._fixture import BOND, DEPOSIT, PENSION, WEALTH


@pytest.fixture(autouse=True)
def _dollar_bond(monkeypatch):
    """The exposure file says the bond is a dollar product; its balance is stored in CNY, as the reader does."""
    config = parse_exposure({"accounts": {"bank_usd": {"currency": "USD", "assets": [
        {"asset_id": BOND, "cny_column": "bond_cny", "native_column": "bond_usd"}]}}})
    monkeypatch.setattr("src.services.money.exposure.load_exposure", lambda *a, **k: config)


def _offered(db):
    return {a["asset_id"]: a["currency"] for a in manual_flows_payload(db, f.context(db))["eligible_assets"]}


def test_a_dollar_product_stored_in_cny_is_offered_in_dollars(db):
    f.balances(db, BOND, [("2026-05", 71_000)])
    f.balances(db, WEALTH, [("2026-05", 50_000)])
    assert db.execute("SELECT DISTINCT currency FROM holdings").fetchall() == [("CNY",)]
    assert _offered(db) == {BOND: "USD", WEALTH: "CNY"}
    assert manual_flows_payload(db, f.context(db), BOND)["assets"][0]["currency"] == "USD"


def test_a_balance_in_its_own_currency_says_so(db):
    f.balances(db, WEALTH, [("2026-05", 9_000)], currency="HKD")
    assert _offered(db) == {WEALTH: "HKD"}


@pytest.mark.parametrize("balance_currency", [None, "EUR"])
def test_a_currency_that_is_not_known_or_not_accepted_is_left_to_the_owner(db, balance_currency):
    if balance_currency:
        f.balances(db, WEALTH, [("2026-05", 9_000)], currency=balance_currency)
    assert manual_flows_payload(db, f.context(db), WEALTH)["assets"][0]["currency"] is None


def test_only_bank_products_are_offered(db):
    for asset_id in ("CASH_DEMO", "Property_DEMO", "INS_DEMO", "US_STK_DEMO"):
        f.register(db, asset_id, "Cash")
        f.balances(db, asset_id, [("2026-05", 1_000)])
    db.execute("INSERT INTO transactions (transaction_date, asset_id, transaction_type, quantity, amount_net, currency, "
               "source_system) VALUES ('2026-05-04', 'US_STK_DEMO', 'buy', 1, 1000, 'USD', 'Schwab_CSV')")
    f.balances(db, DEPOSIT, [("2026-05", 1_000)])
    assert _offered(db) == {DEPOSIT: "CNY"}


def test_a_product_with_a_flow_or_a_logged_cost_is_offered_without_a_balance(db):
    f.flow(db, WEALTH, "2026-04-30", "opening", 2_000)
    f.logged_cost(db, PENSION, None, realized=100)
    offered = _offered(db)
    assert offered == {WEALTH: None, PENSION: None} and all(is_eligible(db, a) for a in offered)


def test_nothing_to_offer_is_an_empty_list(db):
    assert manual_flows_payload(db, f.context(db))["eligible_assets"] == []
