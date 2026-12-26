"""The ratio management status (ratio-management.md A2, F3) on temp databases with invented figures.

The settings and the group list are in ``test_ratio_settings.py``.
"""
from __future__ import annotations

import json
from datetime import date

import pytest

from src.database.connector import DatabaseConnector
from src.services import compass_allocation
from src.services import ratio_management as service
from tests.services import _ratio_fixture as rf
from tests.services._ratio_fixture import ALT, FIXED, METAL, add, configure, status

DECIDED = ("status", "status_reason", "current_pct", "current_pct_reason", "drift_from_target_pct", "action_target_pct",
           "requires_exception_review")


@pytest.fixture
def make(tmp_path):
    """``make(seed=, with_rates=)`` opens a writable temp database, closed at the end."""
    opened = []

    def build(**kwargs):
        db = DatabaseConnector(str(rf.build_db(tmp_path / str(len(opened)), **kwargs)))
        opened.append(db)
        return db

    yield build
    for db in opened:
        db.close()


@pytest.fixture
def db(make):
    return make()


def linked(*ids):
    return {"mode": "linked_assets", "linked_asset_ids": list(ids)}


def group_of(body, key="metal_basket"):
    return next(g for g in body["groups"] if g["group_key"] == key)


# ── The whole answer ─────────────────────────────────────────────────────────

def test_the_example_of_the_spec(db):
    configure(db, FIXED, [METAL, ALT])
    body = status(db)
    assert {k: body[k] for k in ("reporting_currency", "fx_rate", "fx_as_of", "as_of_date", "oldest_snapshot_date",
                                 "excludes_pending_trades", "overlap_warnings")} == {
        "reporting_currency": "CNY", "fx_rate": 7.0, "fx_as_of": "2026-12-22", "as_of_date": "2026-12-22",
        "oldest_snapshot_date": "2026-12-18", "excludes_pending_trades": True, "overlap_warnings": []}
    assert body["currency_meta"]["fx_basis"] == "stored"
    assert body["denominator"] == {
        "mode": "fixed_amount", "basis": "net_of_emergency_fund",
        "investable_net_worth": 1100000.0, "investable_net_worth_reason": None,
        "total_net_worth": 1350000.0, "total_net_worth_reason": None,
        "emergency_fund_status": "configured", "emergency_fund_amount": 100000.0, "emergency_fund_reason": None,
        "emergency_fund_fixed_amount": 100000.0, "emergency_fund_fixed_currency": "CNY",
        "emergency_fund_linked_asset_ids": [], "emergency_fund_unmatched_asset_ids": [],
        "emergency_fund_notes": "Reserve buffer",
        "effective_denominator": 1000000.0, "effective_denominator_reason": None}
    metal, alt = body["groups"]
    assert metal == {
        "group_key": "metal_basket", "name": "Metal Basket", "name_cn": "贵金属篮子", "target_pct": 7.0,
        "buy_below_pct": 6.0, "sell_above_pct": 8.0, "exception_low_pct": 4.0, "exception_high_pct": 11.0,
        "rounding_step": 100.0, "funding_source_note": "Cash reserve account", "notes": None,
        "match_asset_ids": [], "match_classes": ["Gold"],
        "matched_assets": [{"asset_id": "DEMO_METAL_01", "asset_name": "Sample Metal Trust", "asset_class": "Gold",
                            "snapshot_date": "2026-12-22", "market_value": 68500.0, "market_value_reason": None,
                            "share_pct": 6.85}],
        "oldest_snapshot_date": "2026-12-22", "excluded_emergency_fund_asset_ids": [],
        "excluded_non_rebalanceable_asset_ids": [], "invalid_match_references": [],
        "group_value": 68500.0, "group_value_reason": None, "current_pct": 6.85, "current_pct_reason": None,
        "drift_from_target_pct": -0.15, "status": "hold", "status_reason": None, "action_direction": "none",
        "action_reason": None, "action_target_pct": None, "raw_action_amount": None, "action_amount": None,
        "requires_exception_review": False}
    assert [a["share_pct"] for a in alt["matched_assets"]] == [0.95, 0.70]      # 0.695 is shown as 0.70
    assert {k: alt[k] for k in ("group_value", "current_pct", "drift_from_target_pct", "status", "action_direction",
                                "action_target_pct", "raw_action_amount", "action_amount")} == {
        "group_value": 16450.0, "current_pct": 1.65, "drift_from_target_pct": -1.35, "status": "buy",
        "action_direction": "buy", "action_target_pct": 2.0, "raw_action_amount": 3550.0, "action_amount": 3500.0}


