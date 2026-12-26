"""B76: the ``internal_transfer`` tag of a month that dated flows cover is in force whatever the month's
net balance change, so Cash Flow Classification never calls it orphaned. Removing it would count the month's
flows as new money."""
from __future__ import annotations

import json

import pytest

from src.services.light_ledger.flow_feed import FlowFeed
from src.services.light_ledger.manual_flows_view import manual_flows_payload
from src.services.north_star_flows import (
    contribution_metrics,
    contributions_summary,
    flow_contamination_status,
    fs_cash_flow_candidates,
    list_classified_flows,
    list_unclassified_flows,
    tag_flow_manual,
    tag_flows_bulk,
    untag_flows,
)
from tests.services.light_ledger import _fixture as f
from tests.services.light_ledger._fixture import DEPOSIT

MARCH = f"fscash:{DEPOSIT}|2026-03"
USD_DEPOSIT, USD_CNY_COLUMN, USD_NATIVE_COLUMN = "CASH_Deposit_BOC_USD", "美元存款_中行", "美元存款_中行_USD"


def _covered_march(db, delta: float, *, tagged: bool = True) -> None:
    """March moves by ``delta``: 20,000 came in and nearly all of it went out again. The month was tagged
    before the owner logged the opening, as an older whole-month tag is."""
    f.balances(db, DEPOSIT, [("2026-02", 80_000), ("2026-03", 80_000 + delta)])
    _tag_then_open(db, tagged=tagged)


def _tag_then_open(db, *, tagged: bool = True) -> None:
    if tagged:
        f.tag(db, DEPOSIT, "2026-03", "internal_transfer", 0)
    f.flow(db, DEPOSIT, "2026-02-28", "opening", 80_000)
    f.flow(db, DEPOSIT, "2026-03-10", "in", 20_000)
    f.flow(db, DEPOSIT, "2026-03-20", "out", 19_600)


def _row(db, currency: str = "CNY", key: str = MARCH) -> dict:
    rows = [r for r in list_classified_flows(db, ctx=f.context(db, currency)) if r["source_row_key"] == key]
    assert len(rows) == 1
    return rows[0]


# ── the classified list ──────────────────────────────────────────────────────

@pytest.mark.parametrize("delta", [0, 0.01, 400, -400, 999.99, -999.99, 1_000, -20_000])
def test_covered_month_shows_its_asset_month_and_real_delta(db, delta):
    _covered_march(db, delta)
    for currency, amount in (("CNY", delta), ("USD", round(delta / f.RATE, 2))):
        row = _row(db, currency)
        assert row["orphaned"] is False
        assert (row["asset_id"], row["flow_date"], row["transaction_type"]) == (DEPOSIT, "2026-03-01", "cash_delta")
        assert row["amount"] == pytest.approx(amount, abs=0.005) and "amount_reason" not in row


def test_the_classification_filter_returns_it_too(db):
    _covered_march(db, 0)
    ctx = f.context(db)
    assert [r["orphaned"] for r in list_classified_flows(db, "internal_transfer", ctx=ctx)] == [False]
    assert list_classified_flows(db, "external_contribution", ctx=ctx) == []


def test_covered_month_before_the_candidate_floor(db):
    """The floor (2026-01) limits what the owner is asked to tag, not which tags are in force."""
    f.balances(db, DEPOSIT, [("2025-11", 80_000), ("2025-12", 80_400)])
    f.tag(db, DEPOSIT, "2025-12", "internal_transfer", 0)
    f.flow(db, DEPOSIT, "2025-11-30", "opening", 80_000)
    f.flow(db, DEPOSIT, "2025-12-10", "in", 400)
    key = f"fscash:{DEPOSIT}|2025-12"
    assert fs_cash_flow_candidates(db, include_replaced=True) == {}
    for currency, amount in (("CNY", 400), ("USD", round(400 / f.RATE, 2))):
        row = _row(db, currency, key)
        assert (row["orphaned"], row["asset_id"], row["amount"]) == (False, DEPOSIT, amount)


@pytest.mark.parametrize("tag_date", ["2026-03-01", None])
def test_covered_month_without_a_stored_balance_is_unknown_not_orphaned(db, tag_date):
    f.balances(db, DEPOSIT, [("2026-02", 80_000), ("2026-04", 80_400)])      # nothing stored for March
    _tag_then_open(db)
    db.execute("UPDATE cash_flow_tags SET flow_date = ? WHERE source_row_key = ?", [tag_date, MARCH])
    for currency in ("CNY", "USD"):
        row = _row(db, currency)
        assert (row["orphaned"], row["asset_id"], row["flow_date"]) == (False, DEPOSIT, "2026-03-01")
        assert (row["amount"], row["amount_reason"]) == (None, "missing_value")       # unknown, never 0


