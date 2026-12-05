"""The mistakes log and the loss-review context in the reporting currency
(text-outputs-currency.md T6, T7; acceptance T17 items 6 and 7; WS-5e session 5e-3).

Synthetic Tier D fixture (``tests/api/_tier_d_fixture.py``): today 2026-11-20 at 6.60, USDCNY every day
from 2025-01-01 (none near 2024-06), review 1 open on USD ``US_STK_VTI``, review 2 ruled on a CNY fund.
The CNY bodies are pinned by ``test_tier_d_golden.py``.
"""
from __future__ import annotations

from datetime import date

import pytest

from tests.api import _money_fixture as fx
from tests.api import _tier_d_fixture as td
from tests.api.money_endpoints import MONEY_ENDPOINTS

MISTAKES = "/north-star/unforced-errors"
CONTEXT_1, CONTEXT_2 = "/reviews/value-trap/1/context", "/reviews/value-trap/2/context"
ROWS = [row for row in MONEY_ENDPOINTS if row[0] in (MISTAKES, CONTEXT_1)]


@pytest.fixture(scope="module")
def tier_d_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("tier_d_reviews"))


@pytest.fixture
def client(tier_d_db, monkeypatch):
    return td.client_for(monkeypatch, tier_d_db, paths=[MISTAKES, CONTEXT_1, CONTEXT_2])


def _usd(client, path, **params):
    return client.get(path, params={**params, "currency": "USD"})


def test_the_registry_rows_are_flipped():
    assert [(r[0], r[2], r[3]) for r in ROWS] == [(MISTAKES, "D", True), (CONTEXT_1, "D", True)]


@pytest.mark.parametrize("path", [MISTAKES, CONTEXT_1])
def test_each_row_answers_usd_with_its_envelope(client, path):
    resp = _usd(client, path)
    assert resp.status_code == 200 and resp.headers["X-Reporting-Currency"] == "USD"
    assert resp.headers["X-FX-Rate"] == "6.6" and resp.headers["X-FX-As-Of"] == "2026-11-20"
    body = resp.json()
    if isinstance(body, dict):
        assert body["reporting_currency"] == "USD" and body["currency_meta"]["reason"] is None


@pytest.mark.parametrize("path", [MISTAKES, CONTEXT_1])
def test_no_stored_rate_serves_cny_with_rate_unavailable(tmp_path, monkeypatch, path):
    client = td.client_for(monkeypatch, td.build_db(tmp_path, with_rates=False), paths=[path])
    resp = _usd(client, path)
    assert resp.status_code == 200 and resp.headers["X-Reporting-Currency"] == "CNY"
    body = resp.json()
    if isinstance(body, dict):
        assert body["currency_meta"]["reason"] == "rate_unavailable"
        assert body["position"]["value_currency"] == "CNY"
    else:
        assert all(m["est_cost_in_view"] == m["est_cost_cny"] for m in body)


# ── T17 item 6: the mistakes log ─────────────────────────────────────────────

def test_usd_view_converts_each_cost_at_its_own_date(client):
    usd = {m["id"]: m for m in _usd(client, MISTAKES).json()}
    cny = {m["id"]: m for m in client.get(MISTAKES).json()}
    assert set(usd) == {1, 2, 3}                             # the soft-deleted entry stays out
    assert usd[1]["est_cost_in_view"] == round(900.0 / fx.path_rate(date(2026, 10, 12)), 2)
    assert usd[1]["est_cost_in_view_reason"] is None
    assert usd[2]["est_cost_in_view"] is None and usd[2]["est_cost_in_view_reason"] is None   # nothing entered
    assert usd[3]["est_cost_in_view"] is None and usd[3]["est_cost_in_view_reason"] == "missing_rate"
    for mid in usd:                                          # the typed figure is never touched
        assert usd[mid]["est_cost_cny"] == cny[mid]["est_cost_cny"]
        assert cny[mid]["est_cost_in_view"] == cny[mid]["est_cost_cny"]


def test_the_panel_block_and_the_list_agree(client):
    listed = _usd(client, MISTAKES).json()
    panel = _usd(client, "/north-star/panel").json()["unforced_errors"]
    assert panel == listed
    assert client.get("/north-star/panel").json()["unforced_errors"] == client.get(MISTAKES).json()


def test_a_usd_view_patch_stores_the_typed_cny_unchanged(tmp_path, monkeypatch):
    client = td.client_for(monkeypatch, td.build_db(tmp_path), paths=[MISTAKES])
    resp = client.patch(f"{MISTAKES}/1", params={"currency": "USD"}, json={"est_cost_cny": 1000.0})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["est_cost_cny"] == 1000.0 and body["est_cost_in_view"] == 1000.0   # a writer answers in CNY
    assert "reporting_currency" not in body                                         # no envelope on a write
    stored = {m["id"]: m for m in client.get(MISTAKES).json()}[1]
    assert stored["est_cost_cny"] == 1000.0
    assert [h["new"] for h in stored["cost_edit_history"]] == [1000.0]
    in_usd = {m["id"]: m for m in _usd(client, MISTAKES).json()}[1]
    assert in_usd["est_cost_in_view"] == round(1000.0 / fx.path_rate(date(2026, 10, 12)), 2)