def test_dollars_change_the_amounts_and_no_verdict(db):
    configure(db, FIXED, [METAL, ALT, {**ALT, "group_key": "us", "name": "US", "match_asset_ids": ["DEMO_US_FUND"]}])
    cny, usd = status(db), status(db, "USD")
    assert (usd["reporting_currency"], usd["fx_rate"]) == ("USD", 7.0)
    for c, u in zip(cny["groups"], usd["groups"]):
        assert {k: u[k] for k in DECIDED} == {k: c[k] for k in DECIDED}, u["group_key"]
        assert [a["share_pct"] for a in u["matched_assets"]] == [a["share_pct"] for a in c["matched_assets"]]
    # native first: 100,000 dollars and 390,000 yuan at 7.00, not 1,100,000 ÷ 7.00 = 157,142.86
    assert usd["denominator"]["investable_net_worth"] == 155714.29
    assert usd["denominator"]["emergency_fund_amount"] == 14285.71
    assert usd["denominator"]["effective_denominator"] == 141428.57
    assert usd["denominator"]["emergency_fund_fixed_amount"] == 100000.0        # as typed, in its own currency
    alt, us = group_of(usd, "alt_sleeve"), group_of(usd, "us")
    assert (alt["group_value"], alt["raw_action_amount"], alt["action_amount"]) == (2350.0, 507.14, 500.0)
    assert (us["group_value"], us["current_pct"], us["status"]) == (100000.0, 71.0, "exception_high")
    assert (us["raw_action_amount"], us["action_amount"]) == (95714.29, 95700.0)     # (710,000 − 40,000) ÷ 7.00


def test_a_gap_may_be_below_one_step_in_dollars_only(db):
    add(db, "DEMO_ALT_C", "Crypto", 10300)                        # 19,800 of 1,010,300: 406 below 2 %
    configure(db, FIXED, [{**ALT, "match_asset_ids": ["DEMO_ALT_A", "DEMO_ALT_C"]}])
    cny, usd = status(db)["groups"][0], status(db, "USD")["groups"][0]
    assert (cny["status"], cny["action_direction"], cny["action_amount"], cny["action_reason"]) == ("buy", "buy", 400.0, None)
    assert (usd["status"], usd["action_direction"], usd["action_amount"], usd["action_reason"]) == (
        "buy", "none", 0.0, "below_rounding_step")
    assert usd["raw_action_amount"] == 58.0 and usd["action_target_pct"] == 2.0


def test_without_a_context_the_answer_is_cny_with_an_envelope(db):
    body = service.get_ratio_management_status(db)
    assert (body["reporting_currency"], body["fx_rate"]) == ("CNY", 7.0)
    assert body["currency_meta"]["requested_from"] == "default"


def test_every_answer_is_plain_json(db):
    created = service.create_ratio_group(db, METAL)
    answers = [created, service.update_ratio_group(db, "metal_basket", METAL), status(db), status(db, "USD"),
               service.update_denominator_settings(db, linked("DEMO_BOND")), service.get_ratio_settings(db),
               service.delete_ratio_group(db, "metal_basket")]
    for answer in answers:
        assert json.loads(json.dumps(answer, allow_nan=False)) == answer


# ── One set of holdings for Compass and the denominator ──────────────────────

