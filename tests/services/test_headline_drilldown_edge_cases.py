"""Edge-case & reason-propagation regression tests for Headline Figure Drill-Down (P2)."""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

from src.services.drilldown import (
    build_lifetime_gain_drilldown,
    build_unrealized_pnl_drilldown,
    build_xirr_drilldown,
)
from tests.services.test_headline_drilldown import (
    TODAY,
    _build_fixture_db,
    _ctx,
    _exposure_cfg,
)


def test_last_36m_and_uncosted_realized_and_name_only_exclusion(tmp_path):
    """Covers last_36m, uncosted asset with manual realized, and class-name-only exclusion."""
    db = _build_fixture_db(tmp_path, with_returns=True, with_fx=True)
    try:
        # 1. Manual-realized-only on uncosted BOND_UNCOSTED (still has no known cost)
        db.execute(
            "INSERT INTO manual_asset_pnl (asset_id, realized_pnl_cny, as_of_date, memo) "
            "VALUES ('BOND_UNCOSTED', 1500.0, ?, 'coupon')",
            [date(2026, 3, 1)],
        )
        # 2. Class-name-only exclusion: is_rebalanceable=TRUE in registry, but asset_class='Insurance'
        db.execute(
            "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
            "VALUES ('INS_NAME_ONLY', 'Synthetic Policy', 'Insurance', TRUE)"
        )
        db.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
            "market_price_unit, market_value, currency, account, source_system, is_shadow, "
            "market_value_native, fx_rate) "
            "VALUES (?, 'INS_NAME_ONLY', 'Synthetic Policy', 1.0, 50000.0, 50000.0, 50000.0, "
            "'CNY', 'Ins', 'Insurance_Excel', FALSE, 50000.0, 1.0)",
            [TODAY],
        )
        db.execute(
            "INSERT INTO manual_asset_pnl (asset_id, realized_pnl_cny, as_of_date, memo) "
            "VALUES ('INS_NAME_ONLY', 800.0, ?, 'dividend')",
            [date(2026, 4, 1)],
        )

        with patch("src.services.money.exposure.load_exposure", lambda *a, **k: _exposure_cfg()):
            for period in ("all_time", "last_36m"):
                lg = build_lifetime_gain_drilldown(db, period=period, include_non_rebalanceable=False, ctx=_ctx(db, "CNY"))
                assert lg["reconciliation"]["reconciled"] is True, (period, lg["reconciliation"])
                assert abs(lg["reconciliation"]["difference"]) <= 0.05
                up = build_unrealized_pnl_drilldown(db, period=period, include_non_rebalanceable=False, ctx=_ctx(db, "CNY"))
                assert up["reconciliation"]["reconciled"] is True
                xr = build_xirr_drilldown(db, period=period, include_non_rebalanceable=False, ctx=_ctx(db, "CNY"))
                assert xr["period"] == period
    finally:
        db.close()


def test_forced_exceptions_surface_computation_failed_reasons(tmp_path):
    """B1 regression: caught bridge/account-XIRR failures surface computation_failed, never silent None."""
    db = _build_fixture_db(tmp_path, with_returns=True, with_fx=True)
    try:
        with patch("src.services.drilldown.lifetime_gain.build_lifetime_bridge", side_effect=RuntimeError("boom")):
            lg = build_lifetime_gain_drilldown(db, period="all_time", ctx=_ctx(db, "CNY"))
            assert lg["periods"]["bridge_to_headline"] is None
            assert lg["periods"]["bridge_unavailable_reason"] == "computation_failed"

        with patch("src.services.drilldown.xirr.build_asset_xirr", side_effect=RuntimeError("boom")):
            xr = build_xirr_drilldown(db, period="all_time", ctx=_ctx(db, "CNY"))
            assert xr["by_account_xirr"] is None
            assert xr["by_account_xirr_unavailable_reason"] == "computation_failed"
    finally:
        db.close()


