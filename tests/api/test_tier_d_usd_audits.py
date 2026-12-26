"""The audit pages' live sums in the reporting currency (text-outputs-currency.md T9.1, T9.2, T15 rows
28-29; acceptance T17 item 13; WS-5e session 5e-2b).

Tier D fixture (``tests/api/_tier_d_fixture.py``): today 2026-11-20 at 6.60. ``US_STK_NONAT`` is a USD row
without its native amount, alone in its class (``Intl Equity``) and source (``Broker_IBKR``). The CNY bodies
are pinned by ``test_tier_d_golden.py``.
"""
from __future__ import annotations

import re

import pytest

from tests.api import _tier_d_fixture as td
from tests.api.money_endpoints import CNY_BY_DESIGN_FIELDS, MONEY_ENDPOINTS

PIPELINE, PORTFOLIO = "/operations/pipeline", "/operations/portfolio-audit"
CLASS_AUDIT, CASE_FILE, TAX_AUDIT = "/operations/asset-class-audit", "/operations/asset-case-file", "/taxonomy/audit"
ROWS = [row for row in MONEY_ENDPOINTS if row[0] in (PIPELINE, PORTFOLIO, CLASS_AUDIT, CASE_FILE, TAX_AUDIT)]
OLD_TOTAL, OLD_MARKET = "total_value" + "_cny", "market_value" + "_cny"     # the renamed names (rows 28, 29)
STORED_RATE_VTI_CNY = 73000.0       # VTI's stored CNY at the sync's rate (7.30), not today's 6.60


def _seed(db, with_rates: bool = True):
    td.seed_tier_d(db, with_rates=with_rates)
    db.execute("UPDATE holdings SET market_value = ? WHERE asset_id = 'US_STK_VTI' AND is_shadow = FALSE",
               [STORED_RATE_VTI_CNY])


@pytest.fixture(scope="module")
def tier_d_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("tier_d_audits"), seed=_seed)


@pytest.fixture
def client(tier_d_db, monkeypatch):
    return td.client_for(monkeypatch, tier_d_db, paths=[row[0] for row in ROWS])


def _get(client, path, currency, **params):
    resp = client.get(path, params={**params, "currency": currency})
    assert resp.status_code == 200, resp.text[:300]
    return resp


def _paths(body, path):
    """Values at ``a.b[].c`` in ``body`` (a flat list)."""
    nodes = [body]
    for part in path.split("."):
        is_list = part.endswith("[]")
        nxt = []
        for node in nodes:
            if not isinstance(node, dict):
                continue
            value = node.get(part[:-2] if is_list else part)
            nxt.extend(value if is_list and isinstance(value, list) else [value])
        nodes = nxt
    return nodes


def test_the_registry_rows_are_flipped():
    assert [(r[0], r[2], r[3]) for r in ROWS] == [(PIPELINE, "D", True), (PORTFOLIO, "D", True),
                                                  (CLASS_AUDIT, "D", True), (CASE_FILE, "D", True),
                                                  (TAX_AUDIT, "D", True)]


@pytest.mark.parametrize("path,params,_tier,_ready", ROWS)
def test_each_row_answers_usd_with_its_envelope(client, path, params, _tier, _ready):
    resp = _get(client, path, "USD", **params)
    assert resp.headers["X-Reporting-Currency"] == "USD" and resp.headers["X-FX-Rate"] == "6.6"
    body = resp.json()
    assert body["reporting_currency"] == "USD" and body["currency_meta"]["reason"] is None
    assert body["fx_rate"] == 6.6 and body["fx_as_of"] == "2026-11-20"


@pytest.mark.parametrize("path,params,_tier,_ready", ROWS)
def test_no_stored_rate_serves_cny_with_rate_unavailable(tmp_path, monkeypatch, path, params, _tier, _ready):
    client = td.client_for(monkeypatch, td.build_db(tmp_path, with_rates=False), paths=[path])
    resp = _get(client, path, "USD", **params)
    assert resp.headers["X-Reporting-Currency"] == "CNY"
    assert resp.json()["currency_meta"]["reason"] == "rate_unavailable"


