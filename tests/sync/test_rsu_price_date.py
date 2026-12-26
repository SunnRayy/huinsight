"""RSU rows carry the date of their price, so P3 reprices them from any newer close (BACKLOG P9(a)).

The RSU hook prices each holding at its latest transaction's ``price_usd`` while ``snapshot_date``
is the sync day. ``_update_from_dsa`` judges a row by ``price_updated_at`` when the reader set it,
and by ``snapshot_date`` otherwise (the gold-Excel guard). In-memory DuckDB, synthetic numbers.
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.money.fx import RunRate, RunRates
from src.sources.hooks.rsu import derive_rsu_holdings
from src.sync.dsa_sync import _update_from_dsa
from src.sync.phases._ingest import _normalize_holdings_df, _upsert_holdings

D = date(2026, 11, 20)
PRICE_DAY = D - timedelta(days=26)
RATES = RunRates({"USDCNY": RunRate("USDCNY", 6.6, D, "live:test", "today")})


@pytest.fixture(autouse=True)
def no_fx_network(monkeypatch):
    monkeypatch.setattr("src.market_data.fetchers.yfinance_fetcher.fetch_live_fx_quotes",
                        lambda: (_ for _ in ()).throw(AssertionError("no FX fetch in a writer")))


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    yield conn
    conn.close()


def _put(db, *, source="RSU_Excel", asset="RSU_ACME", price_day=PRICE_DAY):
    """Current row: 10 shares at 100 USD, native 1,000, CNY 6,600 at the run rate."""
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
        "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate, "
        "fx_date, price_updated_at, price_source) "
        "VALUES (?, ?, ?, 10, 100, 6600, 'USD', 'T', ?, FALSE, 1000, 6.6, ?, ?, 'file')",
        [D, asset, asset, source, D, price_day])


def _close(db, day, close, code="ACME"):
    db.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES (?, ?, ?, 'test')",
               [code, day, close])


def _row(db, asset="RSU_ACME", source="RSU_Excel"):
    return db.execute(
        "SELECT CAST(market_price_unit AS DOUBLE), CAST(market_value_native AS DOUBLE), "
        "CAST(market_value AS DOUBLE), CAST(fx_rate AS DOUBLE), fx_date, "
        "CAST(price_updated_at AS DATE), price_source FROM holdings "
        "WHERE asset_id = ? AND source_system = ?", [asset, source]).fetchone()


def test_dsa_reprices_rsu_row_from_close_newer_than_its_price_date(db):
    _put(db)
    _close(db, D - timedelta(days=1), 110)  # before snapshot_date, after the price date
    assert _update_from_dsa(db, RATES) == 1
    assert _row(db) == (110.0, 1100.0, 7260.0, 6.6, D, D - timedelta(days=1), "test")
    assert _update_from_dsa(db, RATES) == 0  # idempotent


def test_dsa_leaves_rsu_row_without_a_newer_close(db):
    _put(db)
    _close(db, PRICE_DAY - timedelta(days=4), 90)  # the latest close is older than the price
    assert _update_from_dsa(db, RATES) == 0
    assert _row(db) == (100.0, 1000.0, 6600.0, 6.6, D, PRICE_DAY, "file")


def test_dsa_keeps_snapshot_guard_when_reader_sets_no_price_date(db):
    _put(db, source="Gold_Excel", asset="GOLD_ACME", price_day=None)
    _close(db, D - timedelta(days=1), 110)
    assert _update_from_dsa(db, RATES) == 0
    assert _row(db, "GOLD_ACME", "Gold_Excel") == (100.0, 1000.0, 6600.0, 6.6, D, None, "file")


def _ledger():
    return pd.DataFrame([
        {"asset_id": "RSU_ACME", "quantity": 4.0, "price_usd": 95.0,
         "transaction_date": pd.Timestamp(PRICE_DAY - timedelta(days=60))},
        {"asset_id": "RSU_ACME", "quantity": 6.0, "price_usd": 100.0,
         "transaction_date": pd.Timestamp(PRICE_DAY)},
        {"asset_id": "RSU_GONE", "quantity": 3.0, "price_usd": 50.0,
         "transaction_date": pd.Timestamp(PRICE_DAY - timedelta(days=90))},
        {"asset_id": "RSU_GONE", "quantity": -3.0, "price_usd": 55.0,
         "transaction_date": pd.Timestamp(PRICE_DAY - timedelta(days=30))},
    ])


def test_rsu_hook_frame_carries_latest_transaction_date_and_file_source(db):
    frame = derive_rsu_holdings(_ledger(), {"snapshot_date": D.isoformat(),
                                            "prior_rsu_assets": {"RSU_GONE"}})
    by_id = frame.set_index("asset_id")
    assert pd.Timestamp(by_id.loc["RSU_ACME", "price_updated_at"]).date() == PRICE_DAY
    assert by_id.loc["RSU_ACME", "price_source"] == "file"
    assert by_id.loc["RSU_ACME", "snapshot_date"] == D.isoformat()
    assert pd.isna(by_id.loc["RSU_GONE", "price_updated_at"])  # liquidated: no price date
    assert pd.isna(by_id.loc["RSU_GONE", "price_source"])

    # The date reaches the table through normalize + upsert, and a same-day re-ingest
    # restores it after P3 moved it (the file price comes back with it).
    _upsert_holdings(db, _normalize_holdings_df(frame, "RSU_Excel"), rates=RATES)
    assert _row(db)[5:] == (PRICE_DAY, "file")
    _close(db, D - timedelta(days=1), 110)
    assert _update_from_dsa(db, RATES) == 1
    assert _row(db)[5] == D - timedelta(days=1)
    _upsert_holdings(db, _normalize_holdings_df(frame, "RSU_Excel"), rates=RATES)
    assert _row(db)[:2] == (100.0, 1000.0)
    assert _row(db)[5:] == (PRICE_DAY, "file")


def test_upsert_keeps_p3_price_date_for_readers_without_one(db):
    _put(db, source="Gold_Excel", asset="GOLD_ACME", price_day=D)
    gold = pd.DataFrame([{"asset_id": "GOLD_ACME", "quantity": 10.0, "market_price_unit": 100.0,
                          "market_value": 1000.0, "snapshot_date": D}])
    normalized = _normalize_holdings_df(gold, "Gold_Excel")
    assert "price_updated_at" not in normalized.columns  # other readers' frames are unchanged
    _upsert_holdings(db, normalized, rates=RATES)
    assert _row(db, "GOLD_ACME", "Gold_Excel")[5] == D
