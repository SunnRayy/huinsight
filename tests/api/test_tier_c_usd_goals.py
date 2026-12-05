"""Goals with a target currency, served in the reporting currency (goals-target-currency.md G2-G4;
acceptance G9 items 4, 5, 10).

``GET /analytics/goals`` (array body: envelope in headers) and ``GET /analytics/goals/{id}/probability``
serve USD for ``?currency=USD`` (WS-5d session 4). A goal is evaluated in its own currency, so its
progress and probability are the same in both views; ``target_in_view`` is its target in R at today's
rate. Synthetic Tier C fixture (``tests/api/_tier_c_fixture.py``: today 2026-11-20 at 6.60, a stored
rate every calendar day, goal 1 a CNY goal of the base persona, goal 2 the CNY retirement goal). The
CNY bodies are pinned by ``test_tier_c_golden.py`` and ``test_money_envelope_golden.py``.
"""
from __future__ import annotations

import pytest

from src.database.connector import DatabaseConnector
from src.services import goals_in_r as gr
from src.services.money.reporting import CurrencyChoice, build_context, cny_context
from tests.api import _money_fixture as fx
from tests.api import _tier_c_fixture as tc

R = fx.TODAY_RATE
GOALS, PROB = "/analytics/goals", "/analytics/goals/{}/probability"
PATHS = [GOALS, PROB.format(2), "/north-star/contributions"]
USD_GOAL = {"name": "Persona USD", "target_amount": 400_000.0, "target_date": "2045-01-01",
            "goal_type": "retirement", "target_currency": "USD"}


@pytest.fixture(scope="module")
def tier_c_db(tmp_path_factory):
    return tc.build_db(tmp_path_factory.mktemp("tier_c_goals"))


@pytest.fixture
def client(tier_c_db, monkeypatch):
    return tc.client_for(monkeypatch, tier_c_db, paths=PATHS)


@pytest.fixture
def own_client(tmp_path, monkeypatch):
    """A client on a fresh fixture DB, for the write tests."""
    path = tc.build_db(tmp_path)
    return tc.client_for(monkeypatch, path, paths=PATHS), path


def _get(client, path, currency=None):
    resp = client.get(path, params={"currency": currency} if currency else {})
    assert resp.status_code == 200, resp.text[:300]
    return resp


def _contexts(db_path):
    db = DatabaseConnector(str(db_path), read_only=True)
    usd = build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=fx.FROZEN_TODAY)
    return db, usd, cny_context(db, today=fx.FROZEN_TODAY)


# ── G2/G3: the list in both views ────────────────────────────────────────────

def test_goals_list_in_usd(client, tier_c_db):
    cny_resp, usd_resp = _get(client, GOALS), _get(client, GOALS, "USD")
    assert usd_resp.headers["X-Reporting-Currency"] == "USD" and usd_resp.headers["X-FX-Rate"] == "6.6"
    assert cny_resp.headers["X-Reporting-Currency"] == "CNY"
    cny, usd = cny_resp.json(), usd_resp.json()
    db, usd_ctx, cny_ctx = _contexts(tier_c_db)
    try:
        p0_cny = gr.liquid_net_worth(db, ctx=cny_ctx).value
        p0_usd = gr.liquid_net_worth(db, ctx=usd_ctx).value
    finally:
        db.close()
    assert [g["id"] for g in usd] == [g["id"] for g in cny] == [1, 2]
    for c, u in zip(cny, usd):
        assert c["target_currency"] == u["target_currency"] == "CNY"
        assert u["target_amount"] == c["target_amount"]                     # in G, as typed
        assert c["target_in_view"] == c["target_amount"]                     # identity when G = R
        assert u["target_in_view"] == round(c["target_amount"] / R, 2)
        assert c["progress_pct"] == u["progress_pct"] == round(100 * p0_cny / c["target_amount"], 2)
        assert c["progress_reason"] is u["progress_reason"] is None
        assert u["live"]["current_amount"] == round(p0_usd, 2)
        assert c["live"]["current_amount"] == round(p0_cny, 2)
        assert u["live"]["run_rate_status"] == c["live"]["run_rate_status"] == "available"
    # every current row is at today's rate here, so the R ratio equals the G ratio (G3)
    u = usd[1]
    assert 100 * u["live"]["current_amount"] / u["target_in_view"] == pytest.approx(u["progress_pct"], abs=0.01)


# ── G4: a CNY goal's probability is the same in both views ───────────────────

def test_cny_goal_probability_identical_in_both_views(client):
    cny = _get(client, PROB.format(2)).json()
    usd_resp = _get(client, PROB.format(2), "USD")
    usd = usd_resp.json()
    assert usd["reporting_currency"] == "USD" and usd["currency_meta"]["reason"] is None
    assert cny["reporting_currency"] == "CNY"
    assert fx.canonical(usd, strip_envelope=True) == fx.canonical(cny, strip_envelope=True)
    assert cny["probability"] is not None
    assert cny["target_currency"] == cny["evaluation_currency"] == "CNY"


