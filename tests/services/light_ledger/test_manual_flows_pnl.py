"""P&L of a bank asset from its dated flows, through the real engine (light-web-ledger.md §2.2 items 1-6)."""
from __future__ import annotations

from datetime import date

import pytest

from src.services.light_ledger.balances import balance_history, effective_date
from src.services.pnl.engine import compute_portfolio_pnl
from src.services.pnl.in_r import PnlInR
from src.services.pnl.models import Scope, Treatment
from tests.services.light_ledger import _fixture as f
from tests.services.light_ledger._fixture import BOND, DEPOSIT, FS, PENSION, WEALTH

pytestmark = pytest.mark.critical


def _engine(db, asset_id, *, start=None, currency="CNY"):
    ctx = f.context(db, currency)
    result = compute_portfolio_pnl(db, scope=Scope(start_date=start), ctx=ctx)
    record = next((a for a in result.assets if a.asset_id == asset_id), None)
    return record, PnlInR(ctx), result


def _lifetime(db, asset_id):
    record, _, _ = _engine(db, asset_id)
    return record.cost_basis_cny, record.unrealized_cny, record.realized_cny, record.lifetime_cny


# ── item 1: the balance's real day, and one source ───────────────────────────

def test_a_month_label_is_the_month_end_for_monthly_sources_only():
    assert effective_date(date(2026, 2, 1), FS) == date(2026, 2, 28)
    assert effective_date(date(2026, 2, 1), "Consolidated") == date(2026, 2, 28)
    assert effective_date(date(2026, 2, 1), "PIS") == date(2026, 2, 1)
    assert effective_date(date(2026, 2, 9), FS) == date(2026, 2, 9)


def test_a_mid_month_deposit_is_inside_the_balance_labelled_that_month(db):
    f.balances(db, WEALTH, [("2026-02", 100_000), ("2026-03", 151_000)])
    f.flow(db, WEALTH, "2026-02-28", "opening", 100_000)
    f.flow(db, WEALTH, "2026-03-20", "in", 50_000)          # after the label 03-01, before the month end it means
    assert _lifetime(db, WEALTH) == (150_000, 1_000, 0, 1_000)


def test_one_source_per_asset_in_the_balance_walk(db):
    f.balances(db, PENSION, [("2026-01", 50_000), ("2026-02", 50_500), ("2026-03", 51_000)])
    f.balances(db, PENSION, [("2026-02", 9_000), ("2026-03", 9_100)], source="PIS")
    walked = balance_history(db, [PENSION])[PENSION]
    assert [(b.effective, b.stored) for b in walked] == [
        (date(2026, 1, 31), 50_000), (date(2026, 2, 28), 50_500), (date(2026, 3, 31), 51_000)]
    assert {b.source for b in walked} == {FS}


# ── item 3: pending flows, and no balance yet ────────────────────────────────

def test_a_flow_newer_than_the_last_balance_is_pending_and_never_a_loss(db):
    f.balances(db, WEALTH, [("2026-04", 100_000), ("2026-05", 100_400)])
    f.flow(db, WEALTH, "2026-04-30", "opening", 100_000)
    before = _lifetime(db, WEALTH)
    f.flow(db, WEALTH, "2026-06-15", "in", 80_000)
    assert _lifetime(db, WEALTH) == before == (100_000, 400, 0, 400)


def test_no_balance_since_the_opening_is_unknown_with_a_reason(db):
    f.balances(db, WEALTH, [("2026-04", 100_000)])
    f.flow(db, WEALTH, "2026-06-10", "opening", 120_000)
    record, _, result = _engine(db, WEALTH)
    assert (record.cost_basis_cny, record.unrealized_cny, record.lifetime_cny) == (None, None, None)
    assert record.flow_reason == "no_balance_since_opening"
    assert not record.has_known_cost and result.total_unrealized == 0


# ── items 2 and 4: the V86 bridge and the lifetime formula ───────────────────

