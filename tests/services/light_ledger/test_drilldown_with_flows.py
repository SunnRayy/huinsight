"""The headline drill-downs (headline-drilldown.md) list a flow-tracked bank asset where the headline counts it.

The headline asks ``PnlInR`` whether a cost or a return is known in the served currency; a drill-down that asked the
CNY record instead would put the asset under "no cost" and stop adding up to the figure it explains."""
from __future__ import annotations

import pytest

from src.services.drilldown import build_lifetime_gain_drilldown, build_unrealized_pnl_drilldown
from tests.services.light_ledger import _fixture as f
from tests.services.light_ledger._fixture import BOND, WEALTH

pytestmark = pytest.mark.critical


def _both(db, currency="CNY", period="all_time"):
    ctx = f.context(db, currency)
    return (build_lifetime_gain_drilldown(db, period=period, ctx=ctx),
            build_unrealized_pnl_drilldown(db, period=period, ctx=ctx))


def _bucket_ids(body):
    return {row["asset_id"] for bucket in body["buckets"].values() for row in bucket["assets"]}


def test_a_usd_product_is_costed_in_the_usd_view_when_its_cny_cost_has_no_rate(db):
    f.balances(db, BOND, [("2025-06", 70_000), ("2026-05", 71_400)])
    f.flow(db, BOND, "2025-06-30", "opening", 10_000, "USD")          # before the first stored rate
    gain, unrealized = _both(db, "USD")
    for body in (gain, unrealized):
        assert body["reconciliation"]["reconciled"] is True, body["reconciliation"]
        assert body["uncosted_assets"] == []
    assert [row["asset_id"] for row in gain["assets"]] == [BOND] and _bucket_ids(unrealized) == {BOND}


def test_a_cost_without_a_rate_is_unknown_in_both_the_headline_and_the_rows(db):
    f.balances(db, BOND, [("2025-06", 70_000), ("2026-05", 71_400)])
    f.flow(db, BOND, "2025-06-30", "opening", 10_000, "USD")
    gain, unrealized = _both(db)
    assert gain["headline"]["lifetime_pl"] is None and unrealized["headline"]["unrealized_pl"] is None
    assert gain["uncosted_assets"] == [] == unrealized["uncosted_assets"]
    assert gain["assets"][0]["lifetime"] is None and gain["assets"][0]["lifetime_reason"] == "missing_rate"
    assert _bucket_ids(unrealized) == {BOND}


def test_a_period_gain_from_flows_is_a_measured_asset_not_one_without_a_cost(db):
    f.balances(db, WEALTH, [("2025-05", 100_000), ("2026-05", 153_000)])
    f.flow(db, WEALTH, "2025-05-31", "opening", 100_000)
    f.flow(db, WEALTH, "2026-03-10", "in", 50_000)
    gain, _ = _both(db, period="last_12m")
    assert gain["reconciliation"]["reconciled"] is True and gain["headline"]["lifetime_pl"] == 3_000
    assert [(r["asset_id"], r["unrealized"], r["realized"]) for r in gain["assets"]] == [(WEALTH, 0, 3_000)]
    assert gain["uncosted_assets"] == []


def test_a_flow_asset_without_a_balance_stays_under_no_cost(db):
    f.balances(db, WEALTH, [("2026-04", 100_000)])
    f.flow(db, WEALTH, "2026-06-10", "opening", 120_000)
    gain, unrealized = _both(db)
    assert [r["asset_id"] for r in gain["uncosted_assets"]] == [WEALTH]
    assert [r["asset_id"] for r in unrealized["uncosted_assets"]] == [WEALTH]
