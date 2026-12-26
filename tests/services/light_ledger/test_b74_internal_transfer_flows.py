"""B74 — per-dated-flow and covered-month ``internal_transfer`` tagging, visibility, and cleanup."""
from __future__ import annotations

from datetime import date

import pytest

from src.services.attribution_read_in_r import SummaryFlows
from src.services.light_ledger.flow_feed import FlowFeed
from src.services.light_ledger.manual_flows import create_flow, delete_flow, update_flow
from src.services.light_ledger.manual_flows_view import manual_flows_payload
from src.services.north_star_flows import (
    contribution_metrics,
    contributions_summary,
    flow_contamination_status,
    list_classified_flows,
    list_unclassified_flows,
    tag_flow_manual,
    tag_flows_bulk,
    untag_flows,
)
from tests.services.light_ledger import _fixture as f
from tests.services.light_ledger._fixture import DEPOSIT


@pytest.fixture
def tracked_two_flows(db):
    """Deposit opened at end of Feb, with two dated flows in March (+20k and +5k) and one in April (+9k)."""
    f.balances(db, DEPOSIT, [("2026-02", 80_000), ("2026-03", 105_050), ("2026-04", 114_100)])
    opening_id = f.flow(db, DEPOSIT, "2026-02-28", "opening", 80_000)
    flow_a = f.flow(db, DEPOSIT, "2026-03-10", "in", 20_000)
    flow_b = f.flow(db, DEPOSIT, "2026-03-20", "in", 5_000)
    flow_c = f.flow(db, DEPOSIT, "2026-04-09", "in", 9_000)
    return db, opening_id, flow_a, flow_b, flow_c


def _monthly(db, ctx):
    return {m["month"]: m["amount"] for m in contribution_metrics(db, ctx=ctx)["monthly_series"]}


def test_per_flow_internal_tag_excludes_only_tagged_flow_across_reports(tracked_two_flows):
    db, opening_id, flow_a, flow_b, flow_c = tracked_two_flows
    ctx = f.context(db)

    before_pnl = manual_flows_payload(db, ctx, DEPOSIT)["assets"][0]["pnl"]
    res = tag_flow_manual(db, "manual_asset_flows", str(flow_a), "internal_transfer", note="from own deposit", ctx=ctx)
    assert res["source_table"] == "manual_asset_flows"
    assert res["source_row_key"] == str(flow_a)
    assert res["classification"] == "internal_transfer"
    assert res["amount"] == 0.0

    # Sibling flow_b in the SAME month still counts; flow_a moves to internal_transfer.
    assert _monthly(db, ctx) == {"2026-03": 5_000, "2026-04": 9_000}
    summary = contributions_summary(db, ctx=ctx)
    assert summary["by_classification"] == {
        "external_contribution": 14_000, "internal_transfer": 20_000, "income_reinvested": 0,
    }
    # Attribution SummaryFlows matches in both CNY and USD views.
    assert SummaryFlows(db, ctx).month(date(2026, 3, 1), date(2026, 4, 1))[0] == {
        "external_in": 5_000, "external_out": 0, "net_external": 5_000,
    }
    assert SummaryFlows(db, f.context(db, "USD")).month(date(2026, 3, 1), date(2026, 4, 1))[0]["net_external"] == (
        pytest.approx(5_000 / 7, abs=0.01)
    )

    # Asset P&L is unchanged; payload exposes exact internal_tag_source provenance.
    asset = manual_flows_payload(db, ctx, DEPOSIT)["assets"][0]
    assert asset["pnl"] == before_pnl
    rows_by_id = {r["id"]: r for r in asset["flows"]}
    assert (rows_by_id[opening_id]["contribution_reason"], rows_by_id[opening_id]["internal_tag_source"]) == (
        "opening_balance", None,
    )
    assert (rows_by_id[flow_a]["contribution_counted"], rows_by_id[flow_a]["contribution_reason"],
            rows_by_id[flow_a]["internal_tag_source"]) == (False, "internal_transfer_tag", "flow")
    assert (rows_by_id[flow_b]["contribution_counted"], rows_by_id[flow_b]["contribution_reason"],
            rows_by_id[flow_b]["internal_tag_source"]) == (True, None, None)

    # Unclassified / contamination universe is completely unaffected by dated flows.
    assert list_unclassified_flows(db, ctx=ctx) == []
    assert flow_contamination_status(db, ctx=ctx)["unclassified_count"] == 0


def test_per_flow_only_month_counts_as_zero_in_summary_flows(db):
    f.balances(db, DEPOSIT, [("2026-02", 80_000), ("2026-03", 100_050)])
    f.flow(db, DEPOSIT, "2026-02-28", "opening", 80_000)
    flow_id = f.flow(db, DEPOSIT, "2026-03-12", "in", 20_000)
    tag_flow_manual(db, "manual_asset_flows", str(flow_id), "internal_transfer")

    for currency in ("CNY", "USD"):
        assert SummaryFlows(db, f.context(db, currency)).month(date(2026, 3, 1), date(2026, 4, 1))[0] == {
            "external_in": 0, "external_out": 0, "net_external": 0,
        }


