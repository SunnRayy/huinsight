"""Monthly Attribution in USD: engine and store (Program DCY WS-5d session 5d-1;
docs/api-specs/attribution.md AM.2-AM.4, AM.8, AM.10 items 2-8).

Temp DBs, persona numbers, rates pinned with ``seed_rate_path`` (business-day rows); no network.
"""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services import attribution as attr
from src.services import attribution_in_r as air
from src.services.attribution import compute_month, compute_month_raw, recompute_after_sync
from src.services.attribution_fx import RateBook, exposure_estimates
from tests.services.fx_effect._helpers import holding, make_cfg, trade
from tests.services.money._fx_helpers import seed_rate_path

JUNE, MARCH = date(2026, 6, 1), date(2026, 3, 1)
TODAY = date(2026, 11, 17)
CFG = make_cfg("us_brokers")  # no estimate groups; not_included = US Equity of CN_Fund_Excel
FLAG = air.USD_BACKFILL_FLAG


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    conn.run_migrations()
    yield conn
    conn.close()


def _register(db, asset_id, asset_class):
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
               [asset_id, asset_id, asset_class])


def _row(rows, asset_id):
    return next(r for r in rows if r["asset_id"] == asset_id)


def _gap(r):
    return round(r["mv_end"] - r["mv_start"] - r["price_effect"] - (r["fx_effect"] or 0.0) - r["trade_effect"]
                 - r["transfer_effect"] - r["income_effect"] - r["residual"], 2)


def _am8(db):
    """AM.8: USDCNY t0 7.20, trade day 7.15, t1 7.10; a USD stock and a CNY fund with a buy."""
    seed_rate_path(db, {"2026-05-31": 7.20, "2026-06-15": 7.15, "2026-06-30": 7.10})
    _register(db, "US_STK_SYN", "US Equity")
    _register(db, "CN_FUND_SYN", "CN Equity")
    holding(db, "2026-05-31", "US_STK_SYN", "Schwab_CSV", qty=100, native=5000.0, rate_value=7.20, shadow=True)
    holding(db, "2026-06-30", "US_STK_SYN", "Schwab_CSV", qty=100, native=5500.0, rate_value=7.10)
    holding(db, "2026-05-31", "CN_FUND_SYN", "CN_Fund_Excel", qty=1000, native=10000.0, currency="CNY",
            shadow=True)
    holding(db, "2026-06-30", "CN_FUND_SYN", "CN_Fund_Excel", qty=1100, native=11550.0, currency="CNY")
    trade(db, "2026-06-15", "CN_FUND_SYN", "buy", 100, 10.20, 1020.0, source="CN_Fund_Excel", currency="CNY")


def _usd(db, month=JUNE, cfg=CFG):
    return air.compute_month_raw_in_r(db, month, "USD", today=TODAY, exposure=cfg)


# ── AM.8 worked example, both views, to the cent (AM.10 item 2) ─────────────

def test_am8_usd_stock_both_views(db):
    _am8(db)
    cny = _row(compute_month_raw(db, JUNE, today=TODAY, exposure=CFG), "US_STK_SYN")
    usd = _row(_usd(db), "US_STK_SYN")
    assert (cny["mv_start"], cny["mv_end"], cny["price_effect"], cny["fx_effect"]) == (36000.0, 39050.0,
                                                                                      3550.0, -500.0)
    assert (usd["mv_start"], usd["mv_end"], usd["price_effect"], usd["fx_effect"]) == (5000.0, 5500.0,
                                                                                      500.0, 0.0)
    assert usd["residual"] == 0.0 and usd["unknown_reason"] is None and usd["fx_basis"] is None
    assert _gap(cny) == 0.0 and _gap(usd) == 0.0


def test_am8_cny_fund_both_views(db):
    _am8(db)
    cny = _row(compute_month_raw(db, JUNE, today=TODAY, exposure=CFG), "CN_FUND_SYN")
    usd = _row(_usd(db), "CN_FUND_SYN")
    assert (cny["mv_start"], cny["mv_end"], cny["price_effect"], cny["fx_effect"], cny["trade_effect"],
            cny["residual"]) == (10000.0, 11550.0, 530.0, 0.0, 1020.0, 0.0)
    assert (usd["mv_start"], usd["mv_end"], usd["price_effect"], usd["fx_effect"], usd["trade_effect"],
            usd["residual"]) == (1388.89, 1626.76, 74.65, 20.57, 142.66, -0.01)
    assert _gap(usd) == 0.0


