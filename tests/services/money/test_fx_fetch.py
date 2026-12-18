"""FRED fetch, endpoint order, update_rates and the P3.b sync step (fx-rate.md C3, C4, A3).

Temp in-memory DBs, synthetic rates, mocked transport only (see conftest.py).
"""
from __future__ import annotations

from datetime import date
from unittest.mock import Mock, patch

import src.sync.orchestrator as orch
from src.services.money import fx
from src.sync.phases._common import SyncResult
from src.sync.phases.manifest import PIPELINE_MANIFEST
from tests.services.money._fx_helpers import api_response, csv_response, put, rows

CHUS = ["2026-11-09,6.6000", "2026-11-10,.", "2026-11-11,", "2026-11-12,6.6704", "2026-11-13,6.6710"]
HKUS = ["2026-11-09,7.8000", "2026-11-10,7.8100", "2026-11-11,", "2026-11-12,", "2026-11-13,7.8459"]


def _transport(monkeypatch, csv=None, api=None):
    """Route mocked FRED calls by endpoint and series; a missing series raises."""
    calls = []

    def fake_get(url, params=None, timeout=None, **_):
        if "api.stlouisfed.org" in url:
            calls.append(("api", params["series_id"]))
            if api is None or params["series_id"] not in api:
                raise ConnectionError("synthetic API failure")
            return api_response(api[params["series_id"]])
        calls.append(("csv", params["id"]))
        if csv is None or params["id"] not in csv:
            raise ConnectionError("synthetic CSV failure")
        return csv_response(params["id"], csv[params["id"]])

    monkeypatch.setattr("src.services.money.fred.http_get", fake_get)
    return calls


# ── C3: unpublished values and the derived HKD pair ──────────────────────────

def test_fetch_official_skips_unpublished_values_and_derives_hkdcny(fx_db, monkeypatch):
    _transport(monkeypatch, csv={"DEXCHUS": CHUS, "DEXHKUS": HKUS})
    res = fx.fetch_official(fx_db, "2026-11-09", "2026-11-13")
    assert res["USDCNY"]["written"] == 3 and res["HKDCNY"]["written"] == 2
    assert [r[0] for r in rows(fx_db, "USDCNY")] == ["2026-11-09", "2026-11-12", "2026-11-13"]
    hkd = rows(fx_db, "HKDCNY")
    assert [r[0] for r in hkd] == ["2026-11-09", "2026-11-13"]  # both series published
    assert all(r[3] == "FRED:DEXCHUS/DEXHKUS" for r in hkd)
    assert hkd[1][2] == round(6.6710 / 7.8459, 10)
    assert fx_db.execute("SELECT COUNT(*) FROM fx_daily WHERE rate <= 0").fetchone()[0] == 0


def test_fetch_official_api_payload_skips_dot_values(fx_db, monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "synthetic-key")
    calls = _transport(monkeypatch, api={"DEXCHUS": [("2026-11-12", "6.67"), ("2026-11-13", ".")]})
    res = fx.fetch_official(fx_db, "2026-11-12", "2026-11-13", pairs=("USDCNY",))["USDCNY"]
    assert (res["fetched"], res["endpoint"], res["error"]) == (1, "api", None)
    assert calls == [("api", "DEXCHUS")]


def test_csv_with_an_unexpected_header_is_an_error(fx_db, monkeypatch):
    bad = Mock(text="<html>maintenance</html>")
    monkeypatch.setattr("src.services.money.fred.http_get", Mock(return_value=bad))
    res = fx.fetch_official(fx_db, "2026-11-12", "2026-11-13", pairs=("USDCNY",))["USDCNY"]
    assert res["error"] == "DEXCHUS: ValueError" and rows(fx_db) == []


# ── C4: endpoint order and failure ───────────────────────────────────────────

