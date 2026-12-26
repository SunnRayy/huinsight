"""Unit and integration tests for the P19 serving-path D1 overlay (src/services/valuation/d1_overlay.py)."""
from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest

from src.database.connector import DatabaseConnector, connect_readonly_with_retry, connect_writable_with_retry
from src.services.ai_advisor.context_builder import ContextBuilder
from src.services.context_generator import MarkdownContextGenerator
from src.services.valuation import d1_service
from src.services.valuation.bucket_suppression import apply_bucket_signal_suppression
from src.services.valuation.d1_overlay import (
    LEGACY_CSI_TICKER_TO_D1_KEY,
    apply_d1_snapshot_overlay,
    classify_d1_signal,
    format_valuation_context_row,
    load_d1_csi_map,
)
from src.services.valuation.d1_values import shanghai_today
from tests.services.valuation import _d1_fixture as fx
from tests.services.valuation._d1_fixture import TODAY, YESTERDAY


def _legacy_record(ticker: str, **overrides):
    base = {
        "id": 1,
        "snapshot_date": "2026-11-01",
        "is_stale": True,
        "ticker": ticker,
        "display_name": ticker,
        "row_kind": "tracked_index",
        "linked_ticker": None,
        "asset_id": None,
        "asset_class": "CN_INDEX",
        "pe_ttm": 12.1,
        "pe_forward": None,
        "pb_ratio": 1.35,
        "percentile_value": 51.0,
        "percentile_metric": "pe_ttm",
        "pct_years": 9.0,
        "valuation_signal": "FAIR",
        "signal_basis": "legacy-basis",
        "data_source": "akshare_index_pe",
        "is_estimable": True,
    }
    base.update(overrides)
    return base


@pytest.fixture
def d1_db(tmp_path, monkeypatch):
    """Populated temp D1 DB with distinct percentiles across the 3 legacy CSI indexes."""
    path = fx.build_db(tmp_path / "overlay.duckdb")
    net = fx.FakeNet()
    net.csi["000300"] = fx.series(25.0)   # LOW (< 30)
    net.csi["000905"] = fx.series(59.95)  # FAIR (30..70)
    net.csi["000016"] = fx.series(81.05)  # HIGH (> 70)
    gen = fx.refresher(path, net, monkeypatch)
    run = next(gen)
    run(targets=["csindex"])
    try:
        yield path
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


def test_mapping_covers_three_csi_names_and_codes_not_csi300():
    assert set(LEGACY_CSI_TICKER_TO_D1_KEY) == {"沪深300", "000300", "中证500", "000905", "上证50", "000016"}
    assert "CSI300" not in LEGACY_CSI_TICKER_TO_D1_KEY


@pytest.mark.parametrize("pct,expected", [
    (0.0, "LOW"), (29.99, "LOW"), (30.0, "FAIR"), (50.0, "FAIR"), (70.0, "FAIR"), (70.01, "HIGH"), (100.0, "HIGH"),
])
def test_classify_d1_signal_boundaries(pct, expected):
    assert classify_d1_signal(pct) == expected


