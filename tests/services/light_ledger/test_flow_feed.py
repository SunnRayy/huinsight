"""Dated flows instead of the monthly balance tag: contributions, attribution, impact and anomalies
(light-web-ledger.md §2.2 items 7 and 8)."""
from __future__ import annotations

from datetime import date

import pytest

from src.services.attribution import _derive_dq_reason, compute_month_raw
from src.services.attribution_in_r import compute_month_raw_in_r
from src.services.attribution_read_in_r import SummaryFlows
from src.services.light_ledger.manual_flows import create_flow
from src.services.light_ledger.manual_flows_view import manual_flows_payload
from src.services.money.exposure import load_exposure
from src.services.north_star_flows import contribution_metrics, contributions_summary, fs_cash_flow_candidates
from tests.services.light_ledger import _fixture as f
from tests.services.light_ledger._fixture import BOND, DEPOSIT, PENSION, WEALTH

MONTHS = [("2026-01", 50_000), ("2026-02", 80_000), ("2026-03", 100_050), ("2026-04", 60_100), ("2026-05", 60_200)]


@pytest.fixture
def tagged(db):
    """A deposit tagged by month: +30,000, +20,050, −39,950 (May moved too little to be a candidate)."""
    f.balances(db, DEPOSIT, MONTHS)
    for month, amount in (("2026-02", 30_000), ("2026-03", 20_050), ("2026-04", -39_950)):
        f.tag(db, DEPOSIT, month, "external_contribution", amount)
    return db


def _open(db, day="2026-02-28", amount=80_000):
    f.flow(db, DEPOSIT, day, "opening", amount)
    f.flow(db, DEPOSIT, "2026-03-12", "in", 20_000)
    f.flow(db, DEPOSIT, "2026-04-09", "out", 40_000)


def _months(db):
    return sorted(k[1].rsplit("|", 1)[1] for k in fs_cash_flow_candidates(db))


# ── candidates and contributions ─────────────────────────────────────────────

def test_only_the_months_from_the_opening_on_stop_being_candidates(tagged):
    assert _months(tagged) == ["2026-01", "2026-02", "2026-03", "2026-04"]
    f.flow(tagged, DEPOSIT, "2026-03-05", "opening", 80_000)
    assert _months(tagged) == ["2026-01", "2026-02"]
    assert fs_cash_flow_candidates(tagged)[("fs_cash_delta", f"fscash:{DEPOSIT}|2026-02")]["amount_cny"] == 30_000
    assert tagged.execute("SELECT COUNT(*) FROM cash_flow_tags").fetchone()[0] == 3      # no tag is erased


def test_contributions_count_the_flows_and_the_earlier_tags(tagged):
    ctx = f.context(tagged)
    before = {m["month"]: m["amount"] for m in contribution_metrics(tagged, ctx=ctx)["monthly_series"]}
    assert before == {"2026-02": 30_000, "2026-03": 20_050, "2026-04": -39_950}
    f.flow(tagged, DEPOSIT, "2026-03-05", "opening", 80_000)
    f.flow(tagged, DEPOSIT, "2026-03-12", "in", 20_000)
    f.flow(tagged, DEPOSIT, "2026-04-09", "out", 40_000)
    after = {m["month"]: m["amount"] for m in contribution_metrics(tagged, ctx=ctx)["monthly_series"]}
    assert after == {"2026-02": 30_000, "2026-03": 20_000, "2026-04": -40_000}
    summary = contributions_summary(tagged, ctx=ctx)
    assert summary["by_classification"]["external_contribution"] == 10_000


