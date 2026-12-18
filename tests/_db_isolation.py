"""Test-session DB isolation and the canonical-DB tripwire (BACKLOG A9).

Imported by ``tests/conftest.py`` as its FIRST statement, so this runs in every
pytest process (the xdist controller and each worker) before any ``src``
module is imported and before any test module or fixture can open a database.

1. Isolation. A ``DatabaseConnector`` given no path resolves its default
   file through ``project_root()``, which honours ``UIS_PROJECT_ROOT``. Unless the caller
   already set ``UIS_PROJECT_ROOT`` (``./dev.sh verify --full`` / ``--ci`` do),
   each process gets its own temporary project root holding
   ``data/unified.duckdb``: a freshly bootstrapped empty DB, the same thing
   dev.sh's CI-parity gate builds with main.py's schema-init flag. The first
   process (the controller) bootstraps a template once and publishes its path
   in ``UIS_TEST_TEMPLATE_DB``; workers spawned afterwards inherit that and
   copy it, so no two processes write the same DB file. ``project_root()`` is
   used only to locate the DB, so config/ and seeds/ stay where they are.

2. Tripwire. ``duckdb.connect`` (which ``DatabaseConnector`` and every raw
   caller go through) is wrapped. An attempt to open the repo's real
   ``data/unified.duckdb`` read-write is refused before DuckDB touches the
   file, recorded, and turns the test it happened in into a failure. In an
   isolated session a read-only open of it is refused too (the suite must not
   depend on the owner's data); when the caller chose ``UIS_PROJECT_ROOT``
   (``--full``, or an explicit ``-m requires_live_db`` run against the mirror)
   read-only opens are allowed, read-write never.

The canonical path is computed from this file's location, never through
``project_root()``, so overriding the project root cannot hide it.
"""
from __future__ import annotations

import atexit
import contextlib
import io
import os
import shutil
import tempfile
import traceback
from pathlib import Path

import duckdb
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATE_ENV = "UIS_TEST_TEMPLATE_DB"


def _canonical_db_paths() -> frozenset[str]:
    roots = {REPO_ROOT}
    if ".worktrees" in REPO_ROOT.parts:  # project_root() maps a worktree to the main checkout
        roots.add(Path(*REPO_ROOT.parts[: REPO_ROOT.parts.index(".worktrees")]))
    return frozenset(os.path.realpath(root / "data" / "unified.duckdb") for root in roots)


CANONICAL_DB_PATHS = _canonical_db_paths()


class CanonicalDBAccessError(RuntimeError):
    """Raised instead of opening the owner's real database from a test process."""


# ---------------------------------------------------------------------------
# 1. Isolation
# ---------------------------------------------------------------------------

def _assert_safe_root(root: Path) -> None:
    real = os.path.realpath(root)
    repo = os.path.realpath(REPO_ROOT)
    if real == repo or real.startswith(repo + os.sep):
        raise RuntimeError(f"test project root {real} is inside the repository {repo}")
    if os.path.realpath(root / "data" / "unified.duckdb") in CANONICAL_DB_PATHS:
        raise RuntimeError(f"test project root {real} resolves to the canonical DB")


def _bootstrap_template(path: Path) -> None:
    """Empty, fully migrated DB: what `main.py` schema-init writes for --full."""
    from src.database.connector import DatabaseConnector  # noqa: PLC0415
    from src.database.schema import bootstrap_database  # noqa: PLC0415

    seed_profile = os.environ.pop("UIS_SEED_PROFILE", None)  # unset for --full's init too
    try:
        connector = DatabaseConnector(str(path))
        try:
            with contextlib.redirect_stdout(io.StringIO()):  # migration notices
                bootstrap_database(connector)
        finally:
            connector.close()
    finally:
        if seed_profile is not None:
            os.environ["UIS_SEED_PROFILE"] = seed_profile