def test_am8_usd_totals_and_rates_stored(db):
    _am8(db)
    compute_month(db, JUNE)
    rows = db.execute(
        "SELECT SUM(mv_end) - SUM(mv_start), SUM(price_effect), SUM(fx_effect), SUM(trade_effect), "
        "SUM(residual), MIN(usd_cny_start), MIN(usd_cny_end) FROM attribution_monthly_in_r "
        "WHERE reporting_currency = 'USD' AND month = ?", [JUNE]).fetchone()
    assert [float(v) for v in rows] == [737.87, 574.65, 20.57, 142.66, -0.01, 7.20, 7.10]


def test_am8_qdii_not_included(db):
    seed_rate_path(db, {"2026-02-28": 7.00, "2026-03-31": 7.20})
    _register(db, "QDII_SYN", "US Equity")
    holding(db, "2026-02-28", "QDII_SYN", "CN_Fund_Excel", qty=700, native=7000.0, currency="CNY", shadow=True)
    holding(db, "2026-03-31", "QDII_SYN", "CN_Fund_Excel", qty=700, native=7350.0, currency="CNY")
    row = _row(_usd(db, MARCH), "QDII_SYN")
    assert (row["mv_start"], row["mv_end"], row["price_effect"]) == (1000.0, 1020.83, 20.83)
    assert row["fx_effect"] is None and row["fx_basis"] == air.NOT_INCLUDED and _gap(row) == 0.0
    cny = _row(compute_month_raw(db, MARCH, today=TODAY, exposure=CFG), "QDII_SYN")
    assert cny["fx_effect"] == 0.0  # the CNY view: a CNY asset, as today


def test_a_usd_etf_in_the_qdii_sub_class_is_not_a_qdii_fund(db):
    _am8(db)  # US_STK_SYN is a Schwab USD asset in "US Equity": its currency effect is measured
    assert _row(_usd(db), "US_STK_SYN")["fx_basis"] is None


# ── parity and chaining (AM.10 items 3, 4) ──────────────────────────────────

def test_price_parity_between_the_views(db):
    """USD asset: price_USD × c1 = price_CNY; CNY asset: price_USD × u1 = price_CNY. After rounding
    to the cent the product is off by at most 0.005 × u1 (+ the CNY cent), not 0.01 (AM.10 item 3)."""
    _am8(db)
    cny = {r["asset_id"]: r for r in compute_month_raw(db, JUNE, today=TODAY, exposure=CFG)}
    usd = {r["asset_id"]: r for r in _usd(db)}
    tolerance = 0.005 * 7.10 + 0.005
    for asset in ("US_STK_SYN", "CN_FUND_SYN"):
        assert usd[asset]["price_effect"] * 7.10 == pytest.approx(cny[asset]["price_effect"], abs=tolerance)
    assert 530.0 / 7.10 == pytest.approx(74.6479, abs=1e-4)  # before rounding: (1000·0.50 + 100·0.30) ÷ u1


def test_month_end_chains_into_the_next_month_start(tmp_path):
    from tests.api import _attribution_fixture as af

    conn = DatabaseConnector(str(af.build_db(tmp_path)), read_only=True)
    try:
        rows = conn.execute("SELECT asset_id, month, mv_start, mv_end FROM attribution_monthly_in_r "
                            "ORDER BY asset_id, month").fetchall()
    finally:
        conn.close()
    by_asset = {}
    for aid, _month, start, end in rows:
        by_asset.setdefault(aid, []).append((start, end))
    assert set(by_asset) == set(af.REGISTRY)
    for months in by_asset.values():
        assert len(months) == 3
        assert all(months[k][1] == months[k + 1][0] for k in range(2))


# ── exposure assets (AM.10 item 5) ──────────────────────────────────────────

@pytest.fixture(scope="module")
def fixture_db(tmp_path_factory):
    from tests.api import _attribution_fixture as af

    path = af.build_db(tmp_path_factory.mktemp("attribution_in_r"))
    conn = DatabaseConnector(str(path), read_only=True)
    yield conn, af
    conn.close()


def test_usd_deposit_is_its_native_column_with_no_currency_effect(fixture_db):
    conn, af = fixture_db
    rows = conn.execute("SELECT month, mv_start, mv_end, fx_effect FROM attribution_monthly_in_r "
                        "WHERE asset_id = ? ORDER BY month", [af.USD_DEPOSIT]).fetchall()
    assert [(float(a), float(b), float(c)) for _m, a, b, c in rows] == [
        (2000.0, 2000.0, 0.0), (2000.0, 2500.0, 0.0), (2500.0, 2500.0, 0.0)]


