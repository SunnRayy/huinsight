"""Domain tests for Monthly-Check Cockpit aggregator (docs/api-specs/monthly-check-cockpit.md)."""
from __future__ import annotations

import ast
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import duckdb
import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import bootstrap_database
from src.services.money.reporting import CurrencyChoice, build_context
from src.services.monthly_check import get_monthly_check_snapshot
from src.services.valuation import d1_config as d1_cfg

TODAY = date(2026, 12, 10)
FX_RATE = 7.0

CLEAN_SETTINGS = {"source_registry": {
    "schwab": {"enabled": True}, "ibkr": {"enabled": False}, "cn_fund": {"enabled": False},
    "financial_summary": {"enabled": False}, "gold": {"enabled": False}, "rsu": {"enabled": False},
    "insurance": {"enabled": False},
}}


def _seed_d1_all_pass(conn: DatabaseConnector, as_of: date) -> None:
    """Seed fresh passing D1 snapshots for all CSI + HSI series so veto_gate == 'pass'."""
    now = datetime(as_of.year, as_of.month, as_of.day, 12, 0, 0)
    for reading in (*d1_cfg.CSI_READINGS, *d1_cfg.HSI_READINGS):
        src = "danjuan" if reading.key == d1_cfg.HSI_DANJUAN else (
            "eniu+hsi_month_end" if reading.key == "hsi_official" else "csindex"
        )
        conn.execute(
            "INSERT INTO valuation_d1_snapshots ("
            "series_key, as_of_date, pe_ttm, percentile, window_start, window_end, first_date, "
            "sample_count, count_le, actual_years, near_decision_lines_json, data_source, "
            "latest_point_source, gap_missing_days, unusable_reason, calendar_diagnostics_json, status, error_code, "
            "fetched_at, attempted_at) VALUES (?, ?, 12.0, 45.0, ?, ?, ?, 1000, 450, 10.0, '[]', ?, ?, 0, NULL, "
            "'{}', 'ok', NULL, ?, ?)",
            [reading.key, as_of, date(2016, 12, 10), as_of, date(2016, 12, 10), src, src, now, now],
        )


def _seed_ready_db(tmp_path: Path, *, today: date = TODAY) -> DatabaseConnector:
    """Build a migrated temp DB whose Monthly-Check snapshot evaluates to overall_status == 'ready'."""
    conn = DatabaseConnector(str(tmp_path / "mc_ready.duckdb"))
    bootstrap_database(conn)
    conn.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', ?, 'test')", [today, FX_RATE])
    # Coverage current through end of prior month -> current month is in_progress
    conn.execute(
        "INSERT INTO investment_twr_source (id, coverage_start, coverage_end, frozen_coverage_end, quality, source_sha256) "
        "VALUES (1, ?, ?, ?, 'estimated', 'ok')",
        [date(2025, 1, 31), date(2026, 11, 30), date(2026, 11, 30)],
    )
    # Holdings: 100% aligned with active profile (Equity 80%, Cash 20%), USD + CNY mix
    pid = int(conn.execute("SELECT id FROM risk_profiles WHERE is_active = TRUE ORDER BY id LIMIT 1").fetchone()[0])
    conn.execute("DELETE FROM risk_profile_allocations WHERE profile_id = ?", [pid])
    eq_id = int(conn.execute("SELECT id FROM taxonomy_classes WHERE name = 'US Equity'").fetchone()[0])
    cash_id = int(conn.execute("SELECT id FROM taxonomy_classes WHERE name = 'Cash Deposit'").fetchone()[0])
    conn.execute(
        "INSERT INTO risk_profile_allocations (id, profile_id, class_id, target_pct) VALUES "
        "(501, ?, ?, 80.0), (502, ?, ?, 20.0)",
        [pid, eq_id, pid, cash_id],
    )
    conn.execute(
        "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) VALUES "
        "('DEMO_EQ_A', 'Demo Equity A', 'US Equity', TRUE), "
        "('DEMO_CASH_A', 'Demo Cash A', 'Cash Deposit', TRUE)"
    )
    # Holdings: 700,000 CNY (100,000 USD @ 7.0) + 175,000 CNY = 80% / 20%
    conn.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
        "market_price_unit, market_value, currency, account, source_system, is_shadow, "
        "market_value_native, fx_rate, fx_date) VALUES "
        "(?, 'DEMO_EQ_A', 'Demo Equity A', 1000, 90.0, 100.0, 700000.0, 'USD', 'Schwab', 'Schwab_CSV', FALSE, 100000.0, ?, ?), "
        "(?, 'DEMO_CASH_A', 'Demo Cash A', 1, 175000.0, 175000.0, 175000.0, 'CNY', 'Bank', 'Schwab_CSV', FALSE, 175000.0, 1.0, ?)",
        [today - timedelta(days=2), FX_RATE, today, today - timedelta(days=2), today],
    )
    # Valuation snapshot for DEMO_EQ_A (low/normal PE -> clear, so valuation_not_assessed_count == 0!)
    conn.execute(
        "INSERT INTO valuation_snapshots (snapshot_date, ticker, display_name, row_kind, asset_id, "
        "asset_class, pe_ttm, pe_ttm_pct, pct_years, valuation_signal, signal_basis) "
        "VALUES (?, 'DEMO_EQ_A', 'Demo Equity A', 'holding', 'DEMO_EQ_A', 'US_STOCK', 15.0, 40.0, 10, 'FAIR', 'test')",
        [today - timedelta(days=1)],
    )
    # Ratio management: EF fixed 75,000 CNY (leaves 100,000 unencumbered cash, 800,000 effective denominator)
    now = datetime(today.year, today.month, today.day, 12, 0, 0)
    conn.execute(
        "INSERT INTO portfolio_denominator_settings (id, mode, fixed_amount, fixed_currency, updated_at) "
        "VALUES (1, 'fixed_amount', 75000, 'CNY', ?)",
        [now],
    )
    _seed_d1_all_pass(conn, today - timedelta(days=1))
    return conn


