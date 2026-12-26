"""Line-delimited JSON-RPC 2.0 stdio transport for Huinsight MCP server.

All logs go strictly to sys.stderr; sys.stdout carries ONLY JSON-RPC response lines.
Opens short-lived read-only / writable DuckDB connections per call so it coexists cleanly
with a running API server. Refuses to auto-create a non-existent DB file (Rule 6).
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional, TextIO

from src.database.connector import (
    connect_readonly_with_retry,
    connect_writable_with_retry,
    resolve_db_path,
)
from src.mcp import load_mcp_config
from src.mcp._serialize import safe_json_dumps
from src.mcp.protocol import dispatch_jsonrpc, jsonrpc_error

MAX_STDIO_LINE_BYTES = 262_144

logger = logging.getLogger(__name__)


def configure_stderr_logging() -> None:
    """Ensure every root logging handler writes strictly to sys.stderr (never sys.stdout)."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root.addHandler(handler)
    root.setLevel(logging.WARNING)


def verify_db_exists(db_path: str) -> str:
    """Resolve db_path and refuse to proceed if the DuckDB file does not exist (Rule 6)."""
    resolved = resolve_db_path(db_path)
    if resolved == ":memory:":
        raise FileNotFoundError("stdio MCP server requires a file-backed DuckDB database")
    if not Path(resolved).is_file():
        raise FileNotFoundError(f"Database file does not exist: {resolved}")
    return resolved


def run_stdio_server(
    db_path: str,
    *,
    read_only: bool = False,
    stdin: Optional[TextIO] = None,
    stdout: Optional[TextIO] = None,
    settings: Optional[Dict[str, Any]] = None,
) -> int:
    """Serve line-delimited JSON-RPC 2.0 MCP requests until EOF on stdin."""
    configure_stderr_logging()
    resolved_db = verify_db_exists(db_path)
    cfg = settings if settings is not None else load_mcp_config()
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    if hasattr(in_stream, "reconfigure"):
        in_stream.reconfigure(errors="surrogateescape")
    allow_proposals = not read_only

    def _read_runner(fn: Callable[[Any], Any]) -> Any:
        with connect_readonly_with_retry(resolved_db) as ro:
            return fn(ro)

    def _write_runner(fn: Callable[[Any], Any]) -> Any:
        with connect_writable_with_retry(resolved_db) as rw:
            return fn(rw)

    def _emit(obj: Any) -> None:
        out_stream.write(safe_json_dumps(obj) + "\n")
        out_stream.flush()

    while True:
        raw_line = in_stream.readline(MAX_STDIO_LINE_BYTES + 2)
        if raw_line == "":
            break
        try:
            raw_bytes = raw_line.encode("utf-8")
        except UnicodeEncodeError:
            _emit(jsonrpc_error(None, -32700, "Parse error"))
            continue
        if len(raw_bytes) > MAX_STDIO_LINE_BYTES:
            if not raw_line.endswith("\n"):
                while True:
                    chunk = in_stream.readline(MAX_STDIO_LINE_BYTES)
                    if not chunk or chunk.endswith("\n"):
                        break
            _emit(jsonrpc_error(None, -32600, "Invalid Request"))
            continue
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            payload = json.loads(stripped)
            # Reject lone surrogates (e.g. \ud800) up front as Parse error so response encoding never fails.
            safe_json_dumps(payload).encode("utf-8")
        except (ValueError, RecursionError, UnicodeError):
            _emit(jsonrpc_error(None, -32700, "Parse error"))
            continue
        response = dispatch_jsonrpc(
            payload,
            read_runner=_read_runner,
            write_runner=_write_runner if allow_proposals else None,
            allow_proposals=allow_proposals,
            settings=cfg,
        )
        if response is not None:
            _emit(response)

    return 0
