"""``/performance/fx-effect`` and ``/series`` served in the reporting currency (fx-effect.md A10.12
items 8-10, 13; WS-5b session 3a).

Synthetic persona portfolio (``tests/api/_money_fixture.py``), today's stored rate 6.60, through
the real ``get_db``. The CNY bodies are pinned by ``test_money_envelope_golden.py`` (renamed keys
and ``exposure_rates`` only); the arithmetic of the USD view by
``tests/services/fx_effect/test_in_r.py``.
"""
from __future__ import annotations

import json

import duckdb
import pytest

from src.services.fx_effect import build_fx_snapshot
from src.services.money.fx import RunRate, RunRates
from tests.api import _money_fixture as fx
from tests.api import _money_usd_fixture as ux
from tests.api.money_endpoints import MONEY_ENDPOINTS
from tests.services.fx_effect._helpers import make_cfg

FX = ("/performance/fx-effect", "/performance/fx-effect/series")
OLD_KEYS = ("value_cny", "value_end_cny", "bridge_fx_cny", "rate_source_difference_cny", "difference_cny")


def _cfg():
    return make_cfg("us_brokers", cny=("cn_funds", "cny_balances"))


def _client(tmp_path, monkeypatch, **kwargs):
    client = ux.client_for(monkeypatch, fx.build_db(tmp_path, **kwargs))
    monkeypatch.setattr("src.services.money.exposure.load_exposure", lambda *a, **k: _cfg())
    return client


@pytest.fixture
def client(tmp_path, monkeypatch):
    return _client(tmp_path, monkeypatch)


def _get(client, path, **params):
    resp = client.get(path, params=params)
    assert resp.status_code == 200, (path, resp.text[:300])
    return resp


# 9 ── envelope ─────────────────────────────────────────────────────────────────

def test_registry_rows_are_flipped():
    rows = [r for r in MONEY_ENDPOINTS if r[0] in FX]
    assert len(rows) == 2 and all(r[3] is True for r in rows)


@pytest.mark.parametrize("path", FX)
def test_body_and_envelope_say_usd(client, path):
    resp = _get(client, path, currency="USD")
    body = resp.json()
    assert body["reporting_currency"] == "USD" == resp.headers["X-Reporting-Currency"]
    assert body["fx_rate"] == fx.TODAY_RATE and body["currency_meta"]["reason"] is None


@pytest.mark.parametrize("path", FX)
def test_no_stored_rate_serves_the_cny_body(tmp_path, monkeypatch, path):
    client = _client(tmp_path, monkeypatch, with_rates=False)
    cny, usd = _get(client, path).json(), _get(client, path, currency="USD").json()
    assert usd["reporting_currency"] == "CNY"
    assert usd["currency_meta"]["reason"] == "rate_unavailable"
    strip = ("currency_meta", "computed_at")
    assert {k: v for k, v in usd.items() if k not in strip} == {k: v for k, v in cny.items() if k not in strip}


def test_reconciliation_is_cny_only(client):
    cny = _get(client, "/performance/fx-effect").json()
    usd = _get(client, "/performance/fx-effect", currency="USD").json()
    assert set(cny["reconciliation"]) == {"bridge_fx", "exact_groups_currency_effect",
                                          "rate_source_difference", "difference"}
    assert "reconciliation_cny_only" not in cny["problems"]
    assert usd["reconciliation"] is None and "reconciliation_cny_only" in usd["problems"]


# 8, 13 ── CNY view unchanged, renames, no alias ────────────────────────────────

def test_cny_view_lists_the_phase1_groups_with_exposure_rates(client):
    body = _get(client, "/performance/fx-effect", group_by="account").json()
    assert [r["key"] for r in body["rows"]] == ["us_brokers"]
    rates = body["exposure_rates"]
    assert set(rates) == {"USD"} and rates["USD"]["legs"] == ["USDCNY"]
    assert rates["USD"]["end"] == body["rates"]["USDCNY"]["end"]["rate"]
    assert rates["USD"]["change_pct"] == body["rates"]["USDCNY"]["change_pct"]


@pytest.mark.parametrize("currency", ["CNY", "USD"])
@pytest.mark.parametrize("group_by", ["total", "account", "asset", "class"])
def test_old_names_are_gone(client, currency, group_by):
    text = _get(client, "/performance/fx-effect", currency=currency, group_by=group_by).text
    assert not [k for k in OLD_KEYS if f'"{k}"' in text]
    body = json.loads(text)
    assert "value" in body["not_included"]
    assert all("value_end" in row for row in body["rows"])


def test_usd_view_lists_the_cny_groups(client):
    body = _get(client, "/performance/fx-effect", currency="USD", group_by="account").json()
    rows = {r["key"]: r for r in body["rows"]}
    assert set(rows) == {"cn_funds", "cny_balances"}
    # the persona fund was bought with no recorded platform flow: all time cannot start at 0
    assert rows["cn_funds"]["reason"] == "start_before_history"
    assert body["exposure_rates"]["CNY"]["end"] == round(1 / fx.TODAY_RATE, 10)
    # the persona deposit and home are CNY rows nobody configured for a USD reader
    assert body["total"]["complete"] is False and "unassigned" in body["total"]["missing"]
    assert "unassigned_exposure" in body["problems"]
    summary = _get(client, "/performance/summary", currency="USD").json()
    assert summary["fx_effect"] is None and summary["fx_effect_reason"] == "start_before_history"


