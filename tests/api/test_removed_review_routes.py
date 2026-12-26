"""Routes removed with Review Center, Decision Hub and Strategy Alignment answer 404.

Program RVW WS-8 (2026-11-16). A stale client (an old browser tab, a script) calling
one of these must get a plain 404, bare and under /api, not a 200 from a leftover
handler. Replacements: GET /advisor/decisions, GET /advisor/reviews/scoreboard,
GET /advisor/strategy/alignment (docs/api-specs/ai-advisors.md, "Removed 2026-11-16").
The routes that stay (Dashboard, Brief, Strategy page memos) still answer.
"""
import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector
from src.database.schema import bootstrap_database

REMOVED = [
    ("GET", "/verification/latest"),
    ("GET", "/verification/history"),
    ("GET", "/verification/trends"),
    ("POST", "/verification/run"),
    ("GET", "/decisions/stats"),
    ("GET", "/decisions/scorecard"),
    ("GET", "/decisions/funnel"),
    ("GET", "/decisions/leaderboard"),
    ("GET", "/decisions/quarterly-outcome-report?year=2026&quarter=1"),
    ("GET", "/strategy/alignment"),
    ("POST", "/strategy/review"),
    ("GET", "/strategy/targets"),
]

KEPT = ["/decisions/alerts", "/decisions/timeline", "/decisions/intelligence", "/strategy/memos"]


@pytest.fixture
def client(tmp_path):
    db = DatabaseConnector(str(tmp_path / "removed_routes.duckdb"))
    bootstrap_database(db)
    app.dependency_overrides[get_db] = lambda: db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)
        db.close()


def _registered_paths() -> set[str]:
    return {getattr(r, "path", "") for r in app.routes}


@pytest.mark.parametrize("prefix", ["", "/api"])
@pytest.mark.parametrize("method,path", REMOVED)
def test_removed_route_is_404(client, prefix, method, path):
    r = client.request(method, prefix + path)
    assert r.status_code == 404, (method, prefix + path, r.status_code)


@pytest.mark.parametrize("method,path", REMOVED)
def test_removed_route_is_not_registered(method, path):
    bare = path.split("?")[0]
    assert bare not in _registered_paths()
    assert "/api" + bare not in _registered_paths()


@pytest.mark.parametrize("path", KEPT)
def test_kept_routes_still_answer_under_api(client, path):
    assert client.get("/api" + path).status_code == 200
