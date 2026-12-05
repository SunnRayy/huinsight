"""Integrity checks ``usd_view_value_parity`` and ``fx_effect_account_identity`` (dual-currency-integrity.md I1, I2).

Temp DBs with the full schema; synthetic numbers; the engine is patched for the identity breaks; no network.
"""
from __future__ import annotations

import duckdb
import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.validation.data_integrity_gate import BLOCKING_CHECKS, INTEGRITY_CHECKS, is_blocking
from src.validation.dual_currency_checks import (
    check_fx_effect_account_identity as identity,
    check_usd_view_value_parity as parity,
)

PARITY, IDENTITY = "usd_view_value_parity", "fx_effect_account_identity"
U = 7.0


@pytest.fixture
def db(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "dual.duckdb"))
    initialize_schema(conn)
    conn.run_migrations()
    yield conn
    conn.close()


def _rate(db, value=U):
    db.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', ?, 'TEST')", ["2026-11-17", value])


def _row(db, asset, currency, mv, native, rate, source="Schwab_CSV", day="2026-11-17", shadow=False):
    db.execute(
        """INSERT INTO holdings (snapshot_date, asset_id, quantity, market_price_unit, market_value,
               currency, source_system, is_shadow, market_value_native, fx_rate)
           VALUES (?, ?, 10, 1, ?, ?, ?, ?, ?, ?)""",
        [day, asset, mv, currency, source, shadow, native, rate])


def _clean(db):
    _rate(db)
    _row(db, "CN_SYN", "CNY", 100000.0, 100000.0, 1, source="CN_Fund_Excel")
    _row(db, "US_A", "USD", 7000.0, 1000.0, U)
    _row(db, "US_B", "USD", 14000.0, 2000.0, U, source="Broker_IBKR")


def test_registered_advisory_not_blocking():
    names = [n for n, _ in INTEGRITY_CHECKS]
    for name in (PARITY, IDENTITY):
        assert name in names and name not in BLOCKING_CHECKS and is_blocking(name) is False


def test_parity_clean_passes_with_zero_gap(db):
    _clean(db)
    result = parity(db)
    assert result.passed and not result.skipped, result.details
    assert result.actual_value.startswith("gap 0.00%") and "0 USD rows off" in result.actual_value


def test_parity_old_rate_row_over_tolerance_fails_and_lists_row(db):
    _clean(db)
    # US_C valued at 6.9 while today's rate is 7.0: gap = 20000 * 0.1 = 2000 of ~275000 (0.7 %)
    _row(db, "US_C", "USD", 138000.0, 20000.0, 6.9, source="RSU_Excel")
    result = parity(db)
    assert not result.passed
    assert "1 USD row(s) valued off" in result.details
    assert "(US_C, RSU_Excel, 2026-11-17)" in result.details
    assert "1 USD rows off" in result.actual_value


def test_parity_small_rate_drift_within_tolerance_passes(db):
    _clean(db)
    _row(db, "US_C", "USD", 6990.0, 1000.0, 6.99)  # a 0.14 % rate drift on a small row: gap far under 0.5 %
    assert parity(db).passed


def test_parity_usd_row_without_native_fails(db):
    _clean(db)
    _row(db, "US_C", "USD", 5000.0, None, None)
    result = parity(db)
    assert not result.passed
    assert "1 without native" in result.actual_value
    assert "(US_C, Schwab_CSV, 2026-11-17)" in result.details


def test_parity_ignores_shadow_and_superseded_rows(db):
    _clean(db)
    _row(db, "US_A", "USD", 1.0, 1.0, 1.0, day="2026-10-01")          # older snapshot of the same asset
    _row(db, "US_X", "USD", 9999.0, 1.0, 1.0, shadow=True)            # shadow row
    assert parity(db).passed


def test_parity_no_usd_rows_skipped(db):
    _rate(db)
    _row(db, "CN_SYN", "CNY", 100000.0, 100000.0, 1, source="CN_Fund_Excel")
    result = parity(db)
    assert result.passed and result.skipped


