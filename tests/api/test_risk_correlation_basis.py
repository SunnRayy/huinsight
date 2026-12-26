"""``/risk/correlation`` says which currency its returns are measured in (returns-in-usd.md A4.3, I7.6).

The matrix is computed on the CNY-valued history in every view, so a USD request gets the same body and the page
can label it "in CNY terms".
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.api import _money_fixture as fx


@pytest.fixture(scope="module")
def money_db(tmp_path_factory):
    return fx.build_db(tmp_path_factory.mktemp("risk_corr"))


@pytest.fixture
def client(money_db, monkeypatch):
    from src.api.dependencies import get_db
    from src.api.main import app
    from src.database.connector import DatabaseConnector

    fx.isolate(monkeypatch, money_db)

    def temp_db():  # the temp fixture DB, never the default path (verify.sh [a])
        db = DatabaseConnector(str(money_db))
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = temp_db
    yield TestClient(app)
    app.dependency_overrides.pop(get_db, None)


@pytest.mark.parametrize("params", [{}, {"currency": "usd"}, {"level": "sub"}])
def test_correlation_carries_return_basis_cny(client, params):
    resp = client.get("/risk/correlation", params=params)
    assert resp.status_code == 200
    assert resp.json()["return_basis"] == "CNY"
