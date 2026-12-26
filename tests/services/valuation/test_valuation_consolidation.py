"""Unit tests for Valuation Dashboard Consolidation backend fixes.

Zero real owner fund codes or portfolio amounts appear in this module; all
tickers and fund codes used here are synthetic (e.g. DEMO_300, DEMO50, ACME).
"""
from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.api.routes import valuation as val_routes
from src.database.connector import DatabaseConnector, connect_writable_with_retry
from src.database.schema import initialize_schema
from src.services.valuation import collector as collector_mod
from src.services.valuation import d1_service
from src.services.valuation.collector import (
    FUND_TO_INDEX_MAP,
    HK_BENCHMARK_PROXIES,
    HK_ETF_PROXY_MAP,
    RefreshResult,
    ValuationCollector,
)
from src.services.watchers import _valuation_eval as val_eval
from src.services.watchers import valuation_reviews

TODAY = date(2026, 6, 15)


def _mock_collector_db(history_count: int = 100) -> MagicMock:
    db = MagicMock()
    oldest = date.today() - timedelta(days=365 * 5)

    def _exec(sql: str, params=None):
        res = MagicMock()
        res.fetchone.return_value = None
        res.fetchall.return_value = []
        low = sql.lower()
        if "count(*)" in low and "valuation_history" in low:
            res.fetchone.return_value = (history_count, oldest if history_count else None)
        return res

    db.execute.side_effect = _exec
    return db


def _patch_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(collector_mod, "AKSHARE_INDEX_THROTTLE_SECONDS", 0.0)
    monkeypatch.setattr(collector_mod, "fetch_cn_index_csindex", lambda *a, **k: ({}, []))
    for fn in ("fetch_cn_index_snapshot", "fetch_cn_market_snapshot", "fetch_cn_index_pb",
               "fetch_hk_index_snapshot", "fetch_us_index_snapshot"):
        monkeypatch.setattr(collector_mod, fn, lambda *a, **k: None)
    for fn in ("fetch_cn_index_funddb", "fetch_cn_index_history", "fetch_cn_market_history",
               "fetch_hk_index_pe_history", "fetch_hk_index_pb_history", "fetch_multpl_sp500_pe_history"):
        monkeypatch.setattr(collector_mod, fn, lambda *a, **k: [])
    for fn in ("fetch_yfinance_us_stock", "fetch_fmp_us_stock", "fetch_fmp_us_history", "fetch_yfinance_etf_yield"):
        monkeypatch.setattr(collector_mod, fn, lambda *a, **k: {})


# ── Collector structure, deduplication & PB invariance ────────────────────────

