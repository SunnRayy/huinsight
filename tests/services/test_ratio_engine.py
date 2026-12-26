"""The pure ratio engine (ratio-management.md A4, A5, F3): input checks, band verdicts, exact amounts.

Invented figures only: Metal Basket 7 % / 6-8 % / 4-11 %, Alt Sleeve 3 % / 2-4 % / 1-6.5 %.
"""
from __future__ import annotations

import math
from decimal import Decimal as D

import pytest

from src.services import ratio_engine as engine
from src.services.ratio_engine import RatioGroup, RatioValidationError, evaluate_band, validate_denominator, validate_group

MILLION = D("1000000")
ALT = RatioGroup("alt_sleeve", "Alt Sleeve", target_pct=D("3.00"), buy_below_pct=D("2.00"), sell_above_pct=D("4.00"),
                 exception_low_pct=D("1.00"), exception_high_pct=D("6.50"), match_classes=("Crypto",))
METAL = RatioGroup("metal_basket", "Metal Basket", target_pct=D("7.00"), buy_below_pct=D("6.00"),
                   sell_above_pct=D("8.00"), exception_low_pct=D("4.00"), exception_high_pct=D("11.00"),
                   match_classes=("Gold",))
BODY = {"name": "Metal Basket", "name_cn": "贵金属篮子", "target_pct": 7, "buy_below_pct": 6, "sell_above_pct": 8,
        "exception_low_pct": 4, "exception_high_pct": 11, "rounding_step": 100, "match_classes": ["Gold"]}


def code_of(call, *args):
    with pytest.raises(RatioValidationError) as caught:
        call(*args)
    return caught.value.code


def group_code(**changes):
    return code_of(validate_group, "metal_basket", {**BODY, **changes})


# ── Status at the exact boundaries ───────────────────────────────────────────

@pytest.mark.parametrize("pct,status,direction,review", [
    ("0.99", "exception_low", "buy", True),
    ("1.00", "buy", "buy", False),
    ("1.99", "buy", "buy", False),
    ("2.00", "hold", "none", False),
    ("4.00", "hold", "none", False),
    ("4.01", "reduce", "reduce", False),
    ("6.50", "reduce", "reduce", False),
    ("6.51", "exception_high", "reduce", True),
])
def test_status_at_each_line(pct, status, direction, review):
    result = evaluate_band(ALT, D(pct) / 100 * MILLION, MILLION, D(1))
    assert (result.current_pct, result.status) == (D(pct), status)
    assert (result.action_direction, result.requires_exception_review) == (direction, review)
    assert result.drift_from_target_pct == D(pct) - D("3.00")


def test_an_unknown_share_has_no_verdict_and_no_amount():
    unknown = engine.UNKNOWN_BAND
    assert (unknown.status, unknown.action_direction, unknown.current_pct, unknown.action_amount) == ("unknown", "none", None, None)


def test_without_exception_lines_the_band_still_decides():
    plain = RatioGroup("plain", "Plain", target_pct=D(3), buy_below_pct=D(2), sell_above_pct=D(4))
    assert engine.band_status(D("0.00"), plain) == "buy"
    assert engine.band_status(D("99.99"), plain) == "reduce"


@pytest.mark.parametrize("value,shown,status", [
    ("59949.99", "5.99", "buy"),        # 5.994999 %
    ("59950.00", "6.00", "hold"),       # 5.995 % is shown as 6.00 %, and 6.00 % holds
    ("80049.99", "8.00", "hold"),
    ("80050.00", "8.01", "reduce"),
])
def test_the_percentage_shown_is_the_one_that_decides(value, shown, status):
    result = evaluate_band(METAL, D(value), MILLION, D(1))
    assert (result.current_pct, result.status) == (D(shown), status)
    assert (result.raw_action_amount is None) == (status == "hold")


def test_half_up_not_half_even():
    assert engine.share_of(D("0.00125"), D("1")) == D("0.13")       # binary floats round 0.125 to 0.12


def test_a_share_of_nothing_is_refused_not_zero():
    for denominator in (D(0), D(-5)):
        with pytest.raises(ValueError):
            engine.share_of(D(1), denominator)


# ── Amounts ──────────────────────────────────────────────────────────────────

def test_the_amount_reaches_the_near_line_and_is_rounded_down():
    low = evaluate_band(ALT, D("16450"), MILLION, D(1))               # a gap that is not a whole number of steps
    assert (low.current_pct, low.status, low.action_target_pct) == (D("1.65"), "buy", D("2.00"))
    assert (low.raw_action_amount, low.action_amount) == (D("3550.00"), D("3500.00"))
    high = evaluate_band(METAL, D("95555.55"), MILLION, D(1))
    assert (high.status, high.action_direction, high.action_target_pct) == ("reduce", "reduce", D("8.00"))
    assert (high.raw_action_amount, high.action_amount) == (D("15555.55"), D("15500.00"))


