"""CNY bodies of the WS-5e Tier D surfaces on the Tier D fixture (text-outputs-currency.md T17 item 1).

The goldens in ``tests/api/golden/tier_d/`` were captured on ``tests/api/_tier_d_fixture.py`` at HEAD
``e341b358``, before session 5e-1 changed any of these routes: the six 5e-1 workbook rows, the eight
``CNY_BY_DESIGN`` rows (T9.3), the five live audit rows (T9.1) and the 5e-3 rows (mistakes log, loss-review
context). Every row must answer the same body in CNY once the reporting envelope keys, the additive keys
(``ADDITIVE_KEYS``) and the renames of rows 28, 29 and 31 are accounted for; the session that renames a key
applies it to the golden as a key rename, every value kept. ``run_at`` (a wall-clock stamp) is normalised.
Recapture (with the lead's OK, showing the diff is key names or additive keys only):
``UIS_CAPTURE_TIER_D_GOLDENS=1 pytest tests/api/test_tier_d_golden.py -n 0``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.api import _money_fixture as fx
from tests.api import _tier_c_fixture as tc
from tests.api import _tier_d_fixture as td
from tests.api.money_endpoints import golden_name, without_additive

GOLDEN_DIR = Path(__file__).parent / "golden" / "tier_d"
CAPTURE = os.environ.get("UIS_CAPTURE_TIER_D_GOLDENS") == "1"

WORKBOOK = [  # 5e-1
    ("/balance-sheet/summary", {}),
    ("/balance-sheet/history", {}),
    ("/income-expense/summary", {}),
    ("/income-expense/history", {}),
    ("/analytics/cashflow-trends", {}),
    ("/analytics/cashflow-forecast", {}),
]
CNY_BY_DESIGN_ROWS = [  # T9.3 (8 rows)
    (f"/operations/sync-history/{td.LATEST_SYNC}", {}),
    ("/settings/sources/health", {}),
    ("/audit/v2/reports", {}),
    ("/audit/v2/latest", {}),
    (f"/audit/v2/reports/{td.PRIOR_SYNC}", {}),
    ("/audit/v2/integrity", {}),
    ("/integrity/status", {}),
    ("/integrity/audit", {}),
]
AUDIT = [  # T9.1 (5e-2b)
    ("/operations/pipeline", {}),
    ("/operations/portfolio-audit", {}),
    ("/operations/asset-class-audit", {"class": "US Equity"}),
    ("/operations/asset-case-file", {"asset_id": td.USD_REVIEW_ASSET}),
    ("/taxonomy/audit", {}),
]
TEXT_ROWS = [  # 5e-3
    ("/north-star/unforced-errors", {}),
    ("/reviews/value-trap/1/context", {}),
    ("/reviews/value-trap/2/context", {}),
]
ROWS = WORKBOOK + CNY_BY_DESIGN_ROWS + AUDIT + TEXT_ROWS


@pytest.fixture(scope="module")
def tier_d_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("tier_d_golden"))


@pytest.fixture
def client(tier_d_db, monkeypatch):
    return td.client_for(monkeypatch, tier_d_db, paths=[path for path, _ in ROWS])


def _stable(body):
    """``run_at`` (the integrity routes stamp the wall clock) replaced by a constant, at any depth."""
    if isinstance(body, dict):
        return {k: ("<run_at>" if k == "run_at" else _stable(v)) for k, v in body.items()}
    if isinstance(body, list):
        return [_stable(v) for v in body]
    return body


def _without_envelope(body, golden):
    if isinstance(body, dict) and isinstance(golden, dict):
        body = {k: v for k, v in body.items() if k not in fx.ENVELOPE_KEYS or k in golden}
    return fx.canonical(without_additive(_stable(body), golden))


def test_cny_bodies_equal_the_goldens(client):
    if CAPTURE:
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    mismatched = []
    for path, params in ROWS:
        resp = client.get(path, params=params)
        assert resp.status_code == 200, (path, resp.text[:300])
        target = GOLDEN_DIR / golden_name(path, params)
        if CAPTURE:
            target.write_text(json.dumps(fx.canonical(_stable(resp.json())), indent=1, sort_keys=True,
                                         ensure_ascii=False) + "\n", encoding="utf-8")
            continue
        golden = json.loads(target.read_text(encoding="utf-8"))
        if _without_envelope(resp.json(), golden) != golden:
            mismatched.append(path + (f"?{params}" if params else ""))
    assert not mismatched, f"CNY bodies changed: {mismatched}"


def test_the_fixture_exercises_every_row_kind(client):
    """The goldens are not vacuous: every case the Tier D sessions convert is present."""
    history = client.get("/balance-sheet/history").json()["snapshots"]
    keys = {k for snap in history for item in snap["items"] for k in item}
    assert {td.HKD_DEPOSIT_NATIVE, td.GRAM_COLUMN, td.RATIO_COLUMN, "HKD Rate", "USD Rate",
            "合计总资产", td.LONG_LIABILITY} <= keys
    assert history[-1]["snapshot_date"] == td.OLD_LABEL.isoformat()
    ledger = client.get("/income-expense/history").json()["months"]
    august = next(m for m in ledger if m["month"] == td.UNPAIRED_LEDGER_MONTH.isoformat())
    assert not any(tc.SCHWAB_USD in item for item in august["items"])
    assert len(client.get("/audit/v2/reports").json()["reports"]) == 2
    mistakes = client.get("/north-star/unforced-errors").json()
    assert [m["est_cost_cny"] for m in mistakes] == [900.0, None, 1500.0]   # the deleted one is excluded
    pipeline = client.get("/operations/pipeline").json()
    assert pipeline["sources"], "the pipeline route lists the fixture's sources"
