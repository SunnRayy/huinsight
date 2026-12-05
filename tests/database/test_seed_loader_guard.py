"""seed_demo_content must never seed the canonical DB or a DB holding owner data (RC8).

All databases here are temp files; the canonical path constant is monkeypatched
so the real data/unified.duckdb is never opened.
"""
from __future__ import annotations

import logging

import pytest

from src.database import seed_loader
from src.database.connector import DatabaseConnector
from src.database.schema import bootstrap_database
from src.database.seed_loader import (
    SEED_REFUSED_CANONICAL_DB,
    SEED_REFUSED_OWNER_DATA,
    SEED_SEEDED,
    SEED_SKIPPED_NO_PROFILE,
    seed_demo_content,
)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.delenv("UIS_SEED_PROFILE", raising=False)
    c = DatabaseConnector(str(tmp_path / "t.duckdb"))
    bootstrap_database(c)  # schema only: profile unset, so nothing seeded
    yield c
    c.close()


def _count(c, table):
    return c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _seed_row_counts(c):
    return tuple(_count(c, t) for t in (
        "unforced_errors", "memo_registry", "memo_asset_map", "valuation_reference", "data_fixes"))


def _insert_holding(c):
    cols = [r[0] for r in c.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name='holdings' "
        "AND is_nullable='NO' AND column_default IS NULL").fetchall()]
    assert cols, "expected NOT NULL columns to fill"
    # Fill every required column with a type-appropriate dummy.
    types = dict(c.execute(
        "SELECT column_name, data_type FROM information_schema.columns WHERE table_name='holdings'").fetchall())
    vals = []
    for col in cols:
        t = types[col].upper()
        if "DATE" in t or "TIMESTAMP" in t:
            vals.append("2026-01-01")
        elif any(k in t for k in ("INT", "DECIMAL", "DOUBLE", "FLOAT")):
            vals.append(1)
        elif "BOOL" in t:
            vals.append(False)
        else:
            vals.append("x")
    c.execute(f"INSERT INTO holdings ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(vals))


def test_empty_db_with_profile_seeds(conn, monkeypatch):
    monkeypatch.setenv("UIS_SEED_PROFILE", "example")
    assert seed_demo_content(conn) == SEED_SEEDED
    assert all(n > 0 for n in _seed_row_counts(conn))
    # idempotent
    before = _seed_row_counts(conn)
    assert seed_demo_content(conn) == SEED_SEEDED
    assert _seed_row_counts(conn) == before


def test_db_with_owner_data_is_refused_and_warns(conn, monkeypatch, caplog):
    _insert_holding(conn)
    monkeypatch.setenv("UIS_SEED_PROFILE", "example")
    with caplog.at_level(logging.WARNING, logger="src.database.seed_loader"):
        assert seed_demo_content(conn) == SEED_REFUSED_OWNER_DATA
    assert _seed_row_counts(conn) == (0, 0, 0, 0, 0)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "example" in warnings[0].getMessage() and "owner data" in warnings[0].getMessage()


def test_canonical_path_refused_even_when_empty(conn, monkeypatch, caplog):
    monkeypatch.setenv("UIS_SEED_PROFILE", "example")
    monkeypatch.setattr(seed_loader, "_canonical_db_paths", lambda: {__import__("os").path.realpath(conn.db_path)})
    with caplog.at_level(logging.WARNING, logger="src.database.seed_loader"):
        assert seed_demo_content(conn) == SEED_REFUSED_CANONICAL_DB
    assert _seed_row_counts(conn) == (0, 0, 0, 0, 0)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "canonical" in warnings[0].getMessage()


def test_canonical_paths_include_repo_file_even_if_db_path_overridden(monkeypatch, tmp_path):
    monkeypatch.setenv("UIS_DB_PATH", str(tmp_path / "other.duckdb"))
    monkeypatch.delenv("UIS_PROJECT_ROOT", raising=False)
    paths = seed_loader._canonical_db_paths()
    assert any(p.endswith("data/unified.duckdb") and str(tmp_path) not in p for p in paths)


def test_bootstrap_with_profile_does_not_seed_owner_db(tmp_path, monkeypatch):
    """Bootstrap path (what a pytest-driven app lifespan runs) leaves a populated DB alone."""
    monkeypatch.delenv("UIS_SEED_PROFILE", raising=False)
    c = DatabaseConnector(str(tmp_path / "o.duckdb"))
    bootstrap_database(c)
    _insert_holding(c)
    monkeypatch.setenv("UIS_SEED_PROFILE", "example")
    bootstrap_database(c)
    assert _seed_row_counts(c) == (0, 0, 0, 0, 0)
    c.close()


def test_unset_env_does_nothing(conn, monkeypatch):
    monkeypatch.delenv("UIS_SEED_PROFILE", raising=False)
    assert seed_demo_content(conn) == SEED_SKIPPED_NO_PROFILE
    assert _seed_row_counts(conn) == (0, 0, 0, 0, 0)