# -- T17 item 13: live sums are native first -------------------------------------------------------

def test_class_audit_total_is_native_first_not_a_cny_total_over_the_rate(client):
    usd = _get(client, CLASS_AUDIT, "USD", **{"class": "US Equity"}).json()
    cny = _get(client, CLASS_AUDIT, "CNY", **{"class": "US Equity"}).json()
    vti_usd = next(a for g in usd["groups"] for a in g["assets"] if a["asset_id"] == "US_STK_VTI")
    qdii_cny = next(a for g in cny["groups"] for a in g["assets"] if a["asset_id"] == "CN_FUND_QDII")
    assert vti_usd["market_value"] == 11000.0               # its native, not 73,000 / 6.60 = 11,060.61
    assert vti_usd["currency"] == "USD" and vti_usd["value_currency"] == "USD"
    assert usd["total_value"] == pytest.approx(11000.0 + qdii_cny["market_value"] / 6.6, abs=0.005)
    assert cny["total_value"] == STORED_RATE_VTI_CNY + qdii_cny["market_value"]    # as stored
    assert all(a["value_currency"] == "CNY" for g in cny["groups"] for a in g["assets"])


def test_a_usd_row_without_native_is_unknown_on_its_own_class_source_and_asset(client):
    usd = _get(client, CLASS_AUDIT, "USD", **{"class": td.NO_NATIVE_CLASS}).json()
    [asset] = [a for g in usd["groups"] for a in g["assets"]]
    assert asset["market_value"] is None and asset["market_value_reason"] == "missing_native"
    assert usd["total_value"] is None and usd["total_value_reason"] == "missing_native"
    pipeline = {s["source_system"]: s for s in _get(client, PIPELINE, "USD").json()["sources"]}
    assert pipeline["Broker_IBKR"]["total_value"] is None
    assert pipeline["Broker_IBKR"]["total_value_reason"] == "missing_native"
    assert all(s["total_value"] is not None and "total_value_reason" not in s
               for name, s in pipeline.items() if name != "Broker_IBKR")
    classes = {c["class_name"]: c for c in _get(client, PORTFOLIO, "USD").json()["asset_classes"]}
    assert classes[td.NO_NATIVE_CLASS]["current_value"] is None
    assert classes[td.NO_NATIVE_CLASS]["current_value_reason"] == "missing_native"
    assert all(c["current_value"] is not None for name, c in classes.items() if name != td.NO_NATIVE_CLASS)
    case = _get(client, CASE_FILE, "USD", asset_id=td.NO_NATIVE_ASSET).json()["current_state"]
    assert case["current_market_value"] is None and case["current_market_value_reason"] == "missing_native"
    tax = {a["asset_id"]: a for a in _get(client, TAX_AUDIT, "USD").json()["assets"]}
    assert tax[td.NO_NATIVE_ASSET]["market_value"] is None
    assert tax[td.NO_NATIVE_ASSET]["market_value_reason"] == "missing_native"


def test_the_portfolio_classes_keep_their_order_with_the_unknown_last(client):
    usd = [c["class_name"] for c in _get(client, PORTFOLIO, "USD").json()["asset_classes"]]
    cny = [c["class_name"] for c in _get(client, PORTFOLIO, "CNY").json()["asset_classes"]]
    assert usd[-1] == td.NO_NATIVE_CLASS and set(usd) == set(cny)
    values = [c["current_value"] for c in _get(client, PORTFOLIO, "USD").json()["asset_classes"][:-1]]
    assert values == sorted(values, reverse=True)


def test_the_case_file_value_is_the_active_rows_native(client):
    usd = _get(client, CASE_FILE, "USD", asset_id=td.USD_REVIEW_ASSET).json()["current_state"]
    cny = _get(client, CASE_FILE, "CNY", asset_id=td.USD_REVIEW_ASSET).json()["current_state"]
    assert usd["current_market_value"] == 11000.0 and usd["value_currency"] == "USD"
    assert cny["current_market_value"] == STORED_RATE_VTI_CNY and cny["value_currency"] == "CNY"
    assert usd["current_quantity"] == cny["current_quantity"]