def test_missing_fx_surfaces_periods_reason_and_per_field_reasons_in_usd(tmp_path):
    """B1 + B2 regression: missing historical FX populates periods_unavailable_reason and all *_reason fields."""
    db = _build_fixture_db(tmp_path, with_returns=True, with_fx=True)
    try:
        # Delete historical FX rates except TODAY so monthly returns conversion hits missing_rate
        db.execute("DELETE FROM fx_daily WHERE date < ?", [TODAY])
        # Add early manual cost so USD mode triggers missing_rate on cost/unrealized/lifetime
        db.execute(
            "INSERT INTO manual_asset_pnl (asset_id, cost_basis_cny, as_of_date, memo) "
            "VALUES ('BOND_UNCOSTED', 20000.0, ?, 'old manual cost')",
            [date(2020, 1, 15)],
        )

        with patch("src.services.money.exposure.load_exposure", lambda *a, **k: _exposure_cfg()):
            lg = build_lifetime_gain_drilldown(db, period="all_time", ctx=_ctx(db, "USD"))
            assert lg["periods"]["years"] == []
            assert lg["periods"]["unavailable_reason"] == "missing_rate"
            assert lg["by_status"]["active_costed"]["unrealized_reason"] == "missing_rate"
            assert lg["by_status"]["active_costed"]["lifetime_reason"] == "missing_rate"
            bond_asset = next(a for a in lg["assets"] if a["asset_id"] == "BOND_UNCOSTED")
            assert bond_asset["cost_basis_reason"] == "missing_rate"
            assert bond_asset["unrealized_reason"] == "missing_rate"
            assert bond_asset["lifetime_reason"] == "missing_rate"

            up = build_unrealized_pnl_drilldown(db, period="all_time", ctx=_ctx(db, "USD"))
            assert up["headline"]["cost_basis_reason"] == "missing_rate"
            assert up["headline"]["non_cash_cost_basis_reason"] == "missing_rate"
            assert up["buckets"]["unknown"]["total_unrealized_reason"] == "missing_rate"
            assert up["buckets"]["unknown"]["cost_basis_reason"] == "missing_rate"
            assert any(c.get("unrealized_reason") == "missing_rate" for c in up["by_class"])
            assert any(v.get("unrealized_reason") == "missing_rate" for v in up["by_vintage"])

            xr = build_xirr_drilldown(db, period="all_time", ctx=_ctx(db, "USD"))
            assert xr["periods"] == []
            assert xr["periods_unavailable_reason"] == "missing_rate"
    finally:
        db.close()


def test_200_assets_fractional_reconciliation_no_rounding_drift(tmp_path):
    """BLOCKING #1 regression: 200+ assets with 0.004 fractional P&L stay reconciled (abs(diff) <= 0.01)."""
    db = _build_fixture_db(tmp_path, with_returns=False, with_fx=True)
    try:
        reg_rows = []
        hold_rows = []
        for idx in range(210):
            aid = f"SYN_EQ_{idx:03d}"
            reg_rows.append((aid, f"Synthetic Asset {idx}", "CN Equity", True))
            # qty=1, cost=100, price=150.004 -> each asset gains a whole amount plus a 0.004 fraction
            # 210 * 0.004 = 0.84 total drift if rounded per-row before summing!
            hold_rows.append((
                TODAY, aid, f"Synthetic Asset {idx}", 1.0, 100.0, 150.004,
                150.004, "CNY", "TTFund", "CN_Fund_Excel", False, 150.004, 1.0,
            ))
        db.executemany(
            "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
            "VALUES (?, ?, ?, ?)",
            reg_rows,
        )
        db.executemany(
            "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
            "market_price_unit, market_value, currency, account, source_system, is_shadow, "
            "market_value_native, fx_rate) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            hold_rows,
        )

        lg = build_lifetime_gain_drilldown(db, period="all_time", ctx=_ctx(db, "CNY"))
        assert lg["reconciliation"]["reconciled"] is True, lg["reconciliation"]
        assert abs(lg["reconciliation"]["difference"]) <= 0.01

        up = build_unrealized_pnl_drilldown(db, period="all_time", ctx=_ctx(db, "CNY"))
        assert up["reconciliation"]["reconciled"] is True, up["reconciliation"]
        assert abs(up["reconciliation"]["difference"]) <= 0.01
    finally:
        db.close()


def test_uncosted_reason_code_normalizes_prose_to_ledger_incomplete():
    """BLOCKING #3 regression: verbose engine prose maps to stable 'ledger_incomplete' code."""
    from types import SimpleNamespace
    from src.services.drilldown._common import uncosted_reason_code
    from src.services.pnl.models import Treatment

    assert uncosted_reason_code(
        SimpleNamespace(cost_unavailable_reason="ledger qty 10 != holding 12", treatment=Treatment.traded)
    ) == "ledger_incomplete"
    assert uncosted_reason_code(
        SimpleNamespace(cost_unavailable_reason=None, treatment=Treatment.balance_only)
    ) == "balance_only"
    assert uncosted_reason_code(
        SimpleNamespace(cost_unavailable_reason=None, treatment=Treatment.traded)
    ) == "no_cost_basis"