def test_series_by_group_in_r(client):
    usd = _get(client, "/performance/fx-effect/series", currency="USD", months=3).json()
    cny = _get(client, "/performance/fx-effect/series", months=3).json()
    assert usd["reporting_currency"] == "USD"
    for u, c in zip(usd["items"], cny["items"]):
        assert set(u["by_group"]) == {"cn_funds", "cny_balances"} and set(c["by_group"]) == {"us_brokers"}
        assert (u["usd_rate_start"], u["usd_rate_end"]) == (c["usd_rate_start"], c["usd_rate_end"])


# 10 ── since_last_sync and the sync snapshot ────────────────────────────────────

def _snapshot_seed(cfg_first, cfg_second):
    def seed(db, *, with_rates=True):
        fx.seed_portfolio(db, with_rates=with_rates)
        for cfg, as_of, rate in ((cfg_first, fx.FROZEN_TODAY.replace(day=10), 6.70),
                                 (cfg_second, fx.FROZEN_TODAY, fx.TODAY_RATE)):
            run = RunRates({"USDCNY": RunRate("USDCNY", rate, as_of, "live:yfinance", "today")})
            snap = build_fx_snapshot(db, run, today=as_of, cfg=cfg)
            db.execute("INSERT INTO sync_metrics_log (recorded_at, trigger, ledger_hashes, metrics) "
                       "VALUES (?, 'sync', '{}', ?)", [as_of, json.dumps({"fx_snapshot": snap})])
    return seed


@pytest.mark.parametrize("first, known", [(make_cfg("us_brokers"), False), (None, True)])
def test_since_last_sync_needs_the_cny_groups_in_both_snapshots(tmp_path, monkeypatch, first, known):
    client = _client(tmp_path, monkeypatch, seed=_snapshot_seed(first or _cfg(), _cfg()))
    body = _get(client, "/performance/fx-effect", currency="USD", period="since_last_sync",
                group_by="account").json()
    funds = {r["key"]: r for r in body["rows"]}["cn_funds"]
    if not known:
        assert funds["currency_effect"] is None and funds["reason"] == "no_previous_sync_snapshot"
    else:  # CN_FUND_1 holds ¥12,500 at both snapshots; USDCNY 6.70 → 6.60
        assert funds["currency_effect"] == round(12_500 / 6.60 - 12_500 / 6.70, 2)
        assert funds["price_effect"] == 0.0


def test_build_fx_snapshot_carries_cny_groups_and_qdii(tmp_path):
    path = fx.build_db(tmp_path)
    conn = duckdb.connect(str(path))
    try:
        conn.execute("UPDATE asset_registry SET asset_class = 'US Equity' WHERE canonical_id = 'CN_FUND_1'")
        run = RunRates({"USDCNY": RunRate("USDCNY", 6.6, fx.FROZEN_TODAY, "live:yfinance", "today")})
        snap = build_fx_snapshot(conn, run, today=fx.FROZEN_TODAY, cfg=_cfg())
        phase1 = build_fx_snapshot(conn, run, today=fx.FROZEN_TODAY, cfg=make_cfg("us_brokers"))
    finally:
        conn.close()
    assert snap["groups"]["cn_funds"] == {"native": 12_500.0}        # the platform, QDII included
    assert snap["assets"]["CN_FUND_1"] == {"native": 12_500.0, "group": "not_included"}
    assert "cny_balances" in snap["groups"]
    assert set(phase1["groups"]) == {"us_brokers"}                    # additive: nothing else moves
    assert {k: v for k, v in snap["assets"].items() if v["group"] == "us_brokers"} == phase1["assets"]


def test_endpoints_never_write(tmp_path):
    from src.services.fx_effect import compute_fx_effect, compute_series
    from src.services.money.reporting import CurrencyChoice, build_context

    path = fx.build_db(tmp_path)
    ro = duckdb.connect(str(path), read_only=True)
    try:
        ctx = build_context(ro, CurrencyChoice("USD", "query"), usd_ready=True, today=fx.FROZEN_TODAY)
        for period in ("all", "ytd", "1y", "this_month", "since_last_sync"):
            for group_by in ("total", "account", "class", "asset"):
                body = compute_fx_effect(ro, period=period, group_by=group_by, today=fx.FROZEN_TODAY,
                                         cfg=_cfg(), ctx=ctx)
                assert body["reporting_currency"] == "USD"
        assert len(compute_series(ro, months=24, today=fx.FROZEN_TODAY, cfg=_cfg(), ctx=ctx)["items"]) == 24
    finally:
        ro.close()
