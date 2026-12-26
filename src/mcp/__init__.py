"""Pure-Python Model Context Protocol (MCP 2025-03-26) server for Huinsight."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from src.config import load_config
from src.database.connector import project_root

PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
SERVER_NAME = "huinsight-mcp"

_PACKAGE_ROOT = Path(__file__).resolve().parents[2]


def _resolve_repo_file(*parts: str) -> Path:
    """Resolve a repo asset via project_root(), falling back to the package root when
    UIS_PROJECT_ROOT points to a DB-only isolation directory without config/ or VERSION."""
    candidate = project_root().joinpath(*parts)
    if candidate.exists() or candidate.with_suffix(f".example{candidate.suffix}").exists():
        return candidate
    return _PACKAGE_ROOT.joinpath(*parts)


def server_version() -> str:
    """Read the canonical VERSION file relative to project_root() (cwd-independent)."""
    version_file = _resolve_repo_file("VERSION")
    try:
        text = version_file.read_text(encoding="utf-8").strip()
        return text or "dev"
    except OSError:
        return "dev"


def load_mcp_config() -> Dict[str, Any]:
    """Load config/settings.yaml relative to project_root() without importing settings_manager."""
    return load_config(str(_resolve_repo_file("config", "settings.yaml")))


__all__ = [
    "PROTOCOL_VERSION",
    "SERVER_NAME",
    "SUPPORTED_PROTOCOL_VERSIONS",
    "load_mcp_config",
    "server_version",
]
