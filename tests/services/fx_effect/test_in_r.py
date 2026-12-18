"""The currency effect in the reporting currency R (docs/api-specs/fx-effect.md A10.12 items 1-7, 11).

Synthetic persona numbers only, in-memory DB, no network. The CNY view is Phase 1 (its tests stay
in ``test_engine.py``); here the USD view lists the CNY groups (``cny_accounts``) and HKD, and
every example of A10.12 is checked to the cent.
"""
from __future__ import annotations

from datetime import date

import pytest

from src.services.fx_effect import compute_fx_effect, compute_series
from src.services.fx_effect.assets import _universe, asset_calc
from src.services.fx_effect.groups import ORIGIN, Point, group_calc
from src.services.fx_effect.inputs import Inputs
from src.services.fx_effect.not_included import asset_data, group_calc_in_r
from src.services.fx_effect.pnl_fields import asset_effects, summary_fields
from src.services.money.reporting import CurrencyChoice, build_context
from tests.services.fx_effect._helpers import (
    TODAY, close, flow, holding, make_cfg, payload, rate, rate_path, trade,
)

PAY_DAY = date(2025, 3, 3)
NOW = Point("now", TODAY)


def usd(db):
    """A USD-served context (a stored USDCNY row must exist)."""
    ctx = build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=TODAY)
    assert ctx.currency == "USD"
    return ctx


def _rows(body):
    return {r["key"]: r for r in body["rows"]}


def _registry(db, asset_id, asset_class):
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
               [asset_id, asset_id, asset_class])


def _cn_fund(db, asset_id="CN_FUND_000001", amount=73_000.0, day=PAY_DAY, flow_day=PAY_DAY):
    """¥amount paid into the fund platform, all of it in one fund, NAV unchanged at 1."""
    flow(db, flow_day, amount, 1.0, source="TTFund", currency="CNY")
    trade(db, day, asset_id, "buy", amount, 1.0, -amount, source="CN_Fund_Excel", currency="CNY")
    holding(db, TODAY, asset_id, "CN_Fund_Excel", qty=amount, native=amount, rate_value=1.0,
            currency="CNY")


def _usd_worked_example(db):
    """ADR-030: $10,000 in at 7.30, all of it in VTI, price unchanged, valued at 6.60 today."""
    flow(db, PAY_DAY, 10_000.0, 7.30)
    trade(db, PAY_DAY, "US_STK_VTI", "buy", 50, 200.0, -10_000.0)
    holding(db, TODAY, "US_STK_VTI", "Schwab_CSV", qty=50, native=10_000.0, rate_value=6.6, fx_date=TODAY)


@pytest.fixture
def worked(db):
    rate(db, PAY_DAY, 7.30)
    rate(db, TODAY, 6.60, source="live:yfinance")
    _cn_fund(db)
    _usd_worked_example(db)
    return db


# 1, 6 ── mirrored worked example and the sign ─────────────────────────────────

def test_mirrored_worked_example(worked):
    cfg = make_cfg("us_brokers", cny=("cn_funds",))
    body = compute_fx_effect(worked, period="all", group_by="account", today=TODAY, cfg=cfg,
                             ctx=usd(worked))
    rows = _rows(body)
    assert set(rows) == {"cn_funds"}                     # us_brokers: E = R, not listed
    fund = rows["cn_funds"]
    assert (fund["currency_effect"], fund["price_effect"], fund["total_change"]) == (1060.61, 0.0, 1060.61)
    assert fund["value_end"] == 11_060.61 and fund["currency"] == "CNY"
    assert fund["native_end"] == 73_000.0 and fund["net_flows_native"] == 73_000.0
    assert body["reporting_currency"] == "USD" and body["total"]["complete"] is True
    assert body["exposure_rates"] == {"CNY": {
        "start": None, "end": round(1 / 6.6, 10), "start_date": None,
        "end_date": TODAY.isoformat(), "change_pct": None, "legs": ["USDCNY"]}}
    # CNY view: no CNY group listed, the fund is a measured 0; USD view: VTI is a measured 0
    cny = compute_fx_effect(worked, period="all", group_by="account", today=TODAY, cfg=cfg)
    assert set(_rows(cny)) == {"us_brokers"} and _rows(cny)["us_brokers"]["currency_effect"] == -7000.0
    assert asset_effects(worked, cfg=cfg, today=TODAY).effect("CN_FUND_000001", "CNY") == (0.0, None)
    in_usd = asset_effects(worked, cfg=cfg, today=TODAY, ctx=usd(worked))
    assert in_usd.effect("US_STK_VTI", "USD") == (0.0, None)
    assert in_usd.effect("CN_FUND_000001", "CNY") == (1060.61, None)
    assert in_usd.fields("CN_FUND_000001", "CNY", 100.0)["total_including_fx"] == 1160.61