@pytest.mark.asyncio
async def test_hk_benchmark_proxies_decoupled_from_fund_map(monkeypatch):
    _patch_network(monkeypatch)
    assert HK_ETF_PROXY_MAP == {}
    assert "3033.HK" in HK_BENCHMARK_PROXIES
    assert "上证50" in FUND_TO_INDEX_MAP.values()

    hk_snap = {"pe_ttm": 21.35, "pb_ratio": None, "data_source": "yfinance_hk_proxy"}
    monkeypatch.setattr(collector_mod, "fetch_hk_index_snapshot", lambda t: hk_snap if t == "3033.HK" else None)
    monkeypatch.setattr(collector_mod, "fetch_wealthos_active_holdings", lambda _db: [])
    monkeypatch.setattr(collector_mod, "get_all_references", lambda _db: [])
    collector_mod._daily_counts.clear()

    with patch.object(ValuationCollector, "_write_snapshot") as mock_write:
        await ValuationCollector(_mock_collector_db()).refresh_all()

    hk_calls = [c[0] for c in mock_write.call_args_list if c[0][1] == "3033.HK"]
    assert len(hk_calls) == 1
    _d, ticker, asset_id, asset_class, metrics = hk_calls[0]
    assert (ticker, asset_id, asset_class) == ("3033.HK", "HK_INDEX_3033.HK", "HK_INDEX")
    assert (metrics["row_kind"], metrics["display_name"], metrics["linked_ticker"]) == (
        "tracked_index", "3033.HK", None
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "held_ids,expected_linked",
    [(["CN_FUND_DEMO_50A"], "DEMO_50A"), (["CN_FUND_DEMO_50B"], "DEMO_50B"), ([], "DEMO_50B")],
)
async def test_phase_b_deduplicates_csindex_fetch_preferring_held_fund(monkeypatch, held_ids, expected_linked):
    _patch_network(monkeypatch)
    monkeypatch.setattr(
        collector_mod, "FUND_TO_INDEX_MAP",
        {"DEMO_300": "沪深300", "DEMO_50A": "上证50", "DEMO_50B": "上证50"},
    )
    fetched: list[str] = []
    hist = [{"date": f"2026-01-{i:02d}", "pe_ttm": 10.0 + i * 0.1} for i in range(1, 10)]

    def _csindex(name: str):
        fetched.append(name)
        return ({"pe_ttm": 11.2, "as_of": "2026-06-15"}, hist)

    monkeypatch.setattr(collector_mod, "fetch_cn_index_csindex", _csindex)
    monkeypatch.setattr(
        collector_mod, "fetch_wealthos_active_holdings",
        lambda _db: [{"asset_id": aid, "display_name": aid} for aid in held_ids],
    )
    monkeypatch.setattr(collector_mod, "get_all_references", lambda _db: [])
    collector_mod._daily_counts.clear()

    with patch.object(ValuationCollector, "_write_snapshot") as mock_write:
        await ValuationCollector(_mock_collector_db()).refresh_all()

    assert fetched == ["沪深300", "上证50"]
    sse_rows = [c[0][4] for c in mock_write.call_args_list if c[0][1] == "上证50"]
    assert len(sse_rows) == 1 and sse_rows[0]["linked_ticker"] == expected_linked


def test_us_index_keeps_pb_ratio_none_even_when_etf_proxy_returns_pb(monkeypatch):
    _patch_network(monkeypatch)
    monkeypatch.setattr(
        collector_mod, "fetch_yfinance_us_stock",
        lambda _t: {"pe_ttm": 27.84, "pb_ratio": 1.72, "data_source": "yfinance"},
    )
    collector = ValuationCollector(_mock_collector_db())
    for idx_name, proxy in (("S&P500", "SPY"), ("Nasdaq100", "QQQ")):
        metrics = collector._collect_tracked_us_index(idx_name, proxy, 1.0, {})
        assert metrics is not None and metrics["pe_ttm"] == 27.84
        assert metrics["pb_ratio"] is None and metrics.get("pb_pct") is None


@pytest.mark.asyncio
async def test_legacy_csi_tracked_index_rows_still_written(monkeypatch):
    _patch_network(monkeypatch)
    monkeypatch.setattr(
        collector_mod, "FUND_TO_INDEX_MAP",
        {"DEMO_300": "沪深300", "DEMO_500": "中证500", "DEMO_50": "上证50"},
    )
    hist = [{"date": "2026-06-15", "pe_ttm": 12.0}]
    monkeypatch.setattr(
        collector_mod, "fetch_cn_index_csindex",
        lambda _n: ({"pe_ttm": 12.0, "as_of": "2026-06-15"}, hist),
    )
    monkeypatch.setattr(collector_mod, "fetch_wealthos_active_holdings", lambda _db: [])
    monkeypatch.setattr(collector_mod, "get_all_references", lambda _db: [])
    collector_mod._daily_counts.clear()

    with patch.object(ValuationCollector, "_write_snapshot") as mock_write:
        await ValuationCollector(_mock_collector_db()).refresh_all()

    csi = {
        c[0][1] for c in mock_write.call_args_list
        if c[0][3] == "CN_INDEX" and c[0][4].get("row_kind") == "tracked_index"
    }
    assert csi == {"沪深300", "中证500", "上证50"}