def _seed_past_the_fixture_ids(db, with_rates=True):
    """The fixture inserts ids 1-4 by hand: move the sequence past them so a POST gets a fresh id."""
    td.seed_tier_d(db, with_rates=with_rates)
    for _ in range(4):
        db.execute("SELECT nextval('seq_unforced_errors_id')")


def test_post_delete_restore_answer_with_the_cny_view(tmp_path, monkeypatch):
    client = td.client_for(monkeypatch, td.build_db(tmp_path, seed=_seed_past_the_fixture_ids), paths=[MISTAKES])
    created = client.post(MISTAKES, json={"error_date": "2026-10-01", "description": "Typed in CNY",
                                          "est_cost_cny": 700.0}).json()
    assert created["est_cost_cny"] == 700.0 and created["est_cost_in_view"] == 700.0
    deleted = client.delete(f"{MISTAKES}/{created['id']}").json()
    assert deleted["est_cost_in_view"] == 700.0 and deleted["deleted_at"] is not None
    restored = client.post(f"{MISTAKES}/{created['id']}/restore").json()
    assert restored["est_cost_in_view"] == 700.0 and restored["deleted_at"] is None


# ── T17 item 7: the loss-review context ──────────────────────────────────────

def test_usd_asset_value_is_its_native_not_cny_over_the_rate(client):
    cny = client.get(CONTEXT_1).json()["position"]
    usd = _usd(client, CONTEXT_1).json()["position"]
    assert cny["market_value"] == 72600.0 and cny["value_currency"] == "CNY"
    assert usd["market_value"] == 11000.0 and usd["value_currency"] == "USD"       # 50 × 220.00 native
    assert "market_value_reason" not in usd and "market_value_reason" not in cny
    assert usd["currency"] == cny["currency"] == "USD"                              # the asset's own currency
    for key in ("qty", "cost_price_unit", "market_price_unit", "price"):
        assert usd[key] == cny[key]                                                 # native either way


def test_a_cny_asset_in_the_usd_view_converts_at_todays_rate(client):
    cny = client.get(CONTEXT_2).json()["position"]
    usd = _usd(client, CONTEXT_2).json()["position"]
    assert usd["market_value"] == round(cny["market_value"] / fx.TODAY_RATE, 2)
    assert usd["value_currency"] == "USD" and usd["currency"] == "CNY"


def test_percentages_and_history_are_the_same_in_both_views(client):
    cny, usd = client.get(CONTEXT_1).json(), _usd(client, CONTEXT_1).json()
    for key in ("loss", "decision_history", "decision_history_total", "lot_detail", "memo_linkage"):
        assert usd[key] == cny[key]


def test_a_usd_row_without_a_native_value_is_null_with_missing_native(tmp_path, monkeypatch):
    def seed(db, with_rates=True):
        td.seed_tier_d(db, with_rates=with_rates)
        db.execute("INSERT INTO value_trap_reviews (id, asset_id, asset_name, status, trigger_threshold_pct, "
                   "unrealized_return_pct, opened_at) VALUES (3, ?, ?, 'open', -25.0, -30.0, ?)",
                   [td.NO_NATIVE_ASSET, td.NO_NATIVE_ASSET, fx.FROZEN_NOW])

    client = td.client_for(monkeypatch, td.build_db(tmp_path, seed=seed), paths=[CONTEXT_1])
    path = "/reviews/value-trap/3/context"
    usd = _usd(client, path).json()["position"]
    assert usd["market_value"] is None and usd["market_value_reason"] == "missing_native"
    assert usd["value_currency"] == "USD"
    cny = client.get(path).json()["position"]
    assert cny["market_value"] == 6600.0 and "market_value_reason" not in cny


# ── the draft prompt ─────────────────────────────────────────────────────────

class _Capture:
    model_used = "mock-model"
    content_json = {"thesis_draft": "t", "falsification_draft": "f", "buy_today_draft": "b"}
    prompts: list = []

    def __call__(self, **kwargs):
        _Capture.prompts.append(kwargs.get("user_prompt", ""))
        return self


def _draft(client, monkeypatch, **params):
    _Capture.prompts = []
    monkeypatch.setattr("src.services.llm_client.LLMClient.is_available", lambda self: True)
    monkeypatch.setattr("src.services.llm_client.LLMClient.complete", _Capture())
    resp = client.post("/reviews/value-trap/1/draft", params=params)
    assert resp.status_code == 200, resp.text
    return _Capture.prompts[-1]


def test_the_draft_prompt_carries_the_position_in_r_and_says_so(client, monkeypatch):
    usd = _draft(client, monkeypatch, currency="USD")
    assert '"market_value": 11000.0' in usd and '"value_currency": "USD"' in usd
    assert "72600" not in usd
    cny = _draft(client, monkeypatch)
    assert '"market_value": 72600.0' in cny and '"value_currency": "CNY"' in cny
    assert '"cost_price_unit"' not in usd and "-30.0" not in usd          # the Fix 3 / R2-6 strips still hold