def test_sign_falling_usdcny(worked):
    """USDCNY falls 7.30 → 6.60: a gain on CNY for a USD reader, a loss on USD for a CNY reader."""
    cfg = make_cfg("us_brokers", cny=("cn_funds",))
    assert compute_fx_effect(worked, today=TODAY, cfg=cfg, ctx=usd(worked))["total"]["currency_effect"] > 0
    assert compute_fx_effect(worked, today=TODAY, cfg=cfg)["total"]["currency_effect"] < 0


# 2 ── CNY estimate ─────────────────────────────────────────────────────────────

def test_cny_estimate_balance(db):
    rate(db, date(2026, 9, 30), 7.00)
    rate(db, date(2026, 10, 31), 6.25)
    payload(db, date(2026, 9, 1), {"CNY_Cash_BankA": 70_000.0})
    payload(db, date(2026, 10, 1), {"CNY_Cash_BankA": 77_000.0})
    body = compute_fx_effect(db, from_="2026-09-30", to="2026-10-31", group_by="account",
                             today=TODAY, cfg=make_cfg("us_brokers", cny=("cny_balances",)), ctx=usd(db))
    row = _rows(body)["cny_balances"]
    assert row["currency_effect"] == 1260.00 and row["method"] == "estimate"
    assert row["price_effect"] is None and row["total_change"] is None
    assert row["price_reason"] == "balance_only"
    rates = body["exposure_rates"]["CNY"]
    assert (rates["start"], rates["end"], rates["change_pct"]) == (round(1 / 7, 10), 0.16, 12.0)


# 3 ── HKD cross rate ───────────────────────────────────────────────────────────

def _hkd(db, legs=("HKDCNY", "USDCNY"), t1_legs=("HKDCNY", "USDCNY")):
    t0, t1 = date(2026, 9, 30), date(2026, 10, 31)
    for pair, v0, v1 in (("HKDCNY", 0.92, 0.85), ("USDCNY", 7.20, 6.80)):
        if pair in legs:
            rate(db, t0, v0, pair=pair)
        if pair in t1_legs:
            rate(db, t1, v1, pair=pair)
    for label, cny in ((date(2026, 9, 1), 9200.0), (date(2026, 10, 1), 8500.0)):
        payload(db, label, {"HKD_Deposit_BankB_HKD": 10_000.0, "HKD_Deposit_BankB": cny})


def _hkd_row(db, ctx=None):
    body = compute_fx_effect(db, from_="2026-09-30", to="2026-10-31", group_by="account",
                             today=TODAY, cfg=make_cfg("hkd_deposit"), ctx=ctx)
    return body, _rows(body)["hkd_deposit"]


def test_hkd_cross_rate(db):
    _hkd(db)
    cny_body, cny = _hkd_row(db)
    assert cny["currency_effect"] == -700.00 and cny["value_end"] == 8500.0
    body, row = _hkd_row(db, usd(db))
    assert row["currency_effect"] == -27.78 and row["value_end"] == 1250.00
    assert row["currency"] == "HKD" and row["native_end"] == 10_000.0
    hkd = body["exposure_rates"]["HKD"]
    assert hkd["legs"] == ["HKDCNY", "USDCNY"]
    assert hkd["start"] == round(0.92 / 7.20, 10) and hkd["end"] == round(0.85 / 6.80, 10)
    assert cny_body["exposure_rates"]["HKD"]["legs"] == ["HKDCNY"]
    assert cny_body["exposure_rates"]["HKD"]["end"] == cny_body["rates"]["HKDCNY"]["end"]["rate"]


