# DB safety (BACKLOG A9): this import MUST stay first. It points the process at
# a temporary project root (unless the caller set UIS_PROJECT_ROOT, as
# `./dev.sh verify --full` does) and installs the canonical-DB tripwire, before
# any src module or test module can resolve or open data/unified.duckdb.
# Initial conftests load before collection and, under xdist, before workers
# are spawned; each worker imports this again first thing. See the module.
from tests import _db_isolation
from tests._db_isolation import (  # noqa: F401 — re-exported pytest hooks
    pytest_runtest_makereport,
    pytest_runtest_protocol,
    pytest_sessionfinish,
    pytest_terminal_summary,
    pytest_testnodedown,
    pytest_unconfigure,
)

import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from src.database.connector import DatabaseConnector

# Repo root = parent of tests/
_REPO_ROOT = Path(__file__).resolve().parent.parent
# Tracked config files that the import-adapter approve flow (ADR-018 convergence)
# writes to using real default paths. Without protection, approve-flow tests
# (test_import_adapter_routes, test_service, test_import_adapter_sync) mutate
# these shared files and break later registry-golden / co-authority tests
# (order-dependent failures) and leave the working tree dirty.
_PROTECTED_CONFIG = [
    _REPO_ROOT / "config" / "source_authority.yaml",
    _REPO_ROOT / "config" / "settings.yaml",
]
_READERS_DIR = _REPO_ROOT / "config" / "readers"


@pytest.fixture(scope="session", autouse=True)
def _uis_seed_profile_example():
    """Run the whole test session under $UIS_SEED_PROFILE=example (Program
    OSR WS-3b, refinement 3, session-scoped autouse per the architect's
    request — the alternative was per-test opt-in, but seeds/example's
    vocab is byte-identical to the legacy hardcoded defaults for every
    reader except financial_summary (see seeds/README.md / WS-3a), so
    flipping it globally is a no-op for every non-FS test and is what
    unblocks the synthetic Financial Summary fixture's persona-renamed
    columns (固定资产_房产_阳光花园 etc.) to melt correctly wherever a test
    routes through src.services.reader_mappings.load_reader_mappings.

    Production is unaffected: this only sets the env var inside the test
    process; Cloud Run has no UIS_SEED_PROFILE set and stays on
    _legacy_defaults() (see reader_mappings.py's _get_defaults()).
    """
    os.environ["UIS_SEED_PROFILE"] = "example"
    yield
    os.environ.pop("UIS_SEED_PROFILE", None)


@pytest.fixture(autouse=True)
def _protect_real_config():
    """Snapshot shared config before each test; restore after.

    Keeps tests hermetic w.r.t. the real config/ tree: restores any mutated
    tracked config file and removes stray reader YAMLs a test created.
    """
    before = {p: p.read_bytes() for p in _PROTECTED_CONFIG if p.exists()}
    readers_before = set(_READERS_DIR.glob("*.yaml")) if _READERS_DIR.exists() else set()
    try:
        yield
    finally:
        for p, data in before.items():
            if not p.exists() or p.read_bytes() != data:
                # Atomic restore (temp file + os.replace). A plain write_bytes()
                # truncates in place, and under pytest-xdist another worker
                # reading the file mid-write (e.g. load_config()) sees torn
                # YAML → nondeterministic ParserError (broke deploy CI 2026-07-06).
                fd, tmp_path = tempfile.mkstemp(dir=str(p.parent), prefix=f".{p.name}.")
                try:
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(data)
                    os.replace(tmp_path, p)
                except BaseException:
                    if os.path.exists(tmp_path):
                        os.unlink(tmp_path)
                    raise
        if _READERS_DIR.exists():
            for f in _READERS_DIR.glob("*.yaml"):
                if f not in readers_before:
                    f.unlink()


@pytest.fixture(autouse=True)
def _reset_market_refresh_guard():
    """Start every test with an empty market-refresh single-flight cache.

    src/market_data/refresh_guard.py keeps the last full refresh result
    process-wide for a cooldown window. Without a reset, a test that runs a
    refresh leaves that result behind, and a later test on the same xdist
    worker gets the "deduplicated recent result" shape instead of a fresh one
    — which failed public CI on 2026-09-25 purely by test ordering.
    """
    from src.market_data import refresh_guard

    refresh_guard.reset_for_tests()
    yield
    refresh_guard.reset_for_tests()


