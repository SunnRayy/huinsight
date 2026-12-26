"""src/services/advisor_strategy.py — the Strategy page's Alignment tab (Program RVW WS-6b).

Contract: docs/api-specs/advisor-strategy.md, Section C backend items 1-4 and 8.
Synthetic persona-style rows only (invented ids, classes and values) on in-memory databases.
"""
from __future__ import annotations

from datetime import date

import pytest

from src.classification.schema import create_classification_tables
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import advisor_strategy as svc
from src.services import verification_config
from src.services.compass_allocation import build_compass_allocation
from src.services.strategy_reviewer import review_trading_frequency

TODAY = date(2026, 6, 15)
AUTO = "auto: price-based verdict at +30d"


def _prepare(conn) -> None:
    initialize_schema(conn)
    create_classification_tables(conn)
    # Added by DatabaseConnector.run_migrations on real databases.
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS linked_memo_id INTEGER")


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    _prepare(conn)
    yield conn
    conn.close()


def seed_portfolio(db, *, profile_active: bool = True) -> None:
    """Persona portfolio: equity, bonds and cash (no cash target), plus a house that the
    Allocation Report leaves out (non-rebalanceable)."""
    db.execute(
        "INSERT INTO taxonomy_classes (id, name, name_cn, parent_id, level, is_rebalanceable) VALUES "
        "(1, 'Equity', '股票', NULL, 0, TRUE), (2, 'Fixed Income', '固定收益', NULL, 0, TRUE), "
        "(3, 'Cash', '现金', NULL, 0, TRUE), (4, 'Real Estate', '不动产', NULL, 0, FALSE), "
        "(11, 'US Equity', '美股', 1, 1, TRUE), (21, 'CN Bonds', '中国债券', 2, 1, TRUE)"
    )
    db.execute(
        "INSERT INTO risk_profiles (id, name, name_en, is_active, activated_by_user_at) VALUES "
        "(1, '示例均衡', 'Persona Balanced', ?, NULL), (2, '示例进取', 'Persona Growth', FALSE, NULL)",
        [profile_active],
    )
    db.execute(
        "INSERT INTO risk_profile_allocations (id, profile_id, class_id, target_pct) VALUES "
        "(1, 1, 11, 70), (2, 1, 21, 30), (3, 2, 11, 90), (4, 2, 21, 10)"
    )
    for asset_id, cls, value in [
        ("SYN_EQ_1", "US Equity", 520.0),
        ("SYN_BOND_1", "CN Bonds", 380.0),
        ("SYN_CASH_1", "Cash", 100.0),
        ("SYN_HOUSE_1", "Real Estate", 9000.0),
    ]:
        db.execute(
            "INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
            [asset_id, f"Synthetic {asset_id}", cls],
        )
        db.execute(
            "INSERT INTO holdings (snapshot_date, asset_id, market_value, currency, source_system, is_shadow) "
            "VALUES (DATE '2026-06-12', ?, ?, 'CNY', 'SYN', FALSE)",
            [asset_id, value],
        )


def memo(db, title: str = "Synthetic plan") -> int:
    return db.execute(
        "INSERT INTO strategy_memos (memo_date, title) VALUES (DATE '2026-01-05', ?) RETURNING id", [title]
    ).fetchone()[0]


def trade(db, log_date: date, **cols) -> int:
    cols = {"asset_id": "SYN_EQ_1", "asset_name": "Synthetic Equity Fund", "action": "Buy", **cols}
    names = ["log_date", *cols]
    return db.execute(
        f"INSERT INTO trade_logs ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)}) RETURNING id",
        [log_date, *cols.values()],
    ).fetchone()[0]


# ── 1. Allocation = the Allocation Report's own rows ───────────────────────


def test_allocation_equals_the_allocation_report_top_level_rows(db):
    seed_portfolio(db)
    out = svc.allocation_vs_profile(db)
    report = [r for r in build_compass_allocation(db) if r["is_top_level"]]

    assert [c["class_name"] for c in out["classes"]] == [r["class_name"] for r in report]
    for cls, row in zip(out["classes"], report):
        assert cls["actual_pct"] == row["current_pct"]
        assert cls["status"] == row["status"]
        assert cls["tolerance_pct"] == row["tolerance_pct"]
        if row["has_target"]:
            assert (cls["target_pct"], cls["drift_pct"]) == (row["target_pct"], row["drift_pct"])
        else:
            assert (cls["target_pct"], cls["drift_pct"]) == (None, None)
    assert "current_value" not in out["classes"][0]  # no amounts in this response

    by_name = {c["class_name"]: c for c in out["classes"]}
    assert set(by_name) == {"Equity", "Fixed Income", "Cash"}  # the house is not rebalanceable
    assert by_name["Equity"] == {
        "class_name": "Equity", "class_name_cn": "股票", "actual_pct": 52.0, "target_pct": 70.0,
        "drift_pct": -18.0, "tolerance_pct": 5.0, "status": "under", "by_design_exemption": None,
    }
    assert by_name["Fixed Income"]["drift_pct"] == 8.0 and by_name["Fixed Income"]["status"] == "over"
    assert by_name["Cash"]["status"] == "no_target" and by_name["Cash"]["drift_pct"] is None
    assert out["largest_drift"] == {"class_name": "Equity", "class_name_cn": "股票", "drift_pct": -18.0}
    assert out["drifting_count"] == 2
    assert out["exempted_drifting_count"] == 0
    assert out["risk_profile"] == {"id": 1, "name": "示例均衡", "name_en": "Persona Balanced", "is_default": True}
    assert out["report_path"] == "/compass"


