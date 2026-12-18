"""GET /market/fx-rate (docs/api-specs/fx-rate.md A6, Section C test 7).

Synthetic rates on an in-memory ``fx_daily`` (conftest ``fx_db``); no network.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from src.api.routes.market import fx_rate_payload
from tests.services.money._fx_helpers import put, rows

FIELDS = {"pair", "pair_code", "rate", "as_of", "source", "is_live", "age_days", "stale",
          "reason", "changes"}


@pytest.fixture
def client(fx_db):
    from src.api.dependencies import get_db
    from src.api.main import app

    app.dependency_overrides[get_db] = lambda: fx_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_payload_values_and_changes(fx_db):
    put(fx_db, "2025-11-13", "USDCNY", 7.12, "FRED:DEXCHUS")
    put(fx_db, "2025-12-31", "USDCNY", 7.18, "FRED:DEXCHUS")
    put(fx_db, "2026-10-13", "USDCNY", 6.72, "FRED:DEXCHUS")
    put(fx_db, "2026-11-13", "USDCNY", 6.671, "FRED:DEXCHUS")

    body = fx_rate_payload(fx_db, "USDCNY", today=date(2026, 11, 17))

    assert set(body) == FIELDS
    assert body["pair"] == "USD/CNY" and body["pair_code"] == "USDCNY"
    assert body["rate"] == pytest.approx(6.671)
    assert body["as_of"] == "2026-11-13"
    assert body["source"] == "FRED:DEXCHUS"
    assert body["is_live"] is False
    assert body["age_days"] == 4
    assert body["stale"] is False
    assert body["reason"] is None
    assert body["changes"]["1m"] == {"from_date": "2026-10-13", "from_rate": 6.72,
                                     "change": -0.049, "change_pct": -0.73}
    assert body["changes"]["ytd"]["from_date"] == "2025-12-31"
    assert body["changes"]["ytd"]["change_pct"] == pytest.approx(-7.09)
    assert body["changes"]["1y"]["from_date"] == "2025-11-13"
    assert body["changes"]["1y"]["change_pct"] == pytest.approx(-6.31)


def test_live_row_and_stale_and_unknown_change(fx_db):
    put(fx_db, "2026-11-01", "HKDCNY", 0.8571, "live:yfinance")

    body = fx_rate_payload(fx_db, "HKDCNY", today=date(2026, 11, 17))

    assert body["pair"] == "HKD/CNY" and body["pair_code"] == "HKDCNY"
    assert body["is_live"] is True
    assert body["age_days"] == 16
    assert body["stale"] is True
    assert body["reason"] is None
    assert body["changes"] == {"1m": None, "ytd": None, "1y": None}


def test_no_row_is_null_with_reason(fx_db):
    put(fx_db, "2026-11-13", "USDCNY", 6.67, "FRED:DEXCHUS")  # other pair only

    body = fx_rate_payload(fx_db, "HKDCNY", today=date(2026, 11, 17))

    assert body == {
        "pair": "HKD/CNY", "pair_code": "HKDCNY", "rate": None, "as_of": None,
        "source": None, "is_live": None, "age_days": None, "stale": True,
        "reason": "no_rate_stored", "changes": {"1m": None, "ytd": None, "1y": None},
    }


def test_endpoint_default_pair_shape_and_no_write(client, fx_db):
    today = date.today()
    put(fx_db, today - timedelta(days=1), "USDCNY", 6.7, "FRED:DEXCHUS")
    before = rows(fx_db)

    resp = client.get("/market/fx-rate")

    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == FIELDS
    assert body["pair_code"] == "USDCNY" and body["rate"] == pytest.approx(6.7)
    assert body["age_days"] == 1 and body["stale"] is False
    # useCurrency.tsx reads `rate` (number) and `as_of`; both still present.
    assert isinstance(body["rate"], float) and body["as_of"] == (today - timedelta(days=1)).isoformat()
    assert rows(fx_db) == before  # read only: nothing fetched or written


def test_endpoint_empty_store_is_200_with_null_rate(client, fx_db):
    resp = client.get("/market/fx-rate?pair=HKDCNY")
    assert resp.status_code == 200
    assert resp.json()["rate"] is None
    assert resp.json()["reason"] == "no_rate_stored"
    assert rows(fx_db) == []


def test_endpoint_rejects_unknown_pair(client):
    assert client.get("/market/fx-rate?pair=EURCNY").status_code == 422