def test_exceptions_carry_the_same_gap_as_a_reference():
    low = evaluate_band(METAL, D("30000"), MILLION, D(1))
    assert (low.status, low.action_target_pct, low.action_amount) == ("exception_low", D("6.00"), D("30000"))
    high = evaluate_band(METAL, D("120000"), MILLION, D(1))
    assert (high.status, high.action_target_pct, high.action_amount) == ("exception_high", D("8.00"), D("40000"))


def test_the_step_applies_in_the_display_currency():
    usd = evaluate_band(ALT, D("16450"), MILLION, D("7.00"))
    assert (usd.current_pct, usd.status) == (D("1.65"), "buy")
    assert (usd.raw_action_amount, usd.action_amount) == (D("507.14"), D("500.00"))


def test_an_unknown_rate_leaves_the_verdict_and_hides_the_amount():
    result = evaluate_band(ALT, D("16450"), MILLION, None)
    assert (result.status, result.action_direction, result.action_reason) == ("buy", "buy", None)
    assert result.raw_action_amount is None and result.action_amount is None


@pytest.mark.parametrize("value,raw,amount,direction,reason", [
    ("19900.01", "99.99", "0", "none", "below_rounding_step"),
    ("19900.00", "100.00", "100.00", "buy", None),
])
def test_below_one_step_nothing_is_to_be_done(value, raw, amount, direction, reason):
    result = evaluate_band(ALT, D(value), MILLION, D(1))
    assert (result.status, result.current_pct) == ("buy", D("1.99"))         # the status stays
    assert (result.raw_action_amount, result.action_amount) == (D(raw), D(amount))
    assert (result.action_direction, result.action_reason) == (direction, reason)
    assert result.action_target_pct == D("2.00")


@pytest.mark.parametrize("amount,step", [("0.70", "0.10"), ("0.30", "0.10"), ("4.35", "0.01"), ("1.15", "0.05")])
def test_whole_steps_are_exact_where_floats_lose_one(amount, step):
    assert engine.floor_to_step(D(amount), D(step)) == D(amount)
    assert math.floor(float(amount) / float(step)) * D(step) < D(amount)     # what a float would have answered


# ── The denominator ──────────────────────────────────────────────────────────

def test_only_the_fields_of_the_mode_are_kept():
    everything = {"fixed_amount": 100000, "fixed_currency": "CNY", "linked_asset_ids": ["DEMO_A"], "notes": " buffer "}
    unset = validate_denominator({**everything, "mode": "unset"})
    assert (unset.fixed_amount, unset.fixed_currency, unset.linked_asset_ids, unset.notes) == (None, None, (), "buffer")
    fixed = validate_denominator({**everything, "mode": "fixed_amount"})
    assert (fixed.fixed_amount, fixed.fixed_currency, fixed.linked_asset_ids) == (D("100000.00"), "CNY", ())
    linked = validate_denominator({**everything, "mode": "linked_assets",
                                   "linked_asset_ids": [" DEMO_B ", "DEMO_A", "DEMO_B", ""]})
    assert (linked.fixed_amount, linked.linked_asset_ids) == (None, ("DEMO_B", "DEMO_A"))


@pytest.mark.parametrize("mode", [None, "", "fixed", "UNSET", 1, ["unset"], {}])
def test_an_unknown_mode(mode):
    assert code_of(validate_denominator, {"mode": mode}) == "denominator_mode_invalid"


@pytest.mark.parametrize("amount", [None, 0, -1, 0.001, 0.0049, float("nan"), float("inf"), float("-inf"), "100",
                                    True, [1], 1e16, 10 ** 400, D("NaN")])
def test_an_amount_that_is_none(amount):
    raw = {"mode": "fixed_amount", "fixed_amount": amount, "fixed_currency": "CNY"}
    assert code_of(validate_denominator, raw) == "denominator_amount_invalid"


def test_an_amount_is_rounded_before_it_is_checked():
    raw = {"mode": "fixed_amount", "fixed_amount": 0.005, "fixed_currency": "USD"}
    assert validate_denominator(raw).fixed_amount == D("0.01")


@pytest.mark.parametrize("currency", [None, "", "HKD", "usd", 1, ["CNY"]])
def test_a_currency_other_than_cny_and_usd(currency):
    raw = {"mode": "fixed_amount", "fixed_amount": 1, "fixed_currency": currency}
    assert code_of(validate_denominator, raw) == "denominator_currency_invalid"


@pytest.mark.parametrize("ids", [None, [], [" "], "DEMO_A", [1], {"DEMO_A": 1}])
def test_no_linked_asset(ids):
    assert code_of(validate_denominator, {"mode": "linked_assets", "linked_asset_ids": ids}) == "denominator_assets_empty"