def _more(db, *, with_rates=True):
    """The awkward rows: cents, an asset outside the registry, a sold one, a class outside the taxonomy."""
    rf.seed(db, with_rates=with_rates)
    add(db, "DEMO_US_TWO", "US Equity", 3333.37, usd=471.13)
    add(db, "DEMO_UNREGISTERED", None, 1234.56, registered=False)
    add(db, "DEMO_ODD", "Collectibles", 777.77)
    add(db, "DEMO_SOLD", "US Equity", 0, usd=0, day=date(2024, 1, 5))
    add(db, "Ins_DEMO", "Insurance Products", 4321.09)
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
               "VALUES ('DEMO_FLAGGED', 'DEMO_FLAGGED', 'Curios', FALSE)")
    add(db, "DEMO_FLAGGED", None, 999.99, registered=False)


@pytest.mark.parametrize("currency", ["CNY", "USD"])
@pytest.mark.parametrize("everything", [False, True])
def test_compass_and_the_denominator_add_up_to_the_same_total(make, monkeypatch, currency, everything):
    db = make(seed=_more)
    monkeypatch.setattr(compass_allocation, "round2", lambda value: value)      # the exact class totals
    rows = compass_allocation.build_compass_allocation(db, everything, ctx=rf.context(db, currency))
    compass = sum(row["current_value"] for row in rows if row["is_top_level"])
    ours = status(db, currency)["denominator"]
    name = "total_net_worth" if everything else "investable_net_worth"
    assert ours[name] == round(compass, 2) and ours[f"{name}_reason"] is None
    assert ours["investable_net_worth"] < ours["total_net_worth"]


def test_a_sold_asset_does_not_date_the_page_or_fill_the_lists(make):
    db = make(seed=_more)
    configure(db, None, [{**METAL, "match_classes": ["US Equity"]}])
    body = status(db)
    assert body["oldest_snapshot_date"] == "2026-12-18"
    assert [a["asset_id"] for a in body["groups"][0]["matched_assets"]] == ["DEMO_US_FUND", "DEMO_US_TWO"]
    assert "DEMO_SOLD" not in {a["asset_id"] for a in service.get_ratio_settings(db)["candidate_assets"]}


# ── The denominator ──────────────────────────────────────────────────────────

def test_not_set_is_a_status_never_a_zero(db):
    configure(db, None, [METAL])
    body = status(db)
    d = body["denominator"]
    assert (d["mode"], d["basis"], d["emergency_fund_status"]) == ("unset", "gross_investable_ef_unset", "not_set")
    assert d["emergency_fund_amount"] is None and d["emergency_fund_reason"] == "not_set"
    assert (d["effective_denominator"], d["effective_denominator_reason"]) == (1100000.0, None)
    assert group_of(body)["current_pct"] == 6.23                 # 68,500 of 1,100,000


def test_a_fixed_amount_in_dollars(db):
    configure(db, {**FIXED, "fixed_amount": 10000, "fixed_currency": "USD"}, [METAL])
    cny, usd = status(db), status(db, "USD")
    assert (cny["denominator"]["emergency_fund_amount"], cny["denominator"]["effective_denominator"]) == (70000.0, 1030000.0)
    assert (usd["denominator"]["emergency_fund_amount"], usd["denominator"]["effective_denominator"]) == (10000.0, 145714.29)
    assert cny["denominator"]["emergency_fund_fixed_currency"] == "USD"
    assert group_of(cny)["current_pct"] == group_of(usd)["current_pct"] == 6.65


def test_a_dollar_amount_without_a_stored_rate_is_unknown_not_the_fallback_rate(make):
    db = make(with_rates=False)
    configure(db, {**FIXED, "fixed_currency": "USD"}, [METAL])
    body = status(db)
    d = body["denominator"]
    assert (d["emergency_fund_status"], d["emergency_fund_reason"], d["basis"]) == ("unknown", "missing_rate", "unavailable")
    assert d["emergency_fund_amount"] is None and d["effective_denominator"] is None
    assert d["effective_denominator_reason"] == "missing_rate"
    assert body["currency_meta"]["fx_basis"] == "config_fallback" and d["investable_net_worth"] == 1100000.0
    g = group_of(body)
    assert (g["status"], g["status_reason"], g["current_pct"], g["current_pct_reason"]) == (
        "unknown", "missing_rate", None, "missing_rate")
    assert (g["group_value"], g["action_direction"], g["action_amount"]) == (68500.0, "none", None)
    assert g["matched_assets"][0]["share_pct"] is None
    configure(db, FIXED)                                         # yuan need no rate
    assert status(db)["denominator"]["effective_denominator"] == 1000000.0


