"""HTTP contract of the light web ledger (docs/api-specs/light-web-ledger.md §5), on a temp database served through
the real ``get_db``."""
from __future__ import annotations

import io
import shutil

import openpyxl
import pytest
from fastapi.testclient import TestClient

from src.api.main import app
from src.api.routes import light_ledger as route
from src.database.connector import DatabaseConnector
from src.services import db_write
from tests.api import _money_fixture as fx
from tests.services.light_ledger import _fixture as F
from tests.services.light_ledger import _ledgers as L

FLOWS, ENTRIES, AUTHORITY, EXPORT = (f"/light-ledger/{p}" for p in ("manual-flows", "entries", "authority", "export"))
GOLD_URL = f"{AUTHORITY}/{L.GOLD}"


def seed(db, *, with_rates: bool = True) -> None:
    F.seed(db, with_rates=with_rates)
    L.seed_ledgers(db)
    F.balances(db, F.WEALTH, [("2026-01", 100_000), ("2026-02", 100_300), ("2026-03", 150_800), ("2026-04", 151_300)])
    F.tag(db, F.WEALTH, "2026-03", "external_contribution", 50_500)


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    return fx.build_db(tmp_path_factory.mktemp("light_ledger_routes"), seed=seed)


@pytest.fixture
def path(template, tmp_path, monkeypatch):
    target = tmp_path / "secret-folder" / "ledger.duckdb"
    target.parent.mkdir()
    shutil.copy(template, target)
    fx.isolate(monkeypatch, target)
    for module in ("inputs", "manual_flows_view", "projection", "cutover", "archive_export"):
        monkeypatch.setattr(f"src.services.light_ledger.{module}.app_today", lambda: F.TODAY)
    return target


@pytest.fixture
def dirty(monkeypatch):
    calls = []
    monkeypatch.setattr(db_write, "mark_dirty", lambda: calls.append(1))
    return calls


@pytest.fixture
def client(path, dirty):
    return TestClient(app)


@pytest.fixture
def web(client, dirty):
    for source in (L.GOLD, L.RSU):
        assert client.post(f"{AUTHORITY}/{source}/cutover", json={"cutover_date": "2026-05-31"}).status_code == 200
    dirty.clear()
    return client


def flow(day="2026-01-31", direction="opening", amount=100_000, **extra):
    return {"asset_id": F.WEALTH, "flow_date": day, "direction": direction, "amount": amount, "currency": "CNY",
            **extra}


def refusal(response):
    body = response.json()
    assert set(body) == {"error"} and body["error"]["message"]
    return response.status_code, body["error"]["code"]


def test_the_list_offers_every_asset_a_flow_is_accepted_for(client):
    body = client.get(FLOWS).json()
    offered = body["eligible_assets"]
    assert body["assets"] == [] and {"asset_id": F.WEALTH, "asset_name": f"Sample {F.WEALTH}", "currency": "CNY"} in offered
    for asset in offered:
        made = client.post(FLOWS, json=flow(asset_id=asset["asset_id"], currency=asset["currency"]))
        assert made.status_code == 201, (asset, made.json())
    one = client.get(FLOWS, params={"asset_id": F.WEALTH}).json()
    assert "eligible_assets" not in one and one["assets"][0]["currency"] == "CNY"


# ── bank flows ───────────────────────────────────────────────────────────────

def test_a_flow_from_first_to_last(client, dirty):
    first = client.post(FLOWS, json=flow())
    assert (first.status_code, dirty) == (201, [1])
    assert first.json()["flow"]["direction"] == "opening"
    assert first.json()["before_after_impact"]["replaced_months"] == ["2026-03"]
    second = client.post(FLOWS, json=flow("2026-03-05", "in", 50_000, memo="top-up"))
    assert second.json()["before_after_impact"] is None
    flow_id = second.json()["flow"]["id"]
    assert client.put(f"{FLOWS}/{flow_id}", json=flow("2026-03-05", "in", 50_500)).json()["flow"]["amount"] == 50_500

    body = client.get(FLOWS, params={"asset_id": F.WEALTH}).json()
    (asset,) = body["assets"]
    assert body["reporting_currency"] == "CNY" and asset["pnl"]["currency"] == "CNY"
    assert (asset["pnl"]["net_in"], asset["pnl"]["lifetime_return"]) == (150_500, 800)

    assert client.delete(f"{FLOWS}/{flow_id}").json() == {"id": flow_id, "asset_id": F.WEALTH, "deleted": True}
    assert len(dirty) == 4


