"""Unit tests for src/services/watchers/earmarks.py (rules-and-watchers.md A3, R3, R8)."""
from __future__ import annotations

from datetime import date

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.money.reporting import CurrencyChoice, build_context
from src.services.ratio_management import update_denominator_settings
from src.services.watchers import WatcherValidationError, earmarks as svc

TODAY = date(2026, 6, 15)
RATE = 7.0


@pytest.fixture
def db(tmp_path):
    with DatabaseConnector(str(tmp_path / "earmarks.duckdb")) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        # Synthetic portfolio: Cash Checking (CNY 100k), USD Cash ($10k = 70k), Equity (200k), Property (500k)
        conn.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', ?, 'FRED:DEXCHUS')", [TODAY, RATE])
        assets = [
            ("DEMO_CASH_CNY", "Demo Cash CNY", "Cash Checking", "CNY", 100000.0, 100000.0, 100000.0, 1.0),
            ("DEMO_CASH_USD", "Demo Cash USD", "Cash Deposit", "USD", 10000.0, 70000.0, 10000.0, RATE),
            ("DEMO_EQ_A", "Demo Equity A", "US Equity", "USD", 100.0, 210000.0, 30000.0, RATE),
            ("DEMO_EQ_B", "Demo Equity B", "CN Equity", "CNY", 100.0, 100000.0, 100000.0, 1.0),
            ("Property_DEMO", "Demo Home", "Property", "CNY", 1.0, 500000.0, 500000.0, 1.0),
        ]
        for aid, name, cls, cur, qty, mv_cny, native, fx_rate in assets:
            conn.execute(
                "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
                "VALUES (?, ?, ?, ?)", [aid, name, cls, cls != "Property"]
            )
            conn.execute(
                "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
                "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate, fx_date) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'T', 'Manual', FALSE, ?, ?, ?)",
                [TODAY, aid, name, qty, native / qty, mv_cny, cur, native, fx_rate, TODAY if cur == "USD" else None],
            )
        yield conn


def _ctx(db, currency="CNY"):
    return build_context(db, CurrencyChoice(currency, "query"), usd_ready=True, today=TODAY)


def _fixed(**over):
    return {
        "name": "Tax Reserve", "purpose": "Annual tax pool", "category": "tax_reserve",
        "allocation_mode": "fixed_amount", "amount": 20000, "currency": "CNY", **over,
    }


@pytest.mark.parametrize("payload,code", [
    (_fixed(asset_id="DEMO_CASH_CNY"), "earmark_asset_forbidden"),
    (_fixed(shares=10), "earmark_shares_invalid"),
    (_fixed(amount=0), "earmark_amount_invalid"),
    (_fixed(currency="EUR"), "earmark_currency_invalid"),
    (_fixed(allocation_mode="linked_asset_amount", asset_id=None), "earmark_asset_required"),
    (_fixed(allocation_mode="linked_asset_amount", asset_id="DEMO_CASH_CNY", shares=5), "earmark_shares_invalid"),
    (_fixed(allocation_mode="linked_asset_shares", asset_id=None, amount=None, currency=None, shares=10),
     "earmark_asset_required"),
    (_fixed(allocation_mode="linked_asset_shares", asset_id="DEMO_CASH_USD", amount=1000, currency=None, shares=10),
     "earmark_amount_invalid"),
    (_fixed(allocation_mode="linked_asset_shares", asset_id="DEMO_CASH_USD", amount=None, currency="USD", shares=10),
     "earmark_currency_invalid"),
    (_fixed(allocation_mode="linked_asset_shares", asset_id="DEMO_CASH_USD", amount=None, currency=None, shares=0),
     "earmark_shares_invalid"),
])
def test_three_way_mode_validation(db, payload, code):
    with pytest.raises(WatcherValidationError) as exc:
        svc.create_cash_earmark(db, payload)
    assert exc.value.code == code


def test_gross_ef_unset_honest_absence_and_liquid_set(db):
    svc.create_cash_earmark(db, _fixed(amount=20000, currency="CNY"))
    out = svc.list_cash_earmarks(db, ctx=_ctx(db, "CNY"), today=TODAY)
    rec = out["reconciliation"]
    # Liquid cash = 100k + 70k = 170k (excludes DEMO_EQ_A & Property_DEMO)
    assert rec["liquid_cash_total"] == 170000.0
    assert rec["emergency_fund_mode"] == "unset"
    assert rec["emergency_fund_in_liquid"] is None
    assert rec["emergency_fund_in_liquid_reason"] == "not_set"
    assert rec["liquid_earmarks_total"] == 20000.0
    assert rec["unencumbered_cash"] == 150000.0
    assert rec["unencumbered_cash_reason"] == "gross_ef_unset"