def test_pure_domain_has_no_fastapi_or_settings_manager_imports():
    tree = ast.parse(Path("src/services/monthly_check.py").read_text(encoding="utf-8"))
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
    for forbidden in ("fastapi", "src.api", "src.services.settings_manager"):
        assert not any(mod == forbidden or mod.startswith(f"{forbidden}.") for mod in imports), imports


def test_ready_snapshot_and_cny_usd_parity(tmp_path):
    db = _seed_ready_db(tmp_path)
    try:
        cny = get_monthly_check_snapshot(db, today=TODAY, settings=CLEAN_SETTINGS)
        assert cny["as_of"] == TODAY.isoformat()
        assert cny["reporting_currency"] == "CNY"
        assert cny["failed_sections"] == []
        cs = cny["checklist_summary"]
        assert cs["overall_status"] == "ready" and cs["data_ready"] is True
        assert cs["partial"] is False and cs["has_blockers"] is False and cs["blocker_reasons"] == []
        assert cs["month_end_state"] == "in_progress" and cs["valuation_not_assessed_count"] == 0
        # Nested ratio status must strip the 4 outer envelope keys
        for key in ("reporting_currency", "fx_rate", "fx_as_of", "currency_meta"):
            assert key not in cny["ratio_management"]["status"]

        usd_ctx = build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=TODAY)
        usd = get_monthly_check_snapshot(db, ctx=usd_ctx, today=TODAY, settings=CLEAN_SETTINGS)
        assert usd["reporting_currency"] == "USD" and usd["fx_rate"] == FX_RATE
        assert usd["ratio_management"]["status"]["denominator"]["effective_denominator"] == pytest.approx(
            cny["ratio_management"]["status"]["denominator"]["effective_denominator"] / FX_RATE, abs=0.05
        )
        assert usd["watchers"]["earmarks_reconciliation"]["unencumbered_cash"] == pytest.approx(
            cny["watchers"]["earmarks_reconciliation"]["unencumbered_cash"] / FX_RATE, abs=0.05
        )
    finally:
        db.close()