def test_the_result_follows_the_reporting_currency_and_the_flows_do_not(client):
    client.post(FLOWS, json=flow())
    body = client.get(FLOWS, params={"currency": "USD"}).json()
    asset = next(a for a in body["assets"] if a["asset_id"] == F.WEALTH)
    assert body["reporting_currency"] == asset["pnl"]["currency"] == "USD"
    assert asset["pnl"]["net_in"] == pytest.approx(100_000 / F.RATE, abs=0.01)
    assert (asset["flows"][0]["amount"], asset["flows"][0]["currency"]) == (100_000, "CNY")


@pytest.mark.parametrize("method, url, body, status, code", [
    ("GET", f"{FLOWS}?asset_id=Nothing", None, 404, "ERR_ASSET_NOT_FOUND"),
    ("POST", FLOWS, flow(asset_id="Nothing"), 404, "ERR_ASSET_NOT_FOUND"),
    ("POST", FLOWS, flow(asset_id=L.PAPER), 422, "ERR_ASSET_NOT_ELIGIBLE"),
    ("POST", FLOWS, flow("2026-06-16"), 422, "ERR_FUTURE_DATE"),
    ("POST", FLOWS, flow(amount="much"), 422, "ERR_INVALID_AMOUNT"),
    ("POST", FLOWS, {}, 404, "ERR_ASSET_NOT_FOUND"),
    ("PUT", f"{FLOWS}/999", flow(), 404, "ERR_FLOW_NOT_FOUND"),
    ("DELETE", f"{FLOWS}/999", None, 404, "ERR_FLOW_NOT_FOUND"),
    ("POST", ENTRIES, L.gold("2026-06-05"), 409, "ERR_SOURCE_NOT_IN_WEB_MODE"),
    ("PUT", f"{ENTRIES}/999", L.gold("2026-06-05"), 404, "ERR_ENTRY_NOT_FOUND"),
    ("DELETE", f"{ENTRIES}/999", None, 404, "ERR_ENTRY_NOT_FOUND"),
    ("POST", f"{AUTHORITY}/Schwab_CSV/cutover", {"cutover_date": "2026-05-31"}, 404, "ERR_SOURCE_NOT_FOUND"),
    ("POST", f"{GOLD_URL}/cutover", {}, 422, "ERR_INVALID_DATE"),
    ("POST", f"{GOLD_URL}/revert", None, 409, "ERR_SOURCE_NOT_IN_WEB_MODE"),
    ("GET", f"{EXPORT}?scope=everything", None, 422, "ERR_INVALID_SCOPE"),
])
def test_refusals_have_a_code_and_store_nothing(client, dirty, method, url, body, status, code):
    assert refusal(client.request(method, url, json=body)) == (status, code)
    assert dirty == []


def test_a_second_opening_is_a_conflict(client):
    client.post(FLOWS, json=flow())
    assert refusal(client.post(FLOWS, json=flow("2026-02-28"))) == (409, "ERR_OPENING_ALREADY_EXISTS")


# ── gold and RSU ─────────────────────────────────────────────────────────────