# ── Valuation reviews: SSE-50 parent-index proxy governance ─────────────────────

def test_held_sse50_parent_proxy_opens_valuation_high_review_independent_of_3033hk(tmp_path, monkeypatch):
    with DatabaseConnector(str(tmp_path / "val_consolidation_reviews.duckdb")) as db:
        initialize_schema(db)
        db.run_migrations()
        monkeypatch.setitem(val_eval.FUND_TO_INDEX_MAP, "DEMO50", "上证50")
        db.execute(
            "INSERT INTO asset_registry (canonical_id, display_name, asset_class) "
            "VALUES ('CN_FUND_DEMO50', 'Synthetic SSE50 Feeder', 'CN Equity')"
        )
        db.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, "
            "currency, source_system, is_shadow) "
            "VALUES (?, 'CN_FUND_DEMO50', 'Synthetic SSE50 Feeder', 100.0, 50000.0, 'CNY', 'Manual', FALSE)",
            [TODAY],
        )
        db.execute(
            "INSERT INTO valuation_snapshots (snapshot_date, ticker, display_name, row_kind, linked_ticker, "
            "asset_id, asset_class, pe_ttm, pe_ttm_pct, pct_years, valuation_signal) VALUES "
            "(?, 'DEMO50', 'DEMO50', 'holding', NULL, 'CN_FUND_DEMO50', 'CN_FUND', NULL, NULL, 0, 'N/A'), "
            "(?, '上证50', '上证50', 'tracked_index', 'DEMO50', 'INDEX_上证50', 'CN_INDEX', 11.0, 50.0, 10, 'FAIR'), "
            "(?, '3033.HK', '3033.HK', 'tracked_index', NULL, 'HK_INDEX_3033.HK', 'HK_INDEX', 18.0, 20.0, 5, 'LOW')",
            [TODAY, TODAY, TODAY],
        )
        d1_service.set_manual_override(
            db, "csi_000016", pe_ttm=12.40, percentile=78.50,
            as_of_date=TODAY.isoformat(), source_label="Synthetic", today=TODAY,
        )

        assert valuation_reviews.scan_valuation_reviews(db, today=TODAY)["opened"] == 1
        listed = valuation_reviews.list_valuation_reviews(db, today=TODAY)
        rev = next(r for r in listed["reviews"] if r["asset_id"] == "CN_FUND_DEMO50")
        assert (rev["status"], rev["live_state"], rev["trigger_source"], rev["trigger_percentile"]) == (
            "open", "triggered", "valuation_high", 78.5
        )


# ── Write routes: connect_writable_with_retry, close(), 503 & 409 re-check ───

class _TrackedConn:
    def __init__(self, inner: DatabaseConnector):
        self._inner = inner
        self.closed = False

    def close(self) -> None:
        self.closed = True
        self._inner.close()

    def __getattr__(self, name: str):
        return getattr(self._inner, name)


@pytest.fixture
def ro_route_env(tmp_path, monkeypatch):
    path = str(tmp_path / "val_write_routes.duckdb")
    with DatabaseConnector(path) as init_db:
        initialize_schema(init_db)
        init_db.run_migrations()

    opened: list[_TrackedConn] = []
    dirty: list[int] = []

    def _spy_connect(db_path: str, *args, **kwargs):
        conn = _TrackedConn(connect_writable_with_retry(db_path, *args, **kwargs))
        opened.append(conn)
        return conn

    monkeypatch.setattr(val_routes, "connect_writable_with_retry", _spy_connect)
    monkeypatch.setattr(val_routes, "mark_dirty", lambda: dirty.append(1))

    def _get_ro_db():
        with DatabaseConnector(path, read_only=True) as conn:
            yield conn

    app.dependency_overrides[get_db] = _get_ro_db
    try:
        with TestClient(app) as client:
            yield client, path, opened, dirty
    finally:
        app.dependency_overrides.pop(get_db, None)


