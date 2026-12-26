"""The lifetime bridge in the reporting currency R (returns-in-usd.md A7; spec C2 items 5-7).

Two synthetic DBs, persona numbers only:
- the A7.6 worked example (one CNY fund group, ``_example_db``): every line to the cent in both views;
- the qualified Returns window of ``tests/api/_returns_fixture.py`` (USD broker and RSU columns open at
  the window start, stored at a "workbook" rate 0.02 above the ``fx_daily`` path; today's rate 6.60).

The one formula (lead ruling, spec status line): ``fx_flows + fx_opening`` = minus the currency
effect in R of a group whose exposure is not R (exact method, t0 → today), and ``before_window`` is the
opening value at today's rate − the money put in before it. On the Returns fixture the USD groups held
value at the window start, so in CNY ``before_window`` and ``fx`` move between each other against
HEAD (their sum and every other line unchanged); on the owner's mirror they held nothing then and
the CNY body is unchanged.
"""
from __future__ import annotations

import json
from datetime import date

import pytest

from src.services.fx_effect.methods import exact
from src.services.pnl.bridge import LINE_KEYS, UNEXPLAINED_THRESHOLD_CNY, bridge_group, itemise_months
from tests.api import _money_fixture as fx
from tests.api import _returns_fixture as rf
from tests.services.money._fx_helpers import seed_rate_path

T0, FLOW_DAY, T1, TODAY = date(2026, 8, 31), date(2026, 9, 15), date(2026, 9, 30), date(2026, 10, 20)
RATES = {T0: 7.00, FLOW_DAY: 7.20, T1: 7.25, TODAY: 7.25}


# ── the A7.6 worked example ──────────────────────────────────────────────────

def _payload(fund: float) -> dict:
    zero = {c: 0 for c in (rf.BROKER, rf.BROKER_2, rf.RSU, rf.RSU_2, rf.GOLD)}
    natives = {c + "_USD": 0 for c in (rf.BROKER, rf.BROKER_2, rf.RSU, rf.RSU_2)}
    return {rf.CNY_FUND: fund, **zero, **natives, rf.TOTAL_ASSETS: fund}


def _seed_example(db, *, with_rates: bool = True) -> None:
    """¥70,000 at t0 (7.00), ¥7,200 in at 7.20, ¥80,000 at t1 and today (7.25); ledger ¥60,000
    bought before t0 and the ¥7,200 inside the window; no income. Overview lifetime ¥12,800."""
    from src.financial_analysis.twr import _input_fingerprint, _valuation_fingerprint

    seed_rate_path(db, RATES)
    for label, fund in ((date(2026, 8, 1), 70000.0), (date(2026, 9, 1), 80000.0)):
        db.execute("INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload, source_system) "
                   "VALUES (?, ?, ?, 'Financial_Summary_Excel')",
                   [label.isoformat(), label, json.dumps(_payload(fund), ensure_ascii=False)])
    db.execute("INSERT INTO investment_external_flows (flow_id, event_date, amount_cny, original_amount, "
               "original_currency, fx_date, fx_cny_per_native, source, kind, evidence_status) "
               "VALUES ('E1', ?, 7200, 7200, 'CNY', ?, 1, 'TTFund', 'external_contribution', 'test')",
               [FLOW_DAY, FLOW_DAY])
    db.executemany(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
        "price_unit, amount_net, source_system, currency, is_provisional) "
        "VALUES (?, 'CN_FUND_1', 'CN_FUND_1', 'buy', ?, 1.0, ?, 'CN_Fund_Excel', 'CNY', FALSE)",
        [(date(2026, 6, 1), 60000, -60000.0), (FLOW_DAY, 7200, -7200.0)])
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
               "VALUES ('CN_FUND_1', 'CN_FUND_1', 'CN Equity', TRUE)")
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
        "market_price_unit, market_value, currency, account, source_system, is_shadow, "
        "market_value_native, fx_rate, fx_date) VALUES (?, 'CN_FUND_1', 'CN_FUND_1', 67200, 1.0, ?, 80000, "
        "'CNY', 'T', 'CN_Fund_Excel', FALSE, 80000, 1.0, NULL)", [date(2026, 10, 16), 80000 / 67200])
    db.execute("INSERT INTO investment_twr_source (id, coverage_start, coverage_end, quality, source_sha256) "
               "VALUES (1, ?, ?, 'estimated', 'x')", [T0, T1])
    db.execute("UPDATE investment_twr_source SET valuation_sha256 = ? WHERE id = 1",
               [_valuation_fingerprint(db, T0, T1)])
    db.execute("UPDATE investment_twr_source SET input_fingerprint = ? WHERE id = 1",
               [_input_fingerprint(db, T0, T1)])


