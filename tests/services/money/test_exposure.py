"""Exposure config loader (docs/api-specs/native-values.md A4, Section B test 11).

Loads the committed persona twin ``config/fx_exposure.example.yaml`` (never the owner file),
validates it against an in-memory DuckDB holding synthetic mappings and payloads.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import duckdb
import pytest
import yaml

from src.services.money.exposure import load_exposure, parse_exposure, reset_logged_problems

EXAMPLE = Path(__file__).resolve().parents[3] / "config" / "fx_exposure.example.yaml"


@pytest.fixture(autouse=True)
def _fresh_log_dedupe():
    reset_logged_problems()
    yield
    reset_logged_problems()


def _example_raw() -> dict:
    return yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))


def _sections(raw: dict) -> list:
    return [*raw["accounts"].values(), *raw.get("cny_accounts", {}).values()]


def _all_columns(raw: dict) -> list:
    columns = list(raw["workbook_rate_columns"].values())
    for group in _sections(raw):
        columns += group.get("month_end_native_columns", [])
        for asset in group.get("assets", []):
            columns += [asset["cny_column"], asset.get("native_column", asset["cny_column"])]
    return columns


@pytest.fixture
def matching_db():
    """Synthetic workbook DB in which every mapping and column of the example exists."""
    raw = _example_raw()
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE reader_mappings (reader_key VARCHAR, mapping_kind VARCHAR, "
                 "map_key VARCHAR, map_value VARCHAR, status VARCHAR)")
    conn.execute("CREATE TABLE balance_sheet_monthly (snapshot_date DATE, payload JSON)")
    for group in _sections(raw):
        for asset in group.get("assets", []):
            conn.execute("INSERT INTO reader_mappings VALUES ('financial_summary', 'fs_column', ?, ?, 'active')",
                         [asset["cny_column"], json.dumps({"asset_id": asset["asset_id"], "currency": "CNY"})])
    payload = {column: 100.0 for column in _all_columns(raw)}
    conn.execute("INSERT INTO balance_sheet_monthly VALUES ('2026-10-01', ?)", [json.dumps(payload)])
    yield conn
    conn.close()


def test_example_file_loads_with_five_typed_groups():
    cfg = load_exposure(path=EXAMPLE)
    assert cfg.problems == []
    assert cfg.version == 1 and cfg.source_path == EXAMPLE
    assert {k: (g.currency, g.method) for k, g in cfg.groups.items()} == {
        "us_brokers": ("USD", "exact"), "rsu": ("USD", "exact"),
        "usd_deposits": ("USD", "estimate")}
    brokers = cfg.group("us_brokers")
    assert brokers.cash_asset_id == "CASH_USD" and "Consolidated" in brokers.holdings_sources
    assert cfg.group("usd_deposits").assets[0].native_column.endswith("_USD")
    assert cfg.not_included.holdings_sources == ("CN_Fund_Excel",)
    assert cfg.workbook_rate_columns == {"USD": "USD Rate"}
    assert cfg.workbook_rate_tolerance_pct == 0.5


def test_example_validates_clean_against_matching_db(matching_db):
    assert load_exposure(matching_db, path=EXAMPLE).problems == []


def test_missing_mapping_becomes_a_problem(matching_db):
    matching_db.execute("UPDATE reader_mappings SET status = 'ignored' WHERE map_key = '美元存款_Chase'")
    problems = load_exposure(matching_db, path=EXAMPLE).problems
    assert [(p.code, p.group) for p in problems] == [("missing_mapping", "usd_deposits")]


def test_missing_column_becomes_a_problem(matching_db):
    payload = {c: 1.0 for c in _all_columns(_example_raw()) if c != "美元存款_Chase_USD"}
    matching_db.execute("UPDATE balance_sheet_monthly SET payload = ?", [json.dumps(payload)])
    problems = load_exposure(matching_db, path=EXAMPLE).problems
    assert [(p.code, p.group) for p in problems] == [("missing_column", "usd_deposits")]
    assert "美元存款_Chase_USD" in problems[0].detail


def test_asset_in_two_groups_becomes_a_problem():
    raw = _example_raw()
    raw["accounts"]["rsu"]["assets"] = [raw["accounts"]["usd_deposits"]["assets"][0]]
    cfg = parse_exposure(raw)
    assert [(p.code, p.group) for p in cfg.problems] == [("duplicate_asset", "usd_deposits")]


def test_bad_group_dropped_with_a_problem():
    raw = _example_raw()
    raw["accounts"]["eur_deposit"] = {"currency": "EUR", "assets": []}
    cfg = parse_exposure(raw)
    assert cfg.status("eur_deposit") == "not_configured"
    assert [p.code for p in cfg.problems] == ["invalid_group"]


def test_missing_file_means_not_configured(tmp_path):
    cfg = load_exposure(path=tmp_path / "fx_exposure.yaml")  # no file, no .example twin
    assert cfg.groups == {} and cfg.problems == []
    assert cfg.status("us_brokers") == "not_configured"


def test_missing_section_means_that_group_absent(tmp_path):
    raw = _example_raw()
    del raw["accounts"]["rsu"]
    path = tmp_path / "fx_exposure.yaml"
    path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
    cfg = load_exposure(path=path)
    assert cfg.status("rsu") == "not_configured" and cfg.status("us_brokers") == "configured"


def test_unparseable_file_is_a_problem(tmp_path):
    path = tmp_path / "fx_exposure.yaml"
    path.write_text("accounts: [unclosed\n", encoding="utf-8")
    cfg = load_exposure(path=path)
    assert cfg.groups == {} and [p.code for p in cfg.problems] == ["invalid_file"]


# ── cny_accounts (fx-effect.md A10.3) ────────────────────────────────────────

def test_example_cny_accounts_are_cny_and_kept_apart():
    cfg = load_exposure(path=EXAMPLE)
    assert {k: (g.currency, g.method) for k, g in cfg.cny_groups.items()} == {
        "cn_funds": ("CNY", "exact"), "gold": ("CNY", "exact"), "cny_balances": ("CNY", "estimate"),
        "insurance": ("CNY", "estimate")}                         # A10.14: latest value held constant
    assert cfg.cny_groups["insurance"].value_source == "latest_constant"
    assert cfg.cny_groups["insurance"].assets == ()
    assert cfg.cny_groups["cn_funds"].subtract_not_included is True
    assert cfg.cny_groups["gold"].subtract_not_included is False
    balance = cfg.cny_groups["cny_balances"].assets[0]
    assert balance.native_column == balance.cny_column        # optional, defaults to the CNY column
    assert [g.key for g in cfg.all_groups()][-4:] == ["cn_funds", "gold", "cny_balances", "insurance"]
    assert set(cfg.groups) == {"us_brokers", "rsu", "usd_deposits"}


def test_exposure_currency_comes_from_the_config():
    cfg = load_exposure(path=EXAMPLE)
    assert cfg.exposure_currency("CASH_Deposit_BOC_USD", "CNY") == "USD"   # stored as CNY
    assert cfg.exposure_currency("CASH_Deposit_Chase_USD", "CNY") == "USD"
    assert cfg.exposure_currency("CASH_Deposit_BOC_CNY", "CNY") == "CNY"
    assert cfg.exposure_currency("US_STK_VTI", "usd") == "USD"


def test_cny_accounts_accept_cny_only():
    raw = _example_raw()
    raw["cny_accounts"]["gold"]["currency"] = "USD"
    raw["cny_accounts"]["us_brokers"] = {"holdings_sources": ["X"]}      # a key of accounts
    cfg = parse_exposure(raw)
    assert "gold" not in cfg.cny_groups and "us_brokers" not in cfg.cny_groups
    assert {(p.code, p.group) for p in cfg.problems} == {("invalid_group", "gold"),
                                                         ("invalid_group", "us_brokers")}
    assert cfg.groups["us_brokers"].currency == "USD"


# ── log dedupe across a month loop ───────────────────────────────────────────

def test_month_loop_logs_each_validation_message_once(matching_db, caplog):
    matching_db.execute("UPDATE reader_mappings SET status = 'ignored' WHERE map_key = '美元存款_Chase'")
    with caplog.at_level(logging.WARNING, logger="src.services.money.exposure"):
        results = [load_exposure(matching_db, path=EXAMPLE) for _ in range(12)]  # one call per month
    assert all([(p.code, p.group) for p in r.problems] == [("missing_mapping", "usd_deposits")]
               for r in results)                      # the returned problems are unchanged
    logged = [r for r in caplog.records if "missing_mapping" in r.getMessage()]
    assert len(logged) == 1


def test_changed_file_logs_again(tmp_path, caplog):
    import os
    path = tmp_path / "fx_exposure.yaml"
    path.write_text("accounts: [unclosed\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="src.services.money.exposure"):
        load_exposure(path=path)
        load_exposure(path=path)
        path.write_text("accounts: [still unclosed\n", encoding="utf-8")
        os.utime(path, ns=(1, 1))
        load_exposure(path=path)
    assert len([r for r in caplog.records if "invalid_file" in r.getMessage()]) == 2  # first sighting and the new file version


# ── the public demo workbook ─────────────────────────────────────────────────

def test_every_example_column_exists_in_the_demo_workbook():
    """The example ships with the public demo: its columns are the demo Financial Summary's."""
    persona = yaml.safe_load((EXAMPLE.parents[1] / "tools" / "demo_data" / "persona.yaml")
                             .read_text(encoding="utf-8"))
    demo_columns = set(persona["financial_summary"]["balance_sheet"]["columns"])
    raw = _example_raw()
    needed = {c for c in _all_columns(raw)}
    assert needed - demo_columns == set()
