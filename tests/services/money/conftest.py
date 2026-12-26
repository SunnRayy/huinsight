"""Fixtures for the rate service (docs/api-specs/fx-rate.md Section C).

Every test gets an in-memory DuckDB holding only ``fx_daily`` (DDL copied from
src/database/schema.sql so the two cannot drift) and no network: FRED transport
and the live quote chain are replaced unless a test installs its own stub.
"""
from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import Mock

import duckdb
import pytest

SCHEMA = Path(__file__).resolve().parents[3] / "src" / "database" / "schema.sql"


def fx_daily_ddl() -> str:
    match = re.search(r"CREATE TABLE IF NOT EXISTS fx_daily \(.*?\);", SCHEMA.read_text(), re.S)
    assert match, "fx_daily DDL not found in schema.sql"
    return match.group(0)


@pytest.fixture
def fx_db():
    conn = duckdb.connect(":memory:")
    conn.execute(fx_daily_ddl())
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Default: every FRED request fails and the live chain answers nothing."""
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    monkeypatch.setattr("src.services.money.fred.http_get",
                        Mock(side_effect=ConnectionError("network disabled in tests")))
    monkeypatch.setattr("src.market_data.fetchers.yfinance_fetcher.fetch_live_fx_quotes",
                        lambda: {})

