"""BACKLOG A10: one DB-path resolver for the settings routes; the CLI integrity check is read-only."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import yaml

from src.database.connector import DatabaseConnector, resolve_db_path
from src.database.schema import bootstrap_database
from src.services import settings_manager

ROOT = Path(__file__).parents[2]


def test_settings_db_path_is_the_one_resolver(monkeypatch, tmp_path):
    monkeypatch.delenv("UIS_DB_PATH", raising=False)
    assert settings_manager.settings_db_path() == resolve_db_path()
    monkeypatch.setattr(settings_manager, "SETTINGS_PATH", tmp_path / "config" / "settings.yaml")
    assert settings_manager.settings_db_path() == str(tmp_path / "data" / "unified.duckdb")   # tests stay on temp
    monkeypatch.setenv("UIS_DB_PATH", str(tmp_path / "env.duckdb"))
    assert settings_manager.settings_db_path() == str(tmp_path / "env.duckdb")


def test_the_cli_integrity_check_leaves_the_database_as_it_was(tmp_path):
    db_file = tmp_path / "check.duckdb"
    conn = DatabaseConnector(str(db_file))
    bootstrap_database(conn)
    audit_rows = conn.execute("SELECT COUNT(*) FROM sync_audit_logs").fetchone()[0]
    conn.close()
    # The tracked example (config/settings.yaml is gitignored and absent on CI).
    config = yaml.safe_load((ROOT / "config" / "settings.example.yaml").read_text()) or {}
    config.setdefault("database", {})["path"] = str(db_file)
    config_file = tmp_path / "settings.yaml"
    config_file.write_text(yaml.safe_dump(config, allow_unicode=True))
    before = (db_file.stat().st_size, db_file.stat().st_mtime_ns)

    env = {k: v for k, v in os.environ.items() if k != "UIS_DB_PATH"}
    run = subprocess.run([sys.executable, "main.py", "--config", str(config_file), "--check-integrity", "--json"],
                         cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    assert '"count"' in run.stdout, run.stderr[-2000:]
    assert (db_file.stat().st_size, db_file.stat().st_mtime_ns) == before
    conn = DatabaseConnector(str(db_file), read_only=True)
    assert conn.execute("SELECT COUNT(*) FROM sync_audit_logs").fetchone()[0] == audit_rows
    conn.close()