@pytest.mark.parametrize("amount,reason", [(1099999.99, None), (1100000, "emergency_fund_exceeds_portfolio"),
                                           (5000000, "emergency_fund_exceeds_portfolio")])
def test_an_emergency_fund_as_large_as_the_portfolio(db, amount, reason):
    configure(db, {**FIXED, "fixed_amount": amount}, [METAL])
    body = status(db)
    d = body["denominator"]
    assert d["effective_denominator_reason"] == reason and d["emergency_fund_amount"] == amount
    assert (d["effective_denominator"], d["basis"]) == ((0.01, "net_of_emergency_fund") if reason is None else (None, "unavailable"))
    assert (group_of(body)["status"] == "unknown") == (reason is not None)
    assert group_of(body)["status_reason"] == reason


def test_linked_assets_leave_the_denominator_and_the_groups(db):
    configure(db, linked("DEMO_BOND", "DEMO_METAL_01"), [METAL, {**ALT, "match_asset_ids": ["DEMO_BOND", "DEMO_ALT_A"]}])
    body = status(db)
    d = body["denominator"]
    assert (d["emergency_fund_status"], d["emergency_fund_reason"], d["basis"]) == ("configured", None, "net_of_emergency_fund")
    assert (d["emergency_fund_amount"], d["effective_denominator"]) == (373550.0, 726450.0)
    assert d["emergency_fund_linked_asset_ids"] == ["DEMO_BOND", "DEMO_METAL_01"]
    assert d["emergency_fund_fixed_amount"] is None and d["emergency_fund_fixed_currency"] is None
    metal, alt = body["groups"]
    assert (metal["excluded_emergency_fund_asset_ids"], metal["matched_assets"]) == (["DEMO_METAL_01"], [])
    assert (metal["group_value"], metal["current_pct"], metal["status"]) == (0.0, 0.0, "exception_low")
    assert [a["asset_id"] for a in alt["matched_assets"]] == ["DEMO_ALT_A"]
    assert (alt["excluded_emergency_fund_asset_ids"], alt["current_pct"]) == (["DEMO_BOND"], 1.31)


def test_some_linked_assets_are_gone(db):
    add(db, "DEMO_EMPTY", "Cash Deposit", 0)
    configure(db, linked("DEMO_BOND", "DEMO_GONE", "DEMO_EMPTY", "Property_DEMO"))
    for currency, amount in (("CNY", 305050.0), ("USD", 43578.57)):
        d = status(db, currency)["denominator"]
        assert (d["emergency_fund_status"], d["emergency_fund_reason"]) == ("partial", "partial_unmatched_assets")
        assert d["emergency_fund_unmatched_asset_ids"] == ["DEMO_GONE", "DEMO_EMPTY", "Property_DEMO"]
        assert d["emergency_fund_amount"] == amount and d["basis"] == "net_of_emergency_fund"


@pytest.mark.parametrize("ids", [("DEMO_GONE",), ("DEMO_EMPTY",), ("DEMO_DEBT",), ("Property_DEMO", "DEMO_GONE")])
def test_nothing_linked_is_left(db, ids):
    add(db, "DEMO_EMPTY", "Cash Deposit", 0)
    add(db, "DEMO_DEBT", "Cash Checking", -500)
    configure(db, linked(*ids), [METAL])
    body = status(db)
    d = body["denominator"]
    assert (d["emergency_fund_status"], d["emergency_fund_amount"], d["emergency_fund_reason"]) == (
        "unknown", None, "no_matching_assets")
    assert (d["effective_denominator"], d["basis"], d["effective_denominator_reason"]) == (None, "unavailable", "no_matching_assets")
    assert (group_of(body)["status"], group_of(body)["status_reason"]) == ("unknown", "no_matching_assets")