def test_the_logged_cost_is_the_baseline_and_its_profit_is_carried(db):
    f.balances(db, WEALTH, [("2026-01", 101_000), ("2026-05", 132_000)])
    f.logged_cost(db, WEALTH, 100_000, realized=2_500)
    f.flow(db, WEALTH, "2026-03-10", "in", 30_000)
    # 132,000 − 30,000 − 100,000 + 2,500 carried
    assert _lifetime(db, WEALTH) == (130_000, 2_000, 2_500, 4_500)


def test_a_profit_logged_without_a_cost_is_no_baseline(db):
    f.balances(db, WEALTH, [("2026-05", 132_000)])
    f.logged_cost(db, WEALTH, None, realized=2_500)
    f.flow(db, WEALTH, "2026-03-10", "in", 30_000)
    record, _, _ = _engine(db, WEALTH)
    assert record.lifetime_cny is None and record.flow_reason == "opening_required"


def test_an_explicit_opening_replaces_the_logged_cost_and_profit(db):
    f.balances(db, WEALTH, [("2026-05", 132_000)])
    f.logged_cost(db, WEALTH, 100_000, realized=2_500)
    f.flow(db, WEALTH, "2026-01-31", "opening", 125_000)
    assert _lifetime(db, WEALTH) == (125_000, 7_000, 0, 7_000)


def test_an_asset_without_flows_keeps_the_v86_figures(db):
    f.balances(db, WEALTH, [("2026-05", 132_000)])
    f.logged_cost(db, WEALTH, 100_000, realized=2_500)
    assert _lifetime(db, WEALTH) == (100_000, 32_000, 2_500, 34_500)


def test_withdrawals_return_the_principal_first(db):
    f.balances(db, WEALTH, [("2026-01", 100_000), ("2026-05", 3_000)])
    f.flow(db, WEALTH, "2026-01-31", "opening", 100_000)
    f.flow(db, WEALTH, "2026-04-02", "out", 101_000)
    # net put in −1,000 → cost 0: the 3,000 left is gain, and 1,000 was already taken out
    assert _lifetime(db, WEALTH) == (0, 3_000, 1_000, 4_000)


def test_a_cash_equivalent_books_the_whole_return_as_realized(db):
    f.balances(db, DEPOSIT, [("2026-01", 80_000), ("2026-05", 91_200)])
    f.flow(db, DEPOSIT, "2026-01-31", "opening", 80_000)
    f.flow(db, DEPOSIT, "2026-02-11", "in", 11_000)
    assert _lifetime(db, DEPOSIT) == (91_000, 0, 200, 200)


def test_a_matured_asset_keeps_its_return(db):
    f.balances(db, WEALTH, [("2026-01", 100_000), ("2026-04", 0)])
    f.flow(db, WEALTH, "2026-01-31", "opening", 100_000)
    f.flow(db, WEALTH, "2026-04-15", "out", 101_300)
    assert _lifetime(db, WEALTH)[3] == 1_300


def test_a_reader_ledger_wins_over_the_flows(db):
    f.balances(db, WEALTH, [("2026-05", 132_000)])
    f.flow(db, WEALTH, "2026-01-31", "opening", 100_000)
    db.execute("INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
               "amount_net, currency, source_system) VALUES ('2026-02-01', ?, 'x', 'buy', 1, 130000, 'CNY', "
               "'CN_Fund_Excel')", [WEALTH])
    record, _, _ = _engine(db, WEALTH)
    assert record.flow_tracked is None and "flows" not in record.manual_applied


# ── item 5: a period ─────────────────────────────────────────────────────────

MONTHS = [("2026-01", 100_000), ("2026-02", 100_300), ("2026-03", 150_600), ("2026-04", 140_900), ("2026-05", 141_300)]


def _period(db, start):
    record, _, _ = _engine(db, WEALTH, start=start)
    assert record.flow_tracked_period and not record.has_known_cost
    assert record.cost_basis_cny is None and record.unrealized_cny in (0.0, None)
    return record


def test_a_period_is_the_balance_change_beyond_the_flows(db):
    f.balances(db, WEALTH, MONTHS)
    f.flow(db, WEALTH, "2026-01-31", "opening", 100_000)
    f.flow(db, WEALTH, "2026-03-20", "in", 50_000)
    f.flow(db, WEALTH, "2026-04-08", "out", 10_000)
    record = _period(db, "2026-03-15")
    # from the balance of 02-28: 141,300 − 100,300 − 50,000 + 10,000
    assert (record.unrealized_cny, record.realized_cny, record.lifetime_cny) == (0, 1_000, 1_000)
    assert _period(db, "2026-04-30").lifetime_cny == 400


