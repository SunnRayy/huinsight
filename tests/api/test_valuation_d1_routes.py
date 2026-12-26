"""HTTP contract of the D1 valuation routes (valuation-d1-engine.md, A1–A6), on a temp DB and a fake network."""
import threading
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.api.routes import valuation_d1 as routes
from src.database.connector import DatabaseConnector, connect_readonly_with_retry
from src.services import db_write
from src.services.valuation import collector, d1_guard, d1_service
from src.services.valuation import d1_store as store
from src.services.valuation.d1_values import shanghai_today
from tests.services.valuation import _d1_fixture as fx

TODAY = shanghai_today()
MANUAL = {"pe_ttm": 12.4, "percentile": 55.5, "as_of_date": (TODAY - timedelta(days=1)).isoformat(),
          "source_label": "Synthetic screen"}
LINES = {"invalidation_threshold": 2.10, "recovery_threshold": 1.30, "historical_median": 1.50}
ANCHOR = "/valuation/anchors/ACME/pb_ratio"
OVERRIDE = "/valuation/d1/manual-override/hsi_official"


def current(share, **kwargs):
    return fx.series(share, first=TODAY - timedelta(days=3653), last=TODAY - timedelta(days=1), **kwargs)


@pytest.fixture
def path(tmp_path):
    return fx.build_db(tmp_path / "secret-folder.duckdb")


@pytest.fixture
def net(monkeypatch):
    """The fake network behind the route's own call, dated today."""
    fake = fx.FakeNet()
    fake.csi = {code: current(50) for code in fx.CODES}
    fake.eniu = current(58, fingerprints=False)
    fake.danjuan = current(40, fingerprints=False, step=5)
    fake.quotes = {"ACME": fx.quote(day=TODAY - timedelta(days=1), as_of=TODAY - timedelta(days=60))}
    monkeypatch.setattr(d1_service, "D1Fetchers", fake.fetchers)
    return fake


@pytest.fixture
def dirty(monkeypatch):
    calls = []
    for module in (routes, db_write):            # the refresh marks by itself, the other writes in the helper
        monkeypatch.setattr(module, "mark_dirty", lambda: calls.append(1))
    return calls


@pytest.fixture
def client(path, net, dirty):
    def _db():
        db = connect_readonly_with_retry(path)
        try:
            yield db
        finally:
            db.close()
    d1_guard.reset_for_tests()
    app.dependency_overrides[get_db] = _db
    yield TestClient(app)
    app.dependency_overrides.pop(get_db, None)
    d1_guard.reset_for_tests()


def refresh(client, **body):
    return client.post("/valuation/d1/refresh", json=body)


# ── shapes ───────────────────────────────────────────────────────────────────

def test_an_empty_panel(client, dirty):
    res = client.get("/valuation/d1")
    body = res.json()
    assert res.status_code == 200 and set(body) == {"evaluated_for", "method", "csi", "hsi"}
    assert body["evaluated_for"] == TODAY.isoformat()
    assert (len(body["csi"]), len(body["hsi"]["sources"])) == (5, 2)
    assert set(body["method"]) == {"window_years", "percentile_rule", "decision_lines", "near_pp", "short_history_years",
                                   "dca_ladder", "veto_rules", "dca_pause_rule"}
    assert body["method"]["veto_rules"]["hsi"] == {"line": 75, "vetoed_when": "gte", "sources_required": 2}
    reading = {"series_key", "code", "name", "name_cn", "in_use", "is_manual", "not_in_use_reason", "needs_recheck",
               "recheck_reasons", "auto", "manual", "max_age_days", "last_attempt"}
    assert set(body["csi"][0]) == reading | {"veto_gate", "dca_multiplier", "dca_reason"}
    assert set(body["hsi"]["sources"][0]) == reading | {"at_or_above_veto_line"}
    assert set(body["hsi"]) == {"sources", "veto_gate", "uses_manual", "dca_pause"}
    assert client.get("/valuation/anchors").json() == {"anchors": []} and dirty == []