def test_an_entry_from_first_to_last(web, dirty):
    created = web.post(ENTRIES, json=L.gold("2026-06-05", qty=8))
    assert (created.status_code, dirty) == (201, [1])
    entry = created.json()["entry"]
    assert set(entry) == {
        "id", "source_system", "asset_id", "transaction_date", "transaction_type", "quantity", "unit_price",
        "gross_amount", "commission_fee", "currency", "account", "tax_withheld_shares", "bank_receipt", "memo",
        "created_at", "updated_at"}
    assert set(created.json()["position"]) == {"asset_id", "quantity", "unit_cost", "currency"}
    url = f"{ENTRIES}/{entry['id']}"
    assert web.put(url, json=L.gold("2026-06-08", qty=9)).json()["position"]["quantity"] == 81
    assert [e["quantity"] for e in web.get(ENTRIES, params={"source_system": L.GOLD}).json()["entries"]] == [9]
    gone = web.delete(url).json()
    assert (gone["deleted"], gone["position"]["quantity"]) == (True, 72)
    assert web.get(ENTRIES).json() == {"entries": []}


def test_status_cut_over_and_revert(client):
    body = client.get(AUTHORITY).json()
    assert [(s["source_system"], s["mode"], s["qty_mismatch"]) for s in body["sources"]] == [
        (L.GOLD, "excel", False), (L.RSU, "excel", False)]
    assert client.post(f"{GOLD_URL}/cutover", json={"cutover_date": "2026-05-31"}).json()["mode"] == "web"
    client.post(ENTRIES, json=L.gold("2026-06-05"))
    assert refusal(client.post(f"{GOLD_URL}/revert", json={})) == (409, "ERR_WEB_ENTRIES_EXIST")
    out = client.post(f"{GOLD_URL}/revert", json={"confirm_drop_web_projection": True}).json()
    assert (out["mode"], out["archived_entry_count"], out["ledger_qty"]) == ("excel", 1, 72)


def test_a_mismatch_names_both_quantities(client, path):
    with DatabaseConnector(str(path)) as db:
        db.execute("UPDATE holdings SET quantity = 70 WHERE asset_id = ? AND NOT is_shadow", [L.PAPER])
    response = client.post(f"{GOLD_URL}/cutover", json={"cutover_date": "2026-05-31"})
    assert refusal(response) == (422, "ERR_CUTOVER_QTY_MISMATCH")
    error = response.json()["error"]
    assert (error["ledger_qty"], error["current_holding_qty"]) == (72, 70)


def test_every_ledger_write_is_refused_during_a_sync(web, dirty, monkeypatch):
    entry = web.post(ENTRIES, json=L.gold("2026-06-05")).json()["entry"]["id"]
    dirty.clear()
    monkeypatch.setattr(route, "current_sync", lambda: {"running": True})
    for method, url, body in (("POST", ENTRIES, L.gold("2026-06-06")),
                              ("PUT", f"{ENTRIES}/{entry}", L.gold("2026-06-06")),
                              ("DELETE", f"{ENTRIES}/{entry}", None), ("POST", f"{GOLD_URL}/revert", {}),
                              ("POST", f"{GOLD_URL}/cutover", {"cutover_date": "2026-05-31"})):
        assert refusal(web.request(method, url, json=body)) == (409, "ERR_SYNC_IN_PROGRESS")
    assert dirty == []


def test_an_unexpected_failure_hides_the_path(client, monkeypatch, path):
    def broken(*_args):
        raise RuntimeError(f"cannot open {path}")

    monkeypatch.setattr(route.cutover, "authority_status", broken)
    response = client.get(AUTHORITY)
    assert response.status_code == 500 and "secret-folder" not in response.text


def test_the_archive_is_a_download(client):
    response = client.get(EXPORT)
    assert response.headers["content-type"] == route.XLSX
    assert response.headers["content-disposition"] == "attachment; filename=Huinsight_Ledger_Archive_20260615.xlsx"
    assert "黄金持仓" in openpyxl.load_workbook(io.BytesIO(response.content)).sheetnames


# ── the workbook's door ──────────────────────────────────────────────────────