def test_the_attribution_summary_uses_the_flows_of_a_covered_month(tagged):
    february, march, april, may = (date(2026, m, 1) for m in (2, 3, 4, 5))
    old = SummaryFlows(tagged, f.context(tagged)).month(march, april)
    assert old[0]["net_external"] == 20_050
    f.flow(tagged, DEPOSIT, "2026-03-05", "opening", 80_000)
    f.flow(tagged, DEPOSIT, "2026-03-12", "in", 21_000)
    f.flow(tagged, DEPOSIT, "2026-03-28", "out", 7_000)
    cny = SummaryFlows(tagged, f.context(tagged))
    assert cny.month(march, april)[0] == {"external_in": 21_000, "external_out": -7_000, "net_external": 14_000}
    assert cny.month(february, march)[0]["net_external"] == 30_000
    assert cny.month(april, may)[0] is None                           # covered, and nothing moved
    usd = SummaryFlows(tagged, f.context(tagged, "USD"))
    assert usd.month(march, april)[0] == {"external_in": 3_000, "external_out": -1_000, "net_external": 2_000}


# ── a month the owner tagged as money between own accounts ───────────────────

def _monthly(db, ctx):
    return {m["month"]: m["amount"] for m in contribution_metrics(db, ctx=ctx)["monthly_series"]}


@pytest.fixture
def moved_in_march_and_april(db):
    """20,000 into the deposit in March and 9,000 in April, after an opening at the end of February."""
    f.balances(db, DEPOSIT, [("2026-02", 80_000), ("2026-03", 100_050), ("2026-04", 109_100)])
    f.flow(db, DEPOSIT, "2026-02-28", "opening", 80_000)
    f.flow(db, DEPOSIT, "2026-03-12", "in", 20_000)
    f.flow(db, DEPOSIT, "2026-04-09", "in", 9_000)
    return db


def test_a_flow_without_an_internal_tag_is_new_money(moved_in_march_and_april):
    db = moved_in_march_and_april
    assert _monthly(db, f.context(db)) == {"2026-03": 20_000, "2026-04": 9_000}
    f.tag(db, DEPOSIT, "2026-03", "external_contribution", 20_050)      # another tag: the flow, once
    assert _monthly(db, f.context(db)) == {"2026-03": 20_000, "2026-04": 9_000}


def test_an_internal_transfer_month_is_no_new_money_and_leaves_other_months_alone(moved_in_march_and_april):
    db = moved_in_march_and_april
    f.tag(db, DEPOSIT, "2026-03", "internal_transfer", 0)
    ctx = f.context(db)
    assert _monthly(db, ctx) == {"2026-04": 9_000}
    metrics, summary = contribution_metrics(db, ctx=ctx), contributions_summary(db, ctx=ctx)
    assert metrics["ytd_sum"] == metrics["trailing_12m_sum"] == 9_000
    assert summary["by_classification"] == {
        "external_contribution": 9_000, "internal_transfer": 20_000, "income_reinvested": 0}


def test_an_internal_tag_of_another_asset_changes_nothing(moved_in_march_and_april):
    db = moved_in_march_and_april
    f.tag(db, "CASH_DEMO", "2026-03", "internal_transfer", 0)
    f.tag(db, DEPOSIT, "2026-02", "internal_transfer", 0)
    assert _monthly(db, f.context(db)) == {"2026-03": 20_000, "2026-04": 9_000}


def test_money_moved_out_in_an_internal_month_is_no_withdrawal(moved_in_march_and_april):
    """The tag is for the asset's whole month: leaving out only ``in`` would invent a withdrawal."""
    db = moved_in_march_and_april
    f.flow(db, DEPOSIT, "2026-03-20", "out", 5_000)
    assert _monthly(db, f.context(db))["2026-03"] == 15_000
    f.tag(db, DEPOSIT, "2026-03", "internal_transfer", 0)
    assert _monthly(db, f.context(db)) == {"2026-04": 9_000}


@pytest.mark.parametrize("currency", ["CNY", "USD"])
def test_the_attribution_summary_counts_an_internal_month_as_zero(moved_in_march_and_april, currency):
    db = moved_in_march_and_april
    f.tag(db, DEPOSIT, "2026-03", "internal_transfer", 0)
    months = SummaryFlows(db, f.context(db, currency))
    assert months.month(date(2026, 3, 1), date(2026, 4, 1))[0] == {
        "external_in": 0, "external_out": 0, "net_external": 0}
    assert months.month(date(2026, 4, 1), date(2026, 5, 1))[0]["net_external"] == pytest.approx(
        9_000 if currency == "CNY" else 9_000 / 7, abs=0.01)


