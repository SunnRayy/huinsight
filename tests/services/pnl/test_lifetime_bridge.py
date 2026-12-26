"""Lifetime P&L bridge arithmetic (audit 2026-11-08 issue 6); keys as renamed in WS-5c-3
(field-renames-cny.md rows 14-21). The reporting-currency tests are in test_lifetime_bridge_in_r.py."""
import pytest

from src.services.pnl.bridge import UNEXPLAINED_THRESHOLD_CNY, bridge_group, itemise_months


def _group(**kw):
    g = dict(lifetime=0.0, value_now=0.0, v_start=0.0, v_end=0.0, v_last=0.0, flows_window=0.0,
             flows_post_end=0.0, flows_post_last=0.0, flows_dated_all=0.0, flows_today_all=0.0,
             ledger_pre=0.0, ledger_all=0.0, monthly_flows={}, monthly_ledger={})
    g.update(kw)
    return g


def _lines_sum(out):
    return sum(out[k] for k in ("returns_gain", "after_window", "to_today", "fx_flows", "fx_opening",
                                "before_window", "remainder"))


def test_usd_source_fx_line_explains_the_whole_gap():
    # $1,000 deposited at 7.0, worth $1,100 at 6.5 today; no other differences.
    g = _group(lifetime=(1100 - 1000) * 6.5, value_now=1100 * 6.5, v_end=1100 * 6.5, v_last=1100 * 6.5,
               flows_window=7000.0, flows_dated_all=7000.0, flows_today_all=6500.0,
               ledger_all=6500.0, monthly_flows={"2026-01": 6500.0}, monthly_ledger={"2026-01": 6500.0})
    out = bridge_group(g)
    assert out["returns_gain"] == pytest.approx(150.0)    # 7150 − 7000
    assert out["fx_flows"] == pytest.approx(500.0)              # money in counted 500 lower today
    assert out["remainder"] == pytest.approx(0.0)
    assert _lines_sum(out) == pytest.approx(out["overview_lifetime"])
    assert out["items"] is None


def test_before_window_gain_and_after_window_moves():
    g = _group(lifetime=300.0, value_now=1300.0, v_start=1050.0, v_end=1200.0, v_last=1250.0,
               flows_dated_all=0.0, flows_today_all=0.0, ledger_pre=1000.0, ledger_all=1000.0)
    out = bridge_group(g)
    assert out["before_window"] == 50.0
    assert out["returns_gain"] == 150.0
    assert out["after_window"] == 50.0
    assert out["to_today"] == 50.0
    assert out["remainder"] == 0.0


def test_large_remainder_is_itemised_and_items_add_up():
    # Returns books a 5,646 contribution in March the ledger nets to zero (gross vs net vest).
    g = _group(lifetime=1000.0, flows_window=4646.0, flows_dated_all=4646.0, flows_today_all=4646.0,
               ledger_all=-1000.0, monthly_flows={"2026-03": 5646.0, "2026-04": -1000.0},
               monthly_ledger={"2026-03": 0.0, "2026-04": -1000.0})
    out = bridge_group(g)
    assert out["remainder"] == pytest.approx(5646.0)
    assert out["remainder"] >= UNEXPLAINED_THRESHOLD_CNY
    assert {"month": "2026-03", "amount": 5646.0, "kind": "money_in_gap"} in out["items"]
    assert sum(i["amount"] for i in out["items"]) == pytest.approx(out["remainder"])
    assert _lines_sum(out) == pytest.approx(out["overview_lifetime"])


def test_itemise_names_big_months_merges_timing_and_pools_small():
    items = itemise_months({"2026-03": 37633.0, "2026-06": -6900.0, "2026-07": 6890.0, "2026-08": 40.0, "2026-09": -300.0})
    big = [i for i in items if i["kind"] == "money_in_gap"]
    timing = [i for i in items if i["kind"] == "timing"]
    small = [i for i in items if i["kind"] == "smaller_differences"]
    assert big == [{"month": "2026-03", "amount": 37633.0, "kind": "money_in_gap"}]
    assert timing[0]["month"] == "2026-06→2026-07" and timing[0]["net"] == -10.0
    assert small[0]["amount"] == pytest.approx(-10.0 + 40.0 - 300.0)
    assert sum(i["amount"] for i in items) == pytest.approx(37633.0 - 6900 + 6890 + 40 - 300)


