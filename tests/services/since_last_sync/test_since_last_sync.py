"""What changed since the last sync (docs/api-specs/since-last-sync.md). Synthetic persona, no owner data.

Two syncs a week apart in one month (no month end between them):
- US brokers (exact, USD): VTI bought 2 more (10,000 → 10,400), BND sold out (1,500 → 0),
  SGOV bought new (0 → 2,000); the account's cash (CASH_USD, the remainder row) 3,000 → 2,100.
- USD deposit (estimate): 5,000 → 5,200.
- Fund platform (exact, CNY): CN_FUND_A 20,000 → 20,500; QDII_FUND (not included) 8,000 → 8,100.
- Insurance (constant value): 30,000 → 31,000, recorded as not rebalanceable.
Rates at the syncs: USDCNY 6.65 → 6.60.
"""
from __future__ import annotations

import json
from datetime import date, datetime

import pytest

from src.services.fx_effect import compute_fx_effect
from src.services.since_last_sync import compute_since_last_sync
from src.services.since_last_sync.forecast import contribution_status
from tests.services.fx_effect._helpers import holding, make_cfg, rate_path, trade

D0, D1 = date(2026, 11, 9), date(2026, 11, 16)
TODAY = date(2026, 11, 17)
CFG_GROUPS = ("us_brokers", "usd_deposits")
CNY_GROUPS = ("cn_funds", "insurance")


def path_rate(day):
    return round(6.70 - 0.005 * (day - date(2026, 10, 1)).days, 6)


def cfg():
    return make_cfg(*CFG_GROUPS, cny=CNY_GROUPS)


def _flags(rebalanceable=True, top="Equity"):
    return {"top_class": top, "rebalanceable": rebalanceable}


def _snapshot(as_of, rate, natives, *, insurance=True, classes=True):
    groups = {"us_brokers": {"native": natives["VTI"] + natives["BND"] + natives["SGOV"] + natives["CASH"]},
              "usd_deposits": {"native": natives["DEP"]},
              "cn_funds": {"native": natives["CNA"] + natives["QDII"]}}
    assets = {
        "US_STK_VTI": {"native": natives["VTI"], "group": "us_brokers"},
        "US_STK_BND": {"native": natives["BND"], "group": "us_brokers"},
        "US_STK_SGOV": {"native": natives["SGOV"], "group": "us_brokers"},
        "CASH_USD": {"native": natives["CASH"], "group": "us_brokers"},
        "CASH_Deposit_BankA_USD": {"native": natives["DEP"], "group": "usd_deposits"},
        "CN_FUND_A": {"native": natives["CNA"], "group": "cn_funds"},
        "QDII_FUND": {"native": natives["QDII"], "group": "not_included"},
    }
    if insurance:
        groups["insurance"] = {"native": natives["INS"]}
        assets["INS_POLICY"] = {"native": natives["INS"], "group": "insurance"}
    if classes:
        for aid, entry in assets.items():
            entry.update(_flags(aid != "INS_POLICY", "Insurance" if aid == "INS_POLICY" else "Equity"))
    return {"as_of": as_of.isoformat(), "groups": groups, "assets": assets,
            "rates": {"USDCNY": {"rate": rate, "date": as_of.isoformat(), "source": "sync"},
                      "HKDCNY": {"rate": 0.85, "date": as_of.isoformat(), "source": "sync"}}}


START = dict(VTI=10_000.0, BND=1_500.0, SGOV=0.0, CASH=3_000.0, DEP=5_000.0, CNA=20_000.0, QDII=8_000.0,
             INS=30_000.0)
END = dict(VTI=10_400.0, BND=0.0, SGOV=2_000.0, CASH=2_100.0, DEP=5_200.0, CNA=20_500.0, QDII=8_100.0,
           INS=31_000.0)


def _metrics(snap, nw, pl, forecast=None):
    out = {"snapshot_date": snap["as_of"], "fx_snapshot": snap,
           "rebalanceable": {"net_worth": nw, "lifetime_pl": pl, "unrealized_pl": pl, "realized_pl": 0.0},
           "all_assets": {"net_worth": nw + 31_000.0, "lifetime_pl": pl, "unrealized_pl": pl,
                          "realized_pl": 0.0}}
    if forecast is not None:
        out["forecast_base"] = forecast
    return out