@pytest.fixture(autouse=True)
def _mock_create_backup():
    """Never write a real production-DB backup during any test.

    `run_full_sync_v3` calls `create_backup(reason="pre-sync-v3")`, and
    `create_backup` resolves DEFAULT_DB_PATH (`data/unified.duckdb`) regardless of
    the `:memory:`/temp connector the test passed in — so every test that drives
    the real orchestrator copied the ~99 MB production DB into `data/backups/`.
    A full suite run wrote ~200 MB per run (verified 2026-08-02: integration +
    api/pipeline tests, outside `tests/sync/` where the local guard didn't reach).

    Patches only the orchestrator's reference, so `tests/database/test_backup.py`
    (which imports `create_backup` directly and uses `tmp_path`) is unaffected, and
    backup-behavior tests that re-`patch()` it inside their own with-block still win.
    """
    with patch(
        "src.sync.orchestrator.create_backup",
        return_value="/tmp/mock-backup-noop.duckdb",
    ):
        yield


@pytest.fixture(autouse=True)
def _reset_auth_state():
    """Start every test without failed logins or verified tokens left by another test (both are process-wide)."""
    from src.api import login_limiter, token_cache

    login_limiter.reset_for_tests()
    token_cache.clear()
    yield
    login_limiter.reset_for_tests()
    token_cache.clear()


@pytest.fixture(autouse=True)
def _no_cloud_source_download():
    """A test that sets UIS_GCS_BUCKET must never reach real cloud storage through ``ensure_sources_ready``.

    Tests of the loader patch the same name with their own downloader.
    """
    from src.storage import source_files

    source_files.reset_for_tests()
    with patch.object(source_files, "download_sources_from_gcs", return_value=[]):
        yield
    source_files.reset_for_tests()


@pytest.fixture(autouse=True)
def _no_close_history_download():
    """A test that runs the sync's price phase never downloads closes (step P3.c_close_history, B50).

    Patches the module attribute the orchestrator reads at call time; tests of the step import
    ``complete_closes`` by name and pass their own fetchers.
    """
    from src.market_data import close_history

    with patch.object(close_history, "complete_closes", return_value=close_history.Summary()):
        yield


def _empty_fred_answer(url, *, params=None, **_):
    """A FRED reply with no published value, for either endpoint (JSON API or keyless CSV)."""
    import requests

    response = requests.Response()
    response.status_code, response.url, response.encoding = 200, url, "utf-8"
    series = (params or {}).get("id")
    response._content = (f"observation_date,{series}\n" if series else '{"observations": []}').encode()
    return response


@pytest.fixture(autouse=True)
def _no_fx_download():
    """No test reaches FRED or the live FX quote chain unless it installs its own stub.

    Every ``run_full_sync_v3`` asks both: the run rates (P2), ``P3.b_fx_rates`` and, with USD
    transactions, ``extend_flow_coverage(fetch_fx=True)``. A FRED that stalls costs two series x
    three tries x 15 s = 90 s per sync, which took a deploy CI shard from ~5.5 to ~26 minutes.

    Replaces only the two transports, both read at call time, so parsing, storage and the sync
    steps stay real code. FRED answers "nothing published" and the quote chain "no quote": the
    P3.b step stays ok and writes nothing. A test that patches ``fred.http_get`` or
    ``yfinance_fetcher.fetch_live_fx_quotes`` itself does so after this fixture, so it still wins.
    Do not patch ``fx.update_rates`` or ``fred.fetch_series`` here: their own tests call them.
    """
    from src.market_data.fetchers import yfinance_fetcher
    from src.services.money import fred

    with patch.object(fred, "http_get", _empty_fred_answer), \
         patch.object(yfinance_fetcher, "fetch_live_fx_quotes", lambda: {}):
        yield