def test_overview_fx_effect_is_the_bridge_fx_quantity():
    """usd_flow_fx_effect = Σ (dated CNY − native × today) over flows after the window start,
    the same sum build_lifetime_bridge splits into flows_dated_all − flows_today_all (fx_flows)."""
    import duckdb
    from src.services.pnl.bridge import usd_flow_fx_effect
    con = duckdb.connect(":memory:")
    assert usd_flow_fx_effect(con.execute("CREATE TABLE investment_twr_source(id INT, coverage_start DATE)")
                              or con, 6.5) is None
    con.execute("INSERT INTO investment_twr_source VALUES (1, '2019-11-30')")
    con.execute("CREATE TABLE investment_external_flows(event_date DATE, amount_cny DECIMAL(20,2), "
                "original_amount DECIMAL(20,2), original_currency VARCHAR)")
    con.execute("INSERT INTO investment_external_flows VALUES ('2020-01-10', 700, 100, 'USD'), "
                "('2021-01-10', -360, -50, 'USD'), ('2020-01-10', 999, 999, 'CNY'), ('2019-11-30', 70, 10, 'USD')")
    assert usd_flow_fx_effect(con, 6.5) == pytest.approx((700 - 650) + (-360 + 325))


def _asset(**kw):
    from src.services.pnl.models import AssetPnL, Treatment
    base = dict(asset_id="US_STK_QQQ", name=None, top_class="Equity", sub_class="US Equity",
                source_system="Schwab_CSV", currency="USD", treatment=Treatment.traded,
                realized_cny=0.0, return_pct=None, unrealized_current_lots_pct=None,
                first_acquired=None, has_manual_data=False)
    base.update(kw)
    return AssetPnL(**base)


def test_overview_value_pairs_with_price_based_lifetime():
    """Program DCY WS-3b (fx-effect.md A6): lifetime is price-based, so the bridge's
    'Overview valuation' is cost + unrealized — a USD position at native × today's rate —
    not the stored CNY value, whose valuation rate can differ. Before WS-3b both were
    value-based (lifetime = stored value − cost) and the pairing held the same way.

    10 shares bought at $450 (flow dated at 7.0), price $500, stored at 7.2 (¥36,000), today 7.1.
    """
    from src.services.pnl.bridge import overview_value
    qqq = _asset(market_value_cny=36000.0, cost_basis_cny=4500 * 7.1, unrealized_cny=50 * 10 * 7.1,
                 lifetime_cny=50 * 10 * 7.1)
    assert overview_value(qqq) == pytest.approx(5000 * 7.1)                      # not 36,000
    assert qqq.lifetime_cny == pytest.approx(overview_value(qqq) - 4500 * 7.1)  # identity, today's rate
    unknown = _asset(market_value_cny=1000.0, cost_basis_cny=None, unrealized_cny=None, lifetime_cny=None)
    assert overview_value(unknown) == 1000.0                                    # stored value kept

    # The workbook values the account at 7.1 too: the bridge closes with no remainder.
    g = _group(lifetime=qqq.lifetime_cny, value_now=overview_value(qqq), v_end=35500.0, v_last=35500.0,
               flows_window=31500.0, flows_dated_all=31500.0, flows_today_all=31950.0, ledger_all=31950.0)
    out = bridge_group(g)
    assert out["to_today"] == pytest.approx(0.0)
    assert out["fx_flows"] == pytest.approx(-450.0)
    assert out["remainder"] == pytest.approx(0.0)
    # Pairing price-based lifetime with the stored value would leak the 7.2-vs-7.1 gap.
    leaky = bridge_group({**g, "value_now": 36000.0})
    assert leaky["remainder"] == pytest.approx(-500.0)


def test_unknown_cost_realized_is_the_bridge_line_the_summary_counts():
    """BACKLOG C12 (the owner 12-05: show it as a line). The Overview total counts the realized gain of an asset of
    unknown cost (lifetime None); the per-asset lifetime does not, so the bridge carries it as its own line."""
    from types import SimpleNamespace

    from src.services.money.holdings_value import RValue
    from src.services.pnl.bridge_in_r import BridgeInR, BridgeUnknown

    gold = _asset(asset_id="ALTS_GOLD", market_value_cny=60000.0, realized_cny=4800.5, cost_basis_cny=None, unrealized_cny=None,
                  lifetime_cny=None)
    known = _asset(market_value_cny=3000.0, cost_basis_cny=2400.0, unrealized_cny=600.0, realized_cny=900.0,
                   lifetime_cny=1500.0)
    cny = SimpleNamespace(identity=True)
    assert BridgeInR.unknown_cost_realized(cny, gold) == 4800.5
    assert BridgeInR.unknown_cost_realized(cny, known) == 0.0          # already inside its lifetime
    usd = SimpleNamespace(identity=False, pnl=SimpleNamespace(asset=lambda a: SimpleNamespace(
        realized=RValue(708.7), lifetime=RValue(None))))
    assert BridgeInR.unknown_cost_realized(usd, gold) == 708.7
    broken = SimpleNamespace(identity=False, pnl=SimpleNamespace(asset=lambda a: SimpleNamespace(
        realized=RValue(None, "missing_rate"), lifetime=RValue(None))))
    with pytest.raises(BridgeUnknown):
        BridgeInR.unknown_cost_realized(broken, gold)