def sync_row(db, recorded, metrics, trigger="sync"):
    db.execute("INSERT INTO sync_metrics_log (recorded_at, trigger, ledger_hashes, metrics) VALUES (?, ?, '{}', ?)",
               [recorded, trigger, json.dumps(metrics)])


def forecast_base(nw, *, contribution=3_000.0, status="available", ret=0.06, currency="CNY", target=600_000.0):
    return {"evaluation_currency": currency, "current_nw": nw, "current_nw_reason": None,
            "monthly_contribution": contribution if status == "available" else 0.0,
            "run_rate_status": status, "expected_return": ret, "volatility": 0.12,
            "return_basis": "measured", "target": target, "years_to_target": None,
            "crossing_years": {"p50": 8.0}}


def _registry(db):
    for aid, cls in (("US_STK_VTI", "US Equity ETF"), ("US_STK_BND", "Bond"), ("US_STK_SGOV", "Bond"),
                     ("CASH_USD", "Cash Checking"), ("CASH_Deposit_BankA_USD", "Cash Deposit"),
                     ("CN_FUND_A", "CN Equity"), ("QDII_FUND", "US Equity"), ("INS_POLICY", "Insurance")):
        db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
                   [aid, aid, cls])


@pytest.fixture
def two_syncs(db):
    rate_path(db, date(2026, 10, 1), TODAY, 6.70, -0.005)
    _registry(db)
    trade(db, date(2026, 11, 11), "US_STK_BND", "sell", 20, 75.0, 1_500.0)
    trade(db, date(2026, 11, 12), "US_STK_VTI", "buy", 2, 200.0, -400.0)
    trade(db, date(2026, 11, 13), "US_STK_SGOV", "buy", 20, 100.0, -2_000.0)
    holding(db, TODAY, "INS_POLICY", "Insurance_Excel", qty=1, native=31_000.0, currency="CNY")
    holding(db, TODAY, "QDII_FUND", "CN_Fund_Excel", qty=8_100, native=8_100.0, currency="CNY")
    sync_row(db, datetime(2026, 11, 9, 8), _metrics(_snapshot(D0, 6.65, START), 160_000.0, 20_000.0,
                                                    forecast_base(160_000.0)))
    sync_row(db, datetime(2026, 11, 16, 8), _metrics(_snapshot(D1, 6.60, END), 162_000.0, 21_500.0,
                                                     forecast_base(162_000.0, status="no_ttm_data")))
    return db


def usd(db):
    from src.services.money.reporting import CurrencyChoice, build_context
    return build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=TODAY)


def cny(db):
    from src.services.money.reporting import cny_context
    return cny_context(db, today=TODAY)


def body(db, *, all_assets=False, ctx=None):
    return compute_since_last_sync(db, include_non_rebalanceable=all_assets, ctx=ctx or cny(db),
                                   today=TODAY, cfg=cfg())


def causes(b):
    return {c["key"]: c for c in b["net_worth"]["causes"]}


def assets(b):
    return {a["asset_id"]: a for a in b["net_worth"]["assets"]}


# ── A3.2 identity: the causes add up to the change ───────────────────────────────

@pytest.mark.parametrize("all_assets", [False, True])
@pytest.mark.parametrize("view", ["CNY", "USD"])
def test_causes_add_up_to_the_change(two_syncs, all_assets, view):
    b = body(two_syncs, all_assets=all_assets, ctx=usd(two_syncs) if view == "USD" else None)
    nw = b["net_worth"]
    assert b["net_worth_reason"] is None and not nw["unknown_assets"]
    assert nw["change"] == round(nw["after"] - nw["before"], 2)
    assert sum(c["amount"] for c in nw["causes"]) + nw["not_attributed"] == pytest.approx(nw["change"], abs=1e-6)
    assert abs(nw["not_attributed"]) <= 0.05 and "bridge_gap" not in b["problems"]
    for a in nw["assets"]:
        parts = sum(a[k] or 0.0 for k in ("market", "currency", "trades", "balances", "constant_value"))
        assert parts == pytest.approx(a["change"], abs=0.02), a


