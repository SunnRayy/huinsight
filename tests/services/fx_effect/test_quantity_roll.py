"""Fund quantities before the first fund snapshot (docs/api-specs/fx-effect.md A10.11, A10.12 item 12;
WS-5b session 3b).

Synthetic persona numbers only, in-memory DB, no network. The platform holds one CNY fund
(``CN_FUND_000001``, NAV 1.0 → 1.1) and one QDII fund (``CN_FUND_000002``); its first fund snapshot
is 2026-04-30, so ``ytd`` (t0 2025-12-31) and ``1y`` (t0 2025-10-31) need the roll.
"""
from __future__ import annotations

from datetime import date

import pytest

from src.services.fx_effect import compute_fx_effect
from src.services.fx_effect import quantity_roll as qr
from src.services.fx_effect.assets import _universe, asset_calc
from src.services.fx_effect.groups import Point
from src.services.fx_effect.inputs import Inputs
from src.services.fx_effect.not_included import asset_data
from src.services.money.reporting import CurrencyChoice, build_context
from tests.services.fx_effect._helpers import TODAY, close, flow, holding, make_cfg, payload, rate, trade

YTD_T0, Y1_T0 = date(2025, 12, 31), date(2025, 10, 31)
BUY_DAY, S1, S2 = date(2026, 3, 2), date(2026, 4, 30), date(2026, 8, 31)
FUND, QDII = "CN_FUND_000001", "CN_FUND_000002"
NOW = Point("now", TODAY)


def _usd(db):
    ctx = build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=TODAY)
    assert ctx.currency == "USD"
    return ctx


def _cfg():
    return make_cfg("us_brokers", cny=("cn_funds",))


def _platform(db, *, fund_s2=15_000.0, qdii_s2=100.0, fund_ytd_close=True, extra_buy=0.0):
    """10,000 units of the fund and 100 of the QDII fund held since 2025-06; +5,000 units bought
    with ¥5,000 paid in on 2026-03-02; reader snapshots from 2026-04-30 only."""
    for day, value in ((Y1_T0, 7.30), (YTD_T0, 7.10), (BUY_DAY, 7.00)):
        rate(db, day, value)
    rate(db, TODAY, 6.80, source="live:yfinance")
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
               [QDII, QDII, "US Equity"])
    payload(db, date(2025, 10, 1), {"Fund_Platform_CNY": 11_000.0})
    payload(db, date(2025, 12, 1), {"Fund_Platform_CNY": 11_100.0})
    flow(db, BUY_DAY, 5_000.0, 1.0, source="TTFund", currency="CNY")
    trade(db, date(2025, 6, 2), FUND, "buy", 10_000, 1.0, -10_000.0, source="CN_Fund_Excel", currency="CNY")
    trade(db, date(2025, 6, 2), QDII, "buy", 100, 10.0, -1_000.0, source="CN_Fund_Excel", currency="CNY")
    trade(db, BUY_DAY, FUND, "buy", 5_000 + extra_buy, 1.0, -5_000.0, source="CN_Fund_Excel",
          currency="CNY")
    close(db, "000001", Y1_T0, 1.0)
    close(db, "000001", YTD_T0 if fund_ytd_close else date(2025, 12, 20), 1.0)   # 11 days: too old
    close(db, "000002", Y1_T0, 10.0)
    close(db, "000002", YTD_T0, 11.0)
    for day, fund_qty, qdii_qty in ((S1, 15_000.0, 100.0), (S2, fund_s2, qdii_s2)):
        holding(db, day, FUND, "CN_Fund_Excel", qty=fund_qty, native=fund_qty, currency="CNY", shadow=True)
        holding(db, day, QDII, "CN_Fund_Excel", qty=qdii_qty, native=qdii_qty * 11, currency="CNY",
                shadow=True)
    holding(db, TODAY, FUND, "CN_Fund_Excel", qty=15_000, native=16_500.0, rate_value=1.0, currency="CNY")
    holding(db, TODAY, QDII, "CN_Fund_Excel", qty=100, native=1_200.0, rate_value=1.0, currency="CNY")
    return db


def _body(db, period, group_by="asset", ctx=None):
    return compute_fx_effect(db, period=period, group_by=group_by, today=TODAY, cfg=_cfg(),
                             ctx=_usd(db) if ctx is None else ctx)


def _rows(body):
    return {r["key"]: r for r in body["rows"]}


def _effect(row):
    return row["currency_effect"], row["price_effect"], row["total_change"]


# ── the derivation (pure) ─────────────────────────────────────────────────────

SNAPS = [(S1, 15_000.0), (S2, 15_000.0)]
TRADES = [(date(2025, 6, 2), 10_000.0), (BUY_DAY, 5_000.0)]


def test_roll_back_derives_and_checks():
    roll = qr.roll_back(SNAPS, TRADES, YTD_T0)
    assert roll.accepted and roll.quantity == 10_000.0 and roll.first_snapshot == S1
    assert qr.roll_back(SNAPS, TRADES, date(2025, 5, 31)).quantity == 0.0   # before the first buy


@pytest.mark.parametrize("snaps, trades, status", [
    ([(S1, 15_000.0), (S2, 15_001.0)], TRADES, qr.FORWARD_MISMATCH),     # a later snapshot off by 1
    ([(S1, 15_000.0), (S2, 15_000.011)], TRADES, qr.FORWARD_MISMATCH),   # just past 0.01
    ([(S1, 4_999.98)], TRADES, qr.NEGATIVE),                              # q(t0) = −0.02
    ([(S1, 15_000.0)], [(BUY_DAY, None)], qr.QUANTITY_MISSING),
    ([], TRADES, qr.NO_SNAPSHOT),
])
def test_roll_back_refusals(snaps, trades, status):
    roll = qr.roll_back(snaps, trades, YTD_T0)
    assert roll.status == status and not roll.accepted and roll.quantity is None


