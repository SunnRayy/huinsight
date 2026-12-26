"""CNY bodies of the six WS-5c endpoints on a qualified Returns window (returns-in-usd.md C1 items 1-2).

The goldens in ``tests/api/golden/returns_in_r/`` were captured on ``tests/api/_returns_fixture.py``
at HEAD ``0519129e``, before session 5c-1 changed any of these routes (the WS-5a goldens of
``/wealthos/summary`` and ``/performance/lifetime-bridge`` are ``available: false`` bodies and say
nothing about returns maths). Every row must answer the same body in CNY once the reporting
envelope keys are removed; a later session that renames keys recaptures with the lead's OK and
shows the diff is key names only:
``UIS_CAPTURE_RETURNS_GOLDENS=1 pytest tests/api/test_returns_golden.py -n 0``.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

import pytest

from tests.api import _money_fixture as fx
from tests.api import _returns_fixture as rf
from tests.api.money_endpoints import golden_name, without_additive

GOLDEN_DIR = Path(__file__).parent / "golden" / "returns_in_r"
CAPTURE = os.environ.get("UIS_CAPTURE_RETURNS_GOLDENS") == "1"

ROWS = [
    ("/performance/history", {}),
    ("/performance/history", {"include_non_rebalanceable": "false"}),   # the filtered series
    ("/risk/metrics", {}),
    ("/risk/metrics", {"include_non_rebalanceable": "true"}),
    ("/performance/risk-metrics", {}),
    ("/performance/returns", {}),
    ("/performance/returns", {"period": "last_12m"}),
    ("/wealthos/summary", {}),
    ("/performance/lifetime-bridge", {}),
]


@pytest.fixture(scope="module")
def returns_db(tmp_path_factory):
    return rf.build_db(tmp_path_factory.mktemp("returns_golden"))


@pytest.fixture
def client(returns_db, monkeypatch):
    return rf.client_for(monkeypatch, returns_db, paths=[path for path, _ in ROWS])


def _stable(body):
    if isinstance(body, dict):
        return {k: ("<computed_at>" if k == "computed_at" else _stable(v)) for k, v in body.items()}
    if isinstance(body, list):
        return [_stable(v) for v in body]
    return body


def _without_envelope(body, golden):
    if isinstance(body, dict) and isinstance(golden, dict):
        body = {k: v for k, v in body.items() if k not in fx.ENVELOPE_KEYS or k in golden}
    return fx.canonical(without_additive(_stable(body), golden))


def _differences(body, golden, path="") -> list:
    """Paths where ``body`` differs from ``golden``; floats equal to 1e-9 relative (CI's Python and
    numpy build can differ from the capture machine in the last digit of a ratio)."""
    if isinstance(body, dict) and isinstance(golden, dict):
        return [d for k in sorted(set(body) | set(golden))
                for d in (_differences(body.get(k), golden.get(k), f"{path}.{k}")
                          if k in body and k in golden else [f"{path}.{k}"])]
    if isinstance(body, list) and isinstance(golden, list):
        if len(body) != len(golden):
            return [f"{path}[len]"]
        return [d for i, (b, g) in enumerate(zip(body, golden)) for d in _differences(b, g, f"{path}[{i}]")]
    if isinstance(body, float) and isinstance(golden, (int, float)) and not isinstance(golden, bool):
        return [] if math.isclose(body, golden, rel_tol=1e-9, abs_tol=1e-12) else [path]
    return [] if body == golden else [path]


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
        differences = _differences(_without_envelope(resp.json(), golden), golden)
        if differences:
            mismatched.append((path + (f"?{params}" if params else ""), differences[:10]))
    assert not mismatched, f"CNY bodies changed: {mismatched}"


def test_the_window_is_qualified(client):
    """The fixture is a real Returns window: every account figure is available in CNY."""
    body = client.get("/performance/returns").json()
    assert body["twr_quality"] == "estimated" and body["mwr_quality"] == "estimated"
    assert len(body["account_series"]) == 13
    assert client.get("/performance/risk-metrics").json()["reason"] is None
    assert client.get("/performance/lifetime-bridge").json()["available"] is True
