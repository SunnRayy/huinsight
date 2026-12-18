"""CNY bodies of the three Monthly Attribution endpoints (attribution.md AM.10 item 1).

The goldens in ``tests/api/golden/attribution_in_r/`` were captured on
``tests/api/_attribution_fixture.py`` at HEAD ``ebbf7182``, before session 5d-1 changed the
attribution writer. Every row must answer the same body in CNY once the reporting envelope keys
are removed; a later session that adds the AM.6 keys or the AM.7 event fields recaptures with
the lead's OK and shows the diff is those keys only:
``UIS_CAPTURE_ATTRIBUTION_GOLDENS=1 pytest tests/api/test_attribution_golden.py -n 0``.
Recaptured in session 5d-3 (without the envelope keys): the AM.6 keys only, every value unchanged.
Recaptured for B44 (2026-12-14): the cash rows only, whose balance moves left price_effect.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from tests.api import _attribution_fixture as af
from tests.api import _money_fixture as fx
from tests.api.money_endpoints import golden_name

GOLDEN_DIR = Path(__file__).parent / "golden" / "attribution_in_r"
CAPTURE = os.environ.get("UIS_CAPTURE_ATTRIBUTION_GOLDENS") == "1"

ROWS = [
    ("/attribution/monthly", {"month": "2026-09", "level": "asset"}),
    ("/attribution/monthly", {"month": "2026-09", "level": "sub_class"}),
    ("/attribution/monthly", {"month": "2026-08", "month_to": "2026-10", "level": "sub_class"}),
    ("/attribution/asset/" + af.US_STOCK, {"months": "6"}),
    ("/attribution/summary", {"months": "12"}),
]


@pytest.fixture(scope="module")
def attribution_db(tmp_path_factory):
    return af.build_db(tmp_path_factory.mktemp("attribution_golden"))


@pytest.fixture
def client(attribution_db, monkeypatch):
    return af.client_for(monkeypatch, attribution_db, paths=["/attribution/summary"])


def _without_envelope(body, golden):
    if isinstance(body, dict) and isinstance(golden, dict):
        body = {k: v for k, v in body.items() if k not in fx.ENVELOPE_KEYS or k in golden}
    return fx.canonical(body)


def _strip_volatile(body):
    """``computed_at`` is the write time of the fixture's rows, not a computed figure."""
    if isinstance(body, dict):
        return {k: _strip_volatile(v) for k, v in body.items() if k != "computed_at"}
    if isinstance(body, list):
        return [_strip_volatile(v) for v in body]
    return body


def test_cny_bodies_equal_the_goldens(client):
    if CAPTURE:
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    mismatched = []
    for path, params in ROWS:
        resp = client.get(path, params=params)
        assert resp.status_code == 200, (path, resp.text[:300])
        body = _strip_volatile(resp.json())
        target = GOLDEN_DIR / golden_name(path, params)
        if CAPTURE:
            target.write_text(json.dumps(fx.canonical(body, strip_envelope=True), indent=1, sort_keys=True,
                                         ensure_ascii=False) + "\n", encoding="utf-8")
            continue
        golden = json.loads(target.read_text(encoding="utf-8"))
        if _without_envelope(body, golden) != golden:
            mismatched.append(path + f"?{params}")
    assert not mismatched, f"CNY bodies changed: {mismatched}"


def test_the_fixture_has_every_asset_kind(client):
    body = client.get("/attribution/monthly", params={"month": "2026-09", "level": "asset"}).json()
    assert {r["asset_id"] for r in body["rows"]} == set(af.REGISTRY)