def _assert_ro_readable(path: str) -> None:
    with DatabaseConnector(path, read_only=True) as check:
        assert check.execute("SELECT 1").fetchone() == (1,)


def test_refresh_closes_writable_on_200_429_and_exception(ro_route_env, monkeypatch):
    client, path, opened, dirty = ro_route_env

    monkeypatch.setattr(ValuationCollector, "refresh_all", AsyncMock(return_value=RefreshResult("ok", 3)))
    res_ok = client.post("/valuation/refresh")
    assert res_ok.status_code == 200 and res_ok.json()["refreshed_count"] == 3
    assert len(opened) == 1 and opened[-1].closed and dirty == [1]
    _assert_ro_readable(path)

    dirty.clear()
    monkeypatch.setattr(ValuationCollector, "refresh_all", AsyncMock(return_value=RefreshResult("rate_limited")))
    assert client.post("/valuation/refresh").status_code == 429
    assert len(opened) == 2 and opened[-1].closed and dirty == []
    _assert_ro_readable(path)

    monkeypatch.setattr(ValuationCollector, "refresh_all", AsyncMock(side_effect=RuntimeError("boom")))
    res_err = client.post("/valuation/refresh")
    assert res_err.status_code == 500 and "error" in res_err.json()
    assert len(opened) == 3 and opened[-1].closed and dirty == []
    _assert_ro_readable(path)


def test_refresh_409_rechecks_lock_after_wait_and_closes_writable(ro_route_env, monkeypatch):
    client, path, opened, dirty = ro_route_env

    class _ToggleLock:
        def __init__(self, state: bool):
            self.state = state

        def locked(self) -> bool:
            return self.state

    monkeypatch.setattr(val_routes, "_refresh_lock", _ToggleLock(True))
    assert client.post("/valuation/refresh").status_code == 409 and opened == [] and dirty == []

    lock = _ToggleLock(False)
    monkeypatch.setattr(val_routes, "_refresh_lock", lock)
    refresh_mock = AsyncMock(return_value=RefreshResult("ok", 1))
    monkeypatch.setattr(ValuationCollector, "refresh_all", refresh_mock)

    def _connect_then_lock(db_path: str, *args, **kwargs):
        conn = _TrackedConn(connect_writable_with_retry(db_path, *args, **kwargs))
        opened.append(conn)
        lock.state = True
        return conn

    monkeypatch.setattr(val_routes, "connect_writable_with_retry", _connect_then_lock)
    assert client.post("/valuation/refresh").status_code == 409
    assert len(opened) == 1 and opened[0].closed and dirty == []
    refresh_mock.assert_not_awaited()
    _assert_ro_readable(path)


def test_refresh_preserves_injected_writable_fixture(tmp_path, monkeypatch):
    path = str(tmp_path / "val_injected_rw.duckdb")
    monkeypatch.setattr(ValuationCollector, "refresh_all", AsyncMock(return_value=RefreshResult("ok", 2)))
    monkeypatch.setattr(val_routes, "mark_dirty", lambda: None)
    with DatabaseConnector(path, read_only=False) as rw_db:
        app.dependency_overrides[get_db] = lambda: rw_db
        try:
            assert TestClient(app).post("/valuation/refresh").status_code == 200
        finally:
            app.dependency_overrides.pop(get_db, None)
        assert rw_db.execute("SELECT 1").fetchone() == (1,)