def _prepare_session_root() -> tuple[str, Path, Path | None]:
    """Return (mode, project_root, temp_dir_to_remove). mode: 'caller' | 'isolated'."""
    caller_root = os.environ.get("UIS_PROJECT_ROOT")
    template = os.environ.get(TEMPLATE_ENV)
    if caller_root and not template:
        return "caller", Path(caller_root).expanduser().resolve(), None

    base = Path(tempfile.mkdtemp(prefix="uis_pytest_")).resolve()
    _assert_safe_root(base / "root")
    if not (template and os.path.isfile(template)):
        template_path = base / "template" / "unified.duckdb"
        template_path.parent.mkdir()
        _bootstrap_template(template_path)
        template = str(template_path)
        os.environ[TEMPLATE_ENV] = template
    root = base / "root"
    (root / "data").mkdir(parents=True)
    shutil.copyfile(template, root / "data" / "unified.duckdb")
    os.environ["UIS_PROJECT_ROOT"] = str(root)
    os.environ.setdefault("UIS_SKIP_DB_STARTUP_VALIDATION", "1")  # as --full sets it
    return "isolated", root, base


# ---------------------------------------------------------------------------
# 2. Tripwire
# ---------------------------------------------------------------------------

VIOLATIONS: list[dict] = []      # read-write attempts on the canonical DB (always refused)
BLOCKED_READS: list[dict] = []   # read-only attempts refused in an isolated session
ALLOWED_READS: list[dict] = []   # read-only opens allowed in a caller-rooted session
_state = {"canonical": CANONICAL_DB_PATHS, "allow_reads": False, "test": "<collection>", "reported": 0}
_real_connect = duckdb.connect


def _target(database: object) -> str | None:
    if not isinstance(database, (str, os.PathLike)):
        return None
    db = os.fspath(database)
    if not db or db.startswith(":memory:") or "://" in db or db.startswith("md:"):
        return None
    return os.path.realpath(db)


def _where() -> list[str]:
    """Innermost repository frames (src/, tests/, scripts/) that led to the open."""
    repo = str(REPO_ROOT) + os.sep
    frames = [
        f for f in traceback.extract_stack()
        if f.filename.startswith(repo) and f.filename != __file__ and f"{os.sep}.venv{os.sep}" not in f.filename
    ]
    return [f"{os.path.relpath(f.filename, REPO_ROOT)}:{f.lineno} {f.name}" for f in frames[-6:]]


def _guarded_connect(*args, **kwargs):
    database = kwargs.get("database", args[0] if args else ":memory:")
    read_only = kwargs.get("read_only", args[1] if len(args) > 1 else False)
    config = kwargs.get("config", args[2] if len(args) > 2 else None) or {}
    if str(config.get("access_mode", "")).upper() == "READ_ONLY":
        read_only = True
    path = _target(database)
    if path is not None and path in _state["canonical"]:
        record = {"path": path, "read_only": bool(read_only), "test": _state["test"], "where": _where()}
        if not read_only:
            VIOLATIONS.append(record)
            raise CanonicalDBAccessError(
                f"tests must never open the canonical DB read-write: {path} (blocked, file untouched)"
            )
        if not _state["allow_reads"]:
            BLOCKED_READS.append(record)
            raise CanonicalDBAccessError(
                f"isolated test session refused a read-only open of the canonical DB: {path}"
            )
        ALLOWED_READS.append(record)
    return _real_connect(*args, **kwargs)


@contextlib.contextmanager
def simulated_canonical(paths, allow_reads: bool = False):
    """Self-test helper: treat `paths` as the canonical DB inside the block.

    The session's real records are set aside and restored afterwards, so a
    simulated violation never fails the test that simulates it. The yielded
    dict is filled with what the block recorded when the block exits.
    """
    lists = {"violations": VIOLATIONS, "blocked_reads": BLOCKED_READS, "allowed_reads": ALLOWED_READS}
    saved_lists = {name: list(lst) for name, lst in lists.items()}
    saved_state = dict(_state)
    for lst in lists.values():
        lst.clear()
    _state.update(canonical=frozenset(os.path.realpath(p) for p in paths), allow_reads=allow_reads, reported=0)
    recorded: dict[str, list] = {}
    try:
        yield recorded
    finally:
        for name, lst in lists.items():
            recorded[name] = list(lst)
            lst[:] = saved_lists[name]
        _state.update(saved_state)


