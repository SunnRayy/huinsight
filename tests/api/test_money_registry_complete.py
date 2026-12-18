"""The money-endpoint registry is finished (dual-currency-integrity.md I7.1).

Every row is converted, the registries keep their size, and no workstream marker is left in the registry
or in the frontend types.
"""
from __future__ import annotations

import re
from pathlib import Path

from tests.api.money_endpoints import CNY_BY_DESIGN, MONEY_ENDPOINTS, TEXT_OUTPUTS

ROOT = Path(__file__).resolve().parents[2]
MARKER = re.compile(r"--- (end )?WS-(5e|6) session")


def test_every_money_endpoint_is_converted():
    not_ready = [(path, params) for path, params, _tier, ready in MONEY_ENDPOINTS if ready is not True]
    assert not not_ready, f"rows still usd_ready=False: {not_ready}"


def test_registry_sizes_are_unchanged():
    assert len(MONEY_ENDPOINTS) == 45
    assert sum(1 for row in MONEY_ENDPOINTS if row[2] != "D") == 31
    assert sum(1 for row in MONEY_ENDPOINTS if row[2] == "D") == 14
    assert len(CNY_BY_DESIGN) == 8
    assert len(TEXT_OUTPUTS) == 2 and all(row[3] is True for row in TEXT_OUTPUTS)


def test_rows_are_in_tier_order():
    tiers = [row[2] for row in MONEY_ENDPOINTS]
    assert tiers == sorted(tiers)


def test_no_workstream_marker_is_left():
    for rel in ("tests/api/money_endpoints.py", "ux-command-center/src/services/api/types.ts"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        hits = [n for n, line in enumerate(text.splitlines(), 1) if MARKER.search(line)]
        assert not hits, f"{rel} has workstream markers at lines {hits}"
