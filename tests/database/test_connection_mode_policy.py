"""Request read paths stay READ-ONLY (2026-06-24 lockout rule) and never mix modes with each other."""
import inspect
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import duckdb
import pytest

from src.database.connector import (
    DatabaseConnector, connect_read_connection, connect_readonly_with_retry, connect_writable_with_retry,
)


def _db(tmp_path, name='modes.duckdb'):
    path = str(tmp_path / name)
    with DatabaseConnector(path) as db:
        db.execute('CREATE TABLE sample AS SELECT 42 AS value')
        db.execute("CREATE TABLE user_profile AS SELECT 1 AS id, 'Synthetic' AS display_name, "
                   "NULL::VARCHAR AS avatar_base64, '{}' AS philosophy, 'en' AS language")
    return path


def test_duckdb_rejects_mixed_modes(tmp_path):
    path = str(tmp_path / 'raw.duckdb')
    with duckdb.connect(path):
        with pytest.raises(duckdb.ConnectionException, match='different configuration'):
            duckdb.connect(path, read_only=True)


def test_read_helpers_open_read_only(tmp_path):
    path = _db(tmp_path)
    with connect_readonly_with_retry(path) as db:
        with pytest.raises(Exception):
            db.execute('CREATE TABLE should_fail (x INT)')
    raw = connect_read_connection(path)
    try:
        with pytest.raises(Exception):
            raw.execute('CREATE TABLE should_fail (x INT)')
    finally:
        raw.close()


def test_concurrent_request_reads_coexist(tmp_path):
    path = _db(tmp_path)

    def request():
        with connect_readonly_with_retry(path) as db:
            return db.execute('SELECT value FROM sample').fetchone()[0]

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(lambda _: request(), range(16))) == [42] * 16


def test_profile_read_does_not_fall_back_while_a_request_read_is_open(tmp_path, monkeypatch):
    """Regression: get_profile used a read-WRITE connection, which DuckDB refuses while a
    read-only request connection is open ("different configuration") → "Set your name"."""
    from src.services.settings_manager import get_profile
    path = _db(tmp_path, 'profile.duckdb')
    monkeypatch.setenv('UIS_DB_PATH', path)
    with connect_readonly_with_retry(path):
        assert get_profile()['display_name'] == 'Synthetic'


def test_writer_waits_for_an_open_reader(tmp_path):
    """A page load during a long refresh must delay its write, not lose it (valuation-d1-engine.md F1)."""
    path = _db(tmp_path)
    reader = connect_readonly_with_retry(path)
    timer = threading.Timer(0.4, reader.close)
    timer.start()
    started = time.monotonic()
    try:
        with connect_writable_with_retry(path, wait_seconds=10) as db:
            db.execute('UPDATE sample SET value = 43')
    finally:
        timer.join()
    assert time.monotonic() - started >= 0.3
    with connect_readonly_with_retry(path) as db:
        assert db.execute('SELECT value FROM sample').fetchone()[0] == 43


def test_writer_gives_up_after_its_limit(tmp_path):
    path = _db(tmp_path)
    with connect_readonly_with_retry(path):
        started = time.monotonic()
        with pytest.raises(duckdb.ConnectionException, match='different configuration'):
            connect_writable_with_retry(path, wait_seconds=0.3)
        assert time.monotonic() - started < 2


def test_writer_raises_other_errors_at_once(tmp_path):
    broken = tmp_path / 'broken.duckdb'
    broken.write_bytes(b'not a database' * 1000)
    started = time.monotonic()
    with pytest.raises(Exception):
        connect_writable_with_retry(str(broken), wait_seconds=10)
    assert time.monotonic() - started < 2


def test_writer_has_no_default_path():
    parameter = inspect.signature(connect_writable_with_retry).parameters['db_path']
    assert parameter.default is inspect.Parameter.empty
    with pytest.raises(ValueError):
        connect_writable_with_retry('')
    wait = inspect.signature(connect_writable_with_retry).parameters['wait_seconds'].default
    assert 15 <= wait <= 30


@pytest.mark.parametrize("connect", [connect_readonly_with_retry, connect_writable_with_retry])
def test_a_file_another_thread_is_just_closing_is_opened_on_retry(connect, monkeypatch):
    """DuckDB's words when an open meets the close of the last connection: a 500 for parallel requests until 12-23."""
    opened = []

    def connector(path, read_only):
        opened.append(path)
        if len(opened) == 1:
            raise duckdb.BinderException('Binder Error: Unique file handle conflict: Cannot attach "money" - the database '
                                         'file "/x/money.duckdb" is already attached by database "money"')
        return "connection"

    monkeypatch.setattr("src.database.connector.DatabaseConnector", connector)
    assert (connect("/x/money.duckdb"), len(opened)) == ("connection", 2)