def test_per_flow_internal_tag_excluded_from_before_after_impact(db):
    f.balances(db, DEPOSIT, [("2026-01", 50_000), ("2026-02", 80_000), ("2026-03", 100_050)])
    f.tag(db, DEPOSIT, "2026-02", "external_contribution", 30_000)
    f.tag(db, DEPOSIT, "2026-03", "external_contribution", 20_050)
    f.flow(db, DEPOSIT, "2026-03-05", "opening", 80_000)
    flow_id = f.flow(db, DEPOSIT, "2026-03-12", "in", 20_000)

    before = manual_flows_payload(db, f.context(db), DEPOSIT)["assets"][0]["before_after_impact"]
    assert (before["prior_contribution_total"], before["projected_contribution_total"]) == (50_050, 50_000)

    tag_flow_manual(db, "manual_asset_flows", str(flow_id), "internal_transfer")
    after = manual_flows_payload(db, f.context(db), DEPOSIT)["assets"][0]["before_after_impact"]
    # Prior had Feb (30k) + Mar (20.05k) = 50.05k; projected preserves Feb (30k) + Mar internal flow (0) = 30k.
    assert (after["prior_contribution_total"], after["projected_contribution_total"]) == (50_050, 30_000)


def test_covered_month_can_be_tagged_internal_after_opening_and_remains_visible_and_removable(tracked_two_flows):
    db, _opening, flow_a, flow_b, _flow_c = tracked_two_flows
    ctx = f.context(db)
    march_key = f"fscash:{DEPOSIT}|2026-03"

    # Non-internal tags on a covered post-opening month are still refused.
    with pytest.raises(LookupError):
        tag_flow_manual(db, "fs_cash_delta", march_key, "external_contribution")

    # Tagging the covered post-opening month as internal_transfer succeeds after opening.
    tagged = tag_flow_manual(db, "fs_cash_delta", march_key, "internal_transfer", ctx=ctx)
    assert tagged["classification"] == "internal_transfer" and tagged["amount"] == 0.0

    # Covered month does NOT show up in unclassified, DOES show up in classified with its real delta.
    assert list_unclassified_flows(db, ctx=ctx) == []
    classified = list_classified_flows(db, ctx=ctx)
    assert len(classified) == 1
    assert classified[0]["source_table"] == "fs_cash_delta"
    assert classified[0]["source_row_key"] == march_key
    assert classified[0]["amount"] == 25_050.0
    assert classified[0]["orphaned"] is False

    # No double counting in contributions_summary: internal_transfer counts the dated flows (25k), not the replaced month tag too.
    summary = contributions_summary(db, ctx=ctx)
    assert summary["by_classification"]["internal_transfer"] == 25_000
    assert summary["by_classification"]["external_contribution"] == 9_000

    # Provenance on dated flows is "month"; untagging removes it cleanly.
    flows = {r["id"]: r for r in manual_flows_payload(db, ctx, DEPOSIT)["assets"][0]["flows"]}
    assert flows[flow_a]["internal_tag_source"] == "month"
    assert flows[flow_b]["internal_tag_source"] == "month"

    assert untag_flows(db, [{"source_table": "fs_cash_delta", "source_row_key": march_key}]) == {"deleted": 1}
    assert list_classified_flows(db, ctx=ctx) == []
    assert _monthly(db, ctx) == {"2026-03": 25_000, "2026-04": 9_000}


def test_flow_tag_precedence_over_month_tag(tracked_two_flows):
    db, _opening, flow_a, flow_b, _flow_c = tracked_two_flows
    march_key = f"fscash:{DEPOSIT}|2026-03"
    tag_flow_manual(db, "fs_cash_delta", march_key, "internal_transfer")
    tag_flow_manual(db, "manual_asset_flows", str(flow_a), "internal_transfer")

    feed = FlowFeed(db)
    flows_map = {fl.id: fl for fl in feed.tracking[DEPOSIT].flows}
    assert feed.internal_tag_source(DEPOSIT, flows_map[flow_a]) == "flow"
    assert feed.internal_tag_source(DEPOSIT, flows_map[flow_b]) == "month"

    untag_flows(db, [{"source_table": "manual_asset_flows", "source_row_key": str(flow_a)}])
    assert FlowFeed(db).internal_tag_source(DEPOSIT, flows_map[flow_a]) == "month"