def test_refresh_then_read(client, dirty):
    client.put(ANCHOR, json=LINES)
    dirty.clear()
    res = refresh(client)
    assert res.status_code == 200, res.text
    body = res.json()
    assert set(body) == {"status", "forced", "started_at", "finished_at", "results"}
    assert (body["status"], len(body["results"]), dirty) == ("ok", 8, [1])
    assert all(set(r) == {"key", "outcome", "as_of_date", "error_code"} for r in body["results"])
    panel = client.get("/valuation/d1").json()
    assert set(panel["csi"][0]["auto"]) == {
        "pe_ttm", "percentile", "as_of_date", "age_days", "max_age_days", "is_expired", "window_start", "window_end",
        "first_date", "sample_count", "count_le", "actual_years", "is_short_history", "history_status",
        "near_decision_lines", "data_source", "latest_point_source", "frequency", "gap_missing_days",
        "uncertainty_band", "unusable_reason", "calendar", "fetched_at"}
    assert panel["csi"][0]["auto"]["max_age_days"] == 14
    past = client.get("/valuation/d1", params={"end_date": (TODAY - timedelta(days=30)).isoformat()}).json()
    assert past["csi"][0]["auto"]["calendar"] is None
    anchor = client.get("/valuation/anchors").json()["anchors"][0]
    assert (anchor["status"], anchor["current_value"]) == ("neutral", 1.6)
    dirty.clear()
    again = refresh(client)
    assert (again.status_code, again.json()["status"], dirty) == (200, "skipped", [])      # nothing was written


def test_refresh_without_a_body(client):
    assert client.post("/valuation/d1/refresh").status_code == 200