@pytest.mark.parametrize("t1_legs", [("USDCNY",), ("HKDCNY",)])
def test_hkd_cross_missing_leg_is_missing_rate(db, t1_legs):
    _hkd(db, t1_legs=t1_legs)
    _body, row = _hkd_row(db, usd(db))
    assert row["currency_effect"] is None and row["reason"] == "missing_rate"


# 4 ── exact CNY group with a QDII fund inside ─────────────────────────────────

T0 = date(2026, 10, 31)
FLOW_DAY = date(2026, 11, 5)


def _platform(db, qdii_close=True):
    rate(db, T0, 7.00)
    rate(db, FLOW_DAY, 6.50)
    rate(db, TODAY, 6.40, source="live:yfinance")
    payload(db, date(2026, 10, 1), {"Fund_Platform_CNY": 140_000.0})
    flow(db, FLOW_DAY, 13_000.0, 1.0, source="TTFund", currency="CNY")
    _registry(db, "CN_FUND_000002", "US Equity")         # QDII: a not-included sub class
    holding(db, date(2026, 10, 20), "CN_FUND_000001", "CN_Fund_Excel", qty=126_000, native=126_000.0,
            currency="CNY", shadow=True)
    holding(db, date(2026, 10, 20), "CN_FUND_000002", "CN_Fund_Excel", qty=1000, native=14_000.0,
            currency="CNY", shadow=True)
    close(db, "000001", T0, 1.0)
    if qdii_close:
        close(db, "000002", T0, 14.0)
    trade(db, FLOW_DAY, "CN_FUND_000001", "buy", 13_000, 1.0, -13_000.0, source="CN_Fund_Excel",
          currency="CNY")
    holding(db, TODAY, "CN_FUND_000001", "CN_Fund_Excel", qty=145_000, native=145_000.0, rate_value=1.0,
            currency="CNY")
    holding(db, TODAY, "CN_FUND_000002", "CN_Fund_Excel", qty=1000, native=15_000.0, rate_value=1.0,
            currency="CNY")


def test_platform_minus_qdii(db):
    _platform(db)
    cfg = make_cfg("us_brokers", cny=("cn_funds",))
    group = cfg.cny_groups["cn_funds"]
    inputs = Inputs(db, cfg, TODAY, r="USD")
    p0 = Point("month_end", T0)
    account = group_calc(inputs, group, p0, NOW)
    assert (account.currency_effect, account.price_effect) == (1906.25, 1093.75)
    data = asset_data(inputs)
    qdii = asset_calc(data, group, "CN_FUND_000002", p0, NOW, ["CN_FUND_000002"])[0]
    assert (qdii.currency_effect, qdii.price_effect) == (187.50, 156.25)
    assert _universe(data, group, p0, NOW, qdii=True) == ["CN_FUND_000002"]
    funds = group_calc_in_r(inputs, group, p0, NOW)
    assert (funds.currency_effect, funds.price_effect, funds.total_change) == (1718.75, 937.50, 2656.25)
    # the same as the group computed without the QDII fund: V 126,000 → 145,000, F 13,000
    body = compute_fx_effect(db, period="this_month", group_by="asset", today=TODAY, cfg=cfg, ctx=usd(db))
    rows = [r for r in body["rows"] if r["group"] == "cn_funds"]
    assert {r["key"] for r in rows} == {"CN_FUND_000001", "cn_funds:unassigned"}   # no QDII row
    fund = _rows(body)["CN_FUND_000001"]
    assert (fund["currency_effect"], fund["price_effect"]) == (1718.75, 937.50)
    for attr in ("currency_effect", "price_effect", "total_change"):
        assert sum(r[attr] for r in rows) == pytest.approx(getattr(funds, attr), abs=1e-9)
    rest = _rows(body)["cn_funds:unassigned"]
    assert rest["is_remainder"] and rest["label"] == "Fund platform cash and unassigned"
    assert body["not_included"] == {"value": round(15_000 / 6.4, 2), "asset_count": 1}
    assert compute_fx_effect(db, period="this_month", today=TODAY, cfg=cfg)["not_included"] == {
        "value": 15_000.0, "asset_count": 1}


