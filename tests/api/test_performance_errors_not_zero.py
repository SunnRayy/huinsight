"""A failing /performance/summary, /gains or /by-class answers an error, never a zeroed payload (B21)."""
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.routes.performance import router


@pytest.mark.parametrize("path", ["/performance/summary", "/performance/gains", "/performance/by-class"])
def test_a_failure_is_an_error_not_zeros(path):
    broken = Mock()
    broken.execute.side_effect = RuntimeError("synthetic failure")
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: broken
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(path)
    assert response.status_code >= 500, response.text
    body = response.json()
    assert "error" in body and "net_worth" not in body and "total_market_value" not in body