def test_the_first_opening_projects_no_contribution_for_an_internal_month(db):
    f.balances(db, DEPOSIT, MONTHS)
    f.tag(db, DEPOSIT, "2026-03", "internal_transfer", 0)
    f.logged_cost(db, DEPOSIT, 80_000, as_of="2026-02-28", value=80_000)
    made = create_flow(db, {"asset_id": DEPOSIT, "flow_date": "2026-03-12", "direction": "in", "amount": 20_000})
    impact = made["before_after_impact"]
    assert (impact["prior_contribution_total"], impact["projected_contribution_total"]) == (0, 0)


def test_an_internal_transfer_stays_in_the_return_and_says_why_it_is_no_contribution(moved_in_march_and_april):
    db = moved_in_march_and_april

    def asset():
        return manual_flows_payload(db, f.context(db), DEPOSIT)["assets"][0]

    def rows(a):
        return [(r["flow_date"], r["counted"], r["contribution_counted"], r["contribution_reason"]) for r in a["flows"]]

    before = asset()
    f.tag(db, DEPOSIT, "2026-03", "internal_transfer", 0)
    after = asset()
    assert before["pnl"] == after["pnl"] and after["pnl"]["net_in"] == 109_000
    assert rows(before) == [("2026-02-28", True, False, "opening_balance"), ("2026-03-12", True, True, None),
                            ("2026-04-09", True, True, None)]
    assert rows(after) == [("2026-02-28", True, False, "opening_balance"),
                           ("2026-03-12", True, False, "internal_transfer_tag"), ("2026-04-09", True, True, None)]


def test_every_row_that_is_no_contribution_has_a_reason(db):
    f.flow(db, WEALTH, "2026-03-10", "in", 1_000)                       # no opening, no logged cost
    row = manual_flows_payload(db, f.context(db), WEALTH)["assets"][0]["flows"][0]
    assert (row["contribution_counted"], row["contribution_reason"]) == (False, "opening_required")


# ── attribution ──────────────────────────────────────────────────────────────

def _row(db, asset_id, month, today=f.TODAY):
    rows = compute_month_raw(db, month, today=today)
    return next(r for r in rows if r["asset_id"] == asset_id)


def _effects(row):
    return tuple(row[k] for k in ("price_effect", "transfer_effect", "income_effect", "residual", "dq_flag"))


def test_a_covered_month_is_transfer_and_interest_without_a_tag(db):
    f.balances(db, DEPOSIT, MONTHS)
    assert _row(db, DEPOSIT, date(2026, 3, 1))["dq_flag"] is True                      # untagged: asks for a tag
    _open(db)
    assert _effects(_row(db, DEPOSIT, date(2026, 3, 1))) == (0, 20_000, 50, 0, False)
    assert _effects(_row(db, DEPOSIT, date(2026, 4, 1))) == (0, -40_000, 50, 0, False)
    assert _effects(_row(db, DEPOSIT, date(2026, 5, 1))) == (0, 0, 100, 0, False)


def test_an_unlogged_deposit_stays_in_the_residual(db):
    f.balances(db, DEPOSIT, MONTHS)
    f.flow(db, DEPOSIT, "2026-02-28", "opening", 80_000)
    assert _effects(_row(db, DEPOSIT, date(2026, 3, 1))) == (0, 0, 0, 20_050, True)
    reason = _derive_dq_reason(db, DEPOSIT, date(2026, 3, 1))
    assert reason["dq_detail"]["kind"] == "manual_flows_unreconciled"