@pytest.mark.parametrize(
    "method,url,payload",
    [
        ("POST", "/valuation/refresh", None),
        ("PUT", "/valuation/reference/ACME/pe_forward", {"low_threshold": 10.0, "high_threshold": 20.0}),
        ("POST", "/valuation/watchlist", {"ticker": "ACME", "display_name": "Acme", "asset_type": "US_STOCK"}),
        ("DELETE", "/valuation/watchlist/ACME", None),
    ],
)
@pytest.mark.parametrize("exc", [RuntimeError("Conflicting lock is held"), TimeoutError()])
def test_all_write_routes_return_503_on_lock_timeout(ro_route_env, monkeypatch, method, url, payload, exc):
    client, _path, _opened, dirty = ro_route_env
    monkeypatch.setattr(val_routes, "connect_writable_with_retry", MagicMock(side_effect=exc))
    res = client.request(method, url, json=payload)
    assert res.status_code == 503 and "error" in res.json() and dirty == []


def test_reference_and_delete_watchlist_close_writable_on_success_and_error(ro_route_env, monkeypatch):
    client, path, opened, dirty = ro_route_env

    assert client.put(
        "/valuation/reference/ACME/pe_forward", json={"low_threshold": 12.0, "high_threshold": 24.0}
    ).status_code == 200
    assert len(opened) == 1 and opened[-1].closed and len(dirty) == 1
    _assert_ro_readable(path)

    dirty.clear()
    monkeypatch.setattr(val_routes, "upsert_reference", MagicMock(side_effect=ValueError("bad metric")))
    assert client.put(
        "/valuation/reference/ACME/bad", json={"low_threshold": 12.0, "high_threshold": 24.0}
    ).status_code == 422
    assert len(opened) == 2 and opened[-1].closed and dirty == []
    _assert_ro_readable(path)

    assert client.delete("/valuation/watchlist/ACME").status_code == 200
    assert len(opened) == 3 and opened[-1].closed and len(dirty) == 1
    _assert_ro_readable(path)

    dirty.clear()

    def _failing_conn(db_path: str, *args, **kwargs):
        conn = _TrackedConn(connect_writable_with_retry(db_path, *args, **kwargs))
        conn.execute = MagicMock(side_effect=RuntimeError("delete failed"))
        opened.append(conn)
        return conn

    monkeypatch.setattr(val_routes, "connect_writable_with_retry", _failing_conn)
    res_err = client.delete("/valuation/watchlist/ACME")
    assert res_err.status_code == 500 and "error" in res_err.json()
    assert len(opened) == 4 and opened[-1].closed and dirty == []
    _assert_ro_readable(path)


def test_watchlist_cn_index_backfill_closes_connections_and_holds_no_lock_during_io(ro_route_env, monkeypatch):
    client, path, opened, dirty = ro_route_env
    io_saw_unlocked_db = False

    def _fake_fetch_history(_ticker: str):
        nonlocal io_saw_unlocked_db
        with DatabaseConnector(path, read_only=False) as probe:
            assert probe.execute("SELECT 1").fetchone() == (1,)
        io_saw_unlocked_db = True
        return [{"date": "2025-01-02", "pe_ttm": 12.5}, {"date": "2026-06-15", "pe_ttm": 13.8}]

    monkeypatch.setattr(val_routes, "fetch_cn_index_history", _fake_fetch_history)
    res = client.post(
        "/valuation/watchlist",
        json={"ticker": "DEMO_IDX", "display_name": "Demo CN Index", "asset_type": "CN_INDEX"},
    )
    assert res.status_code == 200 and res.json()["backfill_status"] == "seeded"
    assert io_saw_unlocked_db is True
    assert len(opened) == 2 and all(c.closed for c in opened) and len(dirty) == 2

    with DatabaseConnector(path, read_only=True) as verify_db:
        wl = verify_db.execute("SELECT ticker FROM valuation_watchlist WHERE ticker = 'DEMO_IDX'").fetchone()
        cnt = verify_db.execute(
            "SELECT COUNT(*) FROM valuation_history WHERE ticker = 'DEMO_IDX' AND metric = 'pe_ttm'"
        ).fetchone()
        assert wl == ("DEMO_IDX",) and cnt == (2,)