def test_usd_goal_is_evaluated_in_usd_in_both_views(own_client, monkeypatch):
    """G9 item 4: a USD goal on the pinned rate path: P0, run-rate and basis in USD terms."""
    client, path = own_client
    goal = client.post(GOALS, json=USD_GOAL).json()
    seen = []
    import src.financial_analysis.goals as goals_mod
    real = goals_mod.calculate_goal_probability
    monkeypatch.setattr(goals_mod, "calculate_goal_probability", lambda **kw: seen.append(kw) or real(**kw))
    import src.financial_analysis.projection_defaults as pd_mod
    real_basis, basis_currency = pd_mod.forecast_basis, []
    monkeypatch.setattr(pd_mod, "forecast_basis",
                        lambda db, *, ctx=None: basis_currency.append(ctx.currency) or real_basis(db, ctx=ctx))

    cny = _get(client, PROB.format(goal["id"])).json()
    usd = _get(client, PROB.format(goal["id"]), "USD").json()
    assert cny["evaluation_currency"] == usd["evaluation_currency"] == "USD"
    assert fx.canonical(usd, strip_envelope=True) == fx.canonical(cny, strip_envelope=True)
    assert basis_currency == ["USD", "USD"]
    assert len(seen) == 2 and seen[0] == seen[1]

    from src.services.north_star_glide import _contribution_run_rate
    db, usd_ctx, cny_ctx = _contexts(path)
    try:
        p0_usd = gr.liquid_net_worth(db, ctx=usd_ctx).value
        run_rate_usd, status = _contribution_run_rate(db, ctx=usd_ctx)
        run_rate_cny, _ = _contribution_run_rate(db, ctx=cny_ctx)
    finally:
        db.close()
    assert status == "available"
    assert seen[0]["current_amount"] == pytest.approx(p0_usd)
    assert seen[0]["monthly_contribution"] == run_rate_usd != run_rate_cny
    assert seen[0]["target_amount"] == 400_000.0

    listed = {g["id"]: g for g in _get(client, GOALS).json()}[goal["id"]]  # the CNY view
    assert listed["target_in_view"] == round(400_000.0 * R, 2)
    assert listed["progress_pct"] == round(100 * p0_usd / 400_000.0, 2)


# ── G2: writes (G9 item 5) ───────────────────────────────────────────────────

def test_goal_writes_and_the_currency_rules(own_client):
    client, path = own_client
    plain = client.post(GOALS, json={k: v for k, v in USD_GOAL.items() if k != "target_currency"})
    assert plain.status_code == 200 and plain.json()["target_currency"] == "CNY"
    usd = client.post(GOALS, json={**USD_GOAL, "target_currency": "usd"})
    assert usd.status_code == 200 and usd.json()["target_currency"] == "USD"

    bad = client.post(GOALS, json={**USD_GOAL, "target_currency": "HKD"})
    assert bad.status_code == 422
    assert bad.json() == {"error": {"code": "ERR_GOAL_CURRENCY", "message": "Goal currency must be CNY or USD"}}

    gid = plain.json()["id"]
    relabel = client.put(f"{GOALS}/{gid}", json={"target_currency": "USD"})
    assert relabel.status_code == 422 and relabel.json()["error"]["code"] == "ERR_GOAL_CURRENCY"
    assert "target amount" in relabel.json()["error"]["message"]
    moved = client.put(f"{GOALS}/{gid}", json={"target_currency": "USD", "target_amount": 60_000})
    assert moved.status_code == 200
    assert moved.json()["target_currency"] == "USD" and moved.json()["target_amount"] == 60_000.0

    from src.services.goal_resolver import resolve_north_star_goal
    db = DatabaseConnector(str(path), read_only=True)
    try:
        resolved = resolve_north_star_goal(db)  # the furthest active retirement goal: a 2045 USD goal
    finally:
        db.close()
    assert resolved["source"] == "goals" and resolved["target_currency"] == "USD"


# ── G9 item 10: no stored rate ───────────────────────────────────────────────

def test_no_stored_rate_serves_cny_and_the_usd_goal_is_missing_rate(tmp_path, monkeypatch):
    path = tc.build_db(tmp_path, with_rates=False)
    client = tc.client_for(monkeypatch, path, paths=PATHS)
    goal = client.post(GOALS, json=USD_GOAL).json()
    resp = _get(client, GOALS, "USD")
    assert resp.headers["X-Reporting-Currency"] == "CNY"
    assert resp.json() == _get(client, GOALS).json()
    items = {g["id"]: g for g in resp.json()}
    assert items[goal["id"]]["target_in_view"] is None
    assert items[goal["id"]]["target_in_view_reason"] == "missing_rate"
    assert items[goal["id"]]["progress_pct"] is None and items[goal["id"]]["progress_reason"] == "missing_rate"
    assert items[2]["progress_reason"] is None and items[2]["target_in_view"] == items[2]["target_amount"]
    prob = _get(client, PROB.format(goal["id"]), "USD").json()
    assert prob["currency_meta"]["reason"] == "rate_unavailable"
    assert prob["probability"] is None and prob["reason"] == "missing_rate"
    cny_prob = _get(client, PROB.format(2), "USD").json()
    assert fx.canonical(cny_prob, strip_envelope=True) == fx.canonical(_get(client, PROB.format(2)).json(),
                                                                       strip_envelope=True)