def _bridge(db_path, currency: str, today: date, **kwargs):
    from src.database.connector import connect_readonly_with_retry
    from src.services.money.reporting import CurrencyChoice, build_context
    from src.services.pnl.bridge import build_lifetime_bridge

    db = connect_readonly_with_retry(str(db_path))
    try:
        ctx = build_context(db, CurrencyChoice(currency, "query"), usd_ready=True, today=today)
        assert ctx.currency == currency
        return build_lifetime_bridge(db, today=today, ctx=ctx, **kwargs)
    finally:
        db.close()


@pytest.fixture
def example_db(tmp_path, monkeypatch):
    path = fx.build_db(tmp_path, seed=_seed_example)
    rf.isolate(monkeypatch, path)
    return path


def _line(body, key):
    return next(line["amount"] for line in body["lines"] if line["key"] == key)


# Spec A7.6 table: (line, CNY, USD).
A76 = [("returns_gain", 2800.00, 34.48), ("after_window", 0.0, 0.0), ("to_today", 0.0, 0.0),
       ("fx_flows", 0.0, 6.90), ("fx_opening", 0.0, 344.83), ("before_window", 10000.00, 1379.31),
       ("remainder", 0.0, 0.0), ("overview_lifetime", 12800.00, 1765.52)]


@pytest.mark.parametrize("currency", ["CNY", "USD"])
def test_worked_example_every_line_to_the_cent(example_db, currency):
    """C2 item 5: the A7.6 table in both views; Σ lines = overview_lifetime; closing_error 0."""
    body = _bridge(example_db, currency, TODAY, include_non_rebalanceable=True)
    assert body["available"] is True, body
    cn = next(row for row in body["by_source"] if row["group"] == "cn")
    for key, cny, usd in A76:
        assert cn[key] == (cny if currency == "CNY" else usd), key
    assert body["overview_lifetime"] == (12800.00 if currency == "CNY" else 1765.52)
    assert _line(body, "fx") == pytest.approx(cn["fx_flows"] + cn["fx_opening"], abs=1e-9)
    assert sum(line["amount"] for line in body["lines"]) == pytest.approx(body["overview_lifetime"], abs=1e-9)
    assert body["closing_error"] == 0.0
    assert body["threshold"] == pytest.approx(UNEXPLAINED_THRESHOLD_CNY / (1 if currency == "CNY" else 7.25))


def test_worked_example_fx_terms_are_minus_the_currency_effect(example_db):
    """C2 item 7 on the A7.6 group: −351.72 = −(6.90 + 344.83) (each rounded: within a cent)."""
    body = _bridge(example_db, "USD", TODAY, include_non_rebalanceable=True)
    cn = next(row for row in body["by_source"] if row["group"] == "cn")
    ce = exact(70000.0, 1 / 7.00, 80000.0, 1 / 7.25, [(7200.0, 1 / 7.20)]).currency_effect
    assert ce == -351.72
    assert cn["fx_flows"] + cn["fx_opening"] == pytest.approx(-ce, abs=0.011)


# ── bank assets measured from dated flows (light-web-ledger.md §2.2) beside the worked example ───────────────

BANK, NO_RATE_DAY = "Wealth_DEMO_A", date(2026, 6, 30)      # RATES starts on 2026-08-31


