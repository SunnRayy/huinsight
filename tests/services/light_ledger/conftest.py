"""One migrated database per worker, copied for each test. Temp paths only."""
from __future__ import annotations

import shutil

import pytest

from src.database.connector import DatabaseConnector
from tests.services.light_ledger import _fixture as fixture


@pytest.fixture(scope="session")
def _template(tmp_path_factory):
    return fixture.build_db(tmp_path_factory.mktemp("light_ledger"))


@pytest.fixture
def db_path(_template, tmp_path):
    target = tmp_path / "ledger.duckdb"
    shutil.copy(_template, target)
    return target


@pytest.fixture
def db(db_path):
    with DatabaseConnector(str(db_path)) as conn:
        yield conn


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    """The owner's day is 2026-06-15 in every module that asks for it."""
    for module in ("inputs", "manual_flows_view", "projection", "cutover", "archive_export"):
        monkeypatch.setattr(f"src.services.light_ledger.{module}.app_today", lambda: fixture.TODAY)