def test_cny_balance_carries_the_estimate_in_usd(fixture_db):
    conn, af = fixture_db
    for month, (prev_end, m_end) in zip(af.MONTHS, zip(af.BOUNDARIES, af.BOUNDARIES[1:])):
        stored = conn.execute("SELECT fx_effect, fx_basis FROM attribution_monthly_in_r WHERE asset_id = ? "
                              "AND month = ?", [af.CNY_CASH, month]).fetchone()
        expected = exposure_estimates(conn, [af.CNY_CASH], prev_end, m_end, TODAY, af.exposure_cfg(),
                                      currency="USD")[af.CNY_CASH]
        assert expected and float(stored[0]) == round(expected, 2) and stored[1] is None


def test_hkd_deposit_is_native_times_hkd_into_usd_with_the_estimate(db):
    cfg = make_cfg("hkd_deposit")
    asset = "CASH_Deposit_BankB_HKD"
    seed_rate_path(db, {"2026-05-31": 7.20, "2026-06-30": 7.10})
    seed_rate_path(db, {"2026-05-31": 0.9200, "2026-06-30": 0.9150}, pair="HKDCNY")
    _register(db, asset, "Cash Deposit")
    for snap, native, rate_v, label in (("2026-05-31", 10000.0, 0.9200, "2026-05-01"),
                                        ("2026-06-30", 10000.0, 0.9150, "2026-06-01")):
        holding(db, snap, asset, "Financial_Summary_Excel", qty=1, native=round(native * rate_v, 2),
                currency="CNY", shadow=snap < "2026-06-30")
        db.execute("INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload) VALUES (?, ?, ?)",
                   [f"bs-{label}", label, '{"HKD_Deposit_BankB": %s, "HKD_Deposit_BankB_HKD": %s}'
                    % (round(native * rate_v, 2), native)])
    row = _row(_usd(db, cfg=cfg), asset)
    assert (row["mv_start"], row["mv_end"]) == (round(10000 * 0.92 / 7.20, 2), round(10000 * 0.915 / 7.10, 2))
    expected = exposure_estimates(db, [asset], date(2026, 5, 31), date(2026, 6, 30), TODAY, cfg,
                                  currency="USD")[asset]
    assert expected and row["fx_effect"] == round(expected, 2)
    assert _gap(row) == 0.0


def test_usd_listing_reads_hkd_and_cny_groups_only(fixture_db):
    conn, af = fixture_db
    ids = [af.USD_DEPOSIT, af.HKD_DEPOSIT, af.CNY_CASH]
    cfg = af.exposure_cfg()
    args = (conn, ids, af.BOUNDARIES[0], af.BOUNDARIES[1], TODAY, cfg)
    assert set(exposure_estimates(*args)) == {af.USD_DEPOSIT, af.HKD_DEPOSIT}
    assert set(exposure_estimates(*args, currency="USD")) == {af.HKD_DEPOSIT, af.CNY_CASH}


# ── QDII and not_separated markers (AM.10 item 6; the roll-up is the read path, 5d-3) ──

def test_source_transition_row_is_not_separated(db):
    seed_rate_path(db, {"2026-05-31": 7.20, "2026-06-30": 7.10})
    _register(db, "US_STK_SYN", "US Equity")
    holding(db, "2026-05-31", "US_STK_SYN", "PIS", qty=100, native=5000.0, rate_value=7.20)
    holding(db, "2026-06-30", "US_STK_SYN", "Schwab_CSV", qty=100, native=5500.0, rate_value=7.10)
    row = _row(_usd(db), "US_STK_SYN")
    assert row["source_transition"] and row["dq_flag"] and row["price_effect"] == 0.0
    assert row["residual"] == 500.0 and row["fx_basis"] is None and row["fx_effect"] == 0.0


def test_a_zero_valued_cny_position_is_measured_not_unseparated(db):
    """A policy with units but no value (insurance) has a zero currency effect, not an unknown one:
    a not_separated member would null every USD total at read time (AM.3)."""
    seed_rate_path(db, {"2026-05-31": 7.20, "2026-06-30": 7.10})
    _register(db, "INS_SYN", "Insurance")
    holding(db, "2026-05-31", "INS_SYN", "Insurance_Excel", qty=1, native=0.0, currency="CNY", shadow=True)
    holding(db, "2026-06-30", "INS_SYN", "Insurance_Excel", qty=1, native=0.0, currency="CNY")
    row = _row(_usd(db), "INS_SYN")
    assert row["fx_effect"] == 0.0 and row["fx_basis"] is None and row["price_effect"] == 0.0
    assert _row(compute_month_raw(db, JUNE, today=TODAY, exposure=CFG), "INS_SYN")["fx_effect"] == 0.0


