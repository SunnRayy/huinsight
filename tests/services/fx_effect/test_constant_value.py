"""Constant-value estimate group: the insurance policy in the USD view (fx-effect.md A10.14).

The owner's ruling 2026-11-22: in the USD view the policy joins as an estimate held at its insurance
reader's latest value, constant over the period: effect ≈ V · Δ(1/USDCNY) over the estimate grid.
Synthetic persona numbers only, in-memory DB, no network. The CNY view must not change.
"""
from __future__ import annotations

from datetime import date, timedelta

from src.services.fx_effect import build_fx_snapshot, compute_fx_effect, compute_series
from src.services.fx_effect.pnl_fields import asset_effects
from src.services.money.exposure import parse_exposure
from src.services.money.fx import RunRate, RunRates
from src.services.money.reporting import CurrencyChoice, build_context
from tests.services.fx_effect._helpers import (
    TODAY, holding, make_cfg, rate, rate_path, snapshot_row,
)

POLICY = "INS_POLICY_A"
VALUE = 50_000.0
PATH_START = date(2026, 6, 1)


def usd(db):
    ctx = build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=TODAY)
    assert ctx.currency == "USD"
    return ctx


def u(day: date) -> float:
    """The pinned USDCNY path: 7.10 on 2026-06-01, −0.002 a day."""
    return round(7.10 - 0.002 * (day - PATH_START).days, 6)


def _rows(body):
    return {r["key"]: r for r in body["rows"]}


def _policy(db, value=VALUE, snap=date(2026, 6, 30), qty=1, asset=POLICY):
    holding(db, snap, asset, "Insurance_Excel", qty=qty, native=value, rate_value=None,
            currency="CNY")


def _pinned(db):
    rate_path(db, PATH_START, TODAY, 7.10, -0.002)
    _policy(db)


def _strip(body):
    return {k: v for k, v in body.items() if k != "computed_at"}


# ── config ──────────────────────────────────────────────────────────────────────

def test_config_parses_the_constant_value_group():
    group = make_cfg("us_brokers", cny=("insurance",)).cny_groups["insurance"]
    assert (group.currency, group.method, group.value_source) == ("CNY", "estimate", "latest_constant")
    assert group.holdings_sources == ("Insurance_Excel",) and group.assets == ()


def test_config_rejects_a_misplaced_or_unknown_value_source():
    bad = parse_exposure({
        "accounts": {"usd_ins": {"currency": "USD", "holdings_sources": ["X"], "value": "latest_constant"}},
        "cny_accounts": {
            "odd": {"holdings_sources": ["Insurance_Excel"], "value": "average"},
            "mixed": {"holdings_sources": ["Insurance_Excel"], "value": "latest_constant",
                      "assets": [{"asset_id": "A", "cny_column": "C"}]},
        }})
    assert bad.groups == {} and bad.cny_groups == {}
    assert sorted(p.group for p in bad.problems if p.code == "invalid_group") == ["mixed", "odd", "usd_ins"]


# ── USD view ────────────────────────────────────────────────────────────────────

def test_usd_total_becomes_complete_with_the_insurance_group(db):
    _pinned(db)
    without = compute_fx_effect(db, period="this_month", group_by="account", today=TODAY,
                                cfg=make_cfg("us_brokers", cny=("cny_balances",)), ctx=usd(db))
    assert without["total"]["complete"] is False and without["total"]["missing"] == ["unassigned"]
    assert "unassigned_exposure" in without["problems"]
    body = compute_fx_effect(db, period="this_month", group_by="account", today=TODAY,
                             cfg=make_cfg("us_brokers", cny=("cny_balances", "insurance")), ctx=usd(db))
    assert body["total"]["complete"] is True and body["total"]["missing"] == []
    assert "unassigned_exposure" not in body["problems"]
    row = _rows(body)["insurance"]
    assert (row["label"], row["label_cn"], row["currency"]) == ("Insurance (CNY)", "保险（人民币）", "CNY")
    assert row["method"] == "estimate" and row["price_reason"] == "constant_value"
    assert row["price_effect"] is None and row["total_change"] is None
    assert "insurance" not in body["total"]["price_scope"]