def _bank_asset(db_path, *, flows=(), manual=None, currency="CNY", value=72_500.0, native=None) -> None:
    """A Financial Summary product outside the Returns accounts, valued at the end of 2026-09."""
    import duckdb

    with duckdb.connect(str(db_path)) as db:
        db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
                   "VALUES (?, 'Sample product', 'CN Bonds', TRUE)", [BANK])
        db.execute("INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, currency, "
                   "source_system, is_shadow, market_value_native) "
                   "VALUES ('2026-09-01', ?, 'Sample product', 1, ?, ?, 'Financial_Summary_Excel', FALSE, ?)",
                   [BANK, value, currency, native])
        for day, direction, amount, code in flows:
            db.execute("INSERT INTO manual_asset_flows (asset_id, flow_date, direction, amount, currency) "
                       "VALUES (?, ?, ?, ?, ?)", [BANK, day, direction, amount, code])
        if manual:
            db.execute("INSERT INTO manual_asset_pnl (asset_id, cost_basis_cny, realized_pnl_cny, as_of_date) "
                       "VALUES (?, ?, ?, ?)", [BANK, *manual])


def _parts(db_path, currency: str):
    """``(converter, the bank asset's engine record)``: what the bridge asks, without the headline total before it."""
    from src.database.connector import connect_readonly_with_retry
    from src.services.money.reporting import CurrencyChoice, build_context
    from src.services.pnl import Scope, compute_portfolio_pnl
    from src.services.pnl.bridge_in_r import BridgeInR

    db = connect_readonly_with_retry(str(db_path))
    try:
        ctx = build_context(db, CurrencyChoice(currency, "query"), usd_ready=True, today=TODAY)
        portfolio = compute_portfolio_pnl(db, scope=Scope(), ctx=ctx)
        conv = BridgeInR(db, ctx, float(portfolio.today_fx), start=T0)
        asset = next(a for a in portfolio.assets if a.asset_id == BANK)
        conv.pnl.asset(asset)                       # a flow record converts on first use: do it while db is open
        return conv, asset
    finally:
        db.close()


@pytest.mark.parametrize("currency", ["CNY", "USD"])
@pytest.mark.parametrize("flows,reason", [
    ([(date(2026, 10, 10), "opening", 50_000, "CNY")], "no_balance_since_opening"),
    ([(date(2026, 9, 15), "in", 5_000, "CNY")], "opening_required"),
])
def test_flows_that_measure_nothing_yet_leave_the_bridge_as_it_was(example_db, currency, flows, reason):
    """A product opened after the newest month end has no figure in either view. It adds 0, as in the headline
    total; in USD its reason used to make the whole bridge unavailable."""
    before = _bridge(example_db, currency, TODAY, include_non_rebalanceable=True)
    _bank_asset(example_db, flows=flows)
    conv, asset = _parts(example_db, currency)
    assert asset.flow_reason == reason
    assert conv.lifetime(asset) == 0.0 == conv.unknown_cost_realized(asset)
    body = _bridge(example_db, currency, TODAY, include_non_rebalanceable=True)
    assert body["available"] is True, body
    assert body["closing_error"] == 0.0 and body["lines"] == before["lines"]
    assert body["overview_lifetime"] == before["overview_lifetime"]


@pytest.mark.parametrize("asset,reason", [
    (dict(flows=[(NO_RATE_DAY, "opening", 70_000, "CNY")]), "missing_rate"),
    (dict(manual=(70_000, None, NO_RATE_DAY)), "missing_rate"),
    (dict(manual=(None, 1_450, NO_RATE_DAY)), "missing_rate"),
    (dict(manual=(70_000, None, T1), currency="USD", native=None), "missing_native"),
], ids=["flows", "logged-cost", "logged-profit-only", "no-native-value"])
def test_a_figure_that_cannot_be_converted_still_makes_the_usd_bridge_unavailable(example_db, asset, reason):
    """The CNY view has the figure, so 0 in USD would be a lie. Asked of ``lifetime`` itself as well: in the whole
    bridge the headline total refuses first and would hide a figure swallowed here."""
    from src.services.pnl.bridge_in_r import BridgeUnknown

    _bank_asset(example_db, **asset)
    conv, record = _parts(example_db, "USD")
    with pytest.raises(BridgeUnknown) as unknown:
        conv.lifetime(record)
    assert unknown.value.reason == reason
    assert _bridge(example_db, "USD", TODAY, include_non_rebalanceable=True) == {"available": False, "reason": reason}
    assert _bridge(example_db, "CNY", TODAY, include_non_rebalanceable=True)["available"] is True