def test_overlay_auto_syncs_snapshot_date_is_stale_and_preserves_pb(d1_db):
    records = [
        _legacy_record("沪深300", pb_ratio=1.42, snapshot_date="2026-10-15", is_stale=True),
        _legacy_record("000905", pb_ratio=2.15, snapshot_date="2026-10-15", is_stale=True),
        _legacy_record("上证50", pb_ratio=1.18, snapshot_date="2026-10-15", is_stale=True),
        _legacy_record("CSI300", pe_ttm=14.0, percentile_value=66.0, valuation_signal="FAIR"),
        _legacy_record("VOO", row_kind="holding", asset_class="US_ETF", pe_ttm=25.0, percentile_value=72.0, valuation_signal="HIGH"),
    ]
    with connect_readonly_with_retry(d1_db) as db:
        expected_panel = {r["series_key"]: r for r in d1_service.get_d1_panel(db, today=TODAY)["csi"]}
        out = apply_d1_snapshot_overlay(db, records, today=TODAY)

    by_ticker = {r["ticker"]: r for r in out}
    for ticker, key, expected_sig, pb in (
        ("沪深300", "csi_000300", "LOW", 1.42),
        ("000905", "csi_000905", "FAIR", 2.15),
        ("上证50", "csi_000016", "HIGH", 1.18),
    ):
        row, d1_row = by_ticker[ticker], expected_panel[key]
        auto = d1_row["auto"]
        assert row["pe_ttm"] == auto["pe_ttm"]
        assert row["percentile_value"] == auto["percentile"]
        assert row["percentile_metric"] == "pe_ttm"
        assert row["pct_years"] == auto["actual_years"]
        assert row["data_source"] == "csindex"
        assert row["valuation_signal"] == expected_sig
        assert row["signal_basis"] == f"D1 10年 {auto['percentile']:.2f}% ({auto['as_of_date']})"
        assert row["snapshot_date"] == auto["as_of_date"]
        assert row["is_stale"] is False
        assert row["pb_ratio"] == pb
        assert (row["percentile_method"], row["d1_series_key"], row["d1_in_use"]) == ("d1", key, "auto")
        assert (row["d1_as_of_date"], row["d1_veto_gate"], row["d1_dca_multiplier"], row["d1_not_in_use_reason"]) == (
            auto["as_of_date"], d1_row["veto_gate"], d1_row["dca_multiplier"], None
        )

    assert by_ticker["CSI300"]["percentile_value"] == 66.0 and "percentile_method" not in by_ticker["CSI300"]
    assert by_ticker["VOO"]["percentile_value"] == 72.0 and "percentile_method" not in by_ticker["VOO"]


def test_bare_6digit_cn_fund_and_cn_stock_are_never_matched(d1_db):
    """Blocking check: CN_FUND/CN_STOCK rows with 6-digit codes matching CSI codes stay untouched."""
    cn_fund = _legacy_record("000016", row_kind="holding", asset_class="CN_FUND", pe_ttm=None, percentile_value=None, valuation_signal="N/A", snapshot_date="2026-10-01", is_stale=True)
    cn_stock = _legacy_record("000905", row_kind="watchlist", asset_class="CN_STOCK", pe_ttm=18.5, percentile_value=42.0, valuation_signal="FAIR", snapshot_date="2026-10-01", is_stale=True)
    csi_idx = _legacy_record("000300", asset_class="CN_INDEX")

    # Lazy lookup skips D1 completely when only CN_FUND/CN_STOCK rows exist.
    with patch.object(d1_service, "get_d1_panel") as get_panel:
        assert load_d1_csi_map(MagicMock(spec=DatabaseConnector), [("000016", "CN_FUND"), ("000905", "CN_STOCK")]) is None
        get_panel.assert_not_called()

    # Even alongside a real CN_INDEX row, CN_FUND and CN_STOCK stay untouched in both snapshot and context formatters.
    with connect_readonly_with_retry(d1_db) as db:
        out = apply_d1_snapshot_overlay(db, [cn_fund, cn_stock, csi_idx], today=TODAY)
        d1_map = load_d1_csi_map(db, [("000300", "CN_INDEX")], today=TODAY)

    by_cls = {r["asset_class"]: r for r in out}
    assert "percentile_method" not in by_cls["CN_FUND"] and by_cls["CN_FUND"]["pe_ttm"] is None
    assert "percentile_method" not in by_cls["CN_STOCK"] and by_cls["CN_STOCK"]["pe_ttm"] == 18.5
    assert by_cls["CN_STOCK"]["percentile_value"] == 42.0 and by_cls["CN_STOCK"]["is_stale"] is True
    assert by_cls["CN_INDEX"]["percentile_method"] == "d1"

    assert format_valuation_context_row("000016", "CN_FUND", "N/A", None, None, None, None, None, "2026-10-01", d1_map) == (
        "n/a", "n/a", "N/A", "2026-10-01"
    )
    assert format_valuation_context_row("000905", "CN_STOCK", "FAIR", 18.5, None, 42.0, None, None, "2026-10-01", d1_map) == (
        "PE-TTM 18.5", "42%", "FAIR", "2026-10-01"
    )