def test_effect_is_value_times_change_in_cny_to_usd_rate(db):
    """Latest value (dated before the period end) held constant over 2026-08-31 → 2026-10-31."""
    _pinned(db)
    t0, t1 = date(2026, 8, 31), date(2026, 10, 31)
    body = compute_fx_effect(db, from_=t0.isoformat(), to=t1.isoformat(), group_by="asset",
                             today=TODAY, cfg=make_cfg("us_brokers", cny=("insurance",)), ctx=usd(db))
    row = _rows(body)[POLICY]
    assert row["currency_effect"] == round(VALUE * (1 / u(t1) - 1 / u(t0)), 2)
    assert row["currency_effect"] > 0                         # USDCNY falls: a gain for a USD reader
    assert (row["native_start"], row["native_end"], row["net_flows_native"]) == (VALUE, VALUE, 0.0)
    assert row["value_end"] == round(VALUE / u(t1), 2)
    assert body["total"]["currency_effect"] == row["currency_effect"]
    assert body["total"]["complete"] is True


def test_series_by_month_is_value_times_monthly_rate_change(db):
    _pinned(db)
    items = compute_series(db, months=3, today=TODAY, cfg=make_cfg("us_brokers", cny=("insurance",)),
                           ctx=usd(db))["items"]
    ends = [date(2026, 8, 31), date(2026, 9, 30), date(2026, 10, 31), TODAY]
    for item, (d0, d1) in zip(items, zip(ends, ends[1:])):
        assert item["by_group"]["insurance"] == round(VALUE * (1 / u(d1) - 1 / u(d0)), 2), item["month"]


def test_since_last_sync_uses_the_snapshot_rates_without_a_stored_value(db):
    """Snapshots that predate the group (no ``insurance`` key) still give a known effect."""
    _pinned(db)
    for as_of, value in ((date(2026, 11, 3), 7.00), (date(2026, 11, 13), 6.80)):
        snapshot_row(db, {"as_of": as_of.isoformat(), "groups": {}, "assets": {},
                          "rates": {"USDCNY": {"rate": value, "date": as_of.isoformat(), "source": "sync"}}})
    body = compute_fx_effect(db, period="since_last_sync", group_by="account", today=TODAY,
                             cfg=make_cfg("us_brokers", cny=("insurance",)), ctx=usd(db))
    assert _rows(body)["insurance"]["currency_effect"] == round(VALUE * (1 / 6.80 - 1 / 7.00), 2)


def test_build_fx_snapshot_stores_the_latest_value_for_since_last_sync(db):
    """since-last-sync.md A3.1 (guardrail 2): the latest value is stored per asset and group."""
    _pinned(db)
    run = RunRates({"USDCNY": RunRate("USDCNY", 6.6, TODAY, "live:yfinance", "today")})
    snap = build_fx_snapshot(db, run, today=TODAY, cfg=make_cfg("us_brokers", cny=("insurance",)))
    assert snap["groups"]["insurance"] == {"native": VALUE}
    assert snap["assets"][POLICY] == {"native": VALUE, "group": "insurance"}


def test_a_stored_policy_value_never_changes_the_effect(db):
    """The engine holds the latest value constant (A10.14): a stored value in the snapshots, even
    a different one, gives the same effect as the snapshots without it (the test above)."""
    _pinned(db)
    for as_of, value in ((date(2026, 11, 3), 7.00), (date(2026, 11, 13), 6.80)):
        snapshot_row(db, {"as_of": as_of.isoformat(),
                          "groups": {"insurance": {"native": VALUE / 2}},
                          "assets": {POLICY: {"native": VALUE / 2, "group": "insurance"}},
                          "rates": {"USDCNY": {"rate": value, "date": as_of.isoformat(), "source": "sync"}}})
    body = compute_fx_effect(db, period="since_last_sync", group_by="account", today=TODAY,
                             cfg=make_cfg("us_brokers", cny=("insurance",)), ctx=usd(db))
    assert _rows(body)["insurance"]["currency_effect"] == round(VALUE * (1 / 6.80 - 1 / 7.00), 2)