def test_a_workbook_upload_is_refused_in_web_mode(client, monkeypatch, tmp_path, path):
    from src.api.routes import settings as settings_route

    folder = tmp_path / "drop"
    folder.mkdir()
    monkeypatch.setattr(settings_route.settings_manager, "load_settings", lambda: {"source_registry": {
        "gold": {"data_dir": str(folder), "file_patterns": {"workbook": "gold.xlsx"}}}})
    file = {"file": ("gold.xlsx", client.get(EXPORT, params={"scope": "gold"}).content)}
    cut = {"cutover_date": "2026-05-31"}
    assert client.post("/settings/sources/upload/gold", files=file).status_code == 200
    assert refusal(client.post(f"{GOLD_URL}/cutover", json=cut)) == (409, "ERR_UNSYNCED_UPLOAD_EXISTS")
    with DatabaseConnector(str(path)) as db:                    # the sync has read it
        db.execute("INSERT INTO sync_audit_logs (sync_timestamp, source_system, conflict_type, target_table, "
                   "record_key) VALUES ('2099-01-01', ?, 'reader_insert', 'holdings', 'x')", [L.GOLD])
    assert client.post(f"{GOLD_URL}/cutover", json=cut).status_code == 200
    (folder / "gold.xlsx").unlink()
    response = client.post("/settings/sources/upload/gold", files=file)
    assert refusal(response) == (409, "ERR_SOURCE_IN_WEB_MODE")
    assert response.json()["error"]["cutover_date"] == "2026-05-31" and list(folder.iterdir()) == []


def test_the_sources_page_knows_a_web_ledger(web):
    sources = {s["key"]: s for s in web.get("/settings/sources").json()["sources"]}
    assert (sources["gold"]["web_managed"], sources["gold"]["stale_status"], sources["gold"]["file_stale"]) == (
        True, "exempt", False)
    assert sources["schwab"]["web_managed"] is False


# ── one gain, counted once ───────────────────────────────────────────────────

def test_a_period_counts_a_tracked_gain_once(client, monkeypatch):
    """The gain of a period is the balance change beyond the flows, and all of it is ``realized``: the value of the
    asset must not come back as cost-free profit in the gains list, the classes or the summary (§2.2 item 5)."""
    from src.api.routes import performance

    monkeypatch.setattr(performance, "period_start_date", lambda period: "2026-02-28")
    urls = ("/performance/summary", "/performance/gains", "/performance/by-class")

    def run():
        out = {}
        for url in urls:
            response = client.get(url, params={"period": "3M"})
            assert response.status_code == 200, response.text
            out[url] = response.json()
        return out

    before = run()
    client.post(FLOWS, json=flow())
    client.post(FLOWS, json=flow("2026-03-05", "in", 50_000))
    after = run()

    gain = 151_300 - 100_300 - 50_000                                      # 1,000
    (row,) = [a for a in after[urls[1]]["assets"] if a["asset_id"] == F.WEALTH]
    assert (row["unrealized_pl"], row["realized_pl"], row["period_pl"]) == (0, gain, gain)
    for url in urls[:2]:
        assert after[url]["total_lifetime_pl"] - before[url]["total_lifetime_pl"] == pytest.approx(gain), url
        assert after[url]["total_cost_basis"] == pytest.approx(before[url]["total_cost_basis"]), url
    assert _class_total(after[urls[2]]) - _class_total(before[urls[2]]) == pytest.approx(gain)


def _class_total(body) -> float:
    return sum(c["lifetime_pl"] or 0 for c in body["top_classes"])