@pytest.mark.parametrize("value", [None, 0, -100])
def test_no_investable_money(make, monkeypatch, value):
    """Zero is a real zero; the shares are unknown, not 0 % (``holdings_value.share_pct`` would answer 0)."""
    import src.services.money.holdings_value as holdings_value

    monkeypatch.setattr(holdings_value, "share_pct", lambda *_a: pytest.fail("share_pct was called"))
    db = make(seed=rf.seed_nothing)
    if value is not None:
        add(db, "DEMO_BOND", "CN Bonds", value)
    add(db, "Property_DEMO", "Property", 250000)
    configure(db, None, [METAL])
    body = status(db)
    d = body["denominator"]
    assert (d["investable_net_worth"], d["total_net_worth"]) == (float(value or 0), 250000.0 + (value or 0))
    assert (d["effective_denominator"], d["effective_denominator_reason"], d["basis"]) == (
        None, "investable_net_worth_zero", "unavailable")
    assert (group_of(body)["status"], group_of(body)["status_reason"]) == ("unknown", "investable_net_worth_zero")
    if value != -100:
        assert body["as_of_date"] is None and body["oldest_snapshot_date"] is None


def test_a_missing_native_amount_hides_dollars_and_keeps_the_verdict(db):
    configure(db, linked("DEMO_US_FUND"), [METAL, {**ALT, "match_asset_ids": ["DEMO_US_FUND", "DEMO_ALT_A"]}])
    before = status(db)
    db.execute("UPDATE holdings SET market_value_native = NULL WHERE asset_id = 'DEMO_US_FUND'")
    cny, usd = status(db), status(db, "USD")
    assert cny == before
    d = usd["denominator"]
    for name in ("investable_net_worth", "total_net_worth", "emergency_fund_amount", "effective_denominator"):
        assert d[name] is None, name
    assert {d[f"{n}_reason"] for n in ("investable_net_worth", "total_net_worth", "effective_denominator")} == {"missing_native"}
    assert (d["emergency_fund_status"], d["emergency_fund_reason"], d["basis"]) == (
        "configured", "missing_native", "net_of_emergency_fund")
    for c, u in zip(cny["groups"], usd["groups"]):
        assert {k: u[k] for k in DECIDED} == {k: c[k] for k in DECIDED}
    configure(db, {"mode": "unset"})
    group = status(db, "USD")["groups"][1]
    assert (group["group_value"], group["group_value_reason"], group["status"]) == (None, "missing_native", "exception_high")
    assert group["matched_assets"][0]["market_value"] is None and group["matched_assets"][0]["share_pct"] == 64.55


def test_a_holding_without_a_value_is_unknown_not_zero(db):
    configure(db, FIXED, [METAL, ALT])
    db.execute("UPDATE holdings SET market_value = NULL WHERE asset_id = 'DEMO_ALT_A'")
    for currency in ("CNY", "USD"):
        body = status(db, currency)
        assert body["denominator"]["investable_net_worth"] is None
        assert body["denominator"]["effective_denominator_reason"] == "missing_value"
        assert {(g["status"], g["status_reason"], g["action_amount"]) for g in body["groups"]} == {("unknown", "missing_value", None)}
        assert group_of(body, "alt_sleeve")["group_value"] is None and group_of(body)["group_value"] is not None


# ── Groups ───────────────────────────────────────────────────────────────────

def test_asset_ids_and_classes_are_a_union_and_an_asset_counts_once(db):
    configure(db, FIXED, [{**METAL, "match_asset_ids": ["DEMO_METAL_01", "DEMO_ALT_A"], "match_classes": ["Gold", "Commodity"]}])
    group = status(db)["groups"][0]
    assert [a["asset_id"] for a in group["matched_assets"]] == ["DEMO_METAL_01", "DEMO_ALT_A"]
    assert (group["group_value"], group["current_pct"], group["status"]) == (78000.0, 7.8, "hold")