def test_an_opening_inside_the_window_starts_the_measurement(db):
    """The balance before the opening holds history the owner never logged: it is not the start."""
    f.balances(db, WEALTH, [("2026-01", 40_000), ("2026-02", 100_300), ("2026-05", 151_300)])
    f.flow(db, WEALTH, "2026-02-20", "opening", 100_000)
    f.flow(db, WEALTH, "2026-03-20", "in", 50_000)
    assert _period(db, "2026-02-01").lifetime_cny == 1_300


def test_a_balance_on_the_opening_day_is_the_opening_balance(db):
    f.balances(db, WEALTH, [("2026-02", 100_700), ("2026-05", 101_300)])
    f.flow(db, WEALTH, "2026-02-28", "opening", 100_000)      # principal; worth 100,700 that day
    assert _period(db, "2026-02-01").lifetime_cny == 600


def test_a_logged_cost_inside_the_window_uses_the_value_when_it_was_logged(db):
    f.balances(db, WEALTH, [("2026-05", 104_000)])
    f.flow(db, WEALTH, "2026-05-10", "in", 1_000)
    f.logged_cost(db, WEALTH, 90_000, as_of="2026-03-12", value=102_500)
    assert _period(db, "2026-03-01").lifetime_cny == 500


def test_no_opening_value_inside_the_window_is_unknown(db):
    f.balances(db, WEALTH, [("2026-05", 104_000)])
    f.flow(db, WEALTH, "2026-05-10", "in", 1_000)
    f.logged_cost(db, WEALTH, 90_000, as_of="2026-03-12", value=None)
    record = _period(db, "2026-03-01")
    assert record.lifetime_cny is None and record.flow_reason == "opened_within_period"


def test_no_later_balance_than_the_opening_is_unknown(db):
    f.balances(db, WEALTH, [("2026-04", 104_000)])
    f.flow(db, WEALTH, "2026-06-10", "opening", 104_000)
    assert _period(db, "2026-06-01").flow_reason == "opened_within_period"


def test_no_new_balance_in_the_window_is_unknown_not_zero(db):
    f.balances(db, WEALTH, [("2026-01", 100_000), ("2026-04", 104_000)])
    f.flow(db, WEALTH, "2026-01-31", "opening", 100_000)
    record = _period(db, "2026-05-15")
    assert record.lifetime_cny is None and record.flow_reason == "no_balance_in_period"


# ── item 6: currencies ───────────────────────────────────────────────────────

def test_a_usd_product_stored_in_cny_converts_each_flow_at_its_own_day(db):
    db.execute("UPDATE fx_daily SET rate = 7.20 WHERE date < DATE '2026-02-01'")
    f.balances(db, BOND, [("2026-01", 72_000), ("2026-05", 107_100)])
    f.flow(db, BOND, "2026-01-31", "opening", 10_000, "USD")
    f.flow(db, BOND, "2026-03-10", "in", 5_000, "USD")
    # CNY: 107,100 − 5,000 × 7.00 − 10,000 × 7.20.  USD: 107,100 ÷ 7.00 − 15,000
    assert _lifetime(db, BOND)[3] == pytest.approx(100)
    record, conv, _ = _engine(db, BOND, currency="USD")
    shown = conv.asset(record)
    assert shown.cost_basis.value == pytest.approx(15_000) and shown.lifetime.value == pytest.approx(300)
    assert record.flow_tracked.native_currency == "USD"
    assert record.flow_tracked.in_currency("USD").lifetime == pytest.approx(300)


def test_a_flow_without_a_stored_rate_makes_the_figure_unknown(db):
    f.balances(db, BOND, [("2025-06", 70_000), ("2026-05", 71_000)])
    f.flow(db, BOND, "2025-06-30", "opening", 10_000, "USD")          # before the first stored rate
    record, _, _ = _engine(db, BOND)
    assert record.lifetime_cny is None and record.flow_reason == "missing_rate"
    shown = _engine(db, BOND, currency="USD")
    assert shown[1].asset(shown[0]).lifetime.value == pytest.approx(71_000 / 7 - 10_000)      # no rate needed


