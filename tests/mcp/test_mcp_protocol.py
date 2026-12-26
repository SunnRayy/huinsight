"""MCP 2025-03-26 JSON-RPC protocol, error contract, and cwd-independent stdio tests."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.database.connector import connect_readonly_with_retry, connect_writable_with_retry
from src.mcp import PROTOCOL_VERSION, SERVER_NAME, server_version
from src.mcp.protocol import dispatch_jsonrpc
from src.mcp.stdio import run_stdio_server
from tests.mcp._fixture import build_mcp_db

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def mcp_db(tmp_path_factory):
    return build_mcp_db(tmp_path_factory.mktemp("mcp_proto"))


def _dispatch(db_path: Path, payload, *, allow_proposals: bool = True):
    def _read(fn):
        with connect_readonly_with_retry(str(db_path)) as ro:
            return fn(ro)

    def _write(fn):
        with connect_writable_with_retry(str(db_path)) as rw:
            return fn(rw)

    return dispatch_jsonrpc(
        payload,
        read_runner=_read,
        write_runner=_write if allow_proposals else None,
        allow_proposals=allow_proposals,
    )


def test_initialize_version_negotiation_and_metadata(mcp_db):
    r1 = _dispatch(mcp_db, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}})
    assert r1["result"]["protocolVersion"] == "2025-03-26"
    assert r1["result"]["serverInfo"] == {"name": SERVER_NAME, "version": server_version()}
    assert r1["result"]["capabilities"]["tools"]["listChanged"] is False
    assert r1["result"]["capabilities"]["resources"]["subscribe"] is False

    r2 = _dispatch(mcp_db, {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}})
    assert r2["result"]["protocolVersion"] == "2024-11-05"

    r3 = _dispatch(mcp_db, {"jsonrpc": "2.0", "id": 3, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})
    assert r3["result"]["protocolVersion"] == PROTOCOL_VERSION


def test_notifications_ping_and_stateless_tools_list(mcp_db):
    assert _dispatch(mcp_db, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert _dispatch(mcp_db, {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}}) is None
    assert _dispatch(mcp_db, {"jsonrpc": "2.0", "id": "p1", "method": "ping"}) == {"jsonrpc": "2.0", "id": "p1", "result": {}}

    ro_tools = _dispatch(mcp_db, {"jsonrpc": "2.0", "id": 10, "method": "tools/list"}, allow_proposals=False)["result"]["tools"]
    rw_tools = _dispatch(mcp_db, {"jsonrpc": "2.0", "id": 11, "method": "tools/list"}, allow_proposals=True)["result"]["tools"]
    assert len(ro_tools) == 9
    assert "propose_strategy_changes" not in {t["name"] for t in ro_tools}
    assert len(rw_tools) == 10
    assert "propose_strategy_changes" in {t["name"] for t in rw_tools}

    res = _dispatch(mcp_db, {"jsonrpc": "2.0", "id": 12, "method": "resources/list"})["result"]["resources"]
    assert len(res) == 6


def test_jsonrpc_error_codes_and_batch_limits(mcp_db):
    assert _dispatch(mcp_db, "not-an-object")["error"]["code"] == -32600
    assert _dispatch(mcp_db, {"jsonrpc": "2.0", "id": True, "method": "ping"})["error"]["code"] == -32600
    assert _dispatch(mcp_db, {"jsonrpc": "1.0", "id": 1, "method": "ping"})["error"]["code"] == -32600
    assert _dispatch(mcp_db, {"jsonrpc": "2.0", "id": 2, "method": "nope/method"})["error"]["code"] == -32601
    assert _dispatch(mcp_db, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "no_such_tool"}})["error"]["code"] == -32602
    assert _dispatch(mcp_db, {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_portfolio_overview", "arguments": "bad"}})["error"]["code"] == -32602
    assert _dispatch(
        mcp_db,
        {"jsonrpc": "2.0", "id": 41, "method": "tools/call", "params": {"name": "get_ratio_management_status", "arguments": {"unexpected_key": 1}}},
    )["error"]["code"] == -32602
    assert _dispatch(mcp_db, {"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": "huinsight://missing"}})["error"]["code"] == -32002
    assert _dispatch(
        mcp_db,
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "propose_strategy_changes", "arguments": {}}},
        allow_proposals=False,
    )["error"]["code"] == -32003

    assert _dispatch(mcp_db, [])["error"]["code"] == -32600
    too_big = [{"jsonrpc": "2.0", "id": i, "method": "ping"} for i in range(21)]
    assert _dispatch(mcp_db, too_big)["error"]["code"] == -32600

    assert len(_dispatch(mcp_db, too_big[:20])) == 20

    # At most 5 of them may be tools/call: the whole batch is refused before any tool runs.
    call = {"jsonrpc": "2.0", "method": "tools/call", "params": {"name": "no_such_tool"}}
    calls = [{**call, "id": i} for i in range(6)]
    refused = _dispatch(mcp_db, calls)["error"]
    assert refused["code"] == -32600 and refused["data"]["code"] == "ERR_MCP_BATCH_TOOL_CALL_LIMIT"
    assert "5" in refused["message"]
    within = _dispatch(mcp_db, calls[:5] + too_big[:10])
    assert [r.get("error", {}).get("code") for r in within] == [-32602] * 5 + [None] * 10

    # Valid batch with a notification omitted from response array
    batch = [
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
    ]
    out = _dispatch(mcp_db, batch)
    assert out == [{"jsonrpc": "2.0", "id": 1, "result": {}}]


def test_internal_error_maps_to_safe_32603_without_leaking_paths():
    def _boom(_fn):
        raise RuntimeError("/secret/internal/path/db.duckdb boom")

    resp = dispatch_jsonrpc(
        {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "get_data_freshness", "arguments": {}}},
        read_runner=_boom,
    )
    assert resp["error"]["code"] == -32603
    assert resp["error"]["message"] == "Internal error (RuntimeError)"
    assert "/secret/" not in resp["error"]["message"]

    def _path_value_error(_fn):
        raise ValueError("/secret/internal/path/db.duckdb")

    val_resp = dispatch_jsonrpc(
        {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "get_data_freshness", "arguments": {}}},
        read_runner=_path_value_error,
    )
    assert val_resp["result"]["isError"] is True
    err_body = json.loads(val_resp["result"]["content"][0]["text"])["error"]
    assert err_body["code"] == "ERR_INVALID_TOOL_ARGUMENT"
    assert "/secret/" not in err_body["message"]


def test_stdio_parse_error_and_missing_db_fail_closed(mcp_db, tmp_path):
    missing = tmp_path / "does_not_exist.duckdb"
    with pytest.raises(FileNotFoundError):
        run_stdio_server(str(missing), read_only=True, stdin=io.StringIO(""), stdout=io.StringIO())
    assert not missing.exists()

    stdin = io.StringIO(
        "{not json\n"
        + ("[" * 2000 + "]" * 2000) + "\n"
        + '{"jsonrpc":"2.0","id":2,"method":"\\ud800"}\n'
        + json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n"
    )
    stdout = io.StringIO()
    assert run_stdio_server(str(mcp_db), read_only=True, stdin=stdin, stdout=stdout) == 0
    lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert [ln["error"]["code"] for ln in lines[:3]] == [-32700, -32700, -32700]
    assert lines[3] == {"jsonrpc": "2.0", "id": 1, "result": {}}


def test_stdio_subprocess_works_from_arbitrary_cwd_with_pythonpath(mcp_db, tmp_path):
    """Subprocess launched with cwd=tmp_path + PYTHONPATH=REPO_ROOT resolves VERSION and config via project_root()."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)
    env.pop("UIS_PROJECT_ROOT", None)
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_data_freshness", "arguments": {}}},
    ]
    proc = subprocess.run(
        [sys.executable, "-m", "src.mcp", "--db", str(mcp_db), "--read-only"],
        input="\n".join(json.dumps(r) for r in requests) + "\n",
        text=True,
        capture_output=True,
        cwd=str(tmp_path),
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    out_lines = [line for line in proc.stdout.splitlines() if line.strip()]
    assert len(out_lines) == 2
    init_resp, fresh_resp = (json.loads(line) for line in out_lines)
    assert init_resp["result"]["serverInfo"]["version"] == (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert fresh_resp["result"]["isError"] is False
    fresh_data = json.loads(fresh_resp["result"]["content"][0]["text"])
    assert "sources" in fresh_data and "price_freshness" in fresh_data


def test_stdio_subprocess_handles_truncated_utf8_cleanly_without_hanging(mcp_db, tmp_path):
    """Real subprocess receiving invalid/truncated UTF-8 returns -32700, serves subsequent lines, and exits at EOF."""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT)
    env.pop("UIS_PROJECT_ROOT", None)
    raw_input = (
        b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
        b"\xe4\xb8\n"
        b'{"jsonrpc":"2.0","id":2,"method":"ping"}\n'
        b"\xe4\xb8"
    )
    proc = subprocess.run(
        [sys.executable, "-m", "src.mcp", "--db", str(mcp_db), "--read-only"],
        input=raw_input,
        capture_output=True,
        cwd=str(tmp_path),
        env=env,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
    lines = [json.loads(line) for line in proc.stdout.decode("utf-8").splitlines() if line.strip()]
    assert lines[0] == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert lines[1]["error"]["code"] == -32700
    assert lines[2] == {"jsonrpc": "2.0", "id": 2, "result": {}}
    assert lines[3]["error"]["code"] == -32700
