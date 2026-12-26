"""CNY bodies of the WS-5d contribution and flow endpoints on the Tier C fixture (goals-target-currency.md G9 item 1).

The goldens in ``tests/api/golden/tier_c/`` were captured on ``tests/api/_tier_c_fixture.py`` at HEAD
``ebbf7182``, before session 5d-2 changed any of these routes; then only row 26 of
``docs/api-specs/field-renames-cny.md`` (``amount_cny`` → ``amount`` on the flow rows) was applied to
them, a key rename with every value kept. Every row must answer the same body in CNY once the
reporting envelope keys are removed. Sessions 5d-4 / 5d-5 add their rows here (5d-5's six forecast
rows captured at HEAD ``52268037`` before any edit; their G4/G6/G7 keys are ``ADDITIVE_KEYS``). Recapture (with the
lead's OK, showing the diff is key names or additive keys only):
``UIS_CAPTURE_TIER_C_GOLDENS=1 pytest tests/api/test_tier_c_golden.py -n 0``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.api import _money_fixture as fx
from tests.api import _tier_c_fixture as tc
from tests.api.money_endpoints import golden_name, without_additive

GOLDEN_DIR = Path(__file__).parent / "golden" / "tier_c"
CAPTURE = os.environ.get("UIS_CAPTURE_TIER_C_GOLDENS") == "1"

ROWS = [
    ("/north-star/contributions", {}),
    ("/north-star/contributions", {"window_months": "36"}),
    ("/north-star/contributions", {"window_months": "all"}),
    ("/north-star/flows/unclassified", {}),
    ("/north-star/flows/classified", {}),
    ("/north-star/flows/classified", {"classification": "external_contribution"}),
    ("/analytics/goals", {}),
    ("/analytics/goals/1/probability", {}),
    ("/analytics/goals/2/probability", {}),
    ("/north-star/panel", {}),
    ("/north-star/panel", {"monthly_contribution": "5000"}),
    ("/forecast/levers", {}),
    ("/analytics/projection", {}),
    ("/analytics/projection", {"annual_contribution": "60000", "goal_target": "3000000"}),
    ("/analytics/projection/defaults", {}),
]


@pytest.fixture(scope="module")
def tier_c_db(tmp_path_factory):
    return tc.build_db(tmp_path_factory.mktemp("tier_c_golden"))


@pytest.fixture
def client(tier_c_db, monkeypatch):
    return tc.client_for(monkeypatch, tier_c_db, paths=[path for path, _ in ROWS])


def _without_envelope(body, golden):
    if isinstance(body, dict) and isinstance(golden, dict):
        body = {k: v for k, v in body.items() if k not in fx.ENVELOPE_KEYS or k in golden}
    return fx.canonical(without_additive(body, golden))


def test_cny_bodies_equal_the_goldens(client):
    if CAPTURE:
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    mismatched = []
    for path, params in ROWS:
        resp = client.get(path, params=params)
        assert resp.status_code == 200, (path, resp.text[:300])
        target = GOLDEN_DIR / golden_name(path, params)
        if CAPTURE:
            target.write_text(json.dumps(fx.canonical(resp.json()), indent=1, sort_keys=True,
                                         ensure_ascii=False) + "\n", encoding="utf-8")
            continue
        golden = json.loads(target.read_text(encoding="utf-8"))
        if _without_envelope(resp.json(), golden) != golden:
            mismatched.append(path + (f"?{params}" if params else ""))
    assert not mismatched, f"CNY bodies changed: {mismatched}"


def test_the_fixture_exercises_every_row_kind(client):
    """The goldens are not vacuous: ledger months, RSU, tagged and untagged rows of both sources."""
    body = client.get("/north-star/contributions").json()
    assert body["investment"]["window_start_month"] == "2025-11"
    assert body["investment"]["gross_invested_ttm"] > 0 and body["rsu"]["retained_ttm"] > 0
    assert body["trailing_12m_sum"] > 0 and body["unclassified_count"] > 0
    unclassified = client.get("/north-star/flows/unclassified").json()
    classified = client.get("/north-star/flows/classified").json()
    for rows in (unclassified, classified):
        assert {r["source_table"] for r in rows} == {"transactions", "fs_cash_delta"}
    assert any(r["asset_id"] == tc.BANK_B_ASSET for r in classified)
