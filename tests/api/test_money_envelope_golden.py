"""Tier A bodies are unchanged by the reporting-currency envelope (reporting-currency.md C6, C7).

The golden bodies in ``tests/api/golden/money_envelope/`` were captured on the synthetic DB of
``tests/api/_money_fixture.py`` before WS-5a changed any route. Every ``MONEY_ENDPOINTS`` row
must answer the same body once the envelope keys are removed and carry the envelope headers. Every row is
converted, so the USD answers are tested per tier (``test_tier_a_usd_*.py`` and its siblings); the reason
``endpoint_not_converted`` stays covered by ``tests/services/money/test_convert_and_context.py``.

Recapture (only when a later workstream changes a Tier A body on purpose, with the lead's OK):
``UIS_CAPTURE_MONEY_GOLDENS=1 pytest tests/api/test_money_envelope_golden.py -n 0``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.api import _money_fixture as fx
from tests.api.money_endpoints import MONEY_ENDPOINTS, golden_name, without_additive

# Tier D rows (WS-5e) read the Tier D fixture: test_tier_d_golden.py and test_tier_d_usd_*.py hold theirs.
TIER_A_TO_C_ROWS = [row for row in MONEY_ENDPOINTS if row[2] != "D"]

GOLDEN_DIR = Path(__file__).parent / "golden" / "money_envelope"
CAPTURE = os.environ.get("UIS_CAPTURE_MONEY_GOLDENS") == "1"


@pytest.fixture(scope="module")
def money_db(tmp_path_factory):
    return fx.build_db(tmp_path_factory.mktemp("money_golden"))


@pytest.fixture
def client(money_db, monkeypatch):
    from src.api.main import app

    # No get_db override on purpose: the real get_db opens the temp DB (UIS_DB_PATH, set by
    # fx.isolate), so the one-connection test sees what a request really opens.
    fx.isolate(monkeypatch, money_db)
    c = TestClient(app)  # no lifespan: no scheduler, no first-boot writes
    for path, params, _tier, _ready in TIER_A_TO_C_ROWS:  # warm-up imports lazy services
        c.get(path, params=params)
    fx.freeze_clock(monkeypatch)
    return c


def _without_envelope(body, golden):
    """Drop the envelope keys the golden does not have (fx-effect already had reporting_currency)."""
    if isinstance(body, dict) and isinstance(golden, dict):
        body = {k: v for k, v in body.items() if k not in fx.ENVELOPE_KEYS or k in golden}
    return fx.canonical(without_additive(body, golden))


def test_tier_a_bodies_equal_the_goldens(client):
    if CAPTURE:
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    mismatched = []
    for path, params, _tier, _ready in TIER_A_TO_C_ROWS:
        resp = client.get(path, params=params)
        assert resp.status_code == 200, (path, resp.text[:300])
        body = resp.json()
        target = GOLDEN_DIR / golden_name(path, params)
        if CAPTURE:
            target.write_text(json.dumps(fx.canonical(body), indent=1, sort_keys=True,
                                         ensure_ascii=False) + "\n", encoding="utf-8")
            continue
        golden = json.loads(target.read_text(encoding="utf-8"))
        if _without_envelope(body, golden) != golden:
            mismatched.append(path + (f"?{params}" if params else ""))
    assert not mismatched, f"Tier A bodies changed beyond the envelope: {mismatched}"


def _assert_cny_envelope(resp, *, requested="CNY", requested_from="default", reason=None):
    assert resp.headers["X-Reporting-Currency"] == "CNY"
    assert resp.headers["X-FX-Rate"] == "6.6"
    assert resp.headers["X-FX-As-Of"] == "2026-11-20"
    body = resp.json()
    if isinstance(body, list):
        return
    assert body["reporting_currency"] == "CNY"
    assert body["fx_rate"] == fx.TODAY_RATE and body["fx_as_of"] == "2026-11-20"
    assert body["currency_meta"] == {
        "requested": requested, "requested_from": requested_from, "fx_pair": "USDCNY",
        "fx_source": "live:yfinance", "fx_basis": "stored", "reason": reason}


@pytest.mark.parametrize("path,params,_tier,_ready", TIER_A_TO_C_ROWS)
def test_every_tier_a_row_carries_the_cny_envelope(client, path, params, _tier, _ready):
    """C6: headers on every row, the four keys on object bodies; nothing chosen → CNY default."""
    _assert_cny_envelope(client.get(path, params=params))


def test_api_prefix_mount_carries_the_envelope(client):
    resp = client.get("/api/performance/summary")
    _assert_cny_envelope(resp)


def test_error_responses_carry_no_envelope(client):
    resp = client.get("/performance/movers", params={"window": "2d"})
    assert resp.status_code == 422
    assert "X-Reporting-Currency" not in resp.headers
    assert set(resp.json()) == {"error"}


@pytest.mark.parametrize("path,params,_tier,_ready", TIER_A_TO_C_ROWS)
def test_one_connection_per_request(client, monkeypatch, path, params, _tier, _ready):
    """C5: the route's ``db`` and the context share one read-only connection; nothing else opens one."""
    import src.api.dependencies as deps
    from src.database.connector import DatabaseConnector

    opened = {"readonly": 0, "any": 0}
    real_open, real_init = deps.connect_readonly_with_retry, DatabaseConnector.__init__

    def counting_open(*a, **k):
        opened["readonly"] += 1
        return real_open(*a, **k)

    def counting_init(self, *a, **k):
        opened["any"] += 1
        real_init(self, *a, **k)

    monkeypatch.setattr(deps, "connect_readonly_with_retry", counting_open)
    monkeypatch.setattr(DatabaseConnector, "__init__", counting_init)
    resp = client.get(path, params={**params, "currency": "USD"})
    assert resp.status_code == 200
    assert opened == {"readonly": 1, "any": 1}, (path, opened)