def test_only_the_active_profile_is_the_yardstick(db):
    seed_portfolio(db)
    db.execute("UPDATE risk_profiles SET is_active = (id = 2), activated_by_user_at = "
               "CASE WHEN id = 2 THEN TIMESTAMP '2026-05-01 10:00:00' END")
    out = svc.allocation_vs_profile(db)
    assert out["risk_profile"]["name_en"] == "Persona Growth" and out["risk_profile"]["is_default"] is False
    by_name = {c["class_name"]: c for c in out["classes"]}
    assert by_name["Equity"]["target_pct"] == 90.0 and by_name["Fixed Income"]["target_pct"] == 10.0


def test_no_active_profile_gives_unknowns_not_zeros(db):
    seed_portfolio(db, profile_active=False)
    out = svc.allocation_vs_profile(db)
    assert out["risk_profile"] is None
    assert out["classes"] and all(c["status"] == "no_target" and c["drift_pct"] is None for c in out["classes"])
    assert out["largest_drift"] is None and out["drifting_count"] is None and out["exempted_drifting_count"] is None


def test_allocation_annotates_by_design_exemption_and_preserves_drifting_count(db):
    seed_portfolio(db)
    db.execute(
        "INSERT INTO deviation_exemptions (asset_class, direction, max_exempt_drift_pp, reason_code, "
        "reason_note, expires_on, is_active) VALUES ('Equity', 'underweight', 20.0, "
        "'dry_powder_deployment', 'Staged equity deployment plan', DATE '2026-12-31', TRUE)"
    )
    out = svc.allocation_vs_profile(db, today=TODAY)
    by_name = {c["class_name"]: c for c in out["classes"]}
    assert by_name["Equity"]["by_design_exemption"] is not None
    assert by_name["Equity"]["by_design_exemption"]["reason_code"] == "dry_powder_deployment"
    assert by_name["Fixed Income"]["by_design_exemption"] is None
    assert out["drifting_count"] == 2
    assert out["exempted_drifting_count"] == 1


# ── 2. Memo-linked share of decisions ─────────────────────────────────────


def _seed_decisions(db) -> int:
    memo_id = memo(db)
    trade(db, date(2026, 6, 1), linked_memo_id=memo_id, suggestion_source="manual")      # in, linked
    trade(db, date(2026, 4, 20), linked_memo_id=memo_id, suggestion_source="manual")     # in (90d), linked
    trade(db, date(2026, 5, 30), decision_reason="trim after the run", suggestion_source="manual")  # in
    trade(db, date(2026, 3, 1), verdict="regret", verification_result="sold too early")  # in (90d+), owner verdict
    trade(db, date(2025, 12, 1), linked_memo_id=memo_id)                                  # outside 90d and 180d
    # Not decisions: an imported fill and an auto-verdicted fill, both in the window.
    trade(db, date(2026, 6, 10), suggestion_source="imported", decision_reason="SYN BROKER DESC")
    trade(db, date(2026, 6, 5), verdict="neutral", verification_result=AUTO)
    return memo_id


def test_memo_share_counts_only_decisions_inside_the_window(db):
    _seed_decisions(db)
    share = svc.memo_share(db, today=TODAY, days=90)
    assert share == {"days": 90, "from": "2026-03-17", "to": "2026-06-15",
                     "decisions": 3, "memo_linked": 2, "pct": 66.7}
    share = svc.memo_share(db, today=TODAY, days=30)
    assert (share["decisions"], share["memo_linked"], share["pct"]) == (2, 1, 50.0)
    share = svc.memo_share(db, today=TODAY, days=365)
    assert (share["decisions"], share["memo_linked"]) == (5, 3)


def test_memo_share_is_null_not_zero_without_decisions(db):
    trade(db, date(2026, 6, 10), suggestion_source="imported", decision_reason="SYN BROKER DESC")
    share = svc.memo_share(db, today=TODAY, days=90)
    assert (share["decisions"], share["memo_linked"], share["pct"]) == (0, 0, None)