# ── unknown, never 0 ────────────────────────────────────────────────────────────

def test_missing_policy_value_is_null_with_a_reason(db):
    _pinned(db)
    _policy(db, value=None, asset="INS_POLICY_B")          # a policy row with no value
    body = compute_fx_effect(db, period="this_month", group_by="account", today=TODAY,
                             cfg=make_cfg("us_brokers", cny=("insurance",)), ctx=usd(db))
    row = _rows(body)["insurance"]
    assert row["currency_effect"] is None and row["reason"] == "missing_native"
    assert body["total"]["complete"] is False and body["total"]["missing"] == ["insurance"]
    assets = _rows(compute_fx_effect(db, period="this_month", group_by="asset", today=TODAY,
                                     cfg=make_cfg("us_brokers", cny=("insurance",)), ctx=usd(db)))
    assert assets["INS_POLICY_B"]["currency_effect"] is None
    assert assets["INS_POLICY_B"]["reason"] == "missing_native"
    assert assets[POLICY]["currency_effect"] is not None


def test_missing_rate_at_a_grid_point_is_null(db):
    _policy(db)
    rate(db, date(2026, 8, 31), 7.00)
    rate(db, date(2026, 10, 30), 6.80)                     # nothing near 2026-09-30
    body = compute_fx_effect(db, from_="2026-08-31", to="2026-10-31", group_by="account", today=TODAY,
                             cfg=make_cfg("us_brokers", cny=("insurance",)), ctx=usd(db))
    assert _rows(body)["insurance"]["reason"] == "missing_rate"


def test_all_time_is_unknown_start_before_history(db):
    _pinned(db)
    cfg = make_cfg("us_brokers", cny=("insurance",))
    body = compute_fx_effect(db, period="all", group_by="account", today=TODAY, cfg=cfg, ctx=usd(db))
    assert _rows(body)["insurance"]["reason"] == "start_before_history"
    assert asset_effects(db, cfg=cfg, today=TODAY, ctx=usd(db)).effect(POLICY, "CNY") == \
        (None, "start_before_history")


def test_zero_value_or_no_policy_is_a_measured_zero(db):
    rate_path(db, PATH_START, TODAY, 7.10, -0.002)
    cfg = make_cfg("us_brokers", cny=("insurance",))
    for step in range(2):  # first no row at all, then a policy with no cash value
        if step:
            _policy(db, value=0.0)
        body = compute_fx_effect(db, period="all", group_by="account", today=TODAY, cfg=cfg, ctx=usd(db))
        assert _rows(body)["insurance"]["currency_effect"] == 0.0
        assert _rows(body)["insurance"]["reason"] is None


# ── CNY view unchanged ──────────────────────────────────────────────────────────

def test_cny_view_is_unchanged_by_the_group(db):
    _pinned(db)
    holding(db, TODAY, "US_STK_VTI", "Schwab_CSV", qty=50, native=10_000.0, rate_value=u(TODAY),
            fx_date=TODAY)
    with_ins = make_cfg("us_brokers", cny=("insurance",))
    phase1 = make_cfg("us_brokers")
    for period in ("this_month", "ytd", "1y", "all"):
        for group_by in ("total", "account", "asset"):
            a = compute_fx_effect(db, period=period, group_by=group_by, today=TODAY, cfg=with_ins)
            b = compute_fx_effect(db, period=period, group_by=group_by, today=TODAY, cfg=phase1)
            assert _strip(a) == _strip(b), (period, group_by)
            assert "insurance" not in {r["group"] for r in a["rows"]}
    assert _strip(compute_series(db, months=3, today=TODAY, cfg=with_ins)) == \
        _strip(compute_series(db, months=3, today=TODAY, cfg=phase1))
    assert asset_effects(db, cfg=with_ins, today=TODAY).effect(POLICY, "CNY") == (0.0, None)


def test_rate_path_helper_matches_u():
    assert u(PATH_START + timedelta(days=10)) == round(7.10 - 0.02, 6)
