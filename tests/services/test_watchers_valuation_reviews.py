"""Unit tests for latest_snapshots.py & src/services/watchers/valuation_reviews.py (rules-and-watchers.md A6, R5)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.valuation import anchors as anchors_svc, d1_service
from src.services.valuation.latest_snapshots import get_latest_valuation_snapshots
from src.services.watchers import (
    WatcherConflictError,
    theses,
    valuation_reviews as svc,
)

TODAY = date(2026, 6, 15)


@pytest.fixture
def db(tmp_path):
    with DatabaseConnector(str(tmp_path / "val_reviews.duckdb")) as conn:
        initialize_schema(conn)
        conn.run_migrations()
        yield conn


def _add_holding(db, asset_id: str, asset_class: str, qty: float = 100.0, mv: float = 50000.0):
    db.execute(
        "INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?) "
        "ON CONFLICT (canonical_id) DO NOTHING", [asset_id, asset_id, asset_class]
    )
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, "
        "currency, source_system, is_shadow) VALUES (?, ?, ?, ?, ?, 'CNY', 'Manual', FALSE)",
        [TODAY, asset_id, asset_id, qty, mv],
    )


def _add_snap(
    db, *, snap_date: date, ticker: str, row_kind: str = "holding", asset_id: str | None = None,
    asset_class: str = "US_STOCK", signal: str = "HIGH", pe_ttm: float | None = None,
    pe_fwd: float | None = 30.0, pe_ttm_pct: float | None = None, pe_fwd_pct: float | None = 85.0,
    linked_ticker: str | None = None,
):
    db.execute(
        "INSERT INTO valuation_snapshots (snapshot_date, ticker, display_name, row_kind, linked_ticker, "
        "asset_id, asset_class, pe_ttm, pe_forward, pe_ttm_pct, pe_fwd_pct, pct_years, valuation_signal) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 10, ?)",
        [snap_date, ticker, ticker, row_kind, linked_ticker, asset_id, asset_class,
         pe_ttm, pe_fwd, pe_ttm_pct, pe_fwd_pct, signal],
    )


def test_latest_snapshots_scrubs_nan_and_preserves_canonical_staleness(db):
    _add_holding(db, "US_ETF_VOO", "US Equity")
    _add_snap(
        db, snap_date=TODAY, ticker="VOO", asset_id="US_ETF_VOO", asset_class="US_ETF",
        signal="HIGH", pe_fwd=25.0, pe_fwd_pct=88.0,
    )
    # S&P500 canonical tracked_index is stale (>14d old & behind latest tracked_index run)
    _add_snap(
        db, snap_date=TODAY - timedelta(days=20), ticker="S&P500", row_kind="tracked_index",
        asset_class="US_INDEX", signal="HIGH", pe_ttm=26.0, pe_fwd=None, pe_ttm_pct=91.0, pe_fwd_pct=None,
    )
    _add_snap(
        db, snap_date=TODAY, ticker="Nasdaq100", row_kind="tracked_index",
        asset_class="US_INDEX", signal="FAIR", pe_ttm=28.0, pe_fwd=None, pe_ttm_pct=55.0, pe_fwd_pct=None,
    )

    snaps = get_latest_valuation_snapshots(db, today=TODAY)
    voo = next(r for r in snaps if r["ticker"] == "VOO")
    # No NaN values survive scrubbing
    for v in voo.values():
        assert not (isinstance(v, float) and v != v)
    assert voo["signal_source_series"] == "S&P500"
    assert voo["canonical_is_stale"] is True

    # Because canonical S&P500 is stale, VOO must evaluate as 'unknown' (not_assessed), NOT triggered!
    listed = svc.list_valuation_reviews(db, today=TODAY)
    assert listed["counts"]["unruled_high"] == 0 and listed["counts"]["not_assessed"] == 1


def test_universe_exclusions_cn_proxy_d1_and_watchlist_collision(db, monkeypatch):
    from src.services.watchers import _valuation_eval as val_eval

    # Excluded: cash_like, compliance (RSU_AMZN), ratio (ALTS_Paper_Gold), bond ETF (US_ETF_SGOV)
    for aid, cls in [("DEMO_CASH", "Cash Checking"), ("RSU_AMZN", "US Equity"),
                     ("ALTS_Paper_Gold", "Gold"), ("US_ETF_SGOV", "Fixed Income")]:
        _add_holding(db, aid, cls)
    _add_snap(db, snap_date=TODAY, ticker="SGOV", asset_id="US_ETF_SGOV", asset_class="US_BOND_ETF", signal="HIGH")
    _add_snap(db, snap_date=TODAY, ticker="AMZN", asset_id="RSU_AMZN", asset_class="US_STOCK", signal="HIGH")

    # Included 1: synthetic CN fund mapped via FUND_TO_INDEX_MAP -> 沪深300 (with D1 manual HIGH)
    monkeypatch.setitem(val_eval.FUND_TO_INDEX_MAP, "DEMO1", "沪深300")
    _add_holding(db, "CN_FUND_DEMO1", "CN Equity")
    _add_snap(
        db, snap_date=TODAY, ticker="DEMO1", asset_id="CN_FUND_DEMO1", asset_class="CN_FUND",
        signal="N/A", pe_fwd=None, pe_fwd_pct=None,
    )
    _add_snap(
        db, snap_date=TODAY, ticker="沪深300", row_kind="tracked_index", asset_class="CN_INDEX",
        signal="FAIR", pe_ttm=12.0, pe_fwd=None, pe_ttm_pct=50.0, pe_fwd_pct=None,
    )
    d1_service.set_manual_override(
        db, "csi_000300", pe_ttm=16.5, percentile=82.4, as_of_date=TODAY.isoformat(), source_label="Demo", today=TODAY
    )

    # Included 2: Watchlist overwrite collision (row_kind='watchlist', asset_id=NULL, matches US_STK_ACME by ticker)
    _add_holding(db, "US_STK_ACME", "US Equity")
    _add_snap(
        db, snap_date=TODAY, ticker="ACME", row_kind="watchlist", asset_id=None,
        asset_class="US_STOCK", signal="HIGH", pe_fwd=38.0, pe_fwd_pct=90.0,
    )

    out = svc.list_valuation_reviews(db, today=TODAY)
    triggered_ids = {r["asset_id"] for r in out["reviews"]}
    assert triggered_ids == {"CN_FUND_DEMO1", "US_STK_ACME"}
    csi = next(r for r in out["reviews"] if r["asset_id"] == "CN_FUND_DEMO1")
    assert csi["trigger_percentile"] == 82.4 and csi["trigger_source"] == "valuation_high"


def test_trigger_b_precedence_and_three_state_freshness(db):
    # Asset has BOTH valuation_high AND invalidated 1A anchor -> anchor_invalidated wins precedence!
    _add_holding(db, "US_STK_BRK/B", "US Equity")
    _add_snap(
        db, snap_date=TODAY, ticker="BRK-B", asset_id="US_STK_BRK/B", asset_class="US_STOCK",
        signal="HIGH", pe_fwd=25.0, pe_fwd_pct=88.0,
    )
    theses.upsert_asset_thesis(db, "US_STK_BRK/B", {
        "thesis_summary": "Compound book value", "invalidation_criteria": "PB >= 1.6", "anchor_ticker": "BRK/B",
    }, today=TODAY)
    anchors_svc.upsert_anchor(
        db, "BRK-B", "pb_ratio",
        {"invalidation_threshold": 1.6, "recovery_threshold": 1.2, "manual_denominator": 200.0,
         "denominator_as_of": (TODAY - timedelta(days=5)).isoformat()},
        today=TODAY,
    )
    db.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES ('BRK-B', ?, 340.0, 'test')", [TODAY])

    scan1 = svc.scan_valuation_reviews(db, today=TODAY)
    assert scan1["opened"] == 1
    row = svc.list_valuation_reviews(db, today=TODAY)["reviews"][0]
    assert (row["trigger_source"], row["trigger_metric"], row["status"]) == ("anchor_invalidated", "pb_ratio", "open")

    # Make both snapshot & anchor stale (>14d / stale price) -> unknown must NEVER auto-close open review!
    later = TODAY + timedelta(days=20)
    scan_unknown = svc.scan_valuation_reviews(db, today=later)
    assert (scan_unknown["resolved_cooled"], scan_unknown["not_assessed"]) == (0, 1)
    still_open = svc.list_valuation_reviews(db, today=later)["reviews"][0]
    assert (still_open["status"], still_open["live_state"], still_open["needs_decision"]) == ("open", "unknown", True)


def test_ruling_rearm_append_only_concurrent_idempotency_and_sold_cleanup(db):
    _add_holding(db, "US_STK_ACME", "US Equity")
    _add_snap(db, snap_date=TODAY, ticker="ACME", asset_id="US_STK_ACME", signal="HIGH", pe_fwd=30.0, pe_fwd_pct=80.0)

    # Scan opens review, then 1-click ruling via asset_id rules that open row in place (idempotent!)
    svc.scan_valuation_reviews(db, today=TODAY)
    ruled = svc.record_valuation_ruling(db, {
        "asset_id": "US_STK_ACME", "ruling": "hold_overvalued",
        "rationale": "Strong earnings momentum justifies holding through stretch",
        "next_review_date": (TODAY + timedelta(days=60)).isoformat(), "recheck_percentile_step": 5.0,
    }, today=TODAY)
    assert (ruled["status"], ruled["ruled_percentile"], ruled["recheck_due"]) == ("ruled", 80.0, False)

    # Re-ruling while not due -> 409 valuation_review_not_due
    with pytest.raises(WatcherConflictError) as exc:
        svc.record_valuation_ruling(db, {
            "review_id": ruled["id"], "ruling": "pause_buying", "rationale": "Duplicate early attempt"
        }, today=TODAY)
    assert exc.value.code == "valuation_review_not_due"

    # Different metric escalation (pb_ratio 95%) must NOT trigger percentile_escalated
    db.execute(
        "UPDATE valuation_snapshots SET pe_fwd_pct = NULL, pb_ratio = 8.0, pb_pct = 95.0 WHERE ticker = 'ACME'"
    )
    assert svc.list_valuation_reviews(db, today=TODAY)["reviews"][0]["recheck_due"] is False

    # Same metric escalation (+5pp -> 85.0%) triggers percentile_escalated
    db.execute("UPDATE valuation_snapshots SET pe_fwd_pct = 85.0, pb_pct = NULL WHERE ticker = 'ACME'")
    escalated = svc.list_valuation_reviews(db, today=TODAY)["reviews"][0]
    assert (escalated["recheck_due"], escalated["recheck_reason"]) == (True, "percentile_escalated")

    # Re-ruling appends a NEW row preserving audit history!
    ruled2 = svc.record_valuation_ruling(db, {
        "review_id": ruled["id"], "ruling": "start_trim_review",
        "rationale": "Escalated 5pp further; begin phased trim evaluation",
    }, today=TODAY)
    assert ruled2["id"] != ruled["id"] and ruled2["ruled_percentile"] == 85.0
    assert db.execute("SELECT COUNT(*) FROM valuation_reviews WHERE asset_id = 'US_STK_ACME'").fetchone()[0] == 2

    # Anchor escalation re-arms even before next_review_date
    anchors_svc.upsert_anchor(
        db, "ACME", "pb_ratio",
        {"invalidation_threshold": 5.0, "recovery_threshold": 2.0, "manual_denominator": 10.0,
         "denominator_as_of": (TODAY - timedelta(days=5)).isoformat()},
        today=TODAY,
    )
    db.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES ('ACME', ?, 60.0, 'test')", [TODAY])
    latest = next(r for r in svc.list_valuation_reviews(db, today=TODAY)["reviews"] if r["id"] == ruled2["id"])
    assert (latest["recheck_due"], latest["recheck_reason"]) == (True, "anchor_escalated")

    # Empty-holdings guard: if all holdings vanish, scan resolves NOTHING
    db.execute("UPDATE holdings SET quantity = 0, market_value = 0")
    assert svc.scan_valuation_reviews(db, today=TODAY)["resolved_sold"] == 0

    # Sell ACME while another holding remains -> ruled rows become resolved_sold (preserving ruling/rationale!)
    _add_holding(db, "US_STK_OTHER", "US Equity")
    sold_scan = svc.scan_valuation_reviews(db, today=TODAY)
    assert sold_scan["resolved_sold"] == 2
    saved = db.execute(
        "SELECT status, ruling, rationale FROM valuation_reviews WHERE id = ?", [ruled2["id"]]
    ).fetchone()
    assert saved[0] == "resolved_sold" and saved[1] == "start_trim_review" and saved[2] is not None


def test_b1_stale_trigger_a_with_fresh_clear_anchor_stays_unknown(db):
    """B1: Trigger A unknown (stale) + Trigger B clear (fresh neutral) -> unknown; scan never closes open review."""
    _add_holding(db, "US_STK_ACME", "US Equity")
    # Open a valuation_high review on TODAY first
    _add_snap(db, snap_date=TODAY, ticker="ACME", asset_id="US_STK_ACME", signal="HIGH", pe_fwd=32.0, pe_fwd_pct=88.0)
    assert svc.scan_valuation_reviews(db, today=TODAY)["opened"] == 1

    # Advance 20d: snapshot is now >14d stale (unknown), while fresh 1A anchor is neutral (clear)
    later = TODAY + timedelta(days=20)
    anchors_svc.upsert_anchor(
        db, "ACME", "pb_ratio",
        {"invalidation_threshold": 5.0, "recovery_threshold": 2.0, "manual_denominator": 10.0,
         "denominator_as_of": (later - timedelta(days=5)).isoformat()},
        today=later,
    )
    db.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES ('ACME', ?, 30.0, 'test')", [later])

    listed = svc.list_valuation_reviews(db, today=later)
    assert listed["counts"]["not_assessed"] == 1
    assert listed["reviews"][0]["live_state"] == "unknown"
    scan_later = svc.scan_valuation_reviews(db, today=later)
    assert (scan_later["resolved_cooled"], scan_later["not_assessed"]) == (0, 1)
    assert svc.list_valuation_reviews(db, today=later)["reviews"][0]["status"] == "open"


def test_b2_two_rulings_set_is_latest_and_counts_accurately(db):
    """B2: Two rulings on same asset -> ruled_active=1, resolved=1, newest is_latest=True, older False."""
    _add_holding(db, "US_STK_ACME", "US Equity")
    _add_snap(db, snap_date=TODAY, ticker="ACME", asset_id="US_STK_ACME", signal="HIGH", pe_fwd=30.0, pe_fwd_pct=80.0)
    first = svc.record_valuation_ruling(db, {
        "asset_id": "US_STK_ACME", "ruling": "hold_overvalued",
        "rationale": "First ruling holds through high valuation",
        "next_review_date": (TODAY + timedelta(days=30)).isoformat(),
    }, today=TODAY)
    later = TODAY + timedelta(days=31)
    db.execute("UPDATE valuation_snapshots SET snapshot_date = ? WHERE ticker = 'ACME'", [later])
    second = svc.record_valuation_ruling(db, {
        "review_id": first["id"], "ruling": "pause_buying",
        "rationale": "Second ruling pauses new buys after date arrived",
        "next_review_date": (later + timedelta(days=60)).isoformat(),
    }, today=later)

    listed = svc.list_valuation_reviews(db, today=later)
    assert listed["counts"]["ruled_active"] == 1 and listed["counts"]["resolved"] == 1
    by_id = {r["id"]: r for r in listed["reviews"]}
    assert by_id[second["id"]]["is_latest"] is True
    assert by_id[first["id"]]["is_latest"] is False


def test_metric_not_mislabelled_and_zero_mv_held_not_sold(db):
    """#1: Never label pe_forward as pe_ttm; #7: quantity>0 with market_value=0 stays held (not resolved_sold)."""
    _add_holding(db, "US_STK_ACME", "US Equity", qty=100.0, mv=50000.0)
    # percentile_metric is pe_ttm (pe_ttm_pct set), pe_ttm is NULL, pe_forward is 25.0 -> value must be None
    _add_snap(
        db, snap_date=TODAY, ticker="ACME", asset_id="US_STK_ACME", signal="HIGH",
        pe_ttm=None, pe_fwd=25.0, pe_ttm_pct=88.0, pe_fwd_pct=None,
    )
    assert svc.scan_valuation_reviews(db, today=TODAY)["opened"] == 1
    row = svc.list_valuation_reviews(db, today=TODAY)["reviews"][0]
    assert (row["trigger_metric"], row["trigger_value"], row["current_value"]) == ("pe_ttm", None, None)

    # Temporary missing-price snapshot (quantity=100, market_value=0) must NOT close open review as resolved_sold
    db.execute("UPDATE holdings SET market_value = 0 WHERE asset_id = 'US_STK_ACME'")
    _add_holding(db, "US_STK_OTHER", "US Equity")
    scan = svc.scan_valuation_reviews(db, today=TODAY)
    assert scan["resolved_sold"] == 0
    assert svc.list_valuation_reviews(db, today=TODAY)["reviews"][0]["status"] == "open"