def test_memo_share_with_decisions_but_no_memo_link_is_a_real_zero(db):
    trade(db, date(2026, 6, 1), decision_reason="rebalance", suggestion_source="manual")
    assert svc.memo_share(db, today=TODAY, days=90)["pct"] == 0.0


# ── 3. Trading frequency ────────────────────────────────────────────────


def test_frequency_counts_by_window_and_status_against_the_threshold(db):
    for d in [date(2026, 6, 14), date(2026, 6, 10), date(2026, 6, 1), date(2026, 5, 25), date(2026, 5, 20)]:
        trade(db, d, decision_reason="persona decision", suggestion_source="manual")
    trade(db, date(2026, 4, 1), linked_memo_id=memo(db))
    trade(db, date(2026, 6, 12), suggestion_source="imported", decision_reason="SYN FILL")  # not a decision

    freq = svc.trading_frequency(db, today=TODAY, threshold=4.0)
    assert freq["max_decisions_per_30_days"] == 4.0
    assert freq["threshold_source"].startswith("config/verification.yaml")
    assert freq["windows"] == [
        {"days": 30, "decisions": 5, "limit": 4.0, "status": "above"},
        {"days": 60, "decisions": 5, "limit": 8.0, "status": "within"},
        {"days": 90, "decisions": 6, "limit": 12.0, "status": "within"},
    ]
    # Equal to the limit is within ("at most N a month").
    assert svc.trading_frequency(db, today=TODAY, threshold=5.0)["windows"][0]["status"] == "within"


def test_frequency_without_a_threshold_has_counts_and_no_status(db):
    trade(db, date(2026, 6, 14), decision_reason="persona decision", suggestion_source="manual")
    freq = svc.trading_frequency(db, today=TODAY, threshold=None)
    assert freq["max_decisions_per_30_days"] is None
    assert [(w["decisions"], w["limit"], w["status"]) for w in freq["windows"]] == [(1, None, None)] * 3


def _config(tmp_path, body: str) -> str:
    path = tmp_path / "verification.yaml"
    path.write_text(body)
    return str(path)


def test_threshold_comes_from_config(tmp_path):
    cfg = verification_config.load_verification_config(
        _config(tmp_path, "trading_frequency:\n  max_decisions_per_30_days: 6\n"), force_reload=True)
    assert cfg.trading_frequency.max_decisions_per_30_days == 6.0
    cfg = verification_config.load_verification_config(
        _config(tmp_path, "trading_frequency:\n  max_decisions_per_30_days: null\n"), force_reload=True)
    assert cfg.trading_frequency.max_decisions_per_30_days is None
    cfg = verification_config.load_verification_config(_config(tmp_path, "staleness: {}\n"), force_reload=True)
    assert cfg.trading_frequency.max_decisions_per_30_days == 4.0  # documented default
    verification_config.clear_cache()


def test_the_old_reviewer_reads_the_same_threshold(db, monkeypatch):
    real = verification_config.VerificationConfig
    monkeypatch.setattr(
        verification_config, "load_verification_config",
        lambda *a, **k: real(trading_frequency=verification_config.TradingFrequencySection(7.0)),
    )
    assert review_trading_frequency(db)["philosophy_threshold"] == 7.0


# ── 4. Decisions per memo ─────────────────────────────────────────────────


def test_memo_decision_counts_per_memo(db):
    a, b, unused = memo(db, "Plan A"), memo(db, "Plan B"), memo(db, "Plan C")
    for _ in range(3):
        trade(db, date(2026, 5, 1), linked_memo_id=a)
    trade(db, date(2026, 5, 2), linked_memo_id=b)
    trade(db, date(2026, 5, 3), linked_memo_id=9999)  # memo deleted: not counted
    trade(db, date(2026, 5, 4), decision_reason="no memo", suggestion_source="manual")
    counts = svc.memo_decision_counts(db)
    assert counts == {str(a): 3, str(b): 1}
    assert str(unused) not in counts


def test_memo_decision_counts_without_the_memo_link_column(tmp_path):
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    try:
        assert svc.memo_decision_counts(conn) == {}
        assert svc.memo_share(conn, today=TODAY, days=90)["pct"] is None
    finally:
        conn.close()


# ── 8. One failing section does not blank the others ─────────────────────


def test_a_failing_section_is_null_with_its_error_type(db, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("synthetic failure with a /private/path")

    monkeypatch.setattr(svc, "allocation_vs_profile", boom)
    out = svc.strategy_alignment(db, today=TODAY, days=90)
    assert out["allocation"] is None
    assert out["errors"] == {"allocation": "RuntimeError"}
    assert out["memo_share"]["pct"] is None and out["trading_frequency"]["windows"]


def test_every_section_failing_raises(db, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("synthetic failure")

    for name in ("allocation_vs_profile", "memo_share", "trading_frequency"):
        monkeypatch.setattr(svc, name, boom)
    with pytest.raises(RuntimeError):
        svc.strategy_alignment(db, today=TODAY, days=90)