def test_the_taxonomy_audit_converts_values_and_leaves_prices_and_quantities(client):
    usd = {a["asset_id"]: a for a in _get(client, TAX_AUDIT, "USD").json()["assets"]}
    cny = {a["asset_id"]: a for a in _get(client, TAX_AUDIT, "CNY").json()["assets"]}
    assert usd["US_STK_VTI"]["market_value"] == 11000.0 and cny["US_STK_VTI"]["market_value"] == STORED_RATE_VTI_CNY
    assert usd["US_STK_SOLD"]["market_value"] is None and "market_value_reason" not in usd["US_STK_SOLD"]
    for asset_id, row in cny.items():
        for key in ("market_price", "price_currency", "quantity", "snapshot_date", "tier"):
            assert usd[asset_id][key] == row[key], (asset_id, key)


# -- T9.2: stored figures stay CNY and are listed -------------------------------------------------

@pytest.mark.parametrize("path", [PIPELINE, PORTFOLIO])
def test_stored_fields_are_listed_and_identical_in_both_views(client, path):
    usd, cny = _get(client, path, "USD").json(), _get(client, path, "CNY").json()
    listed = CNY_BY_DESIGN_FIELDS[path]
    assert usd["cny_by_design_fields"] == cny["cny_by_design_fields"] == listed
    for field in listed:
        assert _paths(usd, field) == _paths(cny, field), field
    assert any(_paths(cny, field) for field in listed), "the fixture must exercise the listed fields"


@pytest.mark.parametrize("path,params", [(CLASS_AUDIT, {"class": "US Equity"}), (CASE_FILE, {"asset_id": "US_STK_VTI"}),
                                         (TAX_AUDIT, {})])
def test_routes_without_a_stored_money_field_omit_the_list(client, path, params):
    assert "cny_by_design_fields" not in _get(client, path, "USD", **params).json()


def test_counts_dates_and_statuses_are_the_same_in_both_views(client):
    usd, cny = _get(client, PORTFOLIO, "USD").json(), _get(client, PORTFOLIO, "CNY").json()
    for key in ("open_anomalies", "reader_warnings", "legacy_influence_cases", "integrity", "source_strip"):
        assert usd[key] == cny[key]
    by_name = {c["class_name"]: c for c in cny["asset_classes"]}
    for cls in usd["asset_classes"]:
        other = by_name[cls["class_name"]]
        assert {k: v for k, v in cls.items() if not k.startswith("current_value")} == \
               {k: v for k, v in other.items() if not k.startswith("current_value")}


# -- renames C1-C4 (field-renames-cny.md rows 28, 29) ----------------------------------------------

@pytest.mark.parametrize("currency", ["CNY", "USD"])
def test_rows_28_and_29_are_renamed_without_an_alias(client, currency):
    sources = _get(client, PIPELINE, currency).json()["sources"]
    assert sources and all("total_value" in s and OLD_TOTAL not in s for s in sources)
    assets = _get(client, TAX_AUDIT, currency).json()["assets"]
    assert assets and all("market_value" in a and OLD_MARKET not in a for a in assets)


def test_the_renamed_names_are_gone_from_the_code_and_its_tests():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    pattern = rf"\b{OLD_TOTAL}\b|\b{OLD_MARKET}\b"
    hits = []
    for rel in ("src/api/routes/operations.py", "src/api/routes/taxonomy.py", "src/services/audit_in_r.py",
                "ux-command-center/pages/AssetAudit.tsx", "ux-command-center/pages/TierAudit.tsx",
                "ux-command-center/components/operations/PipelinePanel.tsx",
                "ux-command-center/tests/taxonomy-pages.test.tsx", "tests/api/test_operations_pipeline.py",
                "tests/api/test_taxonomy_routes.py"):
        text = (root / rel).read_text(encoding="utf-8")
        hits += [rel for _ in re.finditer(pattern, text)]
    assert not hits, hits