def test_list_classified_flows_includes_manual_flows_in_cny_and_usd_and_handles_orphans(db):
    f.balances(db, DEPOSIT, [("2026-02", 80_000), ("2026-03", 100_050)])
    f.flow(db, DEPOSIT, "2026-02-28", "opening", 80_000)
    in_id = f.flow(db, DEPOSIT, "2026-03-10", "in", 14_000)
    out_id = f.flow(db, DEPOSIT, "2026-03-15", "out", 7_000)
    tag_flow_manual(db, "manual_asset_flows", str(in_id), "internal_transfer")
    tag_flow_manual(db, "manual_asset_flows", str(out_id), "internal_transfer")

    cny_rows = {r["source_row_key"]: r for r in list_classified_flows(db, ctx=f.context(db, "CNY"))}
    assert cny_rows[str(in_id)]["transaction_type"] == "manual_flow_in"
    assert cny_rows[str(in_id)]["amount"] == 14_000.0
    assert cny_rows[str(in_id)]["asset_id"] == DEPOSIT
    assert cny_rows[str(in_id)]["asset_name"] == f"Sample {DEPOSIT}"
    assert cny_rows[str(in_id)]["orphaned"] is False
    assert cny_rows[str(out_id)]["transaction_type"] == "manual_flow_out"
    assert cny_rows[str(out_id)]["amount"] == -7_000.0

    usd_rows = {r["source_row_key"]: r for r in list_classified_flows(db, ctx=f.context(db, "USD"))}
    assert usd_rows[str(in_id)]["amount"] == 2_000.0
    assert usd_rows[str(out_id)]["amount"] == -1_000.0

    # Simulate an out-of-band delete leaving an orphaned tag -> still surfaced with orphaned=True.
    db.execute("DELETE FROM manual_asset_flows WHERE id = ?", [out_id])
    orphan = next(r for r in list_classified_flows(db, ctx=f.context(db)) if r["source_row_key"] == str(out_id))
    assert orphan["orphaned"] is True and orphan["amount"] is None and orphan["asset_id"] is None


def test_delete_and_update_flow_maintain_manual_flow_tags(db):
    f.balances(db, DEPOSIT, [("2026-02", 80_000), ("2026-03", 100_050), ("2026-04", 100_100)])
    create_flow(db, {"asset_id": DEPOSIT, "flow_date": "2026-02-28", "direction": "opening", "amount": 80_000})
    created = create_flow(db, {"asset_id": DEPOSIT, "flow_date": "2026-03-10", "direction": "in", "amount": 20_000})["flow"]
    tag_flow_manual(db, "manual_asset_flows", str(created["id"]), "internal_transfer")

    # Updating the date keeps cash_flow_tags.flow_date in sync.
    update_flow(db, created["id"], {**created, "flow_date": "2026-04-05"})
    tag_date = db.execute(
        "SELECT flow_date FROM cash_flow_tags WHERE source_table = 'manual_asset_flows' AND source_row_key = ?",
        [str(created["id"])],
    ).fetchone()[0]
    assert tag_date == date(2026, 4, 5)

    # Deleting the flow removes the matching cash_flow_tags row in the same transaction (no orphan).
    delete_flow(db, created["id"])
    remaining = db.execute(
        "SELECT COUNT(*) FROM cash_flow_tags WHERE source_table = 'manual_asset_flows' AND source_row_key = ?",
        [str(created["id"])],
    ).fetchone()[0]
    assert remaining == 0
    assert list_classified_flows(db, ctx=f.context(db)) == []


def test_tag_flow_manual_and_bulk_validation_for_manual_flows(tracked_two_flows):
    db, opening_id, flow_a, flow_b, _flow_c = tracked_two_flows
    with pytest.raises(LookupError):
        tag_flow_manual(db, "manual_asset_flows", "999999", "internal_transfer")
    with pytest.raises(LookupError):
        tag_flow_manual(db, "manual_asset_flows", "not-an-int", "internal_transfer")
    with pytest.raises(ValueError):
        tag_flow_manual(db, "manual_asset_flows", str(opening_id), "internal_transfer")
    with pytest.raises(ValueError):
        tag_flow_manual(db, "manual_asset_flows", str(flow_a), "external_contribution")
    with pytest.raises(ValueError):
        tag_flows_bulk(db, [{"source_table": "manual_asset_flows", "source_row_key": str(flow_a)}], "external_contribution")

    bulk = tag_flows_bulk(
        db,
        [
            {"source_table": "manual_asset_flows", "source_row_key": str(flow_a)},
            {"source_table": "manual_asset_flows", "source_row_key": "999999"},
            {"source_table": "fs_cash_delta", "source_row_key": f"fscash:{DEPOSIT}|2026-03"},
        ],
        "internal_transfer",
    )
    assert bulk == {"tagged": 2, "not_found": 1}


def test_tag_flows_bulk_is_atomic_when_batch_contains_opening_flow(tracked_two_flows):
    """A rejected batch containing [valid_flow, opening_flow] must write 0 rows to cash_flow_tags."""
    db, opening_id, flow_a, _flow_b, _flow_c = tracked_two_flows
    with pytest.raises(ValueError, match="Opening balance"):
        tag_flows_bulk(
            db,
            [
                {"source_table": "manual_asset_flows", "source_row_key": str(flow_a)},
                {"source_table": "fs_cash_delta", "source_row_key": f"fscash:{DEPOSIT}|2026-03"},
                {"source_table": "manual_asset_flows", "source_row_key": str(opening_id)},
            ],
            "internal_transfer",
        )
    assert db.execute("SELECT COUNT(*) FROM cash_flow_tags").fetchone()[0] == 0

