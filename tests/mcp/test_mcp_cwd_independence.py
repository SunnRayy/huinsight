"""Regression tests for Bug 2A: CWD-independent config resolution & co-authority P&L parity (Rule 24)."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src.config import _resolve_config_file, load_config, resolve_repo_path
from src.database.connector import DatabaseConnector
from src.identity.authority_resolver import AuthorityResolver
from src.mcp.tools import (
    tool_get_headline_drilldown,
    tool_get_monthly_check_snapshot,
    tool_get_portfolio_overview,
    tool_get_scenario_pack,
)
from src.services.light_ledger.clock import app_today
from src.services.pnl import Scope, compute_portfolio_pnl
from src.services.portfolio_semantics import build_portfolio_summary_semantics
from src.services.valuation.canonical_underlyings import load_canonical_underlyings
from src.sources.reader_config import load_reader_config
from src.sync.reference_export import _load_reference_config
from tests.mcp._fixture import FX_RATE, build_mcp_db

XFER_ASSET = "US_STK_DEMO_XFER"


def _build_coauthority_transfer_db(tmp_path: Path) -> Path:
    """Seed a synthetic DB with a Schwab -> IBKR transferred US_STK_* asset.

    Buy 100 sh @ $100 in Schwab_CSV; sell 40 sh @ $125 in Broker_IBKR (+$1,000 = +¥6,800
    realized with merged FIFO; would falsely become +$5,000 = +¥34,000 if Schwab buy lots
    were dropped when AuthorityResolver degraded outside repo root!). Remaining holding:
    60 sh @ $130 (cost $100) in Broker_IBKR.
    """
    on = app_today()
    now_dt = datetime(on.year, on.month, on.day, 10, 0, 0)
    db_path = build_mcp_db(tmp_path, name="cwd_parity.duckdb", today=on)
    with DatabaseConnector(str(db_path)) as conn:
        conn.execute(
            "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
            "VALUES (?, 'Demo Transferred Equity', 'US Equity', TRUE)",
            [XFER_ASSET],
        )
        conn.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
            "market_price_unit, market_value, currency, account, source_system, is_shadow, "
            "market_value_native, fx_rate, price_source, price_updated_at) "
            "VALUES (?, ?, 'Demo Transferred Equity', 60.0, 100.0, 130.0, ?, 'USD', 'IBKR', "
            "'Broker_IBKR', FALSE, 7800.0, ?, 'live', ?)",
            [on, XFER_ASSET, 60.0 * 130.0 * FX_RATE, FX_RATE, now_dt],
        )
        conn.execute(
            "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, "
            "quantity, price_unit, amount_net, source_system, currency, is_provisional) "
            "VALUES (?, ?, 'Demo Transferred Equity', 'buy', 100.0, 100.0, -10000.0, 'Schwab_CSV', 'USD', FALSE)",
            [on - timedelta(days=120), XFER_ASSET],
        )
        conn.execute(
            "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, "
            "quantity, price_unit, amount_net, source_system, currency, is_provisional) "
            "VALUES (?, ?, 'Demo Transferred Equity', 'sell', 40.0, 125.0, 5000.0, 'Broker_IBKR', 'USD', FALSE)",
            [on - timedelta(days=20), XFER_ASSET],
        )
    return db_path


def _collect_all_surfaces(db: DatabaseConnector) -> dict:
    pnl = compute_portfolio_pnl(db, scope=Scope())
    xfer = next(a for a in pnl.assets if a.asset_id == XFER_ASSET)
    sem = build_portfolio_summary_semantics(db)
    overview = tool_get_portfolio_overview(db, {"currency": "CNY"})
    drilldown = tool_get_headline_drilldown(db, {"metric": "lifetime_gain", "currency": "CNY"})
    monthly = tool_get_monthly_check_snapshot(db, {"currency": "CNY"})
    q_pack = tool_get_scenario_pack(db, {"pack": "quarterly_north_star", "currency": "CNY"})
    single_pack = tool_get_scenario_pack(
        db, {"pack": "single_asset_decision", "asset_id": XFER_ASSET, "currency": "CNY"}
    )
    return {
        "xfer_realized_cny": round(xfer.realized_cny, 2),
        "xfer_lifetime_cny": round(xfer.lifetime_cny or 0.0, 2),
        "sem": sem,
        "overview_summary": overview["summary"],
        "drilldown_total_realized": drilldown.get("total_realized"),
        "drilldown_total_lifetime": drilldown.get("total_lifetime"),
        "monthly_nw": monthly.get("headline", {}).get("net_worth"),
        "q_pack": q_pack,
        "single_pack": single_pack,
    }


def test_mcp_and_pnl_surfaces_exact_parity_across_cwd(tmp_path, monkeypatch):
    db_path = _build_coauthority_transfer_db(tmp_path)
    outside_dir = tmp_path / "external_mcp_cwd"
    outside_dir.mkdir()

    with DatabaseConnector(str(db_path), read_only=True) as db:
        at_root = _collect_all_surfaces(db)

    # Sanity: merged Schwab+IBKR FIFO realized gain is exactly +$1,000 * 6.80 = +¥6,800 (not +¥34,000!).
    assert at_root["xfer_realized_cny"] == pytest.approx(6800.0, abs=0.01)

    monkeypatch.chdir(outside_dir)
    with DatabaseConnector(str(db_path), read_only=True) as db:
        outside = _collect_all_surfaces(db)

    assert outside["xfer_realized_cny"] == at_root["xfer_realized_cny"]
    assert outside["xfer_lifetime_cny"] == at_root["xfer_lifetime_cny"]
    assert outside["sem"]["total_realized_pl"] == at_root["sem"]["total_realized_pl"]
    assert outside["sem"]["total_lifetime_pl"] == at_root["sem"]["total_lifetime_pl"]
    assert outside["sem"]["net_worth"] == at_root["sem"]["net_worth"]
    assert outside["overview_summary"] == at_root["overview_summary"]
    assert outside["drilldown_total_realized"] == at_root["drilldown_total_realized"]
    assert outside["drilldown_total_lifetime"] == at_root["drilldown_total_lifetime"]
    assert outside["monthly_nw"] == at_root["monthly_nw"]
    assert outside["q_pack"] == at_root["q_pack"]
    assert outside["single_pack"] == at_root["single_pack"]


def test_config_and_authority_resolution_from_external_cwd(tmp_path, monkeypatch):
    outside_dir = tmp_path / "other_cwd"
    outside_dir.mkdir()
    monkeypatch.chdir(outside_dir)

    # AuthorityResolver finds config/source_authority.yaml and keeps co-authority sources
    resolver = AuthorityResolver()
    assert resolver.coauthority_sources() == frozenset({"Schwab_CSV", "Broker_IBKR"})

    # Relative config loaders all resolve cleanly outside repo root
    assert resolve_repo_path("config/source_authority.yaml").is_file()
    assert _resolve_config_file(Path("config/settings.yaml")).is_file()
    assert "database" in load_config("config/settings.yaml")
    underlyings, _ = load_canonical_underlyings()
    assert underlyings.get("VOO") == "SP500"
    assert load_reader_config(Path("config/readers/gold.yaml")).identity.source_key == "gold"
    assert isinstance(_load_reference_config(), list)

    # Local CWD file still takes precedence over repo root (preserves chdir test fixtures)
    local_cfg = outside_dir / "config" / "custom_local.yaml"
    local_cfg.parent.mkdir(parents=True, exist_ok=True)
    local_cfg.write_text("finance_dir: ./from-cwd\n", encoding="utf-8")
    assert resolve_repo_path("config/custom_local.yaml").resolve() == local_cfg.resolve()

    # Custom nonexistent path still returns [] for backward compatibility
    assert AuthorityResolver(config_path="config/does_not_exist_custom.yaml").rules == []

    # Default config/source_authority.yaml missing MUST fail loud (never silently return [])
    monkeypatch.setattr(
        "src.identity.authority_resolver.resolve_repo_path",
        lambda p: tmp_path / "missing_authority.yaml",
    )
    with pytest.raises(FileNotFoundError):
        AuthorityResolver()

    # Empty default config/source_authority.yaml MUST fail loud with ValueError
    empty_auth = tmp_path / "empty_authority.yaml"
    empty_auth.write_text("rules: []\n", encoding="utf-8")
    monkeypatch.setattr("src.identity.authority_resolver.resolve_repo_path", lambda p: empty_auth)
    with pytest.raises(ValueError, match="Empty default source_authority.yaml"):
        AuthorityResolver()