def test_the_opening_month_keeps_what_was_not_logged_visible(db):
    f.balances(db, DEPOSIT, MONTHS)
    f.flow(db, DEPOSIT, "2026-02-20", "opening", 80_000)
    assert _effects(_row(db, DEPOSIT, date(2026, 2, 1))) == (0, 0, 0, 30_000, True)
    assert _derive_dq_reason(db, DEPOSIT, date(2026, 2, 1))["dq_detail"]["kind"] == "manual_flows_opening_month"
    assert _derive_dq_reason(db, DEPOSIT, date(2026, 1, 1))["dq_detail"]["kind"] == "fs_cash_untagged"


def test_a_new_product_enters_as_money_put_in(db):
    f.balances(db, BOND, [("2026-04", 100_300), ("2026-05", 100_600)])
    f.flow(db, BOND, "2026-04-07", "opening", 100_000)
    assert _effects(_row(db, BOND, date(2026, 4, 1))) == (0, 100_000, 300, 0, False)


def test_a_new_usd_product_enters_at_the_rate_of_its_day(db):
    db.execute("UPDATE fx_daily SET rate = 7.10 WHERE date < DATE '2026-04-20'")
    f.balances(db, BOND, [("2026-04", 71_300)])
    f.flow(db, BOND, "2026-04-07", "opening", 10_000, "USD")
    assert _effects(_row(db, BOND, date(2026, 4, 1))) == (0, 71_000, 300, 0, False)


def test_a_flow_without_a_rate_says_so(db):
    f.balances(db, BOND, [("2026-04", 71_300), ("2026-05", 78_400)])
    f.flow(db, BOND, "2026-04-30", "opening", 71_000)
    f.flow(db, BOND, "2026-05-07", "in", 1_000, "USD")
    db.execute("UPDATE fx_daily SET rate = -1 WHERE date BETWEEN DATE '2026-04-25' AND DATE '2026-05-10'")
    row = _row(db, BOND, date(2026, 5, 1))
    assert _effects(row) == (0, 0, 0, 7_100, True)
    assert _derive_dq_reason(db, BOND, date(2026, 5, 1))["dq_detail"]["kind"] == "fx_rate_missing"


def test_a_pension_return_is_a_price_move(db):
    f.balances(db, PENSION, [("2026-04", 50_000), ("2026-05", 53_500)])
    f.flow(db, PENSION, "2026-04-30", "opening", 48_000)
    f.flow(db, PENSION, "2026-05-08", "in", 1_000)
    row = _row(db, PENSION, date(2026, 5, 1))
    assert (row["price_effect"], row["transfer_effect"], row["income_effect"], row["residual"]) == (2_500, 1_000, 0, 0)


def test_attribution_in_usd_feeds_the_same_flows(db):
    f.balances(db, DEPOSIT, MONTHS)
    _open(db)
    rows = compute_month_raw_in_r(db, date(2026, 3, 1), today=f.TODAY, exposure=load_exposure(db))
    row = next(r for r in rows if r["asset_id"] == DEPOSIT)
    assert row["transfer_effect"] == pytest.approx(20_000 / 7, abs=0.01)
    assert row["income_effect"] == pytest.approx(50 / 7, abs=0.01) and row["residual"] == 0 and not row["dq_flag"]


# ── before and after, anomalies, payload ─────────────────────────────────────

def test_the_first_opening_shows_what_changes(tagged):
    made = create_flow(tagged, {"asset_id": DEPOSIT, "flow_date": "2026-03-05", "direction": "opening", "amount": 80_000})
    assert made["before_after_impact"] == {
        "currency": "CNY", "opening_month": "2026-03", "historical_tags_preserved": 1,
        "replaced_months": ["2026-03", "2026-04"], "prior_contribution_total": 10_100,
        "projected_contribution_total": 30_000, "reason": None}
    later = create_flow(tagged, {"asset_id": DEPOSIT, "flow_date": "2026-03-12", "direction": "in", "amount": 20_000})
    assert later["before_after_impact"] is None
    shown = manual_flows_payload(tagged, f.context(tagged, "USD"), DEPOSIT)["assets"][0]["before_after_impact"]
    assert (shown["currency"], shown["projected_contribution_total"]) == ("USD", pytest.approx(50_000 / 7, abs=0.02))