def test_a_parent_class_matches_the_classes_below_it(db):
    configure(db, FIXED, [{**METAL, "match_classes": ["Alternative"]}])
    assert [a["asset_id"] for a in status(db)["groups"][0]["matched_assets"]] == ["DEMO_ALT_A", "DEMO_ALT_B"]


def test_an_asset_without_a_class_is_only_matched_by_its_id(make):
    db = make(seed=_more)
    db.execute("INSERT INTO taxonomy_classes (id, name, is_rebalanceable) VALUES (901, 'Other', TRUE), (902, 'Unclassified', TRUE)")
    configure(db, None, [{**METAL, "match_classes": ["Other", "Unclassified"]}, {**ALT, "match_asset_ids": ["DEMO_UNREGISTERED"]}])
    by_class, by_id = status(db)["groups"]
    assert (by_class["matched_assets"], by_class["invalid_match_references"]) == ([], [])
    assert [(a["asset_id"], a["asset_name"], a["asset_class"]) for a in by_id["matched_assets"]] == [
        ("DEMO_UNREGISTERED", "DEMO_UNREGISTERED", None)]
    assert by_id["invalid_match_references"] == []               # held, so a valid reference


def test_assets_outside_the_rebalanceable_scope_are_named_not_counted(db):
    add(db, "Ins_DEMO", "Insurance Products", 5000)
    configure(db, FIXED, [{**METAL, "match_asset_ids": ["Property_DEMO"], "match_classes": ["Gold", "Insurance"]}])
    group = status(db)["groups"][0]
    assert group["excluded_non_rebalanceable_asset_ids"] == ["Ins_DEMO", "Property_DEMO"]
    assert (group["group_value"], [a["asset_id"] for a in group["matched_assets"]]) == (68500.0, ["DEMO_METAL_01"])


def test_references_that_do_not_exist(db):
    configure(db, FIXED, [
        {**METAL, "match_asset_ids": ["DEMO_TYPO"], "match_classes": ["Gold", "No Such Class"]},
        {**ALT, "match_asset_ids": ["DEMO_TYPO"], "match_classes": ["No Such Class"]},
    ])
    some, none = status(db)["groups"]
    assert (some["invalid_match_references"], some["status"], some["current_pct"]) == (["DEMO_TYPO", "No Such Class"], "hold", 6.85)
    assert (none["status"], none["status_reason"]) == ("unknown", "invalid_match_references")
    assert (none["group_value"], none["group_value_reason"]) == (None, "invalid_match_references")
    assert (none["current_pct"], none["current_pct_reason"]) == (None, "invalid_match_references")


def test_a_class_outside_the_taxonomy_is_invalid_and_matches_nothing(make):
    db = make(seed=_more)
    configure(db, None, [{**METAL, "match_classes": ["Collectibles"]}])       # DEMO_ODD is registered with it
    group = status(db)["groups"][0]
    assert (group["invalid_match_references"], group["matched_assets"], group["status"]) == (["Collectibles"], [], "unknown")


def test_a_valid_reference_with_nothing_held_is_zero_percent(db):
    configure(db, FIXED, [{**METAL, "match_classes": ["Energy"]}])
    group = status(db)["groups"][0]
    assert (group["group_value"], group["current_pct"], group["status"]) == (0.0, 0.0, "exception_low")
    assert (group["raw_action_amount"], group["action_amount"], group["requires_exception_review"]) == (60000.0, 60000.0, True)
    assert group["oldest_snapshot_date"] is None and group["invalid_match_references"] == []


def test_an_asset_in_two_groups_is_reported(db):
    configure(db, FIXED, [METAL, {**ALT, "match_asset_ids": ["DEMO_METAL_01", "DEMO_ALT_A"]}])
    assert status(db)["overlap_warnings"] == [{"asset_id": "DEMO_METAL_01", "group_keys": ["metal_basket", "alt_sleeve"]}]
    configure(db, linked("DEMO_METAL_01"))                       # in no group any more
    assert status(db)["overlap_warnings"] == []
