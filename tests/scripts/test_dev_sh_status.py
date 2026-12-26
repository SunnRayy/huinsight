"""Unit tests for dev.sh status and dev.sh status --json port-listener detection."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DEV_SH = REPO_ROOT / "dev.sh"
BASH = shutil.which("bash") or "/bin/bash"
TEST_BACKEND_PORT = "18008"
TEST_FRONTEND_PORT = "15003"


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _find_dead_pid() -> int:
    for candidate in range(999999, 999000, -1):
        try:
            os.kill(candidate, 0)
        except ProcessLookupError:
            return candidate
        except PermissionError:
            continue
    raise RuntimeError("Could not find an unused PID for stale pid-file test")


def _make_mock_env(
    tmp_path: Path,
    listeners: dict[str, list[int]] | None = None,
    commands: dict[int, str] | None = None,
) -> tuple[dict[str, str], Path]:
    """Build an isolated env with mocked lsof/ps and a temporary UIS_DIR."""
    mock_bin = tmp_path / "mock_bin"
    mock_bin.mkdir(exist_ok=True)
    uis_dir = tmp_path / ".uis"
    uis_dir.mkdir(exist_ok=True)

    listeners = listeners or {}
    commands = commands or {}

    lsof_cases = []
    for port, pids in listeners.items():
        pid_lines = "\\n".join(str(p) for p in pids)
        lsof_cases.append(f'    {port}) printf "{pid_lines}\\n"; exit 0 ;;')
    lsof_script = (
        "#!/usr/bin/env bash\n"
        'port=""\n'
        'for arg in "$@"; do\n'
        '  case "$arg" in\n'
        '    -iTCP:*) port="${arg#-iTCP:}" ;;\n'
        "  esac\n"
        "done\n"
        'case "$port" in\n'
        + "\n".join(lsof_cases)
        + "\n    *) exit 1 ;;\n"
        "esac\n"
    )
    _write_executable(mock_bin / "lsof", lsof_script)

    ps_cases = [
        f'    {pid}) echo "{cmd}"; exit 0 ;;' for pid, cmd in commands.items()
    ]
    ps_script = (
        "#!/usr/bin/env bash\n"
        'pid=""\n'
        'while [[ $# -gt 0 ]]; do\n'
        '  if [[ "$1" == "-p" ]]; then pid="${2:-}"; shift 2; else shift; fi\n'
        "done\n"
        'case "$pid" in\n'
        + "\n".join(ps_cases)
        + "\n    *) exit 1 ;;\n"
        "esac\n"
    )
    _write_executable(mock_bin / "ps", ps_script)

    env = os.environ.copy()
    env["PATH"] = f"{mock_bin}:{env.get('PATH', '')}"
    env["UIS_DIR"] = str(uis_dir)
    env["BACKEND_PORT"] = TEST_BACKEND_PORT
    env["FRONTEND_PORT"] = TEST_FRONTEND_PORT
    return env, uis_dir


def _run_dev_sh(
    args: list[str], env: dict[str, str], script: Path = DEV_SH, check: bool = True
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [BASH, str(script), *args],
        env=env,
        capture_output=True,
        text=True,
        check=check,
    )


def test_status_neither_pid_file_nor_listener(tmp_path: Path) -> None:
    env, uis_dir = _make_mock_env(tmp_path)

    text_res = _run_dev_sh(["status"], env)
    assert "backend" in text_res.stdout
    assert "frontend" in text_res.stdout
    assert text_res.stdout.count("not running") == 2

    json_res = _run_dev_sh(["status", "--json"], env)
    data = json.loads(json_res.stdout)
    assert data["services"] == {
        "backend_running": False,
        "backend_managed": False,
        "backend_pid": None,
        "frontend_running": False,
        "frontend_managed": False,
        "frontend_pid": None,
    }
    assert json.loads((uis_dir / "status.json").read_text(encoding="utf-8")) == data


def test_status_unmanaged_port_listener_without_pid_file(tmp_path: Path) -> None:
    env, _ = _make_mock_env(
        tmp_path,
        listeners={TEST_BACKEND_PORT: [42424, 42425]},
        commands={42424: "uvicorn"},
    )

    text_res = _run_dev_sh(["status"], env)
    assert "backend" in text_res.stdout
    assert "42424" in text_res.stdout
    assert TEST_BACKEND_PORT in text_res.stdout
    assert "unmanaged" in text_res.stdout
    assert "uvicorn" in text_res.stdout
    assert "frontend" in text_res.stdout
    assert text_res.stdout.count("not running") == 1

    json_res = _run_dev_sh(["status", "--json"], env)
    data = json.loads(json_res.stdout)
    assert data["services"] == {
        "backend_running": True,
        "backend_managed": False,
        "backend_pid": 42424,
        "frontend_running": False,
        "frontend_managed": False,
        "frontend_pid": None,
    }


def test_status_live_managed_pid_file(tmp_path: Path) -> None:
    env, uis_dir = _make_mock_env(tmp_path)
    live_pid = os.getpid()
    (uis_dir / "backend.pid").write_text(f"{live_pid}\n", encoding="utf-8")
    (uis_dir / "backend.log").write_text("Uvicorn running on http://127.0.0.1\n", encoding="utf-8")

    text_res = _run_dev_sh(["status"], env)
    assert f"PID {live_pid}" in text_res.stdout
    assert f"port {TEST_BACKEND_PORT}" in text_res.stdout
    assert "Uvicorn running on http://127.0.0.1" in text_res.stdout
    assert "unmanaged" not in text_res.stdout

    json_res = _run_dev_sh(["status", "--json"], env)
    data = json.loads(json_res.stdout)
    assert data["services"] == {
        "backend_running": True,
        "backend_managed": True,
        "backend_pid": live_pid,
        "frontend_running": False,
        "frontend_managed": False,
        "frontend_pid": None,
    }


def test_status_stale_pid_file_with_unmanaged_listener(tmp_path: Path) -> None:
    env, uis_dir = _make_mock_env(
        tmp_path,
        listeners={TEST_BACKEND_PORT: [51515]},
        commands={51515: "python3"},
    )
    dead_pid = _find_dead_pid()
    (uis_dir / "backend.pid").write_text(f"{dead_pid}\n", encoding="utf-8")

    text_res = _run_dev_sh(["status"], env)
    assert "51515" in text_res.stdout
    assert TEST_BACKEND_PORT in text_res.stdout
    assert "unmanaged" in text_res.stdout
    assert "python3" in text_res.stdout
    # Only frontend should report "not running"
    assert text_res.stdout.count("not running") == 1

    json_res = _run_dev_sh(["status", "--json"], env)
    data = json.loads(json_res.stdout)
    assert data["services"] == {
        "backend_running": True,
        "backend_managed": False,
        "backend_pid": 51515,
        "frontend_running": False,
        "frontend_managed": False,
        "frontend_pid": None,
    }


# ── Python resolution of `status --json` ─────────────────────────────────────
# CI installs Python globally and has no .venv, so these run a copy of dev.sh in a
# temporary checkout (never the repo's own .venv) with a PATH that holds only the
# tools dev.sh needs. Each fake python prints a different number, which comes back as
# integrity_check_count and so names the interpreter that was used.

VENV, PARENT_VENV, PATH_PYTHON3, PATH_PYTHON = 101, 102, 103, 104


def _checkout_without_venv(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    """Return (checkout, PATH bin dir, env). The checkout sits where a worktree would."""
    checkout = tmp_path / "main" / ".worktrees" / "wt"
    checkout.mkdir(parents=True)
    shutil.copy(DEV_SH, checkout / "dev.sh")
    shutil.copy(REPO_ROOT / "VERSION", checkout / "VERSION")

    env, _ = _make_mock_env(tmp_path)
    bin_dir = tmp_path / "mock_bin"
    for tool in ("cat", "date", "dirname", "head", "mkdir", "tail", "tr"):
        target = shutil.which(tool)
        assert target, f"{tool} not found"
        (bin_dir / tool).symlink_to(target)
    env["PATH"] = str(bin_dir)
    return checkout, bin_dir, env


def _fake_python(path: Path, marker: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_executable(path, f"#!{BASH}\necho {marker}\n")


@pytest.mark.parametrize(
    "available",
    [
        (VENV, PARENT_VENV, PATH_PYTHON3, PATH_PYTHON),
        (PARENT_VENV, PATH_PYTHON3, PATH_PYTHON),
        (PATH_PYTHON3, PATH_PYTHON),
        (PATH_PYTHON,),
    ],
    ids=["venv", "worktree-parent-venv", "path-python3", "path-python"],
)
def test_status_json_uses_the_first_available_python(tmp_path: Path, available: tuple[int, ...]) -> None:
    checkout, bin_dir, env = _checkout_without_venv(tmp_path)
    locations = {
        VENV: checkout / ".venv" / "bin" / "python",
        PARENT_VENV: tmp_path / "main" / ".venv" / "bin" / "python",
        PATH_PYTHON3: bin_dir / "python3",
        PATH_PYTHON: bin_dir / "python",
    }
    for marker in available:
        _fake_python(locations[marker], marker)

    data = json.loads(_run_dev_sh(["status", "--json"], env, checkout / "dev.sh").stdout)

    assert data["integrity_check_count"] == available[0]
    assert data["version"] == (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()


def test_status_json_fails_only_when_no_python_exists(tmp_path: Path) -> None:
    checkout, _, env = _checkout_without_venv(tmp_path)

    res = _run_dev_sh(["status", "--json"], env, checkout / "dev.sh", check=False)

    assert res.returncode == 1
    assert res.stdout == ""
    assert "python not found" in res.stderr
