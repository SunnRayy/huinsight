"""Integrity check ``insurance_matches_financial_summary`` (BACKLOG B47).

Temp DBs (``tmp_path``) with the full schema; synthetic rows; no network.
"""
from __future__ import annotations

import json

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.validation.data_integrity_gate import BLOCKING_CHECKS, INTEGRITY_CHECKS, is_blocking
from src.validation.source_value_checks import NAME, check_insurance_matches_financial_summary as check


@pytest.fixture
def db(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "ins.duckdb"))
    initialize_schema(conn)
    yield conn
    conn.close()


def _policy(conn, day, asset, value, *, shadow=False):
    conn.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, currency, source_system, is_shadow) "
        "VALUES (?, ?, 0, ?, 'CNY', 'Insurance_Excel', ?)", [day, asset, value, shadow])


def _summary(conn, month_first, **columns):
    payload = {"投资资产_合计": 1.0, **{f"投资资产_长期保险_{k}": v for k, v in columns.items()}}
    conn.execute(
        "INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload) VALUES (?, ?, ?)",
        [f"fs-{month_first}", month_first, json.dumps(payload, ensure_ascii=False)])


def test_registered_and_advisory():
    assert NAME in [name for name, _ in INTEGRITY_CHECKS]
    assert NAME not in BLOCKING_CHECKS
    assert is_blocking(NAME) is False


def test_skipped_without_insurance_rows(db):
    _summary(db, "2026-05-01", 甲=1000)
    r = check(db)
    assert r.passed and r.skipped


def test_skipped_without_a_summary_insurance_column(db):
    _policy(db, "2026-05-29", "INS_A", 1000)
    db.execute("INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload) VALUES "
               "('fs-x', '2026-05-01', '{\"投资资产_合计\": 1}')")
    r = check(db)
    assert r.passed and r.skipped


def test_two_policies_sum_to_the_summary_columns(db):
    _policy(db, "2026-05-29", "INS_A", 1000)
    _policy(db, "2026-05-29", "INS_B", 0)
    _policy(db, "2026-05-29", "INS_C", 250.4)
    _summary(db, "2026-05-01", 甲=1000, 乙=250)
    r = check(db)
    assert r.passed and not r.skipped and r.actual_value == 0


def test_a_past_month_reads_its_own_shadowed_snapshot(db):
    """Superseded snapshots are shadowed; a month end in the past must still read them."""
    _policy(db, "2026-03-31", "INS_A", 1000, shadow=True)
    _policy(db, "2026-06-30", "INS_A", 1200)
    _summary(db, "2026-03-01", 甲=1000)
    _summary(db, "2026-04-01", 甲=1000)   # no April snapshot: March's carries
    _summary(db, "2026-06-01", 甲=1200)
    r = check(db)
    assert r.passed and r.actual_value == 0, r.details


def test_a_stored_history_the_summary_never_showed_fails(db):
    """The B45 shape: the stored history holds a value no Financial Summary month shows."""
    _policy(db, "2026-02-28", "INS_A", 2215.0, shadow=True)
    _policy(db, "2026-06-06", "INS_A", 1000)
    _summary(db, "2026-02-01", 甲=1000)
    _summary(db, "2026-06-01", 甲=1000)
    r = check(db)
    assert not r.passed and r.actual_value == 1
    assert "2026-02" in r.details and "2026-06" not in r.details


def test_months_before_the_first_insurance_snapshot_are_not_judged(db):
    _summary(db, "2025-11-01", 甲=999)
    _policy(db, "2026-02-28", "INS_A", 1000)
    _summary(db, "2026-02-01", 甲=1000)
    assert check(db).passed


@pytest.mark.parametrize("stored, passes", [(1000.9, True), (1004.9, True), (1006.0, False)])
def test_tolerance_is_one_yuan_or_half_a_percent(db, stored, passes):
    _policy(db, "2026-05-29", "INS_A", stored)
    _summary(db, "2026-05-01", 甲=1000)
    assert check(db).passed is passes


def test_a_nan_summary_cell_is_not_compared(db):
    """A NaN would make every comparison False, so it would pass silently."""
    _policy(db, "2026-05-29", "INS_A", 1000)
    db.execute("INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload) VALUES "
               "('fs-nan', '2026-05-01', '{\"投资资产_长期保险_甲\": NaN}')")
    r = check(db)
    assert r.passed and r.skipped