def test_parity_no_stored_rate_skipped_never_constant(db):
    _row(db, "US_A", "USD", 7000.0, 1000.0, U)
    db.execute("INSERT INTO transactions (transaction_date, asset_id, transaction_type, quantity, "
               "price_unit, amount_net, currency, source_system, is_provisional) "
               "VALUES ('2026-11-01', 'US_A', 'BUY', 1, 1, 1, 'USD', 'Schwab_CSV', FALSE)")
    result = parity(db)
    assert result.passed and result.skipped and result.actual_value == "no_rate_stored"


def test_parity_before_v212_skipped():
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE holdings (asset_id VARCHAR, currency VARCHAR, market_value DECIMAL(20,2))")
    result = parity(conn)
    assert result.passed and result.skipped and result.actual_value == "no_native_columns"
    conn.close()


# ── fx_effect_account_identity ───────────────────────────────────────────────

def _engine(accounts, assets, reconciliation=None, problems=()):
    def fake(db, *, period=None, group_by="total", **kw):
        rows = accounts if group_by == "account" else assets
        return {"rows": rows, "reconciliation": reconciliation, "problems": list(problems),
                "total": {"complete": True}}
    return fake


def _acct(key, price, currency, total):
    return {"key": key, "group": key, "price_effect": price, "currency_effect": currency, "total_change": total}


def _asset(group, currency):
    return {"key": f"A_{group}", "group": group, "currency_effect": currency}


@pytest.fixture
def foreign(db):
    _clean(db)
    return db


def _patch(monkeypatch, fake):
    monkeypatch.setattr("src.services.fx_effect.engine.compute_fx_effect", fake)


def test_identity_clean_passes(foreign, monkeypatch):
    _patch(monkeypatch, _engine([_acct("us", 100.0, 50.0, 150.0), _acct("x", None, 5.0, None)],
                                [_asset("us", 30.0), _asset("us", 20.0), _asset("x", 5.0)],
                                {"difference": 0.4}))
    result = identity(foreign)
    assert result.passed, result.details
    assert "0 identity breaks in 1 known account rows; reconciliation within 1 CNY" == result.actual_value


def test_identity_break_over_tolerance_fails(foreign, monkeypatch):
    _patch(monkeypatch, _engine([_acct("us", 100.0, 50.0, 150.02)], [_asset("us", 50.0)]))
    result = identity(foreign)
    assert not result.passed and "identity:us" in result.details


def test_identity_accounts_disagree_with_assets_fails(foreign, monkeypatch):
    _patch(monkeypatch, _engine([_acct("us", 100.0, 50.0, 150.0)], [_asset("us", 30.0), _asset("us", 10.0)]))
    result = identity(foreign)
    assert not result.passed and "accounts_vs_assets:us" in result.details


def test_identity_reconciliation_gap_fails(foreign, monkeypatch):
    _patch(monkeypatch, _engine([_acct("us", 100.0, 50.0, 150.0)], [_asset("us", 50.0)], {"difference": 1.5}))
    result = identity(foreign)
    assert not result.passed and "reconciliation gap over 1 CNY" in result.actual_value


def test_identity_engine_exception_fails_with_type_name_only(foreign, monkeypatch):
    def boom(*a, **k):
        raise ValueError("secret 123456 value")
    _patch(monkeypatch, boom)
    result = identity(foreign)
    assert not result.passed
    assert "ValueError" in result.actual_value and "123456" not in result.actual_value + result.details


def test_identity_no_foreign_exposure_skipped(db):
    result = identity(db)
    assert result.passed and result.skipped


def test_identity_runs_on_the_real_engine(foreign):
    result = identity(foreign)  # fixture data without exposure config accounts: must not raise or break
    assert result.passed or "engine raised" not in result.actual_value, result.details