# ── unknown rows (AM.10 item 7) ─────────────────────────────────────────────

def test_cny_asset_without_a_rate_near_t0_is_missing_rate(db):
    seed_rate_path(db, {"2026-05-20": 7.20, "2026-06-30": 7.10})  # 11 days before t0
    _register(db, "CN_FUND_SYN", "CN Equity")
    holding(db, "2026-05-31", "CN_FUND_SYN", "CN_Fund_Excel", qty=1000, native=10000.0, currency="CNY",
            shadow=True)
    holding(db, "2026-06-30", "CN_FUND_SYN", "CN_Fund_Excel", qty=1000, native=10500.0, currency="CNY")
    row = _row(_usd(db), "CN_FUND_SYN")
    assert row["unknown_reason"] == air.MISSING_RATE
    assert all(row[k] is None for k in air.MONEY_FIELDS) and row["dq_flag"] is False


def test_usd_asset_without_a_native_is_missing_native_never_cny_over_u(db):
    seed_rate_path(db, {"2026-05-31": 7.20, "2026-06-30": 7.10})
    _register(db, "US_STK_SYN", "US Equity")
    db.execute("INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, currency, account, "
               "source_system, is_shadow) VALUES ('2026-05-31', 'US_STK_SYN', 100, 36000, 'USD', 'T', "
               "'Schwab_CSV', TRUE)")
    holding(db, "2026-06-30", "US_STK_SYN", "Schwab_CSV", qty=100, native=5500.0, rate_value=7.10)
    row = _row(_usd(db), "US_STK_SYN")
    assert row["unknown_reason"] == air.MISSING_NATIVE and row["mv_start"] is None
    assert _row(compute_month_raw(db, JUNE, today=TODAY, exposure=CFG), "US_STK_SYN")["mv_start"] == 36000.0


# ── the store (AM.10 item 8) ────────────────────────────────────────────────

def _cny_rows(db):
    return db.execute("SELECT month, asset_id, CAST(mv_start AS VARCHAR), CAST(mv_end AS VARCHAR), "
                      "CAST(price_effect AS VARCHAR), CAST(fx_effect AS VARCHAR), CAST(trade_effect AS VARCHAR), "
                      "CAST(residual AS VARCHAR), dq_flag FROM attribution_monthly ORDER BY 1, 2").fetchall()


def _usd_count(db, month=JUNE):
    return db.execute("SELECT COUNT(*) FROM attribution_monthly_in_r WHERE month = ?", [month]).fetchone()[0]


def test_compute_month_writes_usd_rows_idempotently_and_cny_unchanged(db):
    _am8(db)
    with patch.object(air, "compute_month_in_r", side_effect=RuntimeError("off")):
        compute_month(db, JUNE)
    cny_only = _cny_rows(db)
    first = compute_month(db, JUNE)
    second = compute_month(db, JUNE)
    assert _cny_rows(db) == cny_only
    assert first["usd_rows"] == second["usd_rows"] == 2 and first["usd_unknown"] == 0
    assert _usd_count(db) == 2 and first["usd_warning"] is None


def test_a_raising_usd_path_keeps_the_cny_rows_and_warns(db):
    _am8(db)
    with patch.object(air, "compute_month_raw_in_r", side_effect=RuntimeError("boom")):
        summary = compute_month(db, JUNE)
    assert summary["rows"] == 2 and len(_cny_rows(db)) == 2
    assert summary["usd_rows"] == 0 and "RuntimeError" in summary["usd_warning"]


def test_a_failed_write_rolls_back_to_the_previous_partition(db):
    _am8(db)
    compute_month(db, JUNE)
    bad = [dict(r, asset_id=None) for r in _usd(db)]  # NOT NULL violation inside the transaction
    with patch.object(air, "compute_month_raw_in_r", return_value=bad):
        summary = compute_month(db, JUNE)
    assert "usd_warning" in summary and summary["usd_warning"]
    assert _usd_count(db) == 2


def test_no_stored_rate_skips_the_usd_month_with_a_warning(db):
    _register(db, "CN_FUND_SYN", "CN Equity")
    holding(db, "2026-06-30", "CN_FUND_SYN", "CN_Fund_Excel", qty=1, native=100.0, currency="CNY")
    summary = compute_month(db, JUNE)
    assert summary["rows"] == 1 and summary["usd_skipped"] and "no stored USDCNY" in summary["usd_warning"]
    assert _usd_count(db) == 0