@pytest.fixture
def clean_db():
    """In-memory DuckDB with minimal schema for integrity tests."""
    db = DatabaseConnector(":memory:")

    # Create the tables needed by integrity checks
    db.execute("""
        CREATE TABLE holdings (
            id INTEGER PRIMARY KEY,
            asset_id VARCHAR(100) NOT NULL,
            asset_name VARCHAR(200),
            source_system VARCHAR(50),
            snapshot_date DATE NOT NULL,
            quantity DOUBLE,
            market_price_unit DOUBLE,
            market_value DOUBLE,
            cost_price_unit DOUBLE,
            currency VARCHAR(10) DEFAULT 'CNY',
            is_shadow BOOLEAN DEFAULT FALSE,
            is_provisional BOOLEAN DEFAULT FALSE,
            market_value_native DECIMAL(20,2),
            fx_rate DECIMAL(20,10),
            fx_date DATE
        )
    """)

    db.execute("""
        CREATE TABLE transactions (
            id INTEGER PRIMARY KEY,
            asset_id VARCHAR(100) NOT NULL,
            source_system VARCHAR(50),
            transaction_date DATE NOT NULL,
            transaction_type VARCHAR(50),
            quantity DOUBLE,
            price_unit DOUBLE,
            amount_net DOUBLE,
            currency VARCHAR(10) DEFAULT 'CNY',
            is_provisional BOOLEAN DEFAULT FALSE
        )
    """)

    db.execute("""
        CREATE TABLE sync_audit_logs (
            id INTEGER PRIMARY KEY,
            sync_timestamp TIMESTAMP,
            source_system VARCHAR(50),
            target_table VARCHAR(50),
            record_key VARCHAR(200),
            conflict_type VARCHAR(50),
            source_value VARCHAR(500),
            target_value VARCHAR(500),
            resolution VARCHAR(50),
            resolution_notes VARCHAR(500),
            is_resolved BOOLEAN DEFAULT FALSE,
            resolved_at TIMESTAMP,
            resolved_by VARCHAR(50)
        )
    """)

    db.execute("""
        CREATE TABLE asset_registry (
            id INTEGER PRIMARY KEY,
            canonical_id VARCHAR(100) NOT NULL,
            asset_name VARCHAR(200),
            source_system VARCHAR(50),
            asset_class VARCHAR(100),
            is_rebalanceable BOOLEAN DEFAULT TRUE
        )
    """)

    db.execute("""
        CREATE TABLE taxonomy_classes (
            id INTEGER PRIMARY KEY,
            name VARCHAR(100) NOT NULL,
            parent_id INTEGER,
            is_rebalanceable BOOLEAN DEFAULT TRUE
        )
    """)

    # asset_taxonomy was dropped in Migration 16 (Pass F) — no longer created here

    db.execute("""
        CREATE TABLE balance_sheet_monthly (
            id INTEGER PRIMARY KEY,
            snapshot_date DATE NOT NULL,
            payload JSON
        )
    """)

    yield db
    db.close()

@pytest.fixture
def mock_db():
    pass


# ---------------------------------------------------------------------------
# CI sharding: PYTEST_SHARD="i/n" keeps only the tests whose node id hashes to
# shard i of n, so the deploy workflow can split the suite across parallel
# runners (a private-repo runner has 2 vCPUs). crc32 of the node id is stable
# across processes and xdist workers, so every worker collects the same set.
# Unset (local runs, dev.sh verify): no effect.
# ---------------------------------------------------------------------------
def pytest_collection_modifyitems(config, items):
    # requires_live_db tests are deselected by default (pyproject addopts); if
    # one is selected explicitly in an isolated session, skip it with the
    # opt-in instructions rather than run it against the empty temp DB.
    _db_isolation.skip_live_db_tests_when_isolated(items)
    spec = os.environ.get("PYTEST_SHARD", "").strip()
    if not spec:
        return
    import zlib

    index, total = (int(x) for x in spec.split("/"))
    if not 0 <= index < total:
        raise pytest.UsageError(f"PYTEST_SHARD={spec!r}: index must be in [0, {total})")
    keep, drop = [], []
    for item in items:
        (keep if zlib.crc32(item.nodeid.encode()) % total == index else drop).append(item)
    if drop:
        config.hook.pytest_deselected(items=drop)
    items[:] = keep