def test_r1_unvalued_holding_excluded_from_scanned_and_not_assessed_but_keeps_open_review(db):
    """R1: quantity>0 with market_value=NULL or 0 stays out of scanned/not_assessed, and keeps open review open."""
    _add_holding(db, "US_STK_ACME", "US Equity", qty=100.0, mv=50000.0)
    _add_snap(db, snap_date=TODAY, ticker="ACME", asset_id="US_STK_ACME", signal="HIGH", pe_fwd=30.0, pe_fwd_pct=88.0)
    assert svc.scan_valuation_reviews(db, today=TODAY)["opened"] == 1

    # Add an unvalued holding with market_value = NULL (e.g. illiquid/insurance policy) and set ACME market_value = 0
    db.execute(
        "INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES ('DEMO_UNVAL', 'Unval', 'Other')"
    )
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, "
        "currency, source_system, is_shadow) VALUES (?, 'DEMO_UNVAL', 'Unval', 1.0, NULL, 'CNY', 'Manual', FALSE)",
        [TODAY],
    )
    db.execute("UPDATE holdings SET market_value = 0 WHERE asset_id = 'US_STK_ACME'")

    listed = svc.list_valuation_reviews(db, today=TODAY)
    assert listed["counts"]["not_assessed"] == 0
    assert listed["reviews"][0]["status"] == "open" and listed["reviews"][0]["live_state"] == "unknown"

    scan = svc.scan_valuation_reviews(db, today=TODAY)
    assert (scan["scanned"], scan["not_assessed"], scan["resolved_sold"], scan["resolved_cooled"]) == (0, 0, 0, 0)
    assert svc.list_valuation_reviews(db, today=TODAY)["reviews"][0]["status"] == "open"