def _caller_site(where: list[str]) -> str:
    """Innermost frame outside the connector itself: the code that asked for the DB."""
    outside = [w for w in where if not w.startswith("src/database/connector.py")]
    return (outside or where or ["<unknown>"])[-1]


def _format(records: list[dict]) -> str:
    lines = ["canonical DB tripwire: read-write open(s) of the owner's real database were attempted"]
    for r in records:
        lines.append(f"  {r['path']} during {r['test']}")
        lines.extend(f"    at {w}" for w in r["where"])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Set up at import (see module docstring for why this is early enough)
# ---------------------------------------------------------------------------

MODE, SESSION_ROOT, _TEMP_DIR = _prepare_session_root()
_state["allow_reads"] = MODE == "caller"
duckdb.connect = _guarded_connect


def _cleanup() -> None:
    if _TEMP_DIR is not None:
        shutil.rmtree(_TEMP_DIR, ignore_errors=True)


atexit.register(_cleanup)

LIVE_DB_SKIP_REASON = (
    "isolated test DB: requires_live_db tests read the owner's mirror only when asked; "
    "run them with UIS_PROJECT_ROOT=<repo root> (read-only opens are then allowed)"
)


def skip_live_db_tests_when_isolated(items) -> None:
    if MODE != "isolated":
        return
    for item in items:
        if item.get_closest_marker("requires_live_db"):
            item.add_marker(pytest.mark.skip(reason=LIVE_DB_SKIP_REASON))


# ---------------------------------------------------------------------------
# Hooks (re-exported by tests/conftest.py; loadable as `-p tests._db_isolation`)
# ---------------------------------------------------------------------------

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    _state["test"] = item.nodeid
    yield
    _state["test"] = "<between tests>"


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    new = VIOLATIONS[_state["reported"]:]
    if new:
        _state["reported"] = len(VIOLATIONS)
        report = outcome.get_result()
        text = _format(new)
        report.sections.append(("canonical DB tripwire", text))
        if report.passed or report.skipped:
            report.outcome = "failed"
            report.longrepr = text


@pytest.hookimpl(optionalhook=True)  # xdist hook; absent under -p no:xdist
def pytest_testnodedown(node, error):
    output = getattr(node, "workeroutput", {}) or {}
    VIOLATIONS.extend(output.get("uis_canonical_db_unreported", []))
    BLOCKED_READS.extend(output.get("uis_canonical_db_blocked_reads", []))
    ALLOWED_READS.extend(output.get("uis_canonical_db_allowed_reads", []))


def pytest_sessionfinish(session, exitstatus):
    unreported = VIOLATIONS[_state["reported"]:]
    workeroutput = getattr(session.config, "workeroutput", None)
    if workeroutput is not None:  # xdist worker: hand everything to the controller
        workeroutput["uis_canonical_db_unreported"] = unreported
        workeroutput["uis_canonical_db_blocked_reads"] = BLOCKED_READS
        workeroutput["uis_canonical_db_allowed_reads"] = ALLOWED_READS
        _state["reported"] = len(VIOLATIONS)
        return
    if unreported:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    unreported = VIOLATIONS[_state["reported"]:]
    if unreported:
        terminalreporter.write_sep("=", "canonical DB tripwire", red=True)
        terminalreporter.write_line(_format(unreported) + "\n  (outside any test; session marked failed)")
    if BLOCKED_READS or ALLOWED_READS:
        verb = "refused" if BLOCKED_READS else "allowed"
        sites = sorted({_caller_site(r["where"]) for r in BLOCKED_READS + ALLOWED_READS})
        terminalreporter.write_line(
            f"canonical DB: {len(BLOCKED_READS) + len(ALLOWED_READS)} read-only open(s) {verb} "
            f"(mode={MODE}); sites: {', '.join(sites)}"
        )


def pytest_unconfigure(config):
    _cleanup()