def test_usd_flow_asset_with_missing_historical_fx_works_in_usd_and_propagates_in_cny(client, path):
    """Native-first USD flow asset missing historical USDCNY: USD view computes cleanly without dropping it,
    while CNY view propagates ``missing_rate`` into totals instead of swallowing it as a partial sum."""
    usd_bond = "Bond_DEMO_USD"
    with DatabaseConnector(str(path)) as db:
        F.register(db, usd_bond, "CN Bonds")
        F.balances(db, usd_bond, [("2026-01", 70_000), ("2026-04", 73_500)], currency="USD")
        db.execute("DELETE FROM fx_daily WHERE date BETWEEN DATE '2026-01-15' AND DATE '2026-02-15'")
    assert client.post(FLOWS, json={
        "asset_id": usd_bond, "flow_date": "2026-01-31", "direction": "opening", "amount": 10_000, "currency": "USD",
    }).status_code == 201

    # USD view: native USD balance (10,500) - USD opening (10,000) = +500; zero historical FX needed.
    summary_usd = client.get("/performance/summary", params={"currency": "USD"}).json()
    assert summary_usd["total_cost_basis"] is not None
    assert summary_usd["total_unrealized_pl"] is not None
    assert summary_usd["total_lifetime_pl"] is not None
    assert "total_cost_basis_reason" not in summary_usd
    assert "total_lifetime_pl_reason" not in summary_usd

    gains_usd = client.get("/performance/gains", params={"currency": "USD"}).json()
    usd_row = next(a for a in gains_usd["assets"] if a["asset_id"] == usd_bond)
    assert usd_row["cost_basis"] == pytest.approx(10_000.0)
    assert usd_row["unrealized_pl"] == pytest.approx(500.0)
    assert usd_row["realized_pl"] == pytest.approx(0.0)
    assert usd_row["period_pl"] == pytest.approx(500.0)
    assert "cost_basis_reason" not in usd_row and "period_pl_reason" not in usd_row
    assert gains_usd["total_cost_basis"] is not None and gains_usd["total_lifetime_pl"] is not None

    by_class_usd = client.get("/performance/by-class", params={"currency": "USD"}).json()
    fi_usd = next(c for c in by_class_usd["top_classes"] if c["class_name"].startswith("Fixed Income"))
    assert fi_usd["cost_basis"] == pytest.approx(10_000.0)
    assert fi_usd["unrealized_pl"] == pytest.approx(500.0)
    assert fi_usd["lifetime_pl"] == pytest.approx(500.0)
    assert usd_bond not in {u["asset_id"] for u in fi_usd["uncosted_assets"]}
    assert "cost_basis_reason" not in fi_usd

    # CNY view: historical USDCNY on 2026-01-31 is missing -> propagate missing_rate, never partial sums.
    summary_cny = client.get("/performance/summary", params={"currency": "CNY"}).json()
    assert summary_cny["total_cost_basis"] is None and summary_cny["total_cost_basis_reason"] == "missing_rate"
    assert summary_cny["total_unrealized_pl"] is None and summary_cny["total_unrealized_pl_reason"] == "missing_rate"
    assert summary_cny["total_realized_pl"] is None and summary_cny["total_realized_pl_reason"] == "missing_rate"
    assert summary_cny["total_lifetime_pl"] is None and summary_cny["total_lifetime_pl_reason"] == "missing_rate"

    gains_cny = client.get("/performance/gains", params={"currency": "CNY"}).json()
    cny_row = next(a for a in gains_cny["assets"] if a["asset_id"] == usd_bond)
    assert cny_row["cost_basis"] is None and cny_row["cost_basis_reason"] == "missing_rate"
    assert cny_row["period_pl"] is None and cny_row["period_pl_reason"] == "missing_rate"
    assert gains_cny["total_cost_basis"] is None and gains_cny["total_cost_basis_reason"] == "missing_rate"
    assert gains_cny["total_lifetime_pl"] is None and gains_cny["total_lifetime_pl_reason"] == "missing_rate"

    by_class_cny = client.get("/performance/by-class", params={"currency": "CNY"}).json()
    fi_cny = next(c for c in by_class_cny["top_classes"] if c["class_name"].startswith("Fixed Income"))
    assert fi_cny["cost_basis"] is None and fi_cny["cost_basis_reason"] == "missing_rate"
    assert fi_cny["unrealized_pl"] is None and fi_cny["unrealized_pl_reason"] == "missing_rate"
    assert fi_cny["realized_pl"] is None and fi_cny["realized_pl_reason"] == "missing_rate"
    assert fi_cny["lifetime_pl"] is None


