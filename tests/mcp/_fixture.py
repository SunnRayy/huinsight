"""Shared deterministic synthetic DuckDB fixture for MCP and Scenario Pack tests."""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Optional

from src.database.connector import DatabaseConnector
from src.database.schema import bootstrap_database
from src.services.light_ledger.clock import app_today

FX_RATE = 6.80
HKD_FX_RATE = 0.87


def _template_db(work: Path) -> Path:
    template = os.environ.get("UIS_TEST_TEMPLATE_DB")
    if template and os.path.isfile(template):
        return Path(template)
    target = work / "template_mcp.duckdb"
    if not target.exists():
        seed_profile = os.environ.pop("UIS_SEED_PROFILE", None)
        with DatabaseConnector(str(target)) as conn:
            with contextlib.redirect_stdout(io.StringIO()):
                bootstrap_database(conn)
        if seed_profile is not None:
            os.environ["UIS_SEED_PROFILE"] = seed_profile
    return target


def seed_mcp_fixture(
    db: DatabaseConnector,
    *,
    today: Optional[date] = None,
    with_rates: bool = True,
    with_missing_native: bool = False,
) -> date:
    """Seed round synthetic holdings, FX, D1, ratios, and V235 watchers anchored to ``today``."""
    on = today or app_today()
    now_dt = datetime(on.year, on.month, on.day, 10, 0, 0)
    prev_day = on - timedelta(days=2)

    if with_rates:
        rows = []
        for offset in range(10):
            day = on - timedelta(days=offset)
            rows.append((day, "USDCNY", FX_RATE, "FRED:DEXCHUS"))
            rows.append((day, "HKDCNY", HKD_FX_RATE, "FRED:DEXHKUS"))
        db.executemany("INSERT INTO fx_daily VALUES (?, ?, ?, ?)", rows)

    # Taxonomy + active risk profile: match existing bootstrap taxonomy classes by name alone
    # so sub-classes (US Equity, CN Equity, Property) and root classes (Cash) are never duplicated.
    for tid, name, name_cn, is_rebal, order in (
        (101, "US Equity", "美股", True, 1),
        (102, "CN Equity", "A股", True, 2),
        (103, "Cash", "现金", True, 3),
        (104, "Property", "房产", False, 4),
    ):
        exists = db.execute(
            "SELECT id FROM taxonomy_classes WHERE name = ? LIMIT 1",
            [name],
        ).fetchone()
        if exists is None:
            db.execute(
                "INSERT INTO taxonomy_classes (id, name, name_cn, parent_id, level, sort_order, is_rebalanceable) "
                "VALUES (?, ?, ?, NULL, 0, ?, ?)",
                [tid, name, name_cn, order, is_rebal],
            )

    db.execute("UPDATE risk_profiles SET is_active = FALSE")
    db.execute(
        "INSERT INTO risk_profiles (id, name, name_en, is_active, description) "
        "VALUES (901, 'MCP Balanced', 'MCP Balanced', TRUE, 'Synthetic test profile') ON CONFLICT DO NOTHING"
    )
    us_id = db.execute("SELECT id FROM taxonomy_classes WHERE name = 'US Equity' LIMIT 1").fetchone()[0]
    cn_id = db.execute("SELECT id FROM taxonomy_classes WHERE name = 'CN Equity' LIMIT 1").fetchone()[0]
    cash_id = db.execute("SELECT id FROM taxonomy_classes WHERE name = 'Cash' LIMIT 1").fetchone()[0]
    for aid, cid, pct in ((9011, us_id, 50.0), (9012, cn_id, 30.0), (9013, cash_id, 20.0)):
        db.execute(
            "INSERT INTO risk_profile_allocations (id, profile_id, class_id, target_pct) "
            "VALUES (?, 901, ?, ?) ON CONFLICT DO NOTHING",
            [aid, cid, pct],
        )

    # Asset registry
    registry = [
        ("DEMO_EQ_A", "ACME Broad Index ETF", "US Equity", True),
        ("DEMO_FUND_B", "Demo CSI Index Fund", "CN Equity", True),
        ("DEMO_CASH_A", "Treasury Money Fund", "Cash", True),
        ("DEMO_SOLD_C", "Closed Demo Equity", "CN Equity", True),
        ("Property_DEMO", "Demo Residence", "Property", False),
    ]
    if with_missing_native:
        registry.append(("DEMO_NONAT_USD", "Unfilled Native USD ETF", "US Equity", True))
    for cid, name, cls, rebal in registry:
        db.execute(
            "INSERT INTO asset_registry (canonical_id, display_name, asset_class, is_rebalanceable) "
            "VALUES (?, ?, ?, ?)",
            [cid, name, cls, rebal],
        )

    # Holdings (CNY stored market_value, USD native + fx_rate)
    holdings = [
        # 500 shares @ $100 = $50,000 -> ¥340,000; cost $80/sh -> $40,000 -> ¥272,000
        (on, "DEMO_EQ_A", "ACME Broad Index ETF", 500.0, 80.0, 100.0, 340000.0, "USD", "Schwab", "Schwab_CSV", False, 50000.0, FX_RATE),
        # 100,000 units @ ¥2.00 = ¥200,000; cost ¥1.80 -> ¥180,000
        (on, "DEMO_FUND_B", "Demo CSI Index Fund", 100000.0, 1.80, 2.00, 200000.0, "CNY", "TTFund", "CN_Fund_Excel", False, 200000.0, 1.0),
        # Cash ¥100,000
        (on, "DEMO_CASH_A", "Treasury Money Fund", 100000.0, 1.0, 1.0, 100000.0, "CNY", "Bank", "Financial_Summary_Excel", False, 100000.0, 1.0),
        # Non-rebalanceable Property ¥500,000
        (on, "Property_DEMO", "Demo Residence", 1.0, 450000.0, 500000.0, 500000.0, "CNY", "Property", "Financial_Summary_Excel", False, 500000.0, 1.0),
    ]
    if with_missing_native:
        holdings.append(
            (on, "DEMO_NONAT_USD", "Unfilled Native USD ETF", 10.0, 100.0, 120.0, 8160.0, "USD", "IBKR", "Broker_IBKR", False, None, FX_RATE)
        )
    db.executemany(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
        "market_price_unit, market_value, currency, account, source_system, is_shadow, "
        "market_value_native, fx_rate, price_source, price_updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'live', ?)",
        [(*row, now_dt) for row in holdings],
    )

    # Transactions (including a closed realized gain on DEMO_SOLD_C: buy 5,000 -> sell 6,000 = +1,000 CNY)
    db.execute(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
        "price_unit, amount_net, source_system, currency, is_provisional) "
        "VALUES (?, 'DEMO_EQ_A', 'ACME Broad Index ETF', 'buy', 500, 80.0, -40000.0, 'Schwab_CSV', 'USD', FALSE)",
        [on - timedelta(days=90)],
    )
    db.execute(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
        "price_unit, amount_net, source_system, currency, is_provisional) "
        "VALUES (?, 'DEMO_FUND_B', 'Demo CSI Index Fund', 'buy', 100000, 1.80, -180000.0, 'CN_Fund_Excel', 'CNY', FALSE)",
        [on - timedelta(days=60)],
    )
    db.execute(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
        "price_unit, amount_net, source_system, currency, is_provisional) "
        "VALUES (?, 'DEMO_SOLD_C', 'Closed Demo Equity', 'buy', 100, 50.0, -5000.0, 'CN_Fund_Excel', 'CNY', FALSE)",
        [on - timedelta(days=80)],
    )
    db.execute(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
        "price_unit, amount_net, source_system, currency, is_provisional) "
        "VALUES (?, 'DEMO_SOLD_C', 'Closed Demo Equity', 'sell', 100, 60.0, 6000.0, 'CN_Fund_Excel', 'CNY', FALSE)",
        [on - timedelta(days=30)],
    )
    db.execute(
        "INSERT INTO investment_twr_source (id, coverage_start, coverage_end, quality, source_sha256) "
        "VALUES (1, ?, ?, 'test', 'sha-demo')",
        [on - timedelta(days=180), on],
    )

    # V232 Denominator & Ratio group
    db.execute(
        "INSERT INTO portfolio_denominator_settings (id, mode, fixed_amount, fixed_currency, linked_asset_ids_json, notes, updated_at) "
        "VALUES (1, 'fixed_amount', 40000.00, 'CNY', NULL, 'Synthetic EF', ?)",
        [now_dt],
    )
    db.execute(
        "INSERT INTO ratio_groups (group_key, name, name_cn, match_asset_ids_json, match_classes_json, "
        "target_pct, buy_below_pct, sell_above_pct, rounding_step, sort_order, created_at, updated_at) "
        "VALUES ('core_equity', 'Core Equity', '核心股票', '[\"DEMO_EQ_A\"]', '[]', 50.00, 45.00, 55.00, 100.00, 0, ?, ?)",
        [now_dt, now_dt],
    )

    # V231 D1 snapshot + anchor
    db.execute(
        "INSERT INTO valuation_d1_snapshots (series_key, as_of_date, window_start, window_end, pe_ttm, percentile, "
        "count_le, sample_count, actual_years, first_date, near_decision_lines_json, calendar_diagnostics_json, "
        "data_source, latest_point_source, gap_missing_days, unusable_reason, fetched_at, status, error_code, attempted_at) "
        "VALUES ('csi_000300', ?, ?, ?, 12.50, 45.00, 900, 2000, 10.0, ?, '[]', '{}', 'csindex', 'csindex', 0, NULL, ?, 'ok', NULL, ?)",
        [prev_day, prev_day - timedelta(days=3650), prev_day, prev_day - timedelta(days=3650), now_dt, now_dt],
    )
    db.execute(
        "INSERT INTO valuation_anchors (ticker, metric, invalidation_threshold, recovery_threshold, historical_median, "
        "manual_denominator, denominator_as_of, notes, created_at, updated_at, auto_price, auto_price_date, "
        "auto_currency, auto_financial_currency, auto_denominator, auto_denominator_as_of, auto_share_class_ratio, "
        "auto_sec_check, auto_status, auto_attempted_at) "
        "VALUES ('ACME', 'pb_ratio', 3.0000, 1.5000, 2.0000, 50.0000, ?, 'Demo anchor', ?, ?, 100.0000, ?, 'USD', 'USD', "
        "50.0000, ?, 1, 'matched', 'ok', ?)",
        [prev_day, now_dt, now_dt, prev_day, prev_day, now_dt],
    )

    # V235 Watchers (active + terminal rows for active vs all tests)
    db.execute(
        "INSERT INTO obligations (title, category, due_date, remind_days_before, status, asset_id, created_at, updated_at) "
        "VALUES ('Quarterly Tax Reserve', 'hard_deadline', ?, 14, 'active', 'DEMO_CASH_A', ?, ?)",
        [on + timedelta(days=5), now_dt, now_dt],
    )
    db.execute(
        "INSERT INTO obligations (title, category, due_date, remind_days_before, status, completed_at, created_at, updated_at) "
        "VALUES ('Closed Task', 'system_task', ?, 14, 'completed', ?, ?, ?)",
        [on - timedelta(days=10), now_dt, now_dt, now_dt],
    )
    db.execute(
        "INSERT INTO cash_earmarks (name, purpose, category, allocation_mode, amount, currency, status, created_at, updated_at) "
        "VALUES ('Dry Powder Pool', 'Staged equity buy', 'deployment_pool', 'fixed_amount', 20000.00, 'CNY', 'active', ?, ?)",
        [now_dt, now_dt],
    )
    db.execute(
        "INSERT INTO asset_theses (asset_id, thesis_summary, invalidation_criteria, exit_plan, next_review_date, "
        "review_cadence_days, anchor_ticker, status, created_at, updated_at) "
        "VALUES ('DEMO_EQ_A', 'Broad index compounding', 'Tracking error > 1%', 'Trim above band', ?, 90, 'ACME', 'active', ?, ?)",
        [on - timedelta(days=1), now_dt, now_dt],
    )
    db.execute(
        "INSERT INTO deviation_exemptions (asset_class, direction, max_exempt_drift_pp, reason_code, reason_note, "
        "expires_on, is_active, created_at, updated_at) "
        "VALUES ('Cash', 'overweight', 15.00, 'dry_powder_deployment', 'Active staged pool', ?, TRUE, ?, ?)",
        [on + timedelta(days=60), now_dt, now_dt],
    )
    db.execute(
        "INSERT INTO deviation_exemptions (asset_class, direction, max_exempt_drift_pp, reason_code, reason_note, "
        "expires_on, is_active, created_at, updated_at) "
        "VALUES ('Equity', 'overweight', 10.00, 'strategic_transition', 'Expired transition', ?, TRUE, ?, ?)",
        [on - timedelta(days=5), now_dt, now_dt],
    )
    db.execute(
        "INSERT INTO valuation_reviews (asset_id, asset_name, trigger_source, trigger_metric, trigger_value, "
        "trigger_percentile, status, opened_at) "
        "VALUES ('DEMO_EQ_A', 'ACME Broad Index ETF', 'valuation_high', 'pe_ttm', 28.0, 92.0, 'open', ?)",
        [now_dt],
    )
    db.execute(
        "INSERT INTO valuation_reviews (asset_id, asset_name, trigger_source, status, opened_at, resolved_at) "
        "VALUES ('DEMO_FUND_B', 'Demo CSI Index Fund', 'valuation_high', 'resolved_cooled', ?, ?)",
        [now_dt - timedelta(days=20), now_dt - timedelta(days=2)],
    )
    db.execute(
        "INSERT INTO strategy_memos (memo_date, title, strategic_bias, key_directives) "
        "VALUES (?, 'Q4 Discipline Memo', 'neutral', ?)",
        [prev_day, json.dumps(["Keep emergency fund isolated", "Follow D1 valuation gates"])],
    )
    db.execute(
        "INSERT INTO trade_logs (id, log_date, asset_id, asset_name, action, price, quantity, amount, currency, "
        "decision_reason, verification_status) "
        "VALUES (101, ?, 'DEMO_EQ_A', 'ACME Broad Index ETF', 'BUY', 100.0, 10, 1000.0, 'USD', 'Rebalance', 'pending')",
        [prev_day],
    )
    return on


def build_mcp_db(
    work: Path,
    *,
    name: str = "mcp_test.duckdb",
    today: Optional[date] = None,
    with_rates: bool = True,
    with_missing_native: bool = False,
) -> Path:
    work.mkdir(parents=True, exist_ok=True)
    db_path = work / name
    shutil.copyfile(_template_db(work), db_path)
    with DatabaseConnector(str(db_path)) as conn:
        seed_mcp_fixture(conn, today=today, with_rates=with_rates, with_missing_native=with_missing_native)
    return db_path