def test_overlay_manual_override_when_auto_missing_sets_pct_years_none_and_syncs_date(tmp_path):
    path = fx.build_db(tmp_path / "manual_only.duckdb")
    fx.manual(path, "csi_000300", 77.34, as_of=YESTERDAY, today=TODAY)
    records = [_legacy_record("沪深300", pb_ratio=1.25, snapshot_date="2026-10-01", is_stale=True)]
    with connect_readonly_with_retry(path) as db:
        row = apply_d1_snapshot_overlay(db, records, today=TODAY)[0]
    assert (row["pe_ttm"], row["percentile_value"], row["pct_years"], row["data_source"]) == (12.4, 77.34, None, "d1_manual")
    assert (row["valuation_signal"], row["snapshot_date"], row["is_stale"]) == ("HIGH", YESTERDAY.isoformat(), False)
    assert row["signal_basis"] == f"D1 10年 77.34% ({YESTERDAY.isoformat()})"
    assert (row["d1_in_use"], row["d1_veto_gate"], row["d1_dca_multiplier"], row["d1_not_in_use_reason"]) == ("manual", "vetoed", 1.0, None)
    assert row["pb_ratio"] == 1.25


def test_overlay_strict_honest_absence_when_expired_or_unfetched(d1_db, tmp_path):
    expired_day = YESTERDAY + timedelta(days=20)
    with connect_readonly_with_retry(d1_db) as db:
        row = apply_d1_snapshot_overlay(db, [_legacy_record("沪深300", pb_ratio=1.33)], today=expired_day)[0]
    assert (row["percentile_value"], row["percentile_metric"], row["pct_years"], row["valuation_signal"], row["signal_basis"]) == (
        None, None, None, "N/A", None
    )
    assert (row["percentile_method"], row["d1_series_key"], row["d1_in_use"], row["d1_as_of_date"]) == ("d1", "csi_000300", None, None)
    assert (row["d1_veto_gate"], row["d1_dca_multiplier"], row["d1_not_in_use_reason"], row["pb_ratio"]) == ("incomplete", None, "auto_expired", 1.33)

    empty_path = fx.build_db(tmp_path / "empty_d1.duckdb")
    with connect_readonly_with_retry(empty_path) as db:
        unfetched = apply_d1_snapshot_overlay(db, [_legacy_record("000300")], today=TODAY)[0]
    assert (unfetched["percentile_value"], unfetched["valuation_signal"], unfetched["d1_not_in_use_reason"]) == (None, "N/A", "no_value")


