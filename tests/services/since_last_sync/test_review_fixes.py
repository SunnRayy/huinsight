"""Since last sync: the review fixes of 2026-12-19 (money-market cash, trades from the trades,
the self-check, the audit id, scoped insurance note, names, one line per fund)."""
from __future__ import annotations

import json
from datetime import date, datetime

import pytest

from tests.services.since_last_sync.test_since_last_sync import (
    body, assets, causes, usd, rate_path, _registry, holding, sync_row, _metrics, _snapshot, trade, D0, D1, START, END, TODAY,
)
def test_a_money_market_fund_accrues_as_balances_not_market(two_syncs):
    """D4: a money-market fund's units grow at a NAV of 1; that growth is a balance move."""
    two_syncs.execute("UPDATE asset_registry SET asset_class = 'Money Market' WHERE canonical_id = 'CN_FUND_A'")
    fund = assets(body(two_syncs))["CN_FUND_A"]
    assert fund["market"] is None and fund["balances"] == 500.0 and fund["trades"] == 0.0


def test_trades_come_from_the_trades_themselves(two_syncs):
    """No trade in the window → trades exactly 0, never a rounding leftover."""
    rows = assets(body(two_syncs, ctx=usd(two_syncs)))
    assert rows["CN_FUND_A"]["trades"] == 0.0 and rows["QDII_FUND"]["trades"] == 0.0
    assert causes(body(two_syncs))["trades"]["asset_count"] == 4  # VTI, BND, SGOV and the cash row


def test_not_attributed_catches_a_part_that_does_not_add_up(two_syncs, monkeypatch):
    """The self-check works: a wrong part leaves a residual and raises bridge_gap."""
    import src.services.since_last_sync.bridge as bridge
    real = bridge._flow_value  # the group's flows feed the cash row's trades; nothing else offsets them
    monkeypatch.setattr(bridge, "_flow_value", lambda flows: (real(flows) or 0.0) + 5_000.0)
    b = body(two_syncs)  # two exact groups in scope (US brokers, fund platform): 2 × 5,000 unexplained
    assert b["net_worth"]["not_attributed"] == pytest.approx(-10_000.0, abs=0.05)
    assert "bridge_gap" in b["problems"]


def test_the_end_point_names_its_audit_row(two_syncs):
    two_syncs.execute("UPDATE sync_metrics_log SET metrics = json_merge_patch(metrics, ?) WHERE id = "
                      "(SELECT MAX(id) FROM sync_metrics_log)", [json.dumps({"sync_audit_id": "audit-42"})])
    b = body(two_syncs)
    assert b["end"]["sync_audit_id"] == "audit-42" and b["start"]["sync_audit_id"] is None


def test_unrecorded_insurance_is_named_only_where_it_counts(db):
    rate_path(db, date(2026, 10, 1), TODAY, 6.70, -0.005)
    _registry(db)
    db.execute("INSERT INTO taxonomy_classes (id, name, is_rebalanceable) VALUES (900, 'Insurance', FALSE)")
    holding(db, TODAY, "INS_POLICY", "Insurance_Excel", qty=1, native=31_000.0, currency="CNY")
    sync_row(db, datetime(2026, 11, 9, 8), _metrics(_snapshot(D0, 6.65, START, insurance=False), 160_000.0, 20_000.0))
    sync_row(db, datetime(2026, 11, 16, 8), _metrics(_snapshot(D1, 6.60, END), 162_000.0, 21_500.0))
    assert causes(body(db))["constant_value"]["reason"] is None
    assert causes(body(db, all_assets=True))["constant_value"]["reason"] == "not_recorded"


def test_qdii_and_insurance_lines_carry_their_names(two_syncs):
    rows = assets(body(two_syncs, all_assets=True))
    assert rows["QDII_FUND"]["name"] == "QDII_FUND"  # holdings name of the synthetic row (= its id here)
    two_syncs.execute("UPDATE holdings SET asset_name = 'Policy A' WHERE asset_id = 'INS_POLICY'")
    assert assets(body(two_syncs, all_assets=True))["INS_POLICY"]["name"] == "Policy A"


def test_a_fund_reclassified_out_of_qdii_is_not_counted_twice(two_syncs):
    two_syncs.execute("UPDATE asset_registry SET asset_class = 'CN Equity' WHERE canonical_id = 'QDII_FUND'")
    trade(two_syncs, date(2026, 11, 12), "QDII_FUND", "buy", 100, 1.0, -100.0, source="CN_Fund_Excel", currency="CNY")
    nw = body(two_syncs)["net_worth"]
    assert [a["asset_id"] for a in nw["assets"]].count("QDII_FUND") == 1