@pytest.mark.parametrize("asset", [dict(flows=[(NO_RATE_DAY, "opening", 70_000, "CNY")]),
                                   dict(manual=(70_000, None, NO_RATE_DAY))], ids=["flows", "logged-cost"])
def test_the_value_of_a_cost_without_a_rate_is_unknown_not_the_market_value(example_db, asset):
    from src.services.pnl.bridge_in_r import BridgeUnknown

    _bank_asset(example_db, **asset)
    conv, record = _parts(example_db, "USD")
    with pytest.raises(BridgeUnknown):
        conv.value_now(record)


def test_a_usd_product_without_an_old_cny_rate_is_counted_once_in_usd(example_db):
    """$10,000 in and $12,000 out before the first stored rate, $10,000 left: gain $12,000, of which $2,000 is
    realized. CNY cannot say (no rate); USD can, and the $2,000 is inside the lifetime, not of unknown cost."""
    _bank_asset(example_db, currency="USD", native=10_000.0,
                flows=[(NO_RATE_DAY, "opening", 10_000, "USD"), (date(2026, 7, 31), "out", 12_000, "USD")])
    conv, asset = _parts(example_db, "USD")
    assert asset.lifetime_cny is None and conv.pnl.asset(asset).realized.value == 2_000
    assert conv.lifetime(asset) == 12_000 and conv.unknown_cost_realized(asset) == 0.0
    assert conv.value_now(asset) == 10_000
    body = _bridge(example_db, "USD", TODAY, include_non_rebalanceable=True)
    assert body["available"] is True, body
    assert (_line(body, "scope"), _line(body, "unknown_cost"), body["closing_error"]) == (12_000, 0.0, 0.0)
    assert body["overview_lifetime"] == pytest.approx(1765.52 + 12_000)
    assert _bridge(example_db, "CNY", TODAY, include_non_rebalanceable=True) == {
        "available": False, "reason": "missing_rate"}


@pytest.mark.parametrize("currency,profit", [("CNY", 1450.0), ("USD", 200.0)])
def test_a_profit_logged_without_a_cost_stays_in_the_same_line_in_both_views(example_db, currency, profit):
    """It has a lifetime (the profit) but no known cost: a guard on the cost alone would drop it in USD."""
    _bank_asset(example_db, manual=(None, 1_450, T1))
    body = _bridge(example_db, currency, TODAY, include_non_rebalanceable=True)
    assert (_line(body, "scope"), _line(body, "unknown_cost"), body["closing_error"]) == (profit, 0.0, 0.0)


# ── the Returns fixture: both views ──────────────────────────────────────────

@pytest.fixture(scope="module")
def returns_db(tmp_path_factory):
    return rf.build_db(tmp_path_factory.mktemp("bridge_in_r"))


@pytest.fixture
def client(returns_db, monkeypatch):
    return rf.client_for(monkeypatch, returns_db, paths=["/performance/lifetime-bridge", "/performance/returns",
                                                          "/performance/summary"])


def _get(client, path, currency, **params):
    resp = client.get(path, params={**params, "currency": currency})
    assert resp.status_code == 200, resp.text[:300]
    return resp.json()