def test_d1_failure_and_missing_tables_isolate_to_csi_rows_without_leaking_legacy(tmp_path, caplog):
    """Spec F7 / bucket_suppression pattern: missing D1 table (all or one) or D1 query error
    marks ONLY legacy CSI CN_INDEX rows d1_unavailable; non-CSI rows survive untouched."""
    # 1. Pre-V231 DB (no valuation_d1_* tables at all)
    with DatabaseConnector(":memory:") as db:
        out = apply_d1_snapshot_overlay(db, [_legacy_record("沪深300"), _legacy_record("VOO", asset_class="US_ETF", percentile_value=68.0)], today=TODAY)
    by_t = {r["ticker"]: r for r in out}
    assert (by_t["沪深300"]["percentile_value"], by_t["沪深300"]["valuation_signal"], by_t["沪深300"]["d1_not_in_use_reason"]) == (None, "N/A", "d1_unavailable")
    assert by_t["VOO"]["percentile_value"] == 68.0 and "percentile_method" not in by_t["VOO"]

    # 2. Partial schema (valuation_d1_snapshots exists, valuation_d1_manual_overrides missing)
    with DatabaseConnector(":memory:") as db:
        db.execute("CREATE TABLE valuation_d1_snapshots (series_key VARCHAR PRIMARY KEY)")
        out_p = apply_d1_snapshot_overlay(db, [_legacy_record("000300"), _legacy_record("VOO", asset_class="US_ETF", percentile_value=68.0)], today=TODAY)
        d1_map_p = load_d1_csi_map(db, [("000300", "CN_INDEX")], today=TODAY)
    assert out_p[0]["d1_not_in_use_reason"] == "d1_unavailable" and out_p[0]["percentile_value"] is None
    assert out_p[1]["percentile_value"] == 68.0
    assert format_valuation_context_row("000300", "CN_INDEX", "FAIR", 12.1, None, 51.0, None, None, "2026-12-01", d1_map_p) == (
        "n/a", "n/a (D1 unavailable)", "N/A", "2026-12-01"
    )

    # 3. Simulated unexpected D1 query error
    broken_db = MagicMock(spec=DatabaseConnector)
    with patch.object(d1_service, "get_d1_panel", side_effect=RuntimeError("disk I/O failure")):
        out_e = apply_d1_snapshot_overlay(broken_db, [_legacy_record("沪深300"), _legacy_record("VOO", asset_class="US_ETF", percentile_value=68.0)], today=TODAY)
        d1_map_e = load_d1_csi_map(broken_db, [("沪深300", "CN_INDEX")], today=TODAY)
    assert (out_e[0]["percentile_value"], out_e[0]["valuation_signal"], out_e[0]["d1_not_in_use_reason"]) == (None, "N/A", "d1_unavailable")
    assert out_e[1]["percentile_value"] == 68.0
    assert format_valuation_context_row("沪深300", "CN_INDEX", "FAIR", 12.1, None, 51.0, None, None, "2026-12-01", d1_map_e) == (
        "n/a", "n/a (D1 unavailable)", "N/A", "2026-12-01"
    )
    assert "D1 panel lookup failed" in caplog.text


def test_context_row_formatting_auto_manual_expired_and_zero_percentile(d1_db, tmp_path):
    with connect_readonly_with_retry(d1_db) as db:
        d1_map = load_d1_csi_map(db, [("沪深300", "CN_INDEX")], today=TODAY)
        val, pct, sig, as_of = format_valuation_context_row("沪深300", "CN_INDEX", "FAIR", 12.1, None, 51.0, None, None, "2026-12-01", d1_map)
        assert val.startswith("PE-TTM ") and pct.endswith("% (D1)") and sig == "LOW" and as_of == YESTERDAY.isoformat()

        expired_map = load_d1_csi_map(db, [("沪深300", "CN_INDEX")], today=YESTERDAY + timedelta(days=20))
        assert format_valuation_context_row("沪深300", "CN_INDEX", "FAIR", 12.1, None, 51.0, None, None, "2026-12-01", expired_map) == (
            "n/a", f"n/a (D1 auto_expired, as of {YESTERDAY.isoformat()})", "N/A", YESTERDAY.isoformat()
        )

    manual_path = fx.build_db(tmp_path / "zero.duckdb")
    with connect_writable_with_retry(manual_path) as db:
        d1_service.set_manual_override(db, "csi_000300", pe_ttm=10.5, percentile=0.0, as_of_date=YESTERDAY.isoformat(), source_label="Synthetic", today=TODAY)
    with connect_readonly_with_retry(manual_path) as db:
        m_map = load_d1_csi_map(db, [("000300", "CN_INDEX"), ("000905", "CN_INDEX")], today=TODAY)
    assert format_valuation_context_row("000300", "CN_INDEX", "FAIR", 12.1, None, 50.0, None, None, "2026-12-01", m_map) == (
        "PE-TTM 10.50", "0.00% (D1 manual)", "LOW", YESTERDAY.isoformat()
    )
    assert format_valuation_context_row("000905", "CN_INDEX", "FAIR", 20.0, None, 55.0, None, None, "2026-12-01", m_map) == (
        "n/a", "n/a (D1 no_value)", "N/A", "2026-12-01"
    )
    assert format_valuation_context_row("ACME", "US_STOCK", "LOW", 15.0, 12.0, 10.0, 0.0, None, "2026-12-22", None) == ("Fwd PE 12.0", "0%", "LOW", "2026-12-22")
    assert format_valuation_context_row("创业板", "CN_INDEX", "LOW", 20.0, None, 0.0, None, None, "2026-12-22", None) == ("PE-TTM 20.0", "0%", "LOW", "2026-12-22")