def test_linked_ef_overlap_non_liquid_exclusion_and_over_allocation(db):
    # 1B EF links both DEMO_CASH_CNY (liquid 100k) and DEMO_EQ_A (non-liquid 210k)
    update_denominator_settings(db, {"mode": "linked_assets", "linked_asset_ids": ["DEMO_CASH_CNY", "DEMO_EQ_A"]})
    # Overlap on DEMO_CASH_CNY (40k), USD reserves on DEMO_CASH_USD (11k USD), non-liquid earmark on DEMO_EQ_B
    e1 = svc.create_cash_earmark(db, _fixed(
        name="Overlap", allocation_mode="linked_asset_amount", asset_id="DEMO_CASH_CNY", amount=40000, currency="CNY",
    ))
    svc.create_cash_earmark(db, _fixed(
        name="USD Reserve 1", allocation_mode="linked_asset_amount",
        asset_id="DEMO_CASH_USD", amount=6000, currency="USD",
    ))
    svc.create_cash_earmark(db, _fixed(
        name="USD Reserve 2", allocation_mode="linked_asset_amount",
        asset_id="DEMO_CASH_USD", amount=5000, currency="USD",
    ))
    svc.create_cash_earmark(db, _fixed(
        name="Non-liquid equity sleeve", allocation_mode="linked_asset_shares",
        asset_id="DEMO_EQ_B", amount=None, currency=None, shares=10,
    ))

    out = svc.list_cash_earmarks(db, ctx=_ctx(db, "CNY"), today=TODAY)
    rec = out["reconciliation"]
    assert rec["emergency_fund_in_liquid"] == 100000.0
    assert rec["emergency_fund_non_liquid_asset_ids"] == ["DEMO_EQ_A"]
    assert rec["overlap_warnings"] == [{"earmark_id": e1["id"], "earmark_name": "Overlap", "asset_id": "DEMO_CASH_CNY"}]
    # Liquid earmarks exclude overlapping e1 AND exclude non-liquid DEMO_EQ_B -> only 11k USD = 77k CNY
    assert rec["liquid_earmarks_total"] == 77000.0
    assert rec["non_liquid_earmarks_total"] == 10000.0
    # Unencumbered = 170k - 100k - 77k = -7k (signed!)
    assert rec["unencumbered_cash"] == -7000.0
    assert rec["unencumbered_cash_reason"] is None
    # DEMO_CASH_USD is 10k USD (70k) vs 11k USD earmarked (77k) -> over-allocated
    assert rec["over_allocated_assets"] == [
        {"asset_id": "DEMO_CASH_USD", "earmarked_total": 77000.0, "holding_value": 70000.0}
    ]
    by_name = {e["name"]: e for e in out["earmarks"]}
    assert by_name["Overlap"]["overlaps_emergency_fund"] is True
    assert by_name["USD Reserve 1"]["exceeds_holding_value"] is True
    assert by_name["Non-liquid equity sleeve"]["exceeds_holding_value"] is False


def test_linked_asset_shares_native_first_usd_and_missing_native(db):
    update_denominator_settings(db, {"mode": "fixed_amount", "fixed_amount": 35000, "fixed_currency": "CNY"})
    svc.create_cash_earmark(db, _fixed(
        name="Half USD Cash", allocation_mode="linked_asset_shares",
        asset_id="DEMO_CASH_USD", amount=None, currency=None, shares=5000,
    ))
    cny = svc.list_cash_earmarks(db, ctx=_ctx(db, "CNY"), today=TODAY)
    usd = svc.list_cash_earmarks(db, ctx=_ctx(db, "USD"), today=TODAY)
    assert cny["earmarks"][0]["resolved_value"] == 35000.0
    assert usd["earmarks"][0]["resolved_value"] == 5000.0
    assert usd["reporting_currency"] == "USD" and usd["fx_rate"] == RATE

    # Missing native on USD holding -> null + missing_native in USD view, still known in CNY
    db.execute("UPDATE holdings SET market_value_native = NULL WHERE asset_id = 'DEMO_CASH_USD'")
    usd2 = svc.list_cash_earmarks(db, ctx=_ctx(db, "USD"), today=TODAY)
    assert usd2["earmarks"][0]["resolved_value"] is None
    assert usd2["earmarks"][0]["resolved_value_reason"] == "missing_native"
    assert usd2["reconciliation"]["unencumbered_cash"] is None