def test_cny_view_values_and_parts(two_syncs):
    nw = body(two_syncs, all_assets=True)["net_worth"]
    rows = assets({"net_worth": nw})
    vti = rows["US_STK_VTI"]
    assert (vti["value_before"], vti["value_after"]) == (66_500.0, 68_640.0)
    buy_rate = path_rate(date(2026, 11, 12))  # the 400 paid in, at its trade date's rate
    assert vti["currency"] == pytest.approx(10_000.0 * (6.60 - 6.65) + 400.0 * (6.60 - buy_rate), abs=0.01)
    assert vti["trades"] == pytest.approx(400.0 * buy_rate, abs=0.01)
    assert vti["market"] is not None and vti["balances"] is None
    # CASH_USD is the remainder row: its move is a balance move, never market (D4)
    cash = rows["CASH_USD"]
    assert cash["market"] is None and cash["balances"] is not None and cash["status"] == "continuing"
    # estimate deposit: balances = change − currency
    dep = rows["CASH_Deposit_BankA_USD"]
    assert dep["method"] == "estimate" and dep["market"] is None and dep["trades"] is None
    assert dep["balances"] == pytest.approx(dep["change"] - dep["currency"], abs=0.01)
    # CNY fund in the CNY view: no currency effect
    assert rows["CN_FUND_A"]["currency"] == 0.0 and rows["CN_FUND_A"]["market"] == 500.0
    # insurance: the step is constant_value (D3)
    ins = rows["INS_POLICY"]
    assert ins["method"] == "constant" and ins["constant_value"] == 1_000.0 and ins["currency"] == 0.0
    assert set(nw["new_assets"]) == {"US_STK_SGOV"} and set(nw["removed_assets"]) == {"US_STK_BND"}


def test_qdii_currency_is_zero_in_both_views_with_a_note(two_syncs):
    for ctx in (None, usd(two_syncs)):
        nw = body(two_syncs, ctx=ctx)["net_worth"]
        qdii = assets({"net_worth": nw})["QDII_FUND"]
        assert qdii["method"] == "not_included" and qdii["currency"] == 0.0
        assert qdii["market"] == pytest.approx(qdii["change"] - qdii["trades"], abs=0.01)
        assert nw["not_included_note"]["count"] == 1


def test_usd_view_is_native_first(two_syncs):
    nw = body(two_syncs, ctx=usd(two_syncs))["net_worth"]
    rows = assets({"net_worth": nw})
    vti, fund = rows["US_STK_VTI"], rows["CN_FUND_A"]
    assert (vti["value_before"], vti["value_after"]) == (10_000.0, 10_400.0) and vti["currency"] == 0.0
    assert fund["value_before"] == round(20_000.0 / 6.65, 2) and fund["value_after"] == round(20_500.0 / 6.60, 2)
    assert fund["currency"] != 0.0  # a CNY asset carries the currency effect in the USD view


# ── D4: parity with /fx-effect at all assets ────────────────────────────────────

@pytest.mark.parametrize("view", ["CNY", "USD"])
def test_currency_line_equals_fx_effect_at_all_assets(two_syncs, view):
    ctx = usd(two_syncs) if view == "USD" else cny(two_syncs)
    b = body(two_syncs, all_assets=True, ctx=ctx)
    fx = compute_fx_effect(two_syncs, period="since_last_sync", today=TODAY, cfg=cfg(), ctx=ctx)
    assert fx["total"]["complete"] is True
    assert causes(b)["currency"]["amount"] == pytest.approx(fx["total"]["currency_effect"], abs=0.02)


def test_default_scope_leaves_out_a_non_rebalanceable_asset(two_syncs):
    rebal, every = body(two_syncs), body(two_syncs, all_assets=True)
    assert "INS_POLICY" not in assets(rebal) and "INS_POLICY" in assets(every)
    assert causes(rebal)["constant_value"]["amount"] == 0.0
    assert causes(every)["constant_value"]["amount"] == 1_000.0
    assert rebal["scope"] == "rebalanceable" and every["scope"] == "all_assets"
    assert every["net_worth"]["before"] - rebal["net_worth"]["before"] == pytest.approx(30_000.0)