def test_ai_advisor_and_markdown_export_emit_d1_for_csi_indexes_and_ignore_cn_fund(tmp_path):
    """End-to-end (runs in CI, unlike ignored test_context_builder.py): verifies both
    ContextBuilder.build_valuation_context() and MarkdownContextGenerator._section_5_valuation_dashboard()."""
    today = shanghai_today()
    yday = (today - timedelta(days=1)).isoformat()
    path = fx.build_db(tmp_path / "ctx_p19.duckdb")
    with DatabaseConnector(path) as db:
        db.execute("""CREATE TABLE valuation_snapshots (ticker VARCHAR, asset_class VARCHAR,
            valuation_signal VARCHAR, pe_ttm DOUBLE, pe_forward DOUBLE, pe_ttm_pct DOUBLE,
            pe_fwd_pct DOUBLE, sec_yield DOUBLE, signal_basis VARCHAR, snapshot_date DATE,
            is_estimable BOOLEAN, id INTEGER DEFAULT 0, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""INSERT INTO valuation_snapshots
            (ticker, asset_class, valuation_signal, pe_ttm, pe_forward, pe_ttm_pct,
             pe_fwd_pct, sec_yield, signal_basis, snapshot_date, is_estimable) VALUES
            ('沪深300', 'CN_INDEX', 'FAIR', 12.1, NULL, 51.0, NULL, NULL, 'legacy', ?, TRUE),
            ('中证500', 'CN_INDEX', 'FAIR', 21.0, NULL, 61.0, NULL, NULL, 'legacy', ?, TRUE),
            ('上证50',  'CN_INDEX', 'HIGH', 11.5, NULL, 77.0, NULL, NULL, 'legacy', ?, TRUE),
            ('000016', 'CN_FUND',  'FAIR', 19.0, NULL, 44.0, NULL, NULL, 'fund',   ?, TRUE),
            ('ACME',   'US_STOCK', 'LOW',  14.0, 12.5, 10.0, 0.0,  NULL, 'legacy', ?, TRUE)""",
            [yday, yday, yday, yday, yday])
        d1_service.set_manual_override(db, "csi_000300", pe_ttm=13.24, percentile=50.91, as_of_date=yday, source_label="Synthetic", today=today)
        d1_service.set_manual_override(db, "csi_000905", pe_ttm=22.61, percentile=74.85, as_of_date=yday, source_label="Synthetic", today=today)

        cb = ContextBuilder.__new__(ContextBuilder)
        cb._db, cb._language, cb._aia = db, "en", {}
        outputs = (cb.build_valuation_context(), MarkdownContextGenerator(db)._section_5_valuation_dashboard())
        for text in outputs:
            assert "PE-TTM 13.24" in text and "50.91% (D1 manual)" in text
            assert "PE-TTM 22.61" in text and "74.85% (D1 manual)" in text and "| HIGH |" in text
            assert "n/a (D1 no_value)" in text and "77%" not in text
            # Colliding CN_FUND 000016 keeps its own legacy values (not D1 SSE 50)
            assert "| 000016 | CN_FUND |" in text and "44%" in text
            assert "| Fwd PE 12.5 | 0% |" in text


def test_overlay_compatible_with_bucket_suppression(d1_db):
    records = [
        _legacy_record("沪深300", pb_ratio=1.3),
        _legacy_record("AMZN", row_kind="holding", asset_id="RSU_AMZN", asset_class="US_STOCK", valuation_signal="LOW"),
    ]
    with connect_readonly_with_retry(d1_db) as db:
        final = apply_bucket_signal_suppression(db, apply_d1_snapshot_overlay(db, records, today=TODAY))
    by_ticker = {r["ticker"]: r for r in final}
    assert (by_ticker["沪深300"]["display_mode"], by_ticker["沪深300"]["percentile_method"], by_ticker["沪深300"]["valuation_signal"]) == ("signal", "d1", "LOW")
    assert (by_ticker["AMZN"]["display_mode"], by_ticker["AMZN"]["valuation_signal"]) == ("execution_progress", None)
