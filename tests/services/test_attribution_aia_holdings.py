"""Stale AIA holdings rows are a history floor at an attribution boundary, never added to reader
rows (backlog B38). 'AIA' is the deprecated AI-advisor import: its rows are CNY copies of broker
positions, shadowed and no longer written, so attribution treats them as it treats the PIS family.

Temp in-memory DBs, synthetic persona numbers, no network.
"""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import attribution as attr
from src.services.attribution import (
    BOUNDARY_LEGACY_SOURCES,
    _boundary_by_asset,
    _latest_snapshot_by_asset,
    compute_month_raw,
)
from src.sync.phases._common import LEGACY_HOLDING_SOURCES
from tests.services.fx_effect._helpers import close, make_cfg, rate, trade

TODAY = date(2026, 11, 17)
NO_EXPOSURE = make_cfg("us_brokers")  # no estimate groups
COAUTH = frozenset({"Schwab_CSV", "Broker_IBKR"})
ASSET = "US_STK_SYN"


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    conn.run_migrations()
    with patch.object(attr, "_coauthority_sources", return_value=COAUTH):
        yield conn
    conn.close()


def _register(db, asset_id=ASSET):
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
               [asset_id, asset_id, "US Equity"])


def _hold(db, snap, source, qty, price, *, rate_value=7.0, currency="USD", shadow=False, asset=ASSET):
    """native = qty·price, CNY = native·rate (a CNY row: rate 1, native = CNY)."""
    native = qty * price
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
        "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, 'T', ?, ?, ?, ?)",
        [snap, asset, asset, qty, price, round(native * rate_value, 2), currency, source, shadow,
         native, rate_value])


def _stale_aia(db, snap="2026-02-09", qty=30, asset=ASSET):
    """The deprecated import's shape: a shadowed CNY row (CNY price, rate 1)."""
    _hold(db, snap, "AIA", qty, 700.0, rate_value=1.0, currency="CNY", shadow=True, asset=asset)


def test_aia_is_a_boundary_legacy_source_without_changing_the_shared_set():
    assert BOUNDARY_LEGACY_SOURCES == frozenset(LEGACY_HOLDING_SOURCES) | {"AIA"}
    assert "AIA" not in LEGACY_HOLDING_SOURCES  # the sync's shadow / FX-revalue set is unchanged


def test_stale_aia_row_is_not_added_to_the_current_schwab_row(db):
    _register(db)
    _hold(db, "2026-01-31", "Schwab_CSV", 30, 100.0)
    _stale_aia(db)
    _hold(db, "2026-02-27", "Schwab_CSV", 30, 104.0, rate_value=7.1)

    for info in (_latest_snapshot_by_asset(db, date(2026, 2, 28))[ASSET],
                 _boundary_by_asset(db, date(2026, 2, 28), today=TODAY)[ASSET]):
        assert info["sources"] == ["Schwab_CSV"]
        assert info["quantity"] == pytest.approx(30.0)
        assert info["market_value"] == pytest.approx(30 * 104.0 * 7.1)
        assert info["is_legacy"] is False
    # Still dropped months later, when the AIA row is the newest row of its source (B38 symptom).
    later = _boundary_by_asset(db, date(2026, 11, 30), today=TODAY)[ASSET]
    assert later["sources"] == ["Schwab_CSV"] and later["quantity"] == pytest.approx(30.0)


def test_month_with_a_stale_aia_row_leaves_no_residual(db):
    _register(db)
    _hold(db, "2026-01-31", "Schwab_CSV", 30, 100.0)
    _stale_aia(db)
    _hold(db, "2026-02-27", "Schwab_CSV", 30, 104.0)
    row = {r["asset_id"]: r for r in compute_month_raw(db, date(2026, 2, 1), today=TODAY,
                                                       exposure=NO_EXPOSURE)}[ASSET]
    assert row["mv_start"] == pytest.approx(30 * 100.0 * 7.0)
    assert row["mv_end"] == pytest.approx(30 * 104.0 * 7.0)
    assert row["residual"] == pytest.approx(0.0, abs=0.02) and row["dq_flag"] is False


def test_consolidated_plus_aia_is_the_consolidated_row_only(db):
    _register(db)
    for src, qty in (("Consolidated", 15), ("Schwab_CSV", 10), ("Broker_IBKR", 5)):
        _hold(db, "2026-06-26", src, qty, 50.0)
    _stale_aia(db, qty=12)

    for info in (_latest_snapshot_by_asset(db, date(2026, 6, 30))[ASSET],
                 _boundary_by_asset(db, date(2026, 6, 30), today=TODAY)[ASSET]):
        assert info["sources"] == ["Consolidated"]
        assert info["quantity"] == pytest.approx(15.0)
        assert info["market_value"] == pytest.approx(15 * 50.0 * 7.0)


def _floor_case(db, source, asset):
    """Only ``source`` before 03-15 (with a same-source buy after it), then a Schwab row."""
    _register(db, asset)
    _hold(db, "2026-02-09", source, 30, 700.0, rate_value=1.0, currency="CNY", shadow=True, asset=asset)
    trade(db, "2026-02-20", asset, "buy", 5, 101.0, -505.0, source=source)
    _hold(db, "2026-03-15", "Schwab_CSV", 35, 102.0, asset=asset)


# Legacy sources whose transactions attribution also leaves out (LEGACY_TRANSACTION_SOURCES), as
# it does AIA's, so the twin months differ only in the holdings source.
@pytest.mark.parametrize("legacy_source", ["PIS", "PIS_Excel"])
def test_aia_only_asset_is_a_history_floor_exactly_like_a_legacy_only_asset(db, legacy_source):
    aia, pis = "US_STK_SYNA", "US_STK_SYNP"
    _floor_case(db, "AIA", aia)
    _floor_case(db, legacy_source, pis)
    for code in ("SYNA", "SYNP"):  # a market close a roll would use: neither floor row is rolled
        close(db, code, "2026-02-27", 104.0)
    rate(db, "2026-02-27", 7.0)

    feb = _boundary_by_asset(db, date(2026, 2, 28), today=TODAY)
    latest = _latest_snapshot_by_asset(db, date(2026, 2, 28))
    for asset, source in ((aia, "AIA"), (pis, legacy_source)):
        for info in (feb[asset], latest[asset]):
            assert info["sources"] == [source]
            assert info["is_legacy"] is True
            assert info["quantity"] == pytest.approx(30.0)  # the floor row as stored: not rolled
            assert info["market_value"] == pytest.approx(21000.0)
        assert feb[asset]["rolled"] is None

    # Once a reader row exists the floor is dropped, for both alike.
    mar = _boundary_by_asset(db, date(2026, 3, 31), today=TODAY)
    for asset in (aia, pis):
        assert mar[asset]["sources"] == ["Schwab_CSV"] and mar[asset]["is_legacy"] is False

    # The months agree field for field (floor → reader transition guard included).
    def strip(row):
        return {k: v for k, v in row.items() if k != "asset_id"}

    for month in (date(2026, 2, 1), date(2026, 3, 1)):
        rows = {r["asset_id"]: r for r in compute_month_raw(db, month, today=TODAY, exposure=NO_EXPOSURE)}
        assert strip(rows[aia]) == strip(rows[pis])