def _only_missing_closes(warning):
    """The fixture stores no market_daily close, so its month ends keep their own price (B50)."""
    return warning.startswith("Attribution month ends without that day's price: ") and "; " not in warning


def test_backfill_runs_once_and_sets_the_flag(db):
    _am8(db)
    db.execute("INSERT INTO sync_state (key, value) VALUES (?, '{}')", [attr.RECOMPUTE_FLAG])
    months = []
    real = air.compute_month_in_r

    def counting(conn, month, currency="USD", **kw):
        months.append(month)
        return real(conn, month, currency, **kw)

    with patch.object(air, "compute_month_in_r", side_effect=counting):
        info, warning = recompute_after_sync(db, today=date(2026, 7, 15))
        assert "USD backfilled" in info and _only_missing_closes(warning)
        assert months[:7] == [date(2026, m, 1) for m in range(1, 8)]
        assert db.execute("SELECT 1 FROM sync_state WHERE key = ?", [FLAG]).fetchone()
        months.clear()
        info, warning = recompute_after_sync(db, today=date(2026, 7, 15))
    assert months == [date(2026, 6, 1), date(2026, 7, 1)] and "USD" not in info and _only_missing_closes(warning)


def test_full_cny_recompute_also_sets_the_usd_flag(db):
    _am8(db)
    info, warning = recompute_after_sync(db, today=date(2026, 7, 15))
    assert "one-time" in info and _only_missing_closes(warning)
    assert db.execute("SELECT 1 FROM sync_state WHERE key = ?", [FLAG]).fetchone()
    assert _usd_count(db) == 2


def test_backfill_without_any_rate_leaves_the_flag_unset(db):
    db.execute("INSERT INTO sync_state (key, value) VALUES (?, '{}')", [attr.RECOMPUTE_FLAG])
    info, warning = recompute_after_sync(db, today=date(2026, 7, 15))
    assert "incomplete" in warning and "no stored USDCNY" in warning
    assert not db.execute("SELECT 1 FROM sync_state WHERE key = ?", [FLAG]).fetchone()


def test_only_usd_is_accepted(db):
    with pytest.raises(ValueError):
        air.compute_month_in_r(db, JUNE, "CNY")


# ── rates and the dq threshold ──────────────────────────────────────────────

def test_ratebook_into_usd_and_preload_equal_the_daily_lookup(db):
    seed_rate_path(db, {"2026-05-29": 7.20, "2026-06-15": 7.15})
    seed_rate_path(db, {"2026-05-29": 0.92}, pair="HKDCNY")
    lookup, loaded = RateBook(db, to="USD"), RateBook(db, to="USD")
    assert loaded.preload(date(2026, 5, 25), date(2026, 6, 30)) == 2
    for day in (date(2026, 5, 31), date(2026, 6, 3), date(2026, 6, 5), date(2026, 6, 16), date(2026, 6, 25)):
        for code in ("USD", "CNY", "HKD"):
            assert loaded.get(code, day) == lookup.get(code, day)
    assert lookup.get("CNY", date(2026, 5, 31)) == pytest.approx(1 / 7.20)
    assert lookup.get("HKD", date(2026, 5, 31)) == pytest.approx(0.92 / 7.20)
    assert lookup.get("CNY", date(2026, 6, 5)) is None  # 7 days after the last row
    assert RateBook(db).get("USD", date(2026, 6, 15)) == 7.15 and RateBook(db).get("CNY", JUNE) == 1.0


def test_dq_threshold_is_500_cny_at_the_rows_month_end_rate(db):
    seed_rate_path(db, {"2026-05-31": 7.20, "2026-06-30": 5.00})
    _register(db, "CASH_OTHER", "Cash Deposit")  # not FS cash: no tag absorption
    for snap, mv in (("2026-05-31", 1000.0), ("2026-06-30", 1000.0)):
        db.execute("INSERT INTO holdings (snapshot_date, asset_id, quantity, market_value, currency, account, "
                   "source_system, is_shadow) VALUES (?, 'CASH_OTHER', 0, ?, 'CNY', 'T', 'X', FALSE)",
                   [snap, mv])
    row = _row(_usd(db), "CASH_OTHER")  # qty 0: no held term, the move is residual
    assert row["residual"] == pytest.approx(round(1000 / 5.0, 2) - round(1000 / 7.2, 2))
    assert row["dq_flag"] is False  # 61.11 < 500 ÷ 5.00 = 100 (not 500 ÷ today's rate)