def test_notes_have_a_limit():
    assert validate_denominator({"mode": "unset", "notes": "x" * 500}).notes == "x" * 500
    for notes in ("x" * 501, 5):
        assert code_of(validate_denominator, {"mode": "unset", "notes": notes}) == "notes_too_long"
        assert group_code(notes=notes) == "notes_too_long"
    assert validate_group("g", {**BODY, "funding_source_note": "x" * 200}).funding_source_note == "x" * 200
    assert group_code(funding_source_note="x" * 201) == "notes_too_long"


# ── A group ──────────────────────────────────────────────────────────────────

def test_a_valid_group():
    group = validate_group("metal_basket", {**BODY, "match_asset_ids": ["DEMO_METAL_01", " DEMO_METAL_01 "]})
    assert (group.name, group.name_cn, group.match_asset_ids, group.match_classes) == (
        "Metal Basket", "贵金属篮子", ("DEMO_METAL_01",), ("Gold",))
    assert (group.target_pct, group.rounding_step) == (D("7.00"), D("100.00"))
    bare = validate_group("m", {k: BODY[k] for k in ("name", "target_pct", "buy_below_pct", "sell_above_pct", "match_classes")})
    assert (bare.name_cn, bare.exception_low_pct, bare.exception_high_pct, bare.rounding_step) == (None, None, None, D("100.00"))


@pytest.mark.parametrize("key", ["a", "0", "metal_basket", "group_1a2b3c4d", "a-b", "a" * 40])
def test_good_keys(key):
    assert engine.validate_group_key(key) == key


@pytest.mark.parametrize("key", [None, "", "A", "Metal", "_a", "-a", "a b", "a.b", "a/b", "金", "a" * 41, "a\n", 1])
def test_bad_keys(key):
    assert code_of(validate_group, key, BODY) == "ratio_group_key_invalid"


def test_names():
    assert validate_group("g", {**BODY, "name": "  " + "x" * 60 + " "}).name == "x" * 60
    for name in (None, "", "   ", "x" * 61, 5):
        assert group_code(name=name) == "ratio_group_name_invalid"
    assert group_code(name_cn="篮" * 61) == "ratio_group_name_invalid"
    assert validate_group("g", {**BODY, "name_cn": " "}).name_cn is None


@pytest.mark.parametrize("changes", [
    {"match_classes": None}, {"match_classes": []}, {"match_classes": [" "]}, {"match_classes": "Gold"},
    {"match_classes": [1]}, {"match_asset_ids": [None]}, {"match_asset_ids": 5},
])
def test_nothing_to_match(changes):
    assert group_code(**changes) == "ratio_group_match_empty"


@pytest.mark.parametrize("changes", [
    {"target_pct": None}, {"buy_below_pct": None}, {"sell_above_pct": None}, {"target_pct": "7"}, {"target_pct": True},
    {"target_pct": float("nan")}, {"sell_above_pct": float("inf")}, {"exception_low_pct": float("nan")},
    {"buy_below_pct": 0, "exception_low_pct": None}, {"buy_below_pct": -1, "exception_low_pct": None},
    {"buy_below_pct": 7.01}, {"sell_above_pct": 6.99}, {"sell_above_pct": 100.01, "exception_high_pct": None},
    {"buy_below_pct": 7, "sell_above_pct": 7},
    {"buy_below_pct": 4.996, "target_pct": 5, "sell_above_pct": 5.004},      # all three are 5.00 once rounded
    {"exception_low_pct": 0}, {"exception_low_pct": 6.01}, {"exception_low_pct": 0.004},
    {"exception_high_pct": 7.99}, {"exception_high_pct": 100.01},
])
def test_bands_out_of_order(changes):
    assert group_code(**changes) == "ratio_group_bands_invalid"


def test_bands_may_touch():
    group = validate_group("g", {**BODY, "buy_below_pct": 7, "exception_low_pct": 7, "exception_high_pct": 8})
    assert (group.buy_below_pct, group.exception_low_pct, group.exception_high_pct) == (D(7), D(7), D(8))
    assert validate_group("g", {**BODY, "sell_above_pct": 100, "exception_high_pct": 100}).sell_above_pct == D(100)
    assert validate_group("g", {**BODY, "buy_below_pct": 5.995}).buy_below_pct == D("6.00")


@pytest.mark.parametrize("step", [0, -100, 0.001, 0.0049, float("nan"), float("inf"), "100", True, 1e10])
def test_a_step_that_is_none(step):
    assert group_code(rounding_step=step) == "ratio_group_rounding_invalid"


def test_the_smallest_step():
    assert validate_group("g", {**BODY, "rounding_step": 0.01}).rounding_step == D("0.01")


def test_twenty_groups_at_most():
    engine.check_group_limit(19)
    assert code_of(engine.check_group_limit, 20) == "ratio_group_limit_reached"