@pytest.mark.parametrize("currency", ["CNY", "USD"])
def test_bridge_closes_and_reconciles_with_returns_and_the_summary(client, currency):
    """C2 item 6 and the escalation checks: returns_gain = Returns investment_gain (all time);
    Overview lifetime = /performance/summary total_lifetime_pl for the same scope; closing_error
    within the rounding of the lines (escalation bound: 1)."""
    body = _get(client, "/performance/lifetime-bridge", currency)
    assert body["available"] is True and body["reporting_currency"] == currency
    assert body["currency_meta"]["reason"] is None
    returns = _get(client, "/performance/returns", currency)
    assert body["returns_gain"] == pytest.approx(returns["investment_bridge"]["investment_gain"], abs=0.011)
    summary = _get(client, "/performance/summary", currency, include_non_rebalanceable="false")
    assert body["overview_lifetime"] == pytest.approx(summary["total_lifetime_pl"], abs=0.01)
    assert abs(body["closing_error"]) <= 0.05            # the lines are rounded one by one (USD: −0.01)
    assert body["usd_cny_today"] == fx.TODAY_RATE
    rows = {row["group"]: row for row in body["by_source"]}
    assert set(rows["outside"]) >= {"outside_scope", "fx_opening"}
    for row in rows.values():
        assert sum(row[k] for k in LINE_KEYS if k in row) + row.get("outside_scope", 0.0) == pytest.approx(
            row["overview_lifetime"], abs=0.03)


def _ce_cny_group(natives0, stored0, flows):
    """−CE in CNY of a USD group: V0 at its stored (workbook) rate, flows at their recorded rates."""
    v0 = float(sum(natives0))
    r0 = sum(stored0) / v0
    return exact(v0, r0, v0, fx.TODAY_RATE, [(native, amount_cny / native) for native, amount_cny in flows])


def test_cny_view_usd_groups_fx_terms_are_minus_the_currency_effect(client):
    """C2 item 7, CNY view: the USD groups (E = USD ≠ R) with the natives and rates the bridge used."""
    rows = {r["group"]: r for r in _get(client, "/performance/lifetime-bridge", "CNY")["by_source"]}
    w0 = rf.workbook_rate(rf.LABELS[0])
    flows = {f[0]: (f[4], round(f[4] * fx.path_rate(f[1]), 2)) for f in rf.FLOWS}
    us = _ce_cny_group([rf.BROKER_USD[0]], [round(rf.BROKER_USD[0] * w0, 2)], [flows["R2"]])
    rsu = _ce_cny_group([rf.RSU_USD[0]], [round(rf.RSU_USD[0] * w0, 2)], [flows["R3"]])
    for group, calc in (("us", us), ("rsu", rsu)):
        assert rows[group]["fx_opening"] != 0.0
        assert rows[group]["fx_flows"] + rows[group]["fx_opening"] == pytest.approx(-calc.currency_effect, abs=0.011)
    for group in ("cn", "gold", "outside"):
        assert rows[group]["fx_opening"] == 0.0               # exposure = R


def test_usd_view_cny_group_fx_terms_are_minus_the_currency_effect(client):
    """C2 item 7, USD view: the CNY fund group at u(t) ÷; the USD groups have no currency terms."""
    rows = {r["group"]: r for r in _get(client, "/performance/lifetime-bridge", "USD")["by_source"]}
    t0 = rf.month_end(rf.LABELS[0])
    cny_flows = [(f[4], 1 / fx.path_rate(f[1])) for f in rf.FLOWS if f[3] == "CNY"]
    calc = exact(float(rf.FUND_CNY[0]), 1 / fx.path_rate(t0), float(rf.FUND_CNY[-1]), 1 / fx.TODAY_RATE, cny_flows)
    assert rows["cn"]["fx_flows"] + rows["cn"]["fx_opening"] == pytest.approx(-calc.currency_effect, abs=0.011)
    for group in ("us", "rsu"):
        assert rows[group]["fx_flows"] == 0.0 and rows[group]["fx_opening"] == 0.0


# HEAD (before 5c-3) CNY lines of the Returns fixture, from the golden captured at 0519129e.
HEAD_CNY = {"us": {"fx": 265.39, "before_window": -2399.7}, "rsu": {"fx": 314.92, "before_window": 21060.09},
            "cn": {"fx": 0.0, "before_window": 38000.0}}