def test_qdii_close_missing_is_unseparable(db):
    _platform(db, qdii_close=False)
    body = compute_fx_effect(db, period="this_month", group_by="account", today=TODAY,
                             cfg=make_cfg("us_brokers", cny=("cn_funds",)), ctx=usd(db))
    row = _rows(body)["cn_funds"]
    assert row["currency_effect"] is None and row["reason"] == "not_included_unseparable"


# 5 ── view bridge and price parity ────────────────────────────────────────────

@pytest.fixture
def two_positions(db):
    rate_path(db, date(2025, 1, 1), TODAY, 7.30, -0.001)
    u_now = 7.30 - 0.001 * (TODAY - date(2025, 1, 1)).days
    flow(db, PAY_DAY, 8_000.0, 7.0)
    flow(db, date(2026, 2, 10), 2_000.0, 6.9)
    trade(db, PAY_DAY, "US_STK_VTI", "buy", 40, 200.0, -8_000.0)
    holding(db, TODAY, "US_STK_VTI", "Schwab_CSV", qty=50, native=11_000.0, rate_value=round(u_now, 6),
            fx_date=TODAY)
    _cn_fund(db, amount=50_000.0)
    flow(db, date(2026, 3, 2), -5_000.0, 1.0, source="TTFund", currency="CNY")
    payload(db, date(2025, 12, 1), {"Brokerage_A_USD": 9_000.0, "Fund_Platform_CNY": 52_000.0})
    return db


@pytest.mark.parametrize("start", [None, date(2025, 12, 31)])
def test_view_bridge_and_price_parity(two_positions, start):
    db = two_positions
    cfg = make_cfg("us_brokers", cny=("cn_funds",))
    p0 = ORIGIN if start is None else Point("month_end", start)
    views = {r: Inputs(db, cfg, TODAY, r=r) for r in ("CNY", "USD")}
    u1 = views["CNY"].end_rate("USDCNY").rate
    u0 = views["CNY"].rate("USDCNY", start).rate if start else None
    for group in cfg.all_groups():                       # E = R groups too (currency 0)
        calc = {r: group_calc(inputs, group, p0, NOW) for r, inputs in views.items()}
        assert calc["CNY"].known and calc["USD"].known, group.key
        flows = [f for f in views["CNY"].flows(group.currency, group.flow_sources)
                 if start is None or f.day > start]
        c = (lambda day: views["CNY"].rate("USDCNY", day).rate) if group.currency == "USD" \
            else (lambda day: 1.0)
        w0 = calc["CNY"].native_start * (c(start) if start else 0.0)
        bridge = calc["CNY"].currency_effect / u1 + (w0 * (1 / u1 - 1 / u0) if start else 0.0) + sum(
            f.amount * c(f.day) * (1 / u1 - 1 / views["CNY"].rate("USDCNY", f.day).rate) for f in flows)
        assert calc["USD"].currency_effect == pytest.approx(bridge, abs=0.01), group.key
        assert calc["USD"].price_effect == pytest.approx(calc["CNY"].price_effect / u1, abs=0.01), group.key
        zero = "CNY" if group.currency == "CNY" else "USD"
        assert calc[zero].currency_effect == 0.0, group.key


# 7 ── unknown, never 0 ────────────────────────────────────────────────────────