def test_empty_db_never_reports_ready(tmp_path):
    conn = DatabaseConnector(str(tmp_path / "mc_empty.duckdb"))
    bootstrap_database(conn)
    try:
        snap = get_monthly_check_snapshot(conn, today=TODAY, settings=CLEAN_SETTINGS)
        cs = snap["checklist_summary"]
        assert cs["overall_status"] == "blocked_data" and cs["has_blockers"] is True and cs["data_ready"] is False
        assert {"no_coverage_data", "sources_unknown", "denominator_unavailable", "valuation_gate_incomplete"} <= set(cs["blocker_reasons"])
    finally:
        conn.close()


def test_truth_table_waiting_grace_vs_overdue_vs_far_behind_and_done(tmp_path):
    db = _seed_ready_db(tmp_path, today=TODAY)
    try:
        # 1. Grace window: coverage_end = Oct 31, today = Dec 10 -> Nov waiting, overdue_after = Dec 15 (NOT overdue)
        db.execute("UPDATE investment_twr_source SET coverage_end = ?, frozen_coverage_end = ? WHERE id = 1",
                   [date(2026, 10, 31), date(2026, 10, 31)])
        s_grace = get_monthly_check_snapshot(db, today=date(2026, 12, 10), settings=CLEAN_SETTINGS)
        cs = s_grace["checklist_summary"]
        assert cs["month_end_state"] == "waiting" and cs["month_end_waiting_incomplete"] is True
        assert cs["month_end_overdue"] is False and cs["data_ready"] is False
        assert "month_end_overdue" not in cs["blocker_reasons"] and cs["overall_status"] == "attention_needed"

        # 2. Past 15d grace: today = Dec 20 -> month_end_overdue -> blocked_data
        db.execute("INSERT OR IGNORE INTO fx_daily VALUES (?, 'USDCNY', ?, 'test')", [date(2026, 12, 20), FX_RATE])
        _seed_d1_all_pass_update(db, date(2026, 12, 19))
        s_overdue = get_monthly_check_snapshot(db, today=date(2026, 12, 20), settings=CLEAN_SETTINGS)
        assert s_overdue["checklist_summary"]["month_end_overdue"] is True
        assert "month_end_overdue" in s_overdue["checklist_summary"]["blocker_reasons"]
        assert s_overdue["checklist_summary"]["overall_status"] == "blocked_data"

        # 3. Far behind (>6 months): coverage_end = 2025-12-31 -> all months queued, no waiting month
        db.execute("UPDATE investment_twr_source SET coverage_end = ?, frozen_coverage_end = ? WHERE id = 1",
                   [date(2025, 12, 31), date(2025, 12, 31)])
        s_far = get_monthly_check_snapshot(db, today=TODAY, settings=CLEAN_SETTINGS)
        assert "coverage_far_behind" in s_far["checklist_summary"]["blocker_reasons"]
        assert s_far["intake_and_freshness"]["coverage"]["queued_open_count"] > 0
        assert s_far["checklist_summary"]["overall_status"] == "blocked_data"
    finally:
        db.close()


def _seed_d1_all_pass_update(conn: DatabaseConnector, as_of: date) -> None:
    conn.execute("DELETE FROM valuation_d1_snapshots")
    _seed_d1_all_pass(conn, as_of)