def test_missing_fx_rate_returns_null_never_config_fallback(db):
    db.execute("DELETE FROM fx_daily")
    svc.create_cash_earmark(db, _fixed(name="USD Pool", amount=10000, currency="USD"))
    out = svc.list_cash_earmarks(db, ctx=_ctx(db, "CNY"), today=TODAY)
    assert out["earmarks"][0]["resolved_value"] is None
    assert out["earmarks"][0]["resolved_value_reason"] == "missing_rate"
    assert out["reconciliation"]["active_earmarks_total"] is None
    assert out["reconciliation"]["unencumbered_cash"] is None


def test_sold_linked_asset_propagates_asset_not_held_in_both_linked_modes(db):
    update_denominator_settings(db, {"mode": "fixed_amount", "fixed_amount": 50000, "fixed_currency": "CNY"})
    svc.create_cash_earmark(db, _fixed(
        name="Gone Amount", allocation_mode="linked_asset_amount", asset_id="DEMO_SOLD", amount=10000, currency="CNY"
    ))
    svc.create_cash_earmark(db, _fixed(
        name="Gone Shares", allocation_mode="linked_asset_shares",
        asset_id="DEMO_SOLD_2", amount=None, currency=None, shares=100,
    ))
    out = svc.list_cash_earmarks(db, ctx=_ctx(db, "CNY"), today=TODAY)
    for item in out["earmarks"]:
        assert item["resolved_value"] is None and item["resolved_value_reason"] == "asset_not_held"
        assert item["holding_value"] is None and item["holding_value_reason"] == "asset_not_held"
        assert item["exceeds_holding_value"] is None
    rec = out["reconciliation"]
    assert rec["active_earmarks_total"] is None and rec["active_earmarks_reason"] == "asset_not_held"
    assert rec["liquid_earmarks_total"] is None and rec["liquid_earmarks_reason"] == "asset_not_held"
    assert rec["unencumbered_cash"] is None and rec["unencumbered_cash_reason"] == "asset_not_held"


def test_put_preserves_released_status_when_omitted(db):
    created = svc.create_cash_earmark(db, _fixed(status="released"))
    updated = svc.update_cash_earmark(db, created["id"], _fixed(name="Updated Pool"))
    assert updated["status"] == "released" and updated["name"] == "Updated Pool"


def test_b4_sold_asset_in_linked_ef_propagates_asset_not_held(db):
    """B4: Two linked EF assets, one sold + earmark linked to the sold asset -> propagates asset_not_held."""
    update_denominator_settings(
        db, {"mode": "linked_assets", "linked_asset_ids": ["DEMO_CASH_CNY", "DEMO_CASH_SOLD"]}
    )
    svc.create_cash_earmark(db, _fixed(
        name="Sold EF Asset Pool", allocation_mode="linked_asset_amount",
        asset_id="DEMO_CASH_SOLD", amount=20000, currency="CNY",
    ))
    rec = svc.list_cash_earmarks(db, ctx=_ctx(db, "CNY"), today=TODAY)["reconciliation"]
    assert rec["active_earmarks_total"] is None and rec["active_earmarks_reason"] == "asset_not_held"
    assert rec["liquid_earmarks_total"] is None and rec["liquid_earmarks_reason"] == "asset_not_held"
    assert rec["unencumbered_cash"] is None and rec["unencumbered_cash_reason"] == "asset_not_held"


def test_held_zero_value_asset_reports_missing_price_not_not_held(db):
    """#6: Linked asset with quantity > 0 and market_value = 0 reports missing_price, not asset_not_held."""
    db.execute("UPDATE holdings SET market_value = 0, market_value_native = 0 WHERE asset_id = 'DEMO_CASH_CNY'")
    svc.create_cash_earmark(db, _fixed(
        name="Zero Price Shares", allocation_mode="linked_asset_shares",
        asset_id="DEMO_CASH_CNY", amount=None, currency=None, shares=1000,
    ))
    item = svc.list_cash_earmarks(db, ctx=_ctx(db, "CNY"), today=TODAY)["earmarks"][0]
    assert item["holding_value"] is None and item["holding_value_reason"] == "missing_price"
    assert item["resolved_value"] is None and item["resolved_value_reason"] == "missing_price"
    assert item["exceeds_holding_value"] is None


@pytest.mark.parametrize("payload,code", [
    (_fixed(amount=1e15), "earmark_amount_invalid"),
    (_fixed(amount=1e19), "earmark_amount_invalid"),
    (_fixed(allocation_mode="linked_asset_shares", asset_id="DEMO_CASH_USD",
            amount=None, currency=None, shares=1e15), "earmark_shares_invalid"),
])
def test_oversized_earmark_numbers_rejected_with_422(db, payload, code):
    with pytest.raises(WatcherValidationError) as exc:
        svc.create_cash_earmark(db, payload)
    assert exc.value.code == code
