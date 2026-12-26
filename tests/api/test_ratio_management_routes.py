"""HTTP contract of the ratio management routes (ratio-management.md A1-A5, A7), on a temp database."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector, connect_readonly_with_retry
from src.services import db_write
from src.services import ratio_management as service
from src.services import ratio_store
from src.services.ratio_engine import RatioRequestError
from tests.services import _ratio_fixture as rf
from tests.services._ratio_fixture import ALT, FIXED, METAL

STATUS, SETTINGS = "/ratio-management/status", "/ratio-management/settings"
DENOMINATOR, GROUPS = "/ratio-management/denominator", "/ratio-management/groups"
METAL_URL = f"{GROUPS}/metal_basket"
WRITES = [("PUT", DENOMINATOR, FIXED), ("POST", GROUPS, ALT), ("PUT", METAL_URL, METAL), ("DELETE", METAL_URL, None)]


@pytest.fixture
def path(tmp_path):
    return str(rf.build_db(tmp_path / "secret-folder"))


@pytest.fixture
def dirty(monkeypatch):
    calls = []
    monkeypatch.setattr(db_write, "mark_dirty", lambda: calls.append(1))
    return calls


@pytest.fixture
def client(path, dirty):
    def _db():
        db = connect_readonly_with_retry(path)
        try:
            yield db
        finally:
            db.close()
    app.dependency_overrides[get_db] = _db
    yield TestClient(app)
    app.dependency_overrides.pop(get_db, None)


@pytest.fixture
def stored(client, dirty):
    """The client with one group saved."""
    assert client.post(GROUPS, json=METAL).status_code == 201
    dirty.clear()
    return client


# ── The six endpoints ────────────────────────────────────────────────────────

def test_configure_then_read(client, dirty):
    saved = client.put(DENOMINATOR, json=FIXED)
    assert (saved.status_code, dirty) == (200, [1])
    assert set(saved.json()) == {"mode", "fixed_amount", "fixed_currency", "linked_asset_ids", "notes", "updated_at"}
    created = client.post(GROUPS, json=METAL)
    assert (created.status_code, created.json()["group_key"], dirty) == (201, "metal_basket", [1, 1])
    assert set(created.json()) == {
        "group_key", "name", "name_cn", "target_pct", "buy_below_pct", "sell_above_pct", "exception_low_pct",
        "exception_high_pct", "rounding_step", "funding_source_note", "notes", "match_asset_ids", "match_classes",
        "sort_order", "created_at", "updated_at"}
    settings = client.get(SETTINGS)
    assert settings.status_code == 200
    assert set(settings.json()) == {"denominator", "groups", "candidate_assets", "candidate_classes", "max_groups"}
    assert (settings.json()["denominator"], settings.json()["groups"]) == (saved.json(), [created.json()])

    body = client.get(STATUS).json()
    assert set(body) == {"reporting_currency", "fx_rate", "fx_as_of", "currency_meta", "as_of_date", "oldest_snapshot_date",
                         "excludes_pending_trades", "denominator", "groups", "overlap_warnings"}
    assert (body["denominator"]["effective_denominator"], body["groups"][0]["status"]) == (1000000.0, "hold")
    assert dirty == [1, 1]                                       # reads mark nothing


def test_replace_and_delete(stored, dirty):
    changed = stored.put(METAL_URL, json={**METAL, "name": "Metals", "target_pct": 7.5})
    assert (changed.status_code, changed.json()["name"], changed.json()["target_pct"], dirty) == (200, "Metals", 7.5, [1])
    assert stored.get(SETTINGS).json()["groups"] == [changed.json()]
    gone = stored.delete(METAL_URL)
    assert (gone.status_code, gone.json(), dirty) == (200, {"group_key": "metal_basket", "deleted": True}, [1, 1])
    assert stored.get(SETTINGS).json()["groups"] == []


def test_the_status_in_dollars(stored):
    stored.put(DENOMINATOR, json=FIXED)
    cny, res = stored.get(STATUS).json(), stored.get(STATUS, params={"currency": "USD"})
    usd = res.json()
    assert (res.headers["X-Reporting-Currency"], res.headers["X-FX-Rate"]) == ("USD", "7.0")
    assert (usd["reporting_currency"], usd["fx_rate"], usd["currency_meta"]["reason"]) == ("USD", 7.0, None)
    assert usd["denominator"]["investable_net_worth"] == 155714.29
    for name in ("status", "current_pct", "drift_from_target_pct"):
        assert usd["groups"][0][name] == cny["groups"][0][name]
    assert stored.get(STATUS, params={"currency": "EUR"}).status_code == 422


# ── Refusals: the code of the spec, nothing written, nothing marked ──────────

def test_a_taken_key_is_409(stored, dirty):
    res = stored.post(GROUPS, json={**METAL, "name": "Another"})
    assert (res.status_code, res.json(), dirty) == (409, {"detail": "ratio_group_exists"}, [])
    assert stored.get(SETTINGS).json()["groups"][0]["name"] == "Metal Basket"


@pytest.mark.parametrize("method,body", [("PUT", METAL), ("PUT", {}), ("DELETE", None)])
@pytest.mark.parametrize("key", ["alt_sleeve", "Not-A-Key"])
def test_an_unknown_key_is_404(stored, dirty, method, body, key):
    res = stored.request(method, f"{GROUPS}/{key}", json=body)
    assert (res.status_code, res.json(), dirty) == (404, {"detail": "ratio_group_not_found"}, [])


@pytest.mark.parametrize("change,code", [
    ({"mode": "x"}, "denominator_mode_invalid"),
    ({"mode": None}, "denominator_mode_invalid"),
    ({"fixed_amount": 0}, "denominator_amount_invalid"),
    ({"fixed_amount": "many"}, "denominator_amount_invalid"),
    ({"fixed_currency": "HKD"}, "denominator_currency_invalid"),
    ({"mode": "linked_assets"}, "denominator_assets_empty"),
    ({"notes": "x" * 501}, "notes_too_long"),
])
def test_a_denominator_the_owner_must_correct(client, dirty, change, code):
    res = client.put(DENOMINATOR, json={**FIXED, **change})
    assert (res.status_code, res.json(), dirty) == (422, {"detail": code}, [])
    assert client.get(SETTINGS).json()["denominator"]["mode"] == "unset"


@pytest.mark.parametrize("change,code", [
    ({"group_key": "Metal Basket"}, "ratio_group_key_invalid"),
    ({"group_key": None}, "ratio_group_key_invalid"),
    ({"name": " "}, "ratio_group_name_invalid"),
    ({"match_classes": []}, "ratio_group_match_empty"),
    ({"match_classes": {"Gold": 1}}, "ratio_group_match_empty"),
    ({"target_pct": 9}, "ratio_group_bands_invalid"),
    ({"target_pct": "seven"}, "ratio_group_bands_invalid"),
    ({"rounding_step": 0.001}, "ratio_group_rounding_invalid"),
    ({"funding_source_note": "x" * 201}, "notes_too_long"),
])
def test_a_group_the_owner_must_correct(stored, dirty, change, code):
    res = stored.post(GROUPS, json={**ALT, "match_asset_ids": None, "match_classes": ["Crypto"], **change})
    assert (res.status_code, res.json(), dirty) == (422, {"detail": code}, [])
    if "group_key" not in change:
        res = stored.put(METAL_URL, json={**METAL, **change})
        assert (res.status_code, res.json(), dirty) == (422, {"detail": code}, [])
    assert [g["name"] for g in stored.get(SETTINGS).json()["groups"]] == ["Metal Basket"]


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_numbers_that_are_not_finite(client, dirty, number):
    """Python's JSON reader accepts them, so they do reach the engine."""
    headers = {"Content-Type": "application/json"}
    res = client.put(DENOMINATOR, content=json.dumps(FIXED).replace("100000", number), headers=headers)
    assert (res.status_code, res.json()["detail"]) == (422, "denominator_amount_invalid")
    res = client.post(GROUPS, content=json.dumps(METAL).replace('"target_pct": 7', f'"target_pct": {number}'), headers=headers)
    assert (res.status_code, res.json()["detail"], dirty) == (422, "ratio_group_bands_invalid", [])


