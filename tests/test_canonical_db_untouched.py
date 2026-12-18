"""Tripwire: no test may open the owner's real database read-write (BACKLOG A9).

`tests/_db_isolation.py` (imported first by `tests/conftest.py`) points every
pytest process at a temporary project root and wraps `duckdb.connect`. These
tests check that the isolation is in force and prove the tripwire refuses and
reports an offending open, using a temp file standing in for the canonical
path. Nothing here opens the real `data/unified.duckdb`.
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import duckdb
import pytest

from src.database.connector import DEFAULT_DB_PATH, DatabaseConnector, project_root, resolve_db_path
from tests import _db_isolation
from tests._db_isolation import CanonicalDBAccessError, simulated_canonical

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_DB = os.path.realpath(REPO_ROOT / "data" / "unified.duckdb")


def _fake_canonical(tmp_path: Path) -> Path:
    """A real DuckDB file with one row, created before it is declared canonical."""
    path = tmp_path / "data" / "unified.duckdb"
    path.parent.mkdir(parents=True)
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE owner_rows AS SELECT 42 AS v")
    con.close()
    return path


def _fingerprint(path: Path) -> tuple[int, int, bytes]:
    st = path.stat()
    return st.st_size, st.st_mtime_ns, path.read_bytes()


# ---------------------------------------------------------------------------
# The session is isolated and guarded
# ---------------------------------------------------------------------------

def test_canonical_path_is_the_repository_file_not_the_project_root():
    assert REAL_DB in _db_isolation.CANONICAL_DB_PATHS


def test_duckdb_connect_is_guarded():
    assert duckdb.connect is _db_isolation._guarded_connect


def test_default_db_resolves_away_from_the_canonical_file():
    if _db_isolation.MODE == "isolated":
        assert project_root() == _db_isolation.SESSION_ROOT
        assert os.path.realpath(resolve_db_path(DEFAULT_DB_PATH)) not in _db_isolation.CANONICAL_DB_PATHS
        assert not str(_db_isolation.SESSION_ROOT).startswith(str(REPO_ROOT))
    else:  # the caller chose UIS_PROJECT_ROOT (dev.sh verify --full / --ci, or a live-DB opt-in)
        assert project_root() == Path(os.environ["UIS_PROJECT_ROOT"]).expanduser().resolve()


def test_isolated_root_holds_a_bootstrapped_db():
    if _db_isolation.MODE != "isolated":
        assert _db_isolation.SESSION_ROOT == project_root()
        return
    session_db = _db_isolation.SESSION_ROOT / DEFAULT_DB_PATH
    assert os.path.realpath(resolve_db_path(DEFAULT_DB_PATH)) == os.path.realpath(session_db)
    db = DatabaseConnector(str(session_db), read_only=True)
    try:
        assert db.execute("SELECT COUNT(*) FROM schema_version").fetchone()[0] > 0
        assert db.execute("SELECT COUNT(*) FROM holdings").fetchone()[0] == 0
    finally:
        db.close()


def test_this_process_has_not_attempted_a_read_write_open():
    assert _db_isolation.VIOLATIONS == []


# ---------------------------------------------------------------------------
# Self-test against a stand-in canonical file
# ---------------------------------------------------------------------------

def test_read_write_open_of_canonical_is_refused_and_recorded(tmp_path, monkeypatch):
    fake = _fake_canonical(tmp_path)
    before = _fingerprint(fake)

    with simulated_canonical([fake], allow_reads=True) as seen:
        with pytest.raises(CanonicalDBAccessError):
            duckdb.connect(str(fake))
        with pytest.raises(CanonicalDBAccessError):
            DatabaseConnector(str(fake))
        with pytest.raises(CanonicalDBAccessError):
            duckdb.connect(database=fake, config={"access_mode": "READ_WRITE"})
        monkeypatch.chdir(tmp_path)  # cwd-relative spelling, as raw callers use it
        with pytest.raises(CanonicalDBAccessError):
            duckdb.connect("data/unified.duckdb")

    assert len(seen["violations"]) == 4
    assert all(not v["read_only"] and v["path"] == os.path.realpath(fake) for v in seen["violations"])
    assert any("test_canonical_db_untouched.py" in w for w in seen["violations"][0]["where"])
    assert _fingerprint(fake) == before
    assert _db_isolation.VIOLATIONS == []  # simulated records do not leak into the session


def test_read_only_open_is_refused_when_isolated_and_allowed_when_opted_in(tmp_path):
    fake = _fake_canonical(tmp_path)
    before = _fingerprint(fake)

    with simulated_canonical([fake], allow_reads=False) as isolated:
        with pytest.raises(CanonicalDBAccessError):
            duckdb.connect(str(fake), read_only=True)
        with pytest.raises(CanonicalDBAccessError):
            DatabaseConnector(str(fake), read_only=True)
    assert len(isolated["blocked_reads"]) == 2 and isolated["violations"] == []

    with simulated_canonical([fake], allow_reads=True) as opted_in:
        con = duckdb.connect(str(fake), read_only=True)
        assert con.execute("SELECT v FROM owner_rows").fetchone() == (42,)
        con.close()
        with pytest.raises(CanonicalDBAccessError):
            duckdb.connect(str(fake), read_only=False)
    assert len(opted_in["allowed_reads"]) == 1 and len(opted_in["violations"]) == 1
    assert _fingerprint(fake) == before


def test_other_paths_are_untouched_by_the_guard(tmp_path):
    with simulated_canonical([tmp_path / "canonical.duckdb"]) as seen:
        con = duckdb.connect(str(tmp_path / "other.duckdb"))
        con.execute("SELECT 1")
        con.close()
        duckdb.connect(":memory:").close()
        duckdb.connect().close()
    assert seen == {"violations": [], "blocked_reads": [], "allowed_reads": []}


_NESTED_TESTS = '''
import os

import duckdb
import pytest

from tests import _db_isolation


@pytest.fixture
def canonical(monkeypatch):
    path = os.environ["UIS_TRIPWIRE_FAKE_CANONICAL"]
    monkeypatch.setitem(_db_isolation._state, "canonical", frozenset({os.path.realpath(path)}))
    return path


def test_offender_that_swallows_the_error(canonical):
    try:  # like a fire-and-forget writer: the refusal must still fail the test
        duckdb.connect(canonical)
    except Exception:
        pass


def test_bystander(canonical):
    duckdb.connect(":memory:").close()
'''


def test_tripwire_fails_the_offending_test_even_when_the_error_is_swallowed(tmp_path):
    """End to end: a nested pytest run with the isolation plugin, where one
    test opens the stand-in canonical file read-write and swallows the error."""
    fake = _fake_canonical(tmp_path)
    before = _fingerprint(fake)
    (tmp_path / "test_nested_offender.py").write_text(textwrap.dedent(_NESTED_TESTS))
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    env = dict(os.environ, UIS_TRIPWIRE_FAKE_CANONICAL=str(fake))
    env.pop("PYTEST_ADDOPTS", None)

    result = subprocess.run(
        [
            sys.executable, "-m", "pytest", str(tmp_path / "test_nested_offender.py"),
            "-c", str(tmp_path / "pytest.ini"), "--rootdir", str(tmp_path),
            "-p", "tests._db_isolation", "-p", "no:cacheprovider", "-q", "-rf",
        ],
        cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=120,
    )

    out = result.stdout + result.stderr
    assert result.returncode == 1, out
    assert "1 failed, 1 passed" in out, out
    assert "FAILED" in out and "test_offender_that_swallows_the_error" in out, out
    assert "canonical DB tripwire" in out, out
    assert _fingerprint(fake) == before