def test_truth_table_attention_triggers_never_false_ready(tmp_path):
    db = _seed_ready_db(tmp_path)
    try:
        # Active profile with no targets -> unexempted_drifting_count is None -> attention_needed
        db.execute("DELETE FROM risk_profile_allocations")
        s_no_tgt = get_monthly_check_snapshot(db, today=TODAY, settings=CLEAN_SETTINGS)
        assert s_no_tgt["checklist_summary"]["unexempted_drifting_count"] is None
        assert s_no_tgt["checklist_summary"]["overall_status"] == "attention_needed"

        # Restore targets, remove valuation snapshot -> valuation_not_assessed_count > 0 -> attention_needed
        pid = int(db.execute("SELECT id FROM risk_profiles WHERE is_active = TRUE ORDER BY id LIMIT 1").fetchone()[0])
        eq_id = int(db.execute("SELECT id FROM taxonomy_classes WHERE name = 'US Equity'").fetchone()[0])
        cash_id = int(db.execute("SELECT id FROM taxonomy_classes WHERE name = 'Cash Deposit'").fetchone()[0])
        db.execute("INSERT INTO risk_profile_allocations VALUES (601, ?, ?, 80.0), (602, ?, ?, 20.0)", [pid, eq_id, pid, cash_id])
        db.execute("DELETE FROM valuation_snapshots")
        s_unassessed = get_monthly_check_snapshot(db, today=TODAY, settings=CLEAN_SETTINGS)
        assert s_unassessed["checklist_summary"]["valuation_not_assessed_count"] == 1
        assert s_unassessed["checklist_summary"]["overall_status"] == "attention_needed"

        # Restore valuation snapshot, add oversized earmark -> negative unencumbered_cash -> attention_needed
        db.execute(
            "INSERT INTO valuation_snapshots (snapshot_date, ticker, display_name, row_kind, asset_id, "
            "asset_class, pe_ttm, pe_ttm_pct, pct_years, valuation_signal, signal_basis) "
            "VALUES (?, 'DEMO_EQ_A', 'Demo Equity A', 'holding', 'DEMO_EQ_A', 'US_STOCK', 15.0, 40.0, 10, 'FAIR', 'test')",
            [TODAY - timedelta(days=1)],
        )
        now = datetime(TODAY.year, TODAY.month, TODAY.day, 12, 0, 0)
        db.execute(
            "INSERT INTO cash_earmarks (name, purpose, category, allocation_mode, amount, currency, status, created_at, updated_at) "
            "VALUES ('Large Pool', 'Deployment', 'deployment_pool', 'fixed_amount', 150000, 'CNY', 'active', ?, ?)",
            [now, now],
        )
        s_neg_cash = get_monthly_check_snapshot(db, today=TODAY, settings=CLEAN_SETTINGS)
        assert s_neg_cash["watchers"]["earmarks_reconciliation"]["unencumbered_cash"] < 0
        assert s_neg_cash["checklist_summary"]["overall_status"] == "attention_needed"
    finally:
        db.close()


def test_section_and_subqueue_isolation_plus_total_failure(tmp_path):
    db = _seed_ready_db(tmp_path)
    try:
        # 1. Single top-level failure preserves blocker_reasons from other sections
        db.execute("DELETE FROM valuation_d1_snapshots")  # triggers valuation_gate_incomplete blocker
        with patch("src.services.monthly_check._build_watchers", side_effect=RuntimeError("secret detail")):
            snap = get_monthly_check_snapshot(db, today=TODAY, settings=CLEAN_SETTINGS)
        assert snap["watchers"] is None
        assert snap["ratio_management"] is not None
        assert snap["failed_sections"] == [{"section": "watchers", "error_type": "RuntimeError"}]
        assert snap["checklist_summary"]["partial"] is True
        assert snap["checklist_summary"]["overall_status"] == "partial_error"
        assert snap["checklist_summary"]["has_blockers"] is True
        assert "valuation_gate_incomplete" in snap["checklist_summary"]["blocker_reasons"]
        assert "secret detail" not in json.dumps(snap)

        # 2. Single sub-queue failure inside decisions_queue keeps sibling sub-queues intact
        with patch("src.services.monthly_check._build_overvalued", side_effect=ValueError("boom")):
            snap_sub = get_monthly_check_snapshot(db, today=TODAY, settings=CLEAN_SETTINGS)
        dq = snap_sub["decisions_queue"]
        assert dq is not None and dq["overvalued"] is None
        assert dq["loss_reviews"] is not None and dq["awaiting_verdict"] is not None
        assert snap_sub["checklist_summary"]["decisions_required_count"] is None
        assert snap_sub["failed_sections"] == [{"section": "decisions_overvalued", "error_type": "ValueError"}]

        # 3. All 3 sub-queues fail -> decisions_queue is None & recorded as top-level section
        with (
            patch("src.services.monthly_check._build_overvalued", side_effect=RuntimeError("a")),
            patch("src.services.monthly_check._build_loss_reviews", side_effect=RuntimeError("b")),
            patch("src.services.monthly_check._build_awaiting_verdict", side_effect=RuntimeError("c")),
        ):
            snap_dq = get_monthly_check_snapshot(db, today=TODAY, settings=CLEAN_SETTINGS)
        assert snap_dq["decisions_queue"] is None
        assert snap_dq["failed_sections"] == [{"section": "decisions_queue", "error_type": "RuntimeError"}]

        # 4. All 5 top-level sections fail -> raises (Rule 12)
        with (
            patch("src.services.monthly_check._build_intake_and_freshness", side_effect=RuntimeError("1")),
            patch("src.services.monthly_check._build_ratio_management", side_effect=RuntimeError("2")),
            patch("src.services.monthly_check._build_valuation", side_effect=RuntimeError("3")),
            patch("src.services.monthly_check._build_watchers", side_effect=RuntimeError("4")),
            patch("src.services.monthly_check._build_overvalued", side_effect=RuntimeError("5a")),
            patch("src.services.monthly_check._build_loss_reviews", side_effect=RuntimeError("5b")),
            patch("src.services.monthly_check._build_awaiting_verdict", side_effect=RuntimeError("5c")),
        ):
            with pytest.raises(RuntimeError):
                get_monthly_check_snapshot(db, today=TODAY, settings=CLEAN_SETTINGS)
    finally:
        db.close()