def test_the_group_limit(client, dirty):
    for n in range(20):
        assert client.post(GROUPS, json={**METAL, "group_key": f"g{n}"}).status_code == 201
    dirty.clear()
    res = client.post(GROUPS, json={**METAL, "group_key": "g20"})
    assert (res.status_code, res.json(), dirty) == (422, {"detail": "ratio_group_limit_reached"}, [])


# ── Failures ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("method,url,body", WRITES)
def test_a_failed_write_hides_the_path_and_still_marks_dirty(stored, dirty, monkeypatch, method, url, body):
    def boom(*_args, **_kwargs):
        raise RuntimeError("forced failure in /secret/x.duckdb")
    for name in ("save_denominator", "insert_group", "replace_group", "delete_group"):
        monkeypatch.setattr(ratio_store, name, boom)
    res = stored.request(method, url, json=body)
    assert (res.status_code, res.json()["error"]["code"]) == (500, "ERR_RATIO_MANAGEMENT")
    assert "secret" not in res.text and "RuntimeError" in res.json()["error"]["message"]
    assert dirty == [1]


@pytest.mark.parametrize("method,url,body", WRITES)
def test_a_busy_database_is_503(stored, monkeypatch, method, url, body):
    def busy(path, *_args, **_kwargs):
        raise RuntimeError(f"Connection Error: Can't open a connection to {path} with a different configuration")
    monkeypatch.setattr(db_write, "connect_writable_with_retry", busy)
    res = stored.request(method, url, json=body)
    assert (res.status_code, res.json()["error"]["code"]) == (503, "ERR_RATIO_MANAGEMENT")
    assert "secret" not in res.text


