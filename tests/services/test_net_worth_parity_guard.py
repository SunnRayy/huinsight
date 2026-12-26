"""Structural guard (AGENTS.md Rule 24, BACKLOG C5): every current-net-worth path gives one answer.

Plan: docs/archive/2026-12-17-checks-b47-c13-c5.md. There is no single net-worth function: the
dashboard KPI, Compass, the P&L engine (Performance summary, WealthOS semantics, sync metrics), the
Returns scope reconciliation, the goals' liquid principal and the sync before/after summary each sum
per-asset-latest holdings in their own code. Integrity check 11 compares copies of that SQL, not the
code paths. This test calls the real paths on one synthetic DB built with the known traps and requires
one answer per scope:

- total   — every current asset (``include_non_rebalanceable=true``);
- default — without the non-rebalanceable ids (``rebalanceable_filter``; property here);
- liquid  — the goals' principal (rebalanceable ids in the window; equals default on this data).

Traps: superseded (shadowed) month-end rows, a PIS shadow row at today's date, a ``Consolidated`` row
whose two broker rows are shadowed, an older non-shadow row from a second source, a USD row.

Note: ``/performance/summary`` with no toggle at all answers in the total scope while the dashboard and
Compass answer in the default one. The Performance page always passes the toggle, so no screen shows the
difference; the test pins each route with the toggle given.

A new producer of a ``net_worth`` / ``total_net_worth`` key must join this test (``PRODUCERS``).
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from tests.api import _money_fixture as fx
from tests.api import _tier_d_fixture as td

ROOT = Path(__file__).resolve().parents[2]
TODAY = fx.FROZEN_TODAY
SGOV_NATIVE = 1000.0

#: Every src/ file that emits a net_worth / total_net_worth key, and where this test covers it.
PRODUCERS = {
    "src/api/routes/_data/dashboard.py": "/dashboard/kpi",
    "src/api/routes/compass.py": "/compass/summary",
    "src/api/routes/_performance/summary.py": "/performance/summary",
    "src/services/pnl/aggregate.py": "summary_totals, through /performance/summary",
    "src/services/pnl/in_r.py": "summary_totals_in_r, through /performance/summary",
    "src/services/portfolio_semantics.py": "build_portfolio_summary_semantics",
    "src/services/drilldown/lifetime_gain.py": "/performance/drilldown/lifetime-gain (headline)",
    "src/services/drilldown/unrealized_pnl.py": "/performance/drilldown/unrealized-pnl (headline)",
    "src/services/drilldown/xirr.py": "scope_reconciliation, through /performance/drilldown/xirr",
    "src/services/ratio_management.py": "get_ratio_management_status (total and investable = default scope)",
    "src/services/returns_latest.py": "scope_reconciliation, through /performance/returns",
    "src/services/sync_metrics_log.py": "summary_totals (same engine as /performance/summary)",
    "src/sync/phases/_common.py": "_capture_sync_summary",
    "src/api/routes/operations.py": "a label only ('Financial Bounds'), no figure",
    # since-last-sync.md: no current-net-worth figure. Its ends are sums of two recorded snapshots and its
    # recorded_* fields read metrics[scope].net_worth, which sync_metrics_log (above) wrote.
    "src/services/since_last_sync/__init__.py": "the bridge between two recorded syncs, no current figure",
    "src/services/since_last_sync/forecast.py": "a forecast step key ('net_worth'), no figure",
}
_KEY = re.compile(r"[\"'](?:total_)?net_worth[\"']\s*:")


def _seed(db, *, with_rates: bool = True) -> None:
    fx.seed_portfolio(db, with_rates=with_rates)
    rate = fx.TODAY_RATE
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
               "VALUES ('US_STK_SGOV', 'US_STK_SGOV', 'US Equity', TRUE)")
    rows = [  # Consolidated active, its two broker rows shadowed (co-authority)
        ("Consolidated", SGOV_NATIVE, False), ("Schwab_CSV", SGOV_NATIVE / 2, True), ("Broker_IBKR", SGOV_NATIVE / 2, True),
    ]
    for source, native, shadow in rows:
        db.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, market_price_unit, "
            "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate, fx_date) "
            "VALUES (?, 'US_STK_SGOV', 'SGOV', ?, 100, 100, ?, 'USD', 'T', ?, ?, ?, ?, ?)",
            [TODAY, native / 100, round(native * rate, 2), source, shadow, native, rate, TODAY])
    # A PIS shadow row at today's date with a wild value, and an older live row from a second source.
    db.execute("INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, currency, account, "
               "source_system, is_shadow) VALUES (?, 'US_STK_VTI', 'VTI', 1, 9999999, 'CNY', 'T', 'PIS', TRUE)",
               [TODAY])
    db.execute("INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, currency, account, "
               "source_system, is_shadow, market_value_native, fx_rate) "
               "VALUES (?, 'CN_FUND_1', 'CN_FUND_1', 1, 77777, 'CNY', 'T', 'Manual', FALSE, 77777, 1.0)",
               [date(2026, 10, 15)])


def _expected():
    total = 0.0
    for aid, (_src, cur, _cls, qty, _cost, price) in fx.POSITIONS.items():
        total += qty * price * (fx.TODAY_RATE if cur == "USD" else 1.0)
    total += SGOV_NATIVE * fx.TODAY_RATE
    non_rebalanceable = sum(qty * price for aid, (_s, _c, cls, qty, _co, price) in fx.POSITIONS.items()
                            if cls == "Property")
    return round(total, 2), round(total - non_rebalanceable, 2)


PATHS = ["/dashboard/kpi?include_non_rebalanceable=true", "/dashboard/kpi?include_non_rebalanceable=false",
         "/compass/summary?include_non_rebalanceable=true", "/compass/summary?include_non_rebalanceable=false",
         "/performance/summary?include_non_rebalanceable=true", "/performance/summary?include_non_rebalanceable=false",
         "/performance/returns?include_non_rebalanceable=true", "/performance/returns?include_non_rebalanceable=false",
         *(f"/performance/drilldown/{metric}?include_non_rebalanceable={toggle}"
           for metric in ("lifetime-gain", "unrealized-pnl", "xirr") for toggle in ("true", "false"))]


@pytest.fixture(scope="module")
def parity_db(tmp_path_factory):
    return fx.build_db(tmp_path_factory.mktemp("nw_parity"), seed=_seed)


@pytest.fixture
def client(parity_db, monkeypatch):
    return td.client_for(monkeypatch, parity_db, paths=PATHS)


def _figure(body):
    if "net_worth" in body:
        return body["net_worth"]
    if "total_net_worth" in body:
        return body["total_net_worth"]
    if "net_worth" in (body.get("headline") or {}):
        return body["headline"]["net_worth"]
    scope = body.get("scope_reconciliation") or (body.get("scope") or {}).get("scope_reconciliation")
    return (scope or {}).get("net_worth")


def test_every_route_gives_one_answer_per_scope(client):
    total, default = _expected()
    got = {p: _figure(client.get(p).json()) for p in PATHS}
    for path, value in got.items():
        want = total if path.endswith("=true") else default
        assert value == pytest.approx(want, abs=0.01), (path, value, want, got)


def test_service_paths_agree(parity_db):
    from src.database.connector import DatabaseConnector
    from src.services.goals_in_r import liquid_net_worth
    from src.services.portfolio_semantics import build_portfolio_summary_semantics
    from src.services.ratio_management import get_ratio_management_status
    from src.sync.phases._common import _capture_sync_summary

    total, default = _expected()
    db = DatabaseConnector(str(parity_db))
    try:
        assert build_portfolio_summary_semantics(db, include_non_rebalanceable=True)["net_worth"] == \
            pytest.approx(total, abs=0.01)
        assert build_portfolio_summary_semantics(db, include_non_rebalanceable=False)["net_worth"] == \
            pytest.approx(default, abs=0.01)
        assert _capture_sync_summary(db)["net_worth"] == pytest.approx(total, abs=0.01)
        assert liquid_net_worth(db).value == pytest.approx(default, abs=0.01)
        denominator = get_ratio_management_status(db)["denominator"]
        assert denominator["total_net_worth"] == pytest.approx(total, abs=0.01)
        assert denominator["investable_net_worth"] == pytest.approx(default, abs=0.01)
    finally:
        db.close()


def test_every_net_worth_producer_is_covered_here():
    found = set()
    for path in sorted((ROOT / "src").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if _KEY.search(path.read_text(encoding="utf-8")):
            found.add(rel)
    new = found - set(PRODUCERS)
    gone = set(PRODUCERS) - found
    assert not new, (f"{sorted(new)} emit a net_worth key: call it in this parity test and add it to PRODUCERS, "
                     "or reuse a path already covered here.")
    assert not gone, f"{sorted(gone)} no longer emit a net_worth key: drop them from PRODUCERS."
