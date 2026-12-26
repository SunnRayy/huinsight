"""What each sync records for since-last-sync (docs/api-specs/since-last-sync.md A3.1). Synthetic."""
from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from src.services.money.run_rates import RunRate, RunRates
from src.services.since_last_sync.record import annotate_snapshot, scope_flags
from tests.services.fx_effect._helpers import holding, make_cfg

TODAY = date(2026, 11, 17)
RATES = RunRates({"USDCNY": RunRate("USDCNY", 6.6, TODAY, "live:yfinance", "today")})


def _asset(aid, top, sub="X"):
    return SimpleNamespace(asset_id=aid, top_class=top, sub_class=sub)


def _registry(db, rows):
    for aid, cls in rows:
        db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
                   [aid, aid, cls])


def test_flags_follow_the_headline_rule_on_portfolio_assets(db):
    """Guardrail 3: the id set and the name filter of is_excluded_value, on the same assets."""
    portfolio = [_asset("US_STK_VTI", "Equity"), _asset("Property_HOME", "Real Estate"),
                 _asset("CN_FUND_X", "Equity")]
    flags = scope_flags(db, ["US_STK_VTI", "Property_HOME", "CN_FUND_X"], portfolio,
                        excluded_ids={"CN_FUND_X"})
    assert flags == {"US_STK_VTI": {"top_class": "Equity", "rebalanceable": True},
                     "Property_HOME": {"top_class": "Real Estate", "rebalanceable": False},
                     "CN_FUND_X": {"top_class": "Equity", "rebalanceable": False}}


def test_an_asset_outside_the_portfolio_uses_its_taxonomy_class(db):
    _registry(db, [("US_STK_SGOV", "Bond"), ("Property_FLAT", "Property")])
    flags = scope_flags(db, ["US_STK_SGOV", "Property_FLAT", "UNKNOWN_ID"], [])
    assert flags["US_STK_SGOV"]["rebalanceable"] is True
    assert flags["Property_FLAT"]["rebalanceable"] is False  # Property_% is in the id set
    assert flags["UNKNOWN_ID"] == {"top_class": "Unclassified", "rebalanceable": True}


def test_annotate_adds_both_keys_to_every_asset(db):
    snap = {"assets": {"US_STK_VTI": {"native": 1.0, "group": "us_brokers"}}}
    annotate_snapshot(db, snap, [_asset("US_STK_VTI", "Equity")])
    assert snap["assets"]["US_STK_VTI"] == {"native": 1.0, "group": "us_brokers", "top_class": "Equity",
                                            "rebalanceable": True}


def _record(db, **patches):
    from src.services.sync_metrics_log import record_sync_metrics
    portfolio = SimpleNamespace(assets=[_asset("US_STK_VTI", "Equity")])

    def headline(_db, keep=None):
        if keep is not None:
            keep["portfolio"] = portfolio
        return {}

    with patch("src.services.sync_metrics_log.headline_metrics", headline), \
            patch("src.services.sync_metrics_log.ledger_input_hashes", return_value={}), \
            patch("src.services.money.exposure.load_exposure", return_value=make_cfg("us_brokers")), \
            patch("src.services.forecast_levers.forecast_base_in_g",
                  patches.get("forecast", lambda _db: {"evaluation_currency": "CNY", "years_to_target": 9.1})):
        row_id = record_sync_metrics(db, {}, run_rates=RATES)
    return json.loads(db.execute("SELECT metrics FROM sync_metrics_log WHERE id = ?", [row_id]).fetchone()[0])


def test_a_sync_row_records_flags_and_the_forecast_base(db):
    holding(db, TODAY, "US_STK_VTI", "Schwab_CSV", qty=10, native=2_000.0, rate_value=6.6, fx_date=TODAY)
    metrics = _record(db)
    assert metrics["fx_snapshot"]["assets"]["US_STK_VTI"]["rebalanceable"] is True
    assert metrics["fx_snapshot"]["assets"]["US_STK_VTI"]["top_class"] == "Equity"
    assert metrics["forecast_base"] == {"evaluation_currency": "CNY", "years_to_target": 9.1}


def test_a_failing_forecast_base_never_blocks_the_row(db):
    def boom(_db):
        raise RuntimeError("no goal")
    metrics = _record(db, forecast=boom)
    assert "forecast_base" not in metrics and "fx_snapshot" in metrics and "fx_used" in metrics


def test_forecast_base_is_in_the_goal_currency_only(db):
    """Guardrail 4: the base carries G; no request currency, no converted amount."""
    from src.services.forecast_levers import forecast_base_in_g
    goal = {"target_amount": 80_000.0, "target_currency": "USD"}
    with patch("src.services.goal_resolver.resolve_north_star_goal", return_value=goal):
        base = forecast_base_in_g(db)
    assert base["evaluation_currency"] == "USD" and base["target"] == 80_000.0
    assert set(base) == {"evaluation_currency", "current_nw", "current_nw_reason", "monthly_contribution",
                         "run_rate_status", "expected_return", "volatility", "return_basis", "target",
                         "years_to_target", "crossing_years"}
    # no USDCNY row in this DB: a USD goal's inputs are unknown, never a CNY fallback
    assert base["run_rate_status"] == "missing_rate" and base["return_basis"] == "unavailable"
    assert base["current_nw"] is None and base["years_to_target"] is None