def test_v86_bridge_resave_guards_baseline_and_marks_pre_baseline_flows_not_counted(client, path):
    """Re-saving legacy V86 manual_asset_pnl while dated flows rely on it as their implicit opening must never
    silently advance the baseline date past existing flows, and any flow on/before opening is marked counted=False."""
    with DatabaseConnector(str(path)) as db:
        db.execute(
            "INSERT INTO manual_asset_pnl (asset_id, cost_basis_cny, realized_pnl_cny, as_of_date, updated_at) "
            "VALUES (?, 100000, 0, NULL, TIMESTAMP '2026-01-31 10:00:00')", [F.WEALTH],
        )
    assert client.post(FLOWS, json=flow("2026-03-05", "in", 50_000)).status_code == 201

    # 1. Memo-only re-save with same cost & omitted as_of_date pins existing baseline date (2026-01-31) and gain.
    url = f"/holdings/{F.WEALTH}/manual-pnl"
    resaved = client.put(url, json={"cost_basis_cny": 100_000, "realized_pnl_cny": 0, "memo": "note"})
    assert resaved.status_code == 200, resaved.text
    assert resaved.json()["as_of_date"] == "2026-01-31"
    view = client.get(FLOWS, params={"asset_id": F.WEALTH}).json()["assets"][0]
    assert (view["pnl"]["net_in"], view["pnl"]["lifetime_return"]) == (150_000, 1_300)
    assert [(r["flow_date"], r["counted"], r["pending"]) for r in view["flows"]] == [("2026-03-05", True, False)]

    # 2. Clearing cost via PUT or DELETE is refused (409 ERR_OPENING_REQUIRED_FOR_FLOWS).
    assert refusal(client.put(url, json={"realized_pnl_cny": 500})) == (409, "ERR_OPENING_REQUIRED_FOR_FLOWS")
    assert refusal(client.put(url, json={"cost_basis_cny": 0, "realized_pnl_cny": 500})) == (
        409, "ERR_OPENING_REQUIRED_FOR_FLOWS")
    assert refusal(client.delete(url)) == (409, "ERR_OPENING_REQUIRED_FOR_FLOWS")

    # 3. Changing cost without as_of_date is refused (422 ERR_AS_OF_DATE_REQUIRED).
    assert refusal(client.put(url, json={"cost_basis_cny": 105_000})) == (422, "ERR_AS_OF_DATE_REQUIRED")

    # 4. Baseline date on or after earliest flow is refused (409 ERR_BASELINE_REACHES_FLOW).
    assert refusal(client.put(url, json={"cost_basis_cny": 105_000, "as_of_date": "2026-03-05"})) == (
        409, "ERR_BASELINE_REACHES_FLOW")
    assert refusal(client.put(url, json={"cost_basis_cny": 100_000, "as_of_date": "2026-04-01"})) == (
        409, "ERR_BASELINE_REACHES_FLOW")

    # Valid cost update strictly before earliest flow succeeds.
    ok = client.put(url, json={"cost_basis_cny": 102_000, "as_of_date": "2026-02-01"})
    assert ok.status_code == 200 and ok.json()["as_of_date"] == "2026-02-01"

    # 5. Any flow with flow_date <= opening.day is marked counted=False and excluded from pnl.
    with DatabaseConnector(str(path)) as db:
        db.execute("UPDATE manual_asset_pnl SET as_of_date = DATE '2026-03-10' WHERE asset_id = ?", [F.WEALTH])
    view = client.get(FLOWS, params={"asset_id": F.WEALTH}).json()["assets"][0]
    assert [(r["flow_date"], r["counted"], r["pending"]) for r in view["flows"]] == [("2026-03-05", False, False)]
    assert view["pnl"]["total_in"] == 0.0