def test_r2_anchor_escalated_pairs_current_metric_value_and_null_percentile(db):
    """R2: Ruled on valuation_high (pe_forward 30.0 / 88%), then anchor pb_ratio=6.0 invalidated -> paired fields."""
    _add_holding(db, "US_STK_ACME", "US Equity")
    _add_snap(db, snap_date=TODAY, ticker="ACME", asset_id="US_STK_ACME", signal="HIGH", pe_fwd=30.0, pe_fwd_pct=88.0)
    ruled = svc.record_valuation_ruling(db, {
        "asset_id": "US_STK_ACME", "ruling": "hold_overvalued",
        "rationale": "Core compounder held despite elevated forward multiple",
        "next_review_date": (TODAY + timedelta(days=60)).isoformat(),
    }, today=TODAY)
    assert (ruled["ruled_metric"], ruled["ruled_value"], ruled["ruled_percentile"]) == ("pe_forward", 30.0, 88.0)

    anchors_svc.upsert_anchor(
        db, "ACME", "pb_ratio",
        {"invalidation_threshold": 5.0, "recovery_threshold": 2.0, "manual_denominator": 10.0,
         "denominator_as_of": (TODAY - timedelta(days=5)).isoformat()},
        today=TODAY,
    )
    db.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES ('ACME', ?, 60.0, 'test')", [TODAY])

    row = svc.list_valuation_reviews(db, today=TODAY)["reviews"][0]
    assert (row["recheck_due"], row["recheck_reason"]) == (True, "anchor_escalated")
    assert row["current_metric"] == "pb_ratio"
    assert row["current_value"] == 6.0
    assert row["current_percentile"] is None