def test_hsi_official_monthly_mode_served_cleanly(client, net):
    """B73: when Eniu stopped >65 weekdays ago and official month-ends continue cleanly, HTTP returns monthly mode."""
    def _month_end(year, month):
        nxt = TODAY.replace(year=year + (month // 12), month=(month % 12) + 1, day=1)
        day = nxt - timedelta(days=1)
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        return day

    # Build the last 6 completed calendar month-ends before TODAY's month; freeze Eniu 5 months before the latest.
    months = []
    y, m = TODAY.year, TODAY.month
    for _ in range(6):
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        months.append(_month_end(y, m))
    months.reverse()
    eniu_last = months[0]
    net.eniu = fx.series(58, first=TODAY - timedelta(days=3653), last=eniu_last, fingerprints=False)
    pe = net.eniu[-1].pe
    net.month_end = net._month_ends() + [fx.RawPoint(day, pe) for day in months[1:]]

    res = refresh(client, targets=["hsi"])
    assert res.status_code == 200 and res.json()["status"] == "ok"
    body = client.get("/valuation/d1").json()
    s1 = body["hsi"]["sources"][0]
    assert (s1["in_use"], s1["auto"]["frequency"], s1["auto"]["data_source"]) == ("auto", "monthly", "hsi_month_end")
    assert (s1["auto"]["gap_missing_days"], s1["auto"]["uncertainty_band"], s1["auto"]["max_age_days"]) == (0, None, 45)
    assert body["hsi"]["veto_gate"] == "pass"


def test_manual_value_round_trip(client, dirty):
    res = client.put(OVERRIDE, json=MANUAL)
    assert res.status_code == 200 and dirty == [1]
    row = client.get("/valuation/d1").json()["hsi"]["sources"][0]
    assert res.json() == row
    assert set(row["manual"]) == {"pe_ttm", "percentile", "as_of_date", "age_days", "is_expired", "near_decision_lines",
                                  "source_label", "notes", "updated_at"}
    older = {**MANUAL, "as_of_date": (TODAY - timedelta(days=5)).isoformat()}
    client.put(OVERRIDE, json=older)
    res = client.delete(OVERRIDE)
    assert res.json() == {"source_key": "hsi_official", "cleared": True, "removed": 1, "remaining": 1}
    assert client.delete(OVERRIDE, params={"scope": "all"}).json()["remaining"] == 0
    res = client.delete(OVERRIDE)
    assert (res.status_code, res.json()["cleared"]) == (200, False)
    assert len(dirty) >= 4


def test_anchor_round_trip(client, dirty):
    res = client.put("/valuation/anchors/BRK/B/pb_ratio", json=LINES)
    assert (res.status_code, res.json()["ticker"], dirty) == (200, "BRK-B", [1])
    assert client.get("/valuation/anchors").json()["anchors"] == [res.json()]
    res = client.delete("/valuation/anchors/BRK.B/pb_ratio")
    assert res.json() == {"ticker": "BRK-B", "metric": "pb_ratio", "deleted": True} and dirty == [1, 1]
    res = client.delete("/valuation/anchors/BRK-B/pb_ratio")
    assert (res.status_code, res.json()) == (404, {"detail": "anchor_not_found"})


# ── every code of A6 ─────────────────────────────────────────────────────────

OLD, NEXT = (TODAY - timedelta(days=15)).isoformat(), (TODAY + timedelta(days=2)).isoformat()


@pytest.mark.parametrize("method,url,body,status,code", [
    ("GET", "/valuation/d1?end_date=soon", None, 422, "end_date_out_of_range"),
    ("GET", f"/valuation/d1?end_date={NEXT}", None, 422, "end_date_out_of_range"),
    ("POST", "/valuation/d1/refresh", {"targets": ["other"]}, 422, "refresh_target_invalid"),
    ("POST", "/valuation/d1/refresh", {"targets": []}, 422, "refresh_target_invalid"),
    ("PUT", "/valuation/d1/manual-override/other", MANUAL, 404, "unknown_source"),
    ("DELETE", "/valuation/d1/manual-override/other", None, 404, "unknown_source"),
    ("PUT", OVERRIDE, {}, 422, "override_value_invalid"),
    ("PUT", OVERRIDE, {**MANUAL, "pe_ttm": "abc"}, 422, "override_value_invalid"),
    ("PUT", OVERRIDE, {**MANUAL, "percentile": [1]}, 422, "override_value_invalid"),
    ("PUT", OVERRIDE, {**MANUAL, "as_of_date": OLD}, 422, "override_date_out_of_range"),
    ("PUT", OVERRIDE, {**MANUAL, "as_of_date": 5}, 422, "override_date_out_of_range"),
    ("PUT", OVERRIDE, {**MANUAL, "source_label": " "}, 422, "override_label_invalid"),
    ("PUT", OVERRIDE, {**MANUAL, "notes": "x" * 501}, 422, "notes_too_long"),
    ("DELETE", OVERRIDE + "?scope=some", None, 422, "clear_scope_invalid"),
    ("PUT", "/valuation/anchors/ACME/pe_ratio", LINES, 422, "anchor_metric_unsupported"),
    ("PUT", ANCHOR, {}, 422, "anchor_lines_invalid"),
    ("PUT", ANCHOR, {**LINES, "recovery_threshold": 3}, 422, "anchor_lines_invalid"),
    ("PUT", ANCHOR, {**LINES, "manual_denominator": 200}, 422, "anchor_denominator_incomplete"),
    ("PUT", "/valuation/anchors/A%20B/pb_ratio", LINES, 422, "anchor_ticker_invalid"),
    ("DELETE", "/valuation/anchors/A%20B/pb_ratio", None, 422, "anchor_ticker_invalid"),
    ("DELETE", ANCHOR, None, 404, "anchor_not_found")])
def test_input_errors_carry_one_code(client, net, method, url, body, status, code):
    res = client.request(method, url, json=body)
    assert (res.status_code, res.json()) == (status, {"detail": code})
    assert net.calls == []


def test_all_sources_failing_is_503_and_the_next_read_says_why(client, net, dirty):
    net.fail_all("timeout")
    res = refresh(client)
    assert res.status_code == 503
    assert set(res.json()) == {"error"} and res.json()["error"]["code"] == "ERR_VALUATION_D1_REFRESH"
    assert dirty == [1]                                                                    # the failures are stored
    panel = client.get("/valuation/d1").json()
    assert {(r["last_attempt"]["status"], r["last_attempt"]["error_code"]) for r in panel["csi"] + panel["hsi"]["sources"]} \
        == {("failed", "timeout")}


def test_some_sources_failing_is_200_partial(client, net):
    net.csi["000905"] = fx.D1FetchError("bad_payload")
    res = refresh(client)
    assert (res.status_code, res.json()["status"]) == (200, "partial")


def test_a_second_run_is_409(client, net, dirty):
    entered, leave, first = threading.Event(), threading.Event(), []
    net.on_call = lambda name: (entered.set(), leave.wait(10))
    worker = threading.Thread(target=lambda: first.append(refresh(client)))
    worker.start()
    try:
        assert entered.wait(10)
        res = refresh(client)
        assert client.get("/valuation/d1").status_code == 200                              # pages load meanwhile
    finally:
        leave.set()
        worker.join()
    assert (res.status_code, res.json(), res.headers["Retry-After"]) == (409, {"detail": "d1_refresh_in_progress"}, "5")
    assert first[0].status_code == 200 and dirty == [1]


def test_too_soon_is_429_with_a_wait(client, dirty):
    refresh(client)
    dirty.clear()
    res = refresh(client, force_refresh=True)
    assert (res.status_code, res.json(), dirty) == (429, {"detail": "d1_refresh_rate_limited"}, [])
    assert 1 <= int(res.headers["Retry-After"]) <= 60


def test_the_old_refresh_and_this_one_do_not_block_each_other(client, monkeypatch):
    class Held:
        def locked(self):
            return True
    monkeypatch.setattr(collector, "_refresh_lock", Held())
    counts = dict(collector._daily_counts)
    assert refresh(client).status_code == 200
    assert dict(collector._daily_counts) == counts
    assert not {"d1_guard", "d1_service"} & set(vars(collector))


# ── failures inside ──────────────────────────────────────────────────────────

class Broken:
    def __init__(self, path):
        self.db_path = path

    def close(self):
        pass

    def execute(self, *_args, **_kwargs):
        raise RuntimeError(f"forced failure in {self.db_path}")


@pytest.mark.parametrize("url,code", [("/valuation/d1", "ERR_VALUATION_D1"), ("/valuation/anchors", "ERR_VALUATION_ANCHORS")])
def test_a_failed_read_is_an_error_not_an_empty_panel(client, path, url, code):
    app.dependency_overrides[get_db] = lambda: Broken(path)
    res = client.get(url)
    assert res.status_code >= 500 and res.json()["error"]["code"] == code
    assert "secret" not in res.text


WRITES = [("POST", "/valuation/d1/refresh", {}, "ERR_VALUATION_D1"), ("PUT", OVERRIDE, MANUAL, "ERR_VALUATION_D1"),
          ("DELETE", OVERRIDE, None, "ERR_VALUATION_D1"), ("PUT", ANCHOR, LINES, "ERR_VALUATION_ANCHORS"),
          ("DELETE", ANCHOR, None, "ERR_VALUATION_ANCHORS")]


@pytest.mark.parametrize("method,url,body,code", WRITES)
def test_a_failed_write_hides_the_path_and_still_marks_dirty(client, dirty, monkeypatch, method, url, body, code):
    def boom(*_args, **_kwargs):
        raise RuntimeError("forced failure in /secret/x.duckdb")
    for name in ("write_snapshot", "write_override", "clear_overrides", "write_anchor_settings", "delete_anchor"):
        monkeypatch.setattr(store, name, boom)
    res = client.request(method, url, json=body)
    assert res.status_code >= 500 and res.json()["error"]["code"] == code
    assert "secret" not in res.text and "RuntimeError" in res.json()["error"]["message"]
    assert dirty == [1]


@pytest.mark.parametrize("method,url,body,code", WRITES)
def test_a_busy_database_is_503(client, monkeypatch, method, url, body, code):
    def busy(path, *_args, **_kwargs):
        raise RuntimeError(f"Connection Error: Can't open a connection to {path} with a different configuration")
    monkeypatch.setattr(db_write, "connect_writable_with_retry", busy)
    monkeypatch.setattr(d1_service, "connect_writable_with_retry", busy)
    res = client.request(method, url, json=body)
    assert (res.status_code, res.json()["error"]["code"]) == (503, code)
    assert "secret" not in res.text


def test_writes_go_to_the_injected_path(client, path, monkeypatch):
    opened = []
    for module in (db_write, d1_service):
        real = module.connect_writable_with_retry
        monkeypatch.setattr(module, "connect_writable_with_retry", lambda p, *a, _real=real, **k: opened.append(p) or _real(p, *a, **k))
    for method, url, body, _ in WRITES:
        assert client.request(method, url, json=body).status_code == 200, url
    assert opened == [path] * len(WRITES)
    with DatabaseConnector(path, read_only=True) as db:
        assert db.execute("SELECT COUNT(*) FROM valuation_d1_history").fetchone()[0] > 10_000


# ── mounts ───────────────────────────────────────────────────────────────────

def test_mounted_bare_and_under_api(client):
    assert client.get("/api/valuation/d1").json() == client.get("/valuation/d1").json()
    assert client.put("/api" + ANCHOR, json=LINES).status_code == 200
    assert client.get("/api/valuation/anchors").json()["anchors"][0]["ticker"] == "ACME"
    paths = {(m, r.path) for r in app.routes for m in getattr(r, "methods", ())}
    for method, url in [("GET", "/valuation/d1"), ("POST", "/valuation/d1/refresh"),
                        ("PUT", "/valuation/d1/manual-override/{source_key}"), ("DELETE", "/valuation/d1/manual-override/{source_key}"),
                        ("GET", "/valuation/anchors"), ("PUT", "/valuation/anchors/{ticker:path}/{metric}"),
                        ("DELETE", "/valuation/anchors/{ticker:path}/{metric}")]:
        assert (method, url) in paths and (method, "/api" + url) in paths