@pytest.mark.parametrize("url", [STATUS, SETTINGS])
def test_a_failed_read_is_an_error_and_a_busy_one_is_503(client, monkeypatch, url):
    def fail(message):
        def load(_db):
            raise RuntimeError(message)
        monkeypatch.setattr(ratio_store, "load_groups", load)
        return client.get(url)
    res = fail("forced failure in /secret/x.duckdb")
    assert (res.status_code, res.json()["error"]["code"]) == (500, "ERR_RATIO_MANAGEMENT") and "secret" not in res.text
    assert fail("Can't open a connection with a different configuration").status_code == 503


def test_writes_go_to_the_injected_path(stored, path, monkeypatch):
    opened, real = [], db_write.connect_writable_with_retry
    monkeypatch.setattr(db_write, "connect_writable_with_retry", lambda p, *a, **k: opened.append(p) or real(p, *a, **k))
    for method, url, body in WRITES:
        assert stored.request(method, url, json=body).status_code in (200, 201), url
    assert opened == [path] * len(WRITES)
    with DatabaseConnector(path, read_only=True) as db:
        assert db.execute("SELECT group_key FROM ratio_groups").fetchall() == [("alt_sleeve",)]


# ── Mounts ───────────────────────────────────────────────────────────────────

def test_mounted_bare_and_under_api(stored):
    assert stored.get("/api" + SETTINGS).json() == stored.get(SETTINGS).json()
    assert stored.get("/api" + STATUS).json() == stored.get(STATUS).json()
    paths = {(m, r.path) for r in app.routes for m in getattr(r, "methods", ())}
    for method, url in [("GET", STATUS), ("GET", SETTINGS), ("PUT", DENOMINATOR), ("POST", GROUPS),
                        ("PUT", GROUPS + "/{group_key}"), ("DELETE", GROUPS + "/{group_key}")]:
        assert (method, url) in paths and (method, "/api" + url) in paths


# ── Writes at the same moment ────────────────────────────────────────────────

def at_once(path, calls):
    """Every call through the routes' write helper, in parallel as the server runs them. Results, or what was raised."""
    async def run():
        return await asyncio.gather(*[
            db_write.write_in_thread(SimpleNamespace(db_path=path, close=lambda: None), call, refused=(RatioRequestError,))
            for call in calls], return_exceptions=True)
    return asyncio.run(run())


def test_saves_at_the_same_moment_all_succeed(path, stored):
    """DuckDB refuses the second of two overlapping updates of one row: that was a 500 for a valid request."""
    saved = at_once(path, [lambda c: service.update_denominator_settings(c, FIXED)] * 24
                    + [lambda c: service.update_ratio_group(c, "metal_basket", METAL)] * 24)
    assert [r for r in saved if isinstance(r, Exception)] == []


def test_the_group_limit_holds_for_parallel_requests(path, dirty):
    made = at_once(path, [lambda c, n=n: service.create_ratio_group(c, {**METAL, "group_key": f"g{n}"}) for n in range(30)])
    stored_groups = [r for r in made if isinstance(r, dict)]
    assert sorted(g["sort_order"] for g in stored_groups) == list(range(20)) and len(dirty) == 20
    assert {str(r) for r in made if isinstance(r, Exception)} == {"ratio_group_limit_reached"}