def test_awaiting_verdict_due_first_ordering_cap_and_non_overdue_loss_reviews(tmp_path):
    db = _seed_ready_db(tmp_path)
    try:
        # Insert 25 awaiting trade_logs: 3 due (>30d old) and 22 recent awaiting (<30d old)
        for idx in range(1, 26):
            is_due = idx <= 3
            log_d = date(2026, 7, idx) if is_due else date(2026, 11, 18) + timedelta(days=idx - 4)
            db.execute(
                "INSERT INTO trade_logs (id, log_date, asset_id, asset_name, action, amount, currency, "
                "decision_reason, suggestion_source, verification_status) "
                "VALUES (?, ?, ?, ?, 'BUY', 10000, 'CNY', 'Monthly check test', 'analyze', 'unmatched')",
                [100 + idx, log_d, f"DEMO_EQ_{idx}", f"Demo {idx}"],
            )
        # Insert 1 fresh open loss review (days_open=1, NOT overdue) + 1 ruled recheck_due review
        db.execute(
            "INSERT INTO value_trap_reviews (id, asset_id, asset_name, status, trigger_threshold_pct, "
            "unrealized_return_pct, opened_at) VALUES (1, 'DEMO_EQ_A', 'Demo Equity A', 'open', -15.0, -20.0, ?)",
            [datetime(2026, 12, 9, 10, 0, 0)],
        )
        db.execute(
            "INSERT INTO value_trap_reviews (id, asset_id, asset_name, status, trigger_threshold_pct, "
            "unrealized_return_pct, ruling, next_review_date, opened_at, last_reviewed_at) "
            "VALUES (2, 'DEMO_CASH_A', 'Demo Cash A', 'ruled', -15.0, -18.0, 'hold', ?, ?, ?)",
            [date(2026, 12, 5), datetime(2026, 10, 1, 10, 0, 0), datetime(2026, 10, 5, 10, 0, 0)],
        )

        snap = get_monthly_check_snapshot(db, today=TODAY, settings=CLEAN_SETTINGS)
        av = snap["decisions_queue"]["awaiting_verdict"]
        assert av["truncated"] is True
        assert len(av["items"]) == 20
        assert av["counts"]["due_for_verdict"] == 3
        assert av["counts"]["awaiting_verdict"] == 25
        # First 3 are 'due' in oldest-date ASC order, followed by 'awaiting' oldest-date ASC
        assert [i["verdict_status"] for i in av["items"][:4]] == ["due", "due", "due", "awaiting"]
        assert [i["log_date"] for i in av["items"][:3]] == ["2026-07-01", "2026-07-02", "2026-07-03"]
        assert av["items"][3]["log_date"] == "2026-11-18"

        lr = snap["decisions_queue"]["loss_reviews"]
        assert lr["counts"] == {"open": 1, "overdue": 0, "due_for_recheck": 1}
        assert {i["id"] for i in lr["items"]} == {1, 2}
        open_row = next(i for i in lr["items"] if i["id"] == 1)
        assert open_row["days_open"] == 1 and open_row["status"] == "open"
    finally:
        db.close()