def test_valuation_basis_ties_the_ends_to_the_recorded_net_worth(two_syncs):
    nw = body(two_syncs)["net_worth"]
    assert nw["recorded_before"] == 160_000.0 and nw["recorded_after"] == 162_000.0
    assert nw["valuation_basis_before"] == round(160_000.0 - nw["before"], 2)
    assert nw["valuation_basis_after"] == round(162_000.0 - nw["after"], 2)
    usd_nw = body(two_syncs, ctx=usd(two_syncs))["net_worth"]
    assert usd_nw["recorded_after"] == round(162_000.0 / 6.60, 2)  # the sync's own rate


# ── A4: snapshots before A3.1 ───────────────────────────────────────────────────

def test_older_snapshots_without_insurance_or_classes(db):
    rate_path(db, date(2026, 10, 1), TODAY, 6.70, -0.005)
    _registry(db)
    sync_row(db, datetime(2026, 11, 9, 8), _metrics(_snapshot(D0, 6.65, START, insurance=False, classes=False),
                                                    160_000.0, 20_000.0))
    sync_row(db, datetime(2026, 11, 16, 8), _metrics(_snapshot(D1, 6.60, END), 162_000.0, 21_500.0))
    b = body(db, all_assets=True)
    nw = b["net_worth"]
    assert causes(b)["constant_value"]["reason"] == "not_recorded"
    assert "INS_POLICY" not in assets(b)
    assert nw["reclassified"] is None and nw["reclassified_reason"] == "classes_not_recorded"
    assert b["forecast"] is None and b["forecast_reason"] == "forecast_not_recorded"


def test_unknown_native_is_listed_and_left_out(two_syncs):
    two_syncs.execute("UPDATE sync_metrics_log SET metrics = json_merge_patch(metrics, ?) WHERE id = "
                      "(SELECT MAX(id) FROM sync_metrics_log)",
                      [json.dumps({"fx_snapshot": {"assets": {"CN_FUND_A": {"native": None}}}})])
    nw = body(two_syncs)["net_worth"]
    assert "CN_FUND_A" in nw["unknown_assets"] and "CN_FUND_A" not in assets({"net_worth": nw})
    assert sum(c["amount"] for c in nw["causes"]) + nw["not_attributed"] == pytest.approx(nw["change"], abs=1e-6)


def test_reclassified_asset_is_listed(two_syncs):
    two_syncs.execute("UPDATE sync_metrics_log SET metrics = json_merge_patch(metrics, ?) WHERE id = "
                      "(SELECT MAX(id) FROM sync_metrics_log)",
                      [json.dumps({"fx_snapshot": {"assets": {"CN_FUND_A": {"top_class": "Fixed Income"}}}})])
    moved = body(two_syncs)["net_worth"]["reclassified"]
    assert [(m["asset_id"], m["from_class"], m["to_class"], m["moves_scope"]) for m in moved] == [
        ("CN_FUND_A", "Equity", "Fixed Income", False)]


# ── D2: which two syncs ──────────────────────────────────────────────────────────

def test_same_day_rerun_compares_with_the_earlier_day(two_syncs):
    sync_row(two_syncs, datetime(2026, 11, 16, 20), _metrics(_snapshot(D1, 6.60, END), 162_000.0, 21_500.0))
    b = body(two_syncs)
    assert b["start_rule"] == "previous_day"
    assert (b["start"]["as_of"], b["end"]["as_of"]) == (D0.isoformat(), D1.isoformat())


def test_only_same_day_runs_fall_back_to_the_previous_run(db):
    rate_path(db, date(2026, 10, 1), TODAY, 6.70, -0.005)
    _registry(db)
    for hour in (8, 20):
        sync_row(db, datetime(2026, 11, 16, hour), _metrics(_snapshot(D1, 6.60, END), 162_000.0, 21_500.0))
    b = body(db)
    assert b["start_rule"] == "previous_run" and b["start"]["sync_id"] != b["end"]["sync_id"]
    assert b["net_worth"]["change"] == 0.0