def test_key_absent_uses_the_keyless_csv_endpoint(fx_db, monkeypatch):
    calls = _transport(monkeypatch, csv={"DEXCHUS": CHUS, "DEXHKUS": HKUS})
    res = fx.fetch_official(fx_db, "2026-11-09", "2026-11-13")
    assert {c[0] for c in calls} == {"csv"}
    assert res["USDCNY"]["endpoint"] == res["HKDCNY"]["endpoint"] == "csv"


def test_csv_request_does_not_send_the_browser_user_agent(fx_db, monkeypatch):
    """fred.stlouisfed.org stalls on http_get's default browser UA (2026-11-19)."""
    from src.utils.http_client import _BROWSER_UA
    request = Mock(return_value=csv_response("DEXCHUS", CHUS))
    monkeypatch.setattr("src.services.money.fred.http_get", request)
    fx.fetch_official(fx_db, "2026-11-09", "2026-11-13", pairs=("USDCNY",))
    ua = request.call_args.kwargs["headers"]["User-Agent"]
    assert ua and ua != _BROWSER_UA and "Mozilla" not in ua


def test_api_failure_falls_back_to_csv(fx_db, monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "synthetic-key")
    calls = _transport(monkeypatch, csv={"DEXCHUS": CHUS})
    res = fx.fetch_official(fx_db, "2026-11-09", "2026-11-13", pairs=("USDCNY",))["USDCNY"]
    assert calls == [("api", "DEXCHUS"), ("csv", "DEXCHUS")]
    assert (res["endpoint"], res["written"]) == ("csv", 3)


def test_both_endpoints_failing_writes_nothing_and_reports_the_error(fx_db, monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "synthetic-key")
    _transport(monkeypatch)
    res = fx.fetch_official(fx_db, "2026-11-09", "2026-11-13")
    for pair in ("USDCNY", "HKDCNY"):
        assert res[pair]["written"] == 0 and res[pair]["endpoint"] is None
        assert res[pair]["error"] == "DEXCHUS: ConnectionError"
    assert rows(fx_db) == []


def test_only_the_hkd_series_failing_keeps_usdcny(fx_db, monkeypatch):
    _transport(monkeypatch, csv={"DEXCHUS": CHUS})
    res = fx.fetch_official(fx_db, "2026-11-09", "2026-11-13")
    assert res["USDCNY"]["error"] is None and res["USDCNY"]["written"] == 3
    assert res["HKDCNY"]["error"] == "DEXHKUS: ConnectionError"
    assert rows(fx_db, "HKDCNY") == []


# ── update_rates: backfill window and summary ────────────────────────────────

def test_update_rates_backfills_from_history_start_when_a_gap_exists(fx_db, monkeypatch):
    calls = []

    def fake_get(url, params=None, timeout=None, **_):
        calls.append((params["id"], params["cosd"], params["coed"]))
        return csv_response(params["id"], CHUS if params["id"] == "DEXCHUS" else HKUS)

    monkeypatch.setattr("src.services.money.fred.http_get", fake_get)
    monkeypatch.setattr("src.market_data.fetchers.yfinance_fetcher.fetch_live_fx_quotes",
                        lambda: {"USD": (6.68, "yfinance")})
    summary = fx.update_rates(fx_db, today=date(2026, 11, 16))
    assert summary["full_backfill"] is True and summary["start"] == fx.FX_HISTORY_START
    assert calls[0] == ("DEXCHUS", "2019-10-25", "2026-11-16")
    assert summary["live_written"] == 1 and summary["error"] is None and not summary["warnings"]
    assert summary["message"].startswith("FX rates: USDCNY 6.6800 (2026-11-16, live:yfinance); "
                                         "HKDCNY 0.8503 (2026-11-13, FRED:DEXCHUS/DEXHKUS)")
    assert "official written 5 (0 replaced live); live written 1" in summary["message"]