def test_intake_missing_table_catalog_exception_vs_runtime_error(tmp_path):
    db = _seed_ready_db(tmp_path)
    try:
        with patch("src.services.monthly_check.get_latest_intake_run", side_effect=duckdb.CatalogException("missing")):
            snap = get_monthly_check_snapshot(db, today=TODAY, settings=CLEAN_SETTINGS)
        assert snap["intake_and_freshness"]["latest_intake_run"] is None
        assert snap["failed_sections"] == []

        with patch("src.services.monthly_check.get_latest_intake_run", side_effect=RuntimeError("db broken")):
            snap_err = get_monthly_check_snapshot(db, today=TODAY, settings=CLEAN_SETTINGS)
        assert snap_err["intake_and_freshness"] is None
        assert snap_err["failed_sections"] == [{"section": "intake_and_freshness", "error_type": "RuntimeError"}]
    finally:
        db.close()


def test_settings_none_falls_back_to_load_config_and_done_waiting_is_attention_needed(tmp_path):
    db = _seed_ready_db(tmp_path)
    try:
        with patch("src.services.monthly_check.load_config", return_value=CLEAN_SETTINGS) as mock_cfg:
            snap = get_monthly_check_snapshot(db, today=TODAY, settings=None)
        mock_cfg.assert_called_once()
        assert snap["checklist_summary"]["overall_status"] == "ready"

        # Waiting month with done == total (all inputs satisfied, awaiting sync): still attention_needed, never ready
        fake_cov = {
            "frozen_end": "2026-10-31",
            "coverage_end": "2026-10-31",
            "next_month": "2026-11-01",
            "blockers": [],
            "month_end": {
                "reviewed_through": "2026-10-31",
                "included_through": "2026-10-31",
                "months": [
                    {
                        "month": "2026-11", "end": "2026-11-30", "state": "waiting",
                        "overdue": True, "overdue_after": "2026-12-15", "done": 4, "total": 4,
                        "inputs": [
                            {"code": "fs_row", "done": True, "latest_date": "2026-11-30", "needed_through": "2026-11-30",
                             "action": "upload_reader:financial_summary"},
                            {"code": "ttfund", "done": True, "latest_date": "2026-11-30", "needed_through": "2026-11-30",
                             "evidence": "units_check", "units_check": {"ok": True}, "action": "upload_reader:cn_fund"},
                            {"code": "source", "source": "Schwab", "source_system": "Schwab_CSV", "done": True,
                             "latest_date": "2026-11-30", "needed_through": "2026-11-30", "action": "upload_reader:schwab"},
                            {"code": "source", "source": "IBKR", "source_system": "Broker_IBKR", "done": True,
                             "latest_date": "2026-11-30", "needed_through": "2026-11-30", "action": "upload_reader:ibkr"},
                            {"code": "reviews", "done": True, "count": 2, "action": "confirm_reviews"},
                        ],
                    },
                ],
            },
        }
        with patch("src.services.monthly_check.coverage_status", return_value=fake_cov):
            snap_done = get_monthly_check_snapshot(db, today=date(2026, 12, 20), settings=CLEAN_SETTINGS)
        cs = snap_done["checklist_summary"]
        assert cs["month_end_state"] == "waiting"
        assert cs["month_end_waiting_incomplete"] is False
        assert cs["month_end_overdue"] is False
        assert cs["data_ready"] is True
        assert cs["overall_status"] == "attention_needed"
        # B1: source, source_system, and count must survive input serialization
        inputs = snap_done["intake_and_freshness"]["coverage"]["current_month_item"]["inputs"]
        src_entries = [(i["source"], i["source_system"]) for i in inputs if i["code"] == "source"]
        assert src_entries == [("Schwab", "Schwab_CSV"), ("IBKR", "Broker_IBKR")]
        rev_entry = next(i for i in inputs if i["code"] == "reviews")
        assert rev_entry["count"] == 2
        ttf_entry = next(i for i in inputs if i["code"] == "ttfund")
        assert ttf_entry["evidence"] == "units_check" and ttf_entry["units_check"] == {"ok": True}
    finally:
        db.close()