def test_rows_of_other_triggers_are_never_a_sync(two_syncs):
    """Guardrail 1: an owner action row is not a sync, for this endpoint and for /fx-effect."""
    sync_row(two_syncs, datetime(2026, 11, 17, 8), _metrics(_snapshot(TODAY, 6.50, END), 1.0, 1.0),
             trigger="twr_rereview")
    b = body(two_syncs)
    assert (b["start"]["as_of"], b["end"]["as_of"]) == (D0.isoformat(), D1.isoformat())
    fx = compute_fx_effect(two_syncs, period="since_last_sync", today=TODAY, cfg=cfg())
    assert (fx["from_date"], fx["to_date"]) == (D0.isoformat(), D1.isoformat())


def test_agent_run_is_a_sync_and_says_so(two_syncs):
    sync_row(two_syncs, datetime(2026, 11, 17, 8), _metrics(_snapshot(TODAY, 6.58, END), 162_000.0, 21_500.0),
             trigger="agent")
    b = body(two_syncs)
    assert b["end"]["started_by"] == "agent" and b["start"]["started_by"] == "owner"
    assert b["end"]["as_of"] == TODAY.isoformat() and b["start"]["as_of"] == D1.isoformat()


def test_fewer_than_two_syncs_is_a_reason_not_an_error(db):
    b = body(db)
    assert b["start"] is None and b["net_worth"] is None
    assert b["net_worth_reason"] == b["pnl_reason"] == b["forecast_reason"] == "no_previous_sync_snapshot"


# ── A3.4 P&L ─────────────────────────────────────────────────────────────────────

def test_pnl_in_cny_and_a_reason_in_usd(two_syncs):
    b = body(two_syncs)
    assert b["pnl"]["lifetime"] == {"before": 20_000.0, "after": 21_500.0, "change": 1_500.0}
    u = body(two_syncs, ctx=usd(two_syncs))
    assert u["pnl"] is None and u["pnl_reason"] == "stored_cny_only"


# ── A3.3 forecast (D5) ───────────────────────────────────────────────────────────

def test_forecast_steps_add_up_and_name_the_contribution_state(two_syncs):
    f = body(two_syncs)["forecast"]
    assert [s["key"] for s in f["steps"]] == ["net_worth", "contribution", "return", "target"]
    assert sum(s["change"] for s in f["steps"]) == pytest.approx(f["change"], abs=0.02)
    assert f["inputs_before"]["contribution_status"] == "available"
    assert f["inputs_after"]["contribution_status"] == "assumed"
    assert f["inputs_after"]["monthly_contribution"] == 0.0
    assert f["steps"][1]["change"] > 0  # contribution lost → later
    assert f["evaluation_currency"] == "CNY"


def test_forecast_compares_only_one_goal_currency(two_syncs):
    sync_row(two_syncs, datetime(2026, 11, 17, 8),
             _metrics(_snapshot(TODAY, 6.58, END), 162_000.0, 21_500.0,
                      forecast_base(24_000.0, currency="USD", target=90_000.0)))
    b = body(two_syncs)
    assert b["forecast"] is None and b["forecast_reason"] == "evaluation_currency_changed"


def test_an_unreachable_step_nulls_the_rest(two_syncs):
    two_syncs.execute("UPDATE sync_metrics_log SET metrics = json_merge_patch(metrics, ?) WHERE id = "
                      "(SELECT MAX(id) FROM sync_metrics_log)",
                      [json.dumps({"forecast_base": {"expected_return": None}})])
    f = body(two_syncs)["forecast"]
    assert f["years_after"] is None and f["change"] is None
    assert [s["reason"] for s in f["steps"]] == [None, None, "unreachable", "unreachable"]


@pytest.mark.parametrize("status, expected", [("available", "available"), ("missing_rate", "unavailable"),
                                              ("no_ttm_data", "assumed"), (None, "assumed")])
def test_contribution_status(status, expected):
    assert contribution_status(status) == expected