def test_start_before_history_fund_platform_and_gold_passes(worked):
    trade(worked, date(2025, 1, 2), "CN_FUND_900005", "buy", 100, 1.0, -100.0, source="CN_Fund_Excel",
          currency="CNY")                                # older than the first platform flow
    flow(worked, PAY_DAY, 5_000.0, 1.0, source="Gold", currency="CNY", kind="gold_buy")
    trade(worked, PAY_DAY, "ALTS_Paper_Gold", "buy", 10, 500.0, -5_000.0, source="Gold_Excel", currency="CNY")
    holding(worked, TODAY, "ALTS_Paper_Gold", "Gold_Excel", qty=10, native=5_000.0, rate_value=1.0,
            currency="CNY")
    cfg = make_cfg("us_brokers", cny=("cn_funds", "gold"))
    body = compute_fx_effect(worked, period="all", group_by="account", today=TODAY, cfg=cfg, ctx=usd(worked))
    rows = _rows(body)
    assert rows["cn_funds"]["currency_effect"] is None
    assert rows["cn_funds"]["reason"] == "start_before_history"
    assert rows["gold"]["currency_effect"] == pytest.approx(5_000 / 6.6 - 5_000 / 7.3, abs=0.005)
    assert body["total"]["complete"] is False and body["total"]["missing"] == ["cn_funds"]
    summary = summary_fields(worked, lifetime=10.0, all_time=True, cfg=cfg, today=TODAY, ctx=usd(worked))
    assert summary == {"fx_effect": None, "fx_effect_reason": "start_before_history",
                       "total_including_fx": None}
    assert summary_fields(worked, lifetime=10.0, all_time=True, cfg=cfg, today=TODAY)["fx_effect"] == -7000.0


@pytest.mark.parametrize("group, asset, source", [
    ("gold", "ALTS_Paper_Gold", "Gold_Excel"),          # no roll outside the fund platform: unknown
    ("cn_funds", "CN_FUND_000001", "CN_Fund_Excel"),    # session 3b rolls it back (A10.11)
])
def test_cny_asset_traded_before_t0_without_a_row(db, group, asset, source):
    rate(db, date(2026, 10, 30), 7.0)
    rate(db, TODAY, 6.6, source="live:yfinance")
    payload(db, date(2026, 10, 1), {"Fund_Platform_CNY": 1_000.0, "Paper_Gold_CNY": 1_000.0})
    trade(db, date(2026, 9, 15), asset, "buy", 1000, 1.0, -1000.0, source=source, currency="CNY")
    close(db, "000001", date(2026, 10, 30), 1.0)
    holding(db, TODAY, asset, source, qty=1000, native=1000.0, rate_value=1.0, currency="CNY")
    body = compute_fx_effect(db, period="this_month", group_by="asset", today=TODAY,
                             cfg=make_cfg("us_brokers", cny=(group,)), ctx=usd(db))
    fund = _rows(body)[asset]
    if group == "gold":
        assert fund["currency_effect"] is None and fund["reason"] == "missing_native"
    else:
        assert fund["native_start"] == 1000.0 and fund["reason"] is None


def test_unassigned_cny_row_in_the_usd_view(worked):
    holding(worked, TODAY, "INS_POLICY", "Insurance_Excel", qty=1, native=9_000.0, rate_value=1.0,
            currency="CNY")
    cfg = make_cfg("us_brokers", cny=("cn_funds",))
    total = compute_fx_effect(worked, period="all", today=TODAY, cfg=cfg, ctx=usd(worked))
    assert total["total"]["complete"] is False and total["total"]["missing"] == ["unassigned"]
    assert "unassigned_exposure" in total["problems"]
    assert total["total"]["currency_effect"] == 1060.61   # Σ the known groups
    cny = compute_fx_effect(worked, period="all", today=TODAY, cfg=cfg)
    assert cny["total"]["complete"] is True and "unassigned_exposure" not in cny["problems"]