def test_roll_back_tolerances():
    assert qr.roll_back([(S1, 15_000.0), (S2, 15_000.01)], TRADES, YTD_T0).accepted
    small = qr.roll_back([(S1, 4_999.995)], TRADES, YTD_T0)
    assert small.accepted and small.quantity == 0.0                       # (−0.01, 0) counts as 0


def test_signs_of_the_reader_types(db):
    for ttype, qty in (("buy", 10), ("adjustment_buy", 1), ("dividend_reinvest", 2), ("transfer_in", 3),
                       ("sell", 4), ("transfer_out", 5), ("dividend_cash", 99)):
        trade(db, BUY_DAY, FUND, ttype, qty, 1.0, -qty, source="CN_Fund_Excel", currency="CNY")
    holding(db, S1, FUND, "CN_Fund_Excel", qty=100, native=100.0, currency="CNY")
    assert sum(q for _, q in qr.signed_trades(db, FUND)) == 10 + 1 + 2 + 3 - 4 - 5
    assert qr.QuantityRoll(db).roll(FUND, ("CN_Fund_Excel",), YTD_T0).quantity == 100 - 7


# ── A10.12 item 12 through the engine (USD view) ──────────────────────────────

def test_accepted_roll_makes_the_qdii_term_known_for_ytd(db):
    _platform(db)
    inputs = Inputs(db, _cfg(), TODAY, r="USD")
    group = _cfg().cny_groups["cn_funds"]
    data = asset_data(inputs)
    p0 = Point("month_end", YTD_T0)
    assert _universe(data, group, p0, NOW, qdii=True) == [QDII]
    term = asset_calc(data, group, QDII, p0, NOW, [QDII])[0]
    # V 100 × 11 = 1,100 at 1/7.10 → 1,200 at 1/6.80, no trades in the period
    assert (term.native_start, term.price_effect, term.currency_effect) == (1_100.0, 14.71, 6.84)
    assert data.rolls().statuses() == {(QDII, YTD_T0): qr.ACCEPTED}


@pytest.mark.parametrize("period, group, fund", [
    # group = the account (V 11,100 / 11,000 at 1/u0, F +5,000 at 1/7.00, V1 17,700 at 1/6.80)
    # minus the QDII term, in rounded parts (A10.4); the fund row is the non-QDII part directly
    # (V 10,000 → 16,500, F 5,000); the remainder carries the cent of rounding
    ("ytd", (83.14, 220.58, 303.72), (83.15, 220.59, 303.74)),     # u0 = 7.10
    ("1y", (121.74, 220.59, 342.33), (121.73, 220.59, 342.32)),    # u0 = 7.30
])
def test_cn_funds_known_for_ytd_and_1y(db, period, group, fund):
    _platform(db)
    account = _rows(_body(db, period, "account"))["cn_funds"]
    assert account["reason"] is None and _effect(account) == group
    rows = [r for r in _body(db, period)["rows"] if r["group"] == "cn_funds"]
    row = next(r for r in rows if r["key"] == FUND)
    assert _effect(row) == fund and row["native_start"] == 10_000.0
    assert {r["key"] for r in rows} == {FUND, "cn_funds:unassigned"}          # no QDII row
    for i in range(3):                                                          # rows + remainder = group
        assert sum(_effect(r)[i] for r in rows) == pytest.approx(group[i], abs=1e-9)
        assert abs(group[i] - fund[i]) <= 0.02


def test_later_snapshot_off_by_one_unit_is_missing_native(db):
    _platform(db, fund_s2=15_001.0)
    fund = _rows(_body(db, "ytd"))[FUND]
    assert fund["currency_effect"] is None and fund["reason"] == "missing_native"
    assert _rows(_body(db, "ytd", "account"))["cn_funds"]["reason"] is None    # the group is still known


def test_qdii_roll_refused_is_unseparable(db):
    _platform(db, qdii_s2=101.0)
    row = _rows(_body(db, "ytd", "account"))["cn_funds"]
    assert row["currency_effect"] is None and row["reason"] == "not_included_unseparable"


def test_negative_derived_quantity_is_missing_native(db):
    _platform(db, extra_buy=10_000.02)  # 15,000.02 bought after t0, 15,000 held at S1: q(t0) = −0.02
    fund = _rows(_body(db, "ytd"))[FUND]
    assert fund["currency_effect"] is None and fund["reason"] == "missing_native"


def test_no_close_within_7_days_is_missing_native(db):
    _platform(db, fund_ytd_close=False)
    fund = _rows(_body(db, "ytd"))[FUND]
    assert fund["currency_effect"] is None and fund["reason"] == "missing_native"
    assert _effect(_rows(_body(db, "1y"))[FUND]) == (121.73, 220.59, 342.32)    # 1y has its close


def test_cny_view_does_not_use_the_roll(db, monkeypatch):
    _platform(db)
    cny = {p: compute_fx_effect(db, period=p, group_by="asset", today=TODAY, cfg=_cfg())
           for p in ("ytd", "1y", "this_month", "all")}
    monkeypatch.setattr("src.services.fx_effect.assets.applies", lambda group: False)
    for period, body in cny.items():
        again = compute_fx_effect(db, period=period, group_by="asset", today=TODAY, cfg=_cfg())
        strip = ("computed_at",)
        assert {k: v for k, v in body.items() if k not in strip} == \
            {k: v for k, v in again.items() if k not in strip}, period
        assert all(r["group"] != "cn_funds" for r in body["rows"])