def test_a_cny_flow_in_the_usd_view_is_unknown_without_its_rate(db):
    f.balances(db, WEALTH, [("2025-06", 70_000), ("2026-05", 71_000)])
    f.flow(db, WEALTH, "2025-06-30", "opening", 70_000)
    assert _lifetime(db, WEALTH)[3] == 1_000
    record, conv, _ = _engine(db, WEALTH, currency="USD")
    shown = conv.asset(record)
    assert shown.lifetime.value is None and shown.lifetime.reason == "missing_rate"


def test_the_treatment_is_manual_and_totals_count_the_asset_once(db):
    f.balances(db, WEALTH, MONTHS)
    f.flow(db, WEALTH, "2026-01-31", "opening", 100_000)
    f.flow(db, WEALTH, "2026-03-20", "in", 40_000)
    record, _, result = _engine(db, WEALTH)
    assert record.treatment is Treatment.manual
    assert (result.total_cost_basis, result.total_unrealized, result.total_realized) == (140_000, 1_300, 0)
    _, _, period = _engine(db, WEALTH, start="2026-04-15")
    assert (period.total_unrealized, period.total_realized) == (0, 141_300 - 150_600)


def test_a_database_from_before_v234_has_no_flows(db):
    from src.services.light_ledger.flow_feed import FlowFeed
    from src.services.light_ledger.manual_flows_pnl import load_flow_tracking

    f.before_v234(db)
    f.balances(db, WEALTH, [("2026-05", 132_000)])
    assert load_flow_tracking(db, {}) == {} and FlowFeed(db).tracking == {}
    assert _lifetime(db, WEALTH)[3] is None


def test_matured_bank_product_appears_in_wealthos_assets_and_preserves_taxonomy(db):
    """A matured (zero-balance) flow-tracked bank product must appear in WealthOS as CLOSED with its
    registry type, holding period from opening date, and realized gain — not silently dropped."""
    from src.services.pnl.wealthos import build_wealthos_assets

    f.balances(db, WEALTH, [("2026-01", 100_000), ("2026-04", 0)])
    f.flow(db, WEALTH, "2026-01-31", "opening", 100_000)
    f.flow(db, WEALTH, "2026-04-20", "out", 102_500)

    payload = build_wealthos_assets(db, include_non_rebalanceable=True, ctx=f.context(db))
    row = next(r for r in payload["assets"] if r["code"] == WEALTH)
    assert row["status"] == "CLOSED"
    assert row["type"] == "CN Bonds"
    assert row["period"] != "Unknown"
    assert row["cur"] == 0.0
    assert row["pl"] == pytest.approx(2_500.0)
    assert row["has_manual_data"] is True

    result = compute_portfolio_pnl(
        db, scope=Scope(positive_positions_only=True, with_transaction_provenance=True, resolve_taxonomy=True),
        ctx=f.context(db),
    )
    closed = next(a for a in result.assets if a.asset_id == WEALTH)
    assert closed.is_current is False
    assert closed.top_class.startswith("Fixed Income") and closed.sub_class.startswith("CN Bonds")
    assert closed.first_acquired == date(2026, 1, 31)
    assert closed.realized_cny == pytest.approx(2_500.0)


def test_parse_date_unwraps_datetime_subclass_and_period_handles_no_balances(db):
    from datetime import datetime
    from src.services.light_ledger.inputs import parse_date
    from src.services.light_ledger.manual_flows_pnl import Flow, FlowTracking

    parsed = parse_date(datetime(2026, 6, 15, 14, 30), "flow_date")
    assert type(parsed) is date and parsed == date(2026, 6, 15)

    tracked = FlowTracking(WEALTH, Flow(1, date(2026, 1, 31), "opening", 100_000, "CNY"), [], [])
    figs = tracked.figures(lambda v, c, d: (v, None), "CNY", f.TODAY, cash=False,
                           start=date(2026, 2, 1), end=date(2026, 5, 31))
    assert figs.reason == "no_balance_at_period_start"