def test_per_asset_order_in_both_views(worked):
    rate(worked, date(2026, 9, 30), 7.0)
    rate(worked, date(2026, 10, 31), 6.7)
    payload(worked, date(2026, 10, 1), {"USD_Deposit_BankA_USD": 1_000.0, "USD_Deposit_BankA": 6_700.0})
    _registry(worked, "CN_FUND_QD", "US Equity")
    holding(worked, TODAY, "CN_FUND_QD", "CN_Fund_Excel", qty=100, native=2_000.0, rate_value=1.0,
            currency="CNY")
    holding(worked, TODAY, "INS_POLICY", "Insurance_Excel", qty=1, native=9_000.0, rate_value=1.0,
            currency="CNY")
    cfg = make_cfg("us_brokers", "usd_deposits", cny=("cn_funds",))
    in_usd = asset_effects(worked, cfg=cfg, today=TODAY, ctx=usd(worked))
    assert in_usd.effect("US_STK_VTI", "USD") == (0.0, None)
    assert in_usd.effect("CASH_Deposit_BankA_USD", "CNY") == (0.0, None)   # E = USD from the config
    fund = in_usd.effect("CN_FUND_000001", "CNY")
    assert fund[0] == 1060.61 and fund[1] is None
    assert in_usd.effect("CN_FUND_QD", "CNY") == (None, "not_included")
    assert in_usd.effect("INS_POLICY", "CNY") == (None, "not_configured")
    # CNY view: the cny_accounts section changes nothing
    phase1 = asset_effects(worked, cfg=make_cfg("us_brokers", "usd_deposits"), today=TODAY)
    in_cny = asset_effects(worked, cfg=cfg, today=TODAY)
    for aid, ccy in (("US_STK_VTI", "USD"), ("CASH_Deposit_BankA_USD", "CNY"), ("CN_FUND_000001", "CNY"),
                     ("CN_FUND_QD", "CNY"), ("INS_POLICY", "CNY")):
        assert in_cny.effect(aid, ccy) == phase1.effect(aid, ccy), aid
    assert in_cny.effect("US_STK_VTI", "USD")[0] == -7000.0


# 11 ── series in R ─────────────────────────────────────────────────────────────

def test_series_in_r(db):
    rate_path(db, date(2026, 8, 1), TODAY, 7.10, -0.002)
    _registry(db, "CN_FUND_000002", "US Equity")
    trade(db, date(2025, 6, 2), "CN_FUND_000002", "buy", 100, 10.0, -1000.0, source="CN_Fund_Excel",
          currency="CNY")
    holding(db, date(2026, 10, 15), "CN_FUND_000002", "CN_Fund_Excel", qty=100, native=1000.0,
            currency="CNY", shadow=True)
    close(db, "000002", date(2026, 10, 30), 10.0)
    holding(db, TODAY, "CN_FUND_000002", "CN_Fund_Excel", qty=100, native=1000.0, rate_value=1.0,
            currency="CNY")
    holding(db, TODAY, "ALTS_Paper_Gold", "Gold_Excel", qty=10, native=5_000.0, rate_value=1.0,
            currency="CNY")
    for label in (date(2026, 8, 1), date(2026, 9, 1), date(2026, 10, 1)):
        payload(db, label, {"Fund_Platform_CNY": 3_000.0, "Paper_Gold_CNY": 5_000.0, "USD Rate": 7.0})
    cfg = make_cfg("us_brokers", cny=("cn_funds", "gold"))
    usd_items = compute_series(db, months=3, today=TODAY, cfg=cfg, ctx=usd(db))["items"]
    cny_items = compute_series(db, months=3, today=TODAY, cfg=cfg)["items"]
    assert [i["month"] for i in usd_items] == ["2026-09", "2026-10", "2026-11"]
    for usd_item, cny_item in zip(usd_items, cny_items):
        assert set(usd_item["by_group"]) == {"cn_funds", "gold"}
        assert set(cny_item["by_group"]) == {"us_brokers"}
        for key in ("usd_rate_start", "usd_rate_end", "workbook_usd_rate", "rate_diff_pct",
                    "rate_diff_flag", "partial", "month"):
            assert usd_item[key] == cny_item[key], key
        known = [v for v in usd_item["by_group"].values() if v is not None]
        assert usd_item["currency_effect"] == pytest.approx(sum(known))
    assert usd_items[0]["by_group"]["cn_funds"] is None        # QDII quantity unknown at 2026-08-31
    assert usd_items[2]["by_group"]["cn_funds"] is not None    # the 2026-10 snapshot is there
    sept = usd_items[0]
    start, end = sept["usd_rate_start"]["rate"], sept["usd_rate_end"]["rate"]
    assert sept["by_group"]["gold"] == pytest.approx(5_000 * (1 / end - 1 / start), abs=0.005)
    assert sept["usd_rate_end"]["date"] == "2026-09-30"