@pytest.mark.parametrize("payload_months, usd", [
    (("2026-02", "2026-03"), {"amount": 50}),
    (("2026-02",), {"amount": None, "amount_reason": "missing_native"}),
])
def test_usd_deposit_month_reads_its_native_delta(db, payload_months, usd):
    """A workbook exposure asset: the CNY view shows the stored CNY delta, the USD view the native one, or
    unknown with its reason when the month's native balance is not stored. Neither is an orphan."""
    stored = {"2026-02": (7_000, 1_000), "2026-03": (7_350, 1_050)}
    f.register(db, USD_DEPOSIT, "Cash")
    f.balances(db, USD_DEPOSIT, [(m, cny) for m, (cny, _native) in stored.items()])
    for month in payload_months:
        cny, native = stored[month]
        db.execute("INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload) VALUES (?, ?, ?)",
                   [month, f"{month}-01", json.dumps({USD_CNY_COLUMN: cny, USD_NATIVE_COLUMN: native})])
    f.tag(db, USD_DEPOSIT, "2026-03", "internal_transfer", 0)
    f.flow(db, USD_DEPOSIT, "2026-02-28", "opening", 1_000, "USD")
    key = f"fscash:{USD_DEPOSIT}|2026-03"
    for currency, expected in (("CNY", {"amount": 350}), ("USD", usd)):
        row = _row(db, currency, key)
        assert {k: row[k] for k in ("amount", "amount_reason") if k in row} == expected
        assert (row["orphaned"], row["asset_id"]) == (False, USD_DEPOSIT)


# ── what must not change ─────────────────────────────────────────────────────

@pytest.mark.parametrize("delta", [0, 400, 5_000])
def test_covered_month_is_never_asked_for_or_counted_twice(db, delta):
    _covered_march(db, delta, tagged=False)
    f.flow(db, DEPOSIT, "2026-04-09", "in", 9_000)
    ctx = f.context(db)

    def figures():
        march = {m["month"]: m["amount"] for m in contribution_metrics(db, ctx=ctx)["monthly_series"]}.get("2026-03")
        by = contributions_summary(db, ctx=ctx)["by_classification"]
        return march, by["external_contribution"], by["internal_transfer"]

    asked = [r["source_row_key"] for r in list_unclassified_flows(db, ctx=ctx)]
    status = flow_contamination_status(db, ctx=ctx)
    assert MARCH not in asked and ("fs_cash_delta", MARCH) not in fs_cash_flow_candidates(db)
    assert figures() == (400, 9_400, 0)

    f.tag(db, DEPOSIT, "2026-03", "internal_transfer", 0)
    assert figures() == (None, 9_000, 400)                    # the dated flows only, never the month's delta too
    assert [r["source_row_key"] for r in list_unclassified_flows(db, ctx=ctx)] == asked
    assert flow_contamination_status(db, ctx=ctx) == status

    # Following the old "remove it" advice would have counted the flows as new money.
    untag_flows(db, [{"source_table": "fs_cash_delta", "source_row_key": MARCH}])
    assert figures() == (400, 9_400, 0)


def test_the_before_after_comparison_keeps_the_report_threshold(db):
    """The report never counted a delta below ¥1,000, so "before" must not start to."""
    f.balances(db, DEPOSIT, [("2026-01", 50_000), ("2026-02", 80_000), ("2026-03", 80_400)])
    f.tag(db, DEPOSIT, "2026-02", "external_contribution", 30_000)
    f.tag(db, DEPOSIT, "2026-03", "external_contribution", 400)
    f.flow(db, DEPOSIT, "2026-02-28", "opening", 80_000)
    impact = manual_flows_payload(db, f.context(db), DEPOSIT)["assets"][0]["before_after_impact"]
    assert impact["prior_contribution_total"] == 30_000
    assert ("fs_cash_delta", MARCH) not in fs_cash_flow_candidates(db, include_replaced=True)


def test_a_month_no_flow_covers_is_still_orphaned_below_the_threshold(db):
    f.balances(db, DEPOSIT, [("2026-02", 80_000), ("2026-03", 80_400)])
    f.tag(db, DEPOSIT, "2026-03", "internal_transfer", 0)
    row = _row(db)
    assert (row["orphaned"], row["asset_id"], row["amount"]) == (True, None, None)

    f.flow(db, DEPOSIT, "2026-04-02", "opening", 80_400)      # opened later: March is before the opening
    assert not FlowFeed(db).replaces(DEPOSIT, "2026-03")
    assert _row(db)["orphaned"] is True


def test_an_unused_external_tag_of_a_covered_month_stays_out_of_the_list(db):
    _covered_march(db, 400, tagged=False)
    f.tag(db, DEPOSIT, "2026-03", "external_contribution", 400)
    assert list_classified_flows(db, ctx=f.context(db)) == []


# ── tagging: an untag can be taken back ──────────────────────────────────────

@pytest.mark.parametrize("delta", [0, 400])
def test_a_small_covered_month_can_be_tagged_internal_again(db, delta):
    _covered_march(db, delta)
    item = {"source_table": "fs_cash_delta", "source_row_key": MARCH}
    assert untag_flows(db, [item]) == {"deleted": 1}
    with pytest.raises(LookupError):
        tag_flow_manual(db, "fs_cash_delta", MARCH, "external_contribution")
    assert tag_flows_bulk(db, [item], "external_contribution") == {"tagged": 0, "not_found": 1}

    assert tag_flow_manual(db, "fs_cash_delta", MARCH, "internal_transfer", ctx=f.context(db))["amount"] == 0.0
    assert _row(db)["orphaned"] is False
    untag_flows(db, [item])
    assert tag_flows_bulk(db, [item], "internal_transfer") == {"tagged": 1, "not_found": 0}
    assert (_row(db)["orphaned"], _row(db)["amount"]) == (False, delta)