def test_update_rates_is_incremental_when_history_is_covered(fx_db, monkeypatch):
    for pair in fx.PAIRS:  # weekly rows: every day from the history start is covered
        fx_db.execute(
            "INSERT INTO fx_daily SELECT CAST(d AS DATE), ?, 1.0, ? FROM "
            "generate_series(DATE '2019-10-25', DATE '2026-11-13', INTERVAL 5 DAY) t(d)",
            [pair, fx.OFFICIAL_SOURCE[pair]])
    newest = fx_db.execute("SELECT MAX(date) FROM fx_daily").fetchone()[0]
    calls = _transport(monkeypatch, csv={"DEXCHUS": CHUS, "DEXHKUS": HKUS})
    summary = fx.update_rates(fx_db, today=date(2026, 11, 16))
    assert summary["full_backfill"] is False
    assert summary["start"] == date.fromordinal(newest.toordinal() - fx.REFETCH_DAYS)
    assert {c[0] for c in calls} == {"csv"}


def test_update_rates_failure_is_reported_not_raised(fx_db, monkeypatch):
    put(fx_db, "2026-11-13", "USDCNY", 6.67, "FRED:DEXCHUS")
    summary = fx.update_rates(fx_db, today=date(2026, 11, 16))  # conftest: every request fails
    assert summary["error"] == "ConnectionError"
    assert len(summary["warnings"]) == 2 and "DEXCHUS: ConnectionError" in summary["warnings"][0]
    assert "HKDCNY none" in summary["message"]
    assert rows(fx_db) == [("2026-11-13", "USDCNY", 6.67, "FRED:DEXCHUS")]


# ── C4: the P3.b sync step ───────────────────────────────────────────────────

def _run_p3(conn):
    result = SyncResult(success=True)
    with patch("src.market_data.refresh_guard.run_guarded_refresh", return_value={}):
        orch._run_phase3_price_refresh(conn, result)
    return result


def _fx_step(result):
    steps = [s for s in result.steps if s.name == "P3.b_fx_rates"]
    assert len(steps) == 1, [s.name for s in result.steps]
    return steps[0]


def test_p3b_failure_is_non_critical_and_the_sync_still_succeeds(fx_db):
    result = _run_p3(fx_db)
    step = _fx_step(result)
    assert (step.status, step.critical, step.error) == ("failed", False, "ConnectionError")
    assert result.success is True and result.degraded is True
    assert [s.name for s in result.steps] == ["live_price_refresh", "P3.b_fx_rates", "P3.c_close_history",
                                              "P3.d_boundary_prices"]
    assert any("DEXCHUS: ConnectionError" in w for w in result.warnings)
    assert rows(fx_db) == []


def test_p3b_ok_records_one_info_line(fx_db, monkeypatch):
    _transport(monkeypatch, csv={"DEXCHUS": CHUS, "DEXHKUS": HKUS})
    result = _run_p3(fx_db)
    step = _fx_step(result)
    assert (step.status, step.critical, step.error) == ("ok", False, None)
    assert sum(m.startswith("FX rates: ") for m in result.info_messages) == 1


def test_p3b_unexpected_exception_is_recorded(fx_db, monkeypatch):
    monkeypatch.setattr("src.services.money.fx.update_rates", Mock(side_effect=KeyError("x")))
    result = _run_p3(fx_db)
    assert (_fx_step(result).status, _fx_step(result).error) == ("failed", "KeyError")
    assert result.success is True


def test_full_sync_succeeds_when_the_fx_fetch_fails(fx_db, monkeypatch):
    for spec in PIPELINE_MANIFEST:
        if spec.phase_id != "P3":
            monkeypatch.setattr(orch, spec.runner, lambda *a, **k: None)
    monkeypatch.setattr(orch, "_capture_sync_summary", lambda connector: {})
    with patch("src.market_data.refresh_guard.run_guarded_refresh", return_value={}):
        result = orch.run_full_sync_v3(fx_db, {}, dry_run=True)
    assert result.success is True
    assert _fx_step(result).status == "failed" and _fx_step(result).critical is False
