"""CLI entry point: python -m src.mcp [--db PATH] [--read-only]."""
from __future__ import annotations

import argparse
import os
import sys
from typing import Optional, Sequence

from src.database.connector import DEFAULT_DB_PATH
from src.mcp.stdio import configure_stderr_logging, run_stdio_server


def _env_read_only() -> bool:
    return (os.getenv("UIS_MCP_READ_ONLY") or "").strip().lower() in ("1", "true", "yes")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.mcp",
        description="Huinsight Model Context Protocol (MCP 2025-03-26) stdio server.",
    )
    parser.add_argument(
        "--db",
        default=DEFAULT_DB_PATH,
        help="Path to an existing Huinsight DuckDB database file (defaults to UIS_DB_PATH or data/unified.duckdb).",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        default=False,
        help="Disable draft strategy proposals (or set UIS_MCP_READ_ONLY=1).",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    configure_stderr_logging()
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    read_only = bool(args.read_only or _env_read_only())
    try:
        return run_stdio_server(args.db, read_only=read_only)
    except FileNotFoundError as exc:
        sys.stderr.write(f"huinsight-mcp error: {exc}\n")
        sys.stderr.flush()
        return 2
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