def test_no_impact_without_earlier_tags(db):
    made = create_flow(db, {"asset_id": WEALTH, "flow_date": "2026-03-05", "direction": "opening", "amount": 80_000})
    assert made["before_after_impact"] is None


def test_the_payload_of_one_asset(db):
    f.balances(db, DEPOSIT, [*MONTHS[:4], ("2026-05", 90_100)])
    _open(db)
    f.flow(db, DEPOSIT, "2026-06-02", "in", 7_000)
    body = manual_flows_payload(db, f.context(db), DEPOSIT)
    asset = body["assets"][0]
    assert [(r["direction"], r["pending"]) for r in asset["flows"]] == [
        ("opening", False), ("in", False), ("out", False), ("in", True)]
    assert asset["opening"]["source"] == "opening_flow" and asset["latest_balance_date"] == "2026-05-31"
    assert asset["pending_flows"] == {"pending_flow_count": 1, "currency": "CNY", "reason": None,
                                      "pending_inflow": 7_000, "pending_outflow": 0}
    assert asset["pnl"] == {"currency": "CNY", "reason": None, "market_value": 90_100, "opening_amount": 80_000,
                            "total_in": 20_000, "total_out": 40_000, "net_in": 60_000, "cost_basis": 60_000,
                            "unrealized": 0, "realized": 30_100, "lifetime_return": 30_100}
    assert asset["anomalies"] == [{"month": "2026-05", "kind": "likely_unlogged_in", "currency": "CNY",
                                   "unexplained_amount": 30_000, "reason": None,
                                   "share_of_opening_balance_pct": 49.9}]
    usd = manual_flows_payload(db, f.context(db, "USD"), DEPOSIT)["assets"][0]
    assert usd["pnl"]["lifetime_return"] == 4_300 and usd["pending_flows"]["pending_inflow"] == 1_000
    assert usd["flows"][1]["amount"] == 20_000 and usd["flows"][1]["currency"] == "CNY"


@pytest.mark.parametrize("last, kind", [(50_000, "likely_unlogged_out"), (69_000, None), (69_300, "likely_unlogged_in")])
def test_an_anomaly_needs_more_than_fifteen_percent(db, last, kind):
    f.balances(db, WEALTH, [("2026-03", 20_000), ("2026-04", 60_000), ("2026-05", last)])
    f.flow(db, WEALTH, "2026-04-10", "opening", 60_000)            # April, the opening month, is not judged
    found = manual_flows_payload(db, f.context(db), WEALTH)["assets"][0]["anomalies"]
    assert [a["kind"] for a in found] == ([kind] if kind else [])


def test_a_small_amount_is_no_anomaly(db):
    f.balances(db, WEALTH, [("2026-04", 2_000), ("2026-05", 2_900)])
    f.flow(db, WEALTH, "2026-04-30", "opening", 2_000)
    assert manual_flows_payload(db, f.context(db), WEALTH)["assets"][0]["anomalies"] == []


def test_the_list_holds_flows_and_logged_costs(db):
    f.balances(db, WEALTH, [("2026-05", 104_000)])
    f.logged_cost(db, WEALTH, 90_000, realized=700)
    f.logged_cost(db, PENSION, None, realized=100)
    f.flow(db, BOND, "2026-04-30", "opening", 2_000)
    assets = {a["asset_id"]: a for a in manual_flows_payload(db, f.context(db))["assets"]}
    assert set(assets) == {WEALTH, BOND}
    assert assets[WEALTH]["opening"] == {"source": "logged_cost", "flow_id": None, "date": "2026-01-31",
                                         "amount": 90_000, "currency": "CNY", "realized_carried": 700,
                                         "realized_carried_currency": "CNY"}
    assert assets[WEALTH]["pnl"]["reason"] == "no_flows" and assets[BOND]["pnl"]["reason"] == "no_balance_since_opening"
