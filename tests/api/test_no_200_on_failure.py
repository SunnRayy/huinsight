"""A failed query is an error, never an empty or whole-looking answer (AGENTS.md Rule 12, backlog B65).

One query fails at a time, on the synthetic Returns database, so each hidden ``except`` is reached
where it is: patching a service to raise would pass while the service still swallows its own failure.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from src.api.dependencies import get_db
from src.database.connector import DatabaseConnector
from tests.api import _returns_fixture as rf

SCOPE_SQL = "r.canonical_id LIKE 'Property_%'"   # fetch_non_rebalanceable_asset_ids
FILTERED = {"include_non_rebalanceable": "false"}


class FailingDB:
    """The real connector, except that a query containing ``needle`` raises."""

    def __init__(self, inner, needle):
        self._inner, self._needle = inner, needle

    def execute(self, query, params=()):
        if self._needle in query:
            raise RuntimeError("forced failure in /secret/path.duckdb")
        return self._inner.execute(query, params)

    def __getattr__(self, name):
        return getattr(self._inner, name)


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = rf.build_db(tmp_path)
    client = rf.client_for(monkeypatch, path)
    app = client.app      # the one the client serves: other tests reload src.api.main, which leaves two

    def fail(needle):
        def _db():
            with DatabaseConnector(str(path), read_only=True) as inner:
                yield FailingDB(inner, needle)
        app.dependency_overrides[get_db] = _db
        return client

    yield client, fail
    app.dependency_overrides.pop(get_db, None)


def assert_error(res, status=None):
    assert res.status_code >= 500 if status is None else res.status_code == status, res.text[:300]
    assert set(res.json()) == {"error"} and res.json()["error"]["code"].startswith("ERR_")
    assert "secret" not in res.text


@pytest.mark.parametrize("path,params,needle", [
    ("/audit/summary", {}, "sync_audit_logs"),
    ("/balance-sheet/summary", {}, "balance_sheet_monthly"),
    ("/balance-sheet/history", {}, "balance_sheet_monthly"),
    ("/balance-sheet/dates", {}, "balance_sheet_monthly"),
    ("/income-expense/summary", {}, "income_expense_monthly"),
    ("/income-expense/history", {}, "income_expense_monthly"),
    ("/income-expense/dates", {}, "income_expense_monthly"),
    ("/market/sentiment", {}, "market_sentiment_cache"),
    ("/valuation/macro", {}, "market_sentiment_cache"),
    ("/performance/sync-log", {}, "sync_metrics_log"),
    ("/performance/history", {}, "balance_sheet_monthly"),
    ("/performance/history", {}, "latest_per_asset"),
    ("/performance/attribution", {}, "latest_per_asset"),
    ("/performance/attribution", {}, "risk_profile_allocations"),
    ("/compass/summary", {}, "risk_profile_allocations"),
    ("/compass/allocation", {}, "risk_profile_allocations"),
    ("/compass/allocation", {}, "latest_per_asset"),
    ("/ratio-management/status", {}, "portfolio_denominator_settings"),
    ("/ratio-management/status", {}, "ratio_groups"),
    ("/ratio-management/status", {}, "latest_per_asset"),
    ("/ratio-management/status", {}, "FROM asset_registry"),
    ("/ratio-management/status", {}, "FROM taxonomy_classes"),
    ("/ratio-management/settings", {}, "portfolio_denominator_settings"),
    ("/ratio-management/settings", {}, "ratio_groups"),
    ("/ratio-management/settings", {}, "latest_per_asset"),
    ("/ratio-management/settings", {}, "FROM taxonomy_classes"),
    # the scope lookup: a swallowed failure put every asset in a "rebalanceable" figure
    ("/performance/history", FILTERED, SCOPE_SQL),
    ("/dashboard/kpi", FILTERED, SCOPE_SQL),
    ("/performance/summary", FILTERED, SCOPE_SQL),
    ("/performance/gains", FILTERED, SCOPE_SQL),
    ("/performance/attribution", FILTERED, SCOPE_SQL),
    ("/wealthos/assets", FILTERED, SCOPE_SQL),
    ("/risk/metrics", FILTERED, SCOPE_SQL),
    ("/risk/correlation", FILTERED, SCOPE_SQL),
    ("/compass/summary", FILTERED, SCOPE_SQL),
    ("/compass/allocation", FILTERED, SCOPE_SQL),
    ("/ratio-management/status", {}, SCOPE_SQL),
    ("/ratio-management/settings", {}, SCOPE_SQL),
    ("/watchers/obligations", {}, "FROM obligations"),
    ("/watchers/earmarks", {}, "FROM cash_earmarks"),
    ("/watchers/earmarks", {}, "portfolio_denominator_settings"),
    ("/watchers/earmarks", {}, SCOPE_SQL),
    ("/watchers/theses", {}, "FROM asset_theses"),
    ("/watchers/exemptions", {}, "FROM deviation_exemptions"),
    ("/watchers/valuation-reviews", {}, "FROM valuation_reviews"),
])
def test_one_failed_query_is_an_error(env, path, params, needle):
    client, fail = env
    assert client.get(path, params=params).status_code == 200
    assert_error(fail(needle).get(path, params=params))


def test_alerts_name_the_check_that_could_not_run(env):
    client, fail = env
    assert client.get("/decisions/alerts").json()["failed_checks"] == []
    body = fail("strategy_memos").get("/decisions/alerts").json()
    assert body["failed_checks"] == ["strategy"]
    assert "drift" in fail("latest_per_asset").get("/decisions/alerts").json()["failed_checks"]


def test_monthly_check_names_the_section_that_could_not_run(env):
    client, fail = env
    baseline = client.get("/monthly-check")
    assert baseline.status_code == 200
    assert baseline.json()["failed_sections"] == []

    partial_resp = fail("FROM obligations").get("/monthly-check")
    assert partial_resp.status_code == 200
    body = partial_resp.json()
    assert body["watchers"] is None
    assert body["ratio_management"] is not None
    assert body["valuation"] is not None
    assert body["checklist_summary"]["partial"] is True
    assert body["checklist_summary"]["overall_status"] == "partial_error"
    assert body["failed_sections"] == [{"section": "watchers", "error_type": "RuntimeError"}]
    assert "secret" not in partial_resp.text


def test_portfolio_audit_without_integrity_checks_is_unknown(env):
    client, _ = env
    assert client.get("/operations/portfolio-audit").json()["integrity"]["total"] > 0
    with patch("src.api.routes.operations.run_integrity_checks", side_effect=RuntimeError("x")):
        body = client.get("/operations/portfolio-audit").json()
    assert body["integrity"] is None and body["open_anomalies"] is None
    assert {h["status"] for h in body["global_health"]} == {"unknown"}


def test_import_preview(env):
    with patch("src.validation.run_reader_validation.run_full_validation", side_effect=RuntimeError("/secret")):
        assert_error(env[0].get("/management/import/preview"))


@pytest.mark.parametrize("path", ["/settings/sources/events", "/settings/sources/events/schwab",
                                  "/settings/sources/upload-history", "/settings/sources/upload-history/schwab"])
def test_source_history(env, path):
    with patch("src.api.routes.settings._read_upload_history", side_effect=RuntimeError("/secret")):
        assert_error(env[0].get(path), 500)
    with patch("src.api.routes.settings._read_upload_history",
               side_effect=RuntimeError("IO Error: conflicting lock is held")):
        busy = env[0].get(path)
    assert_error(busy, 503)
    assert busy.headers["Retry-After"] == "1"