def test_cny_view_moves_only_between_fx_and_before_window(client):
    """A USD group open at the window start: in CNY the opening value's rate move leaves
    before_window for fx (fx_opening); the sum, fx_flows and every other line are as at HEAD."""
    body = _get(client, "/performance/lifetime-bridge", "CNY")
    rows = {r["group"]: r for r in body["by_source"]}
    for group, head in HEAD_CNY.items():
        row = rows[group]
        assert row["fx_flows"] == head["fx"]
        assert row["fx_flows"] + row["fx_opening"] + row["before_window"] == pytest.approx(
            head["fx"] + head["before_window"], abs=0.011)
    assert _line(body, "fx") + _line(body, "before_window") == pytest.approx(580.31 + 56660.39, abs=0.011)
    assert (body["overview_lifetime"], body["returns_gain"], _line(body, "to_today"), _line(body, "remainder")) == (
        10820.0, 20181.41, -89822.11, 23220.0)


# ── all or nothing in USD (A7.4) ─────────────────────────────────────────────

def _drop_rates_near_t0(db, *, with_rates: bool = True) -> None:
    rf.seed_returns(db, with_rates=with_rates)
    t0 = rf.month_end(rf.LABELS[0])
    db.execute("DELETE FROM fx_daily WHERE pair = 'USDCNY' AND date BETWEEN ? AND ?",
               [date(t0.year, t0.month, 20), t0])


def _drop_broker_native(db, *, with_rates: bool = True) -> None:
    """The opening month's broker column keeps its CNY value but loses its ``_USD`` sibling
    (``original_amount`` is NOT NULL in the schema, so a native goes missing here)."""
    from src.financial_analysis.twr import _input_fingerprint, _valuation_fingerprint

    rf.seed_returns(db, with_rates=with_rates)
    data = rf.payload(0)
    data.pop(rf.BROKER + "_USD")
    db.execute("UPDATE balance_sheet_monthly SET payload = ? WHERE snapshot_date = ?",
               [json.dumps(data, ensure_ascii=False), rf.LABELS[0]])
    start, end = rf.month_end(rf.LABELS[0]), rf.month_end(rf.LABELS[-1])
    db.execute("UPDATE investment_twr_source SET valuation_sha256 = ? WHERE id = 1",
               [_valuation_fingerprint(db, start, end)])
    db.execute("UPDATE investment_twr_source SET input_fingerprint = ? WHERE id = 1",
               [_input_fingerprint(db, start, end)])


@pytest.mark.parametrize("seed,reason", [(_drop_rates_near_t0, "missing_rate"), (_drop_broker_native, "missing_native")])
def test_usd_bridge_is_all_or_nothing(tmp_path, monkeypatch, seed, reason):
    client = rf.client_for(monkeypatch, rf.build_db(tmp_path, seed=seed), paths=["/performance/lifetime-bridge"])
    usd = _get(client, "/performance/lifetime-bridge", "USD")
    assert usd["reporting_currency"] == "USD"
    assert {k: usd[k] for k in ("available", "reason")} == {"available": False, "reason": reason}
    assert _get(client, "/performance/lifetime-bridge", "CNY")["available"] is True   # CNY unaffected


def test_thresholds_are_converted_into_r():
    """§A9 item 6: the ¥5,000 / ¥1,000 constants ÷ u_today in USD; a $200 month is named at 7.25."""
    item_min = 1000.0 / 7.25
    items = itemise_months({"2026-03": 200.0, "2026-04": 50.0}, item_min)
    assert {"month": "2026-03", "amount": 200.0, "kind": "money_in_gap"} in items
    g = dict(lifetime=700.0, value_now=0.0, v_start=0.0, v_end=0.0, v_last=0.0, flows_window=0.0,
             flows_post_end=0.0, flows_post_last=0.0, flows_dated_all=0.0, flows_today_all=0.0,
             ledger_pre=0.0, ledger_all=0.0, monthly_flows={}, monthly_ledger={})
    assert bridge_group(g)["items"] is None                                   # ¥700 < ¥5,000
    assert bridge_group(g, threshold=5000 / 7.25, item_min=item_min)["items"] is not None  # $700 ≥ $689.66
