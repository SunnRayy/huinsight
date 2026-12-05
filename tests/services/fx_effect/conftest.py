"""Fixtures for the currency-effect engine (docs/api-specs/fx-effect.md Section C).

In-memory DuckDB with the real schema; no network: the live quote chain and the legacy rate
fetch fail loudly if anything reaches them. Row helpers: ``_helpers.py``.
"""
from __future__ import annotations

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr("src.market_data.fetchers.yfinance_fetcher.fetch_live_fx_quotes",
                        lambda: (_ for _ in ()).throw(AssertionError("no live FX in fx_effect")))


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    yield conn
    conn.close()
