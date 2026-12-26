"""The daily closes step (BACKLOG B49 + B50, src/market_data/close_history.py).

Temp in-memory DBs, synthetic figures, no network: every fetcher is passed in or patched.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.market_data import close_history as ch
from src.market_data.close_history import complete_closes, confirmed_dates, needed_codes, store_closes
from src.market_data.fetchers import yfinance_fetcher as yf
from src.market_data.fetchers.types import DayClose
from src.services.attribution import RECOMPUTE_FROM_KEY

TODAY = date(2026, 11, 17)
D = date


@pytest.fixture
def db():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    conn.run_migrations()
    yield conn
    conn.close()


def _close(db, code, day, value, source="yfinance"):
    db.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES (?, ?, ?, ?)",
               [code, day, value, source])


def _closes(db, code):
    return {d: float(c) for d, c in db.execute(
        "SELECT date, close FROM market_daily WHERE code = ? ORDER BY date", [code]).fetchall()}


def _archive(db):
    return [(c, d, float(o), float(n), s) for c, d, o, n, s in db.execute(
        "SELECT code, date, old_close, new_close, old_data_source FROM market_daily_close_archive "
        "ORDER BY code, date").fetchall()]


def _hold(db, asset, snap, qty=10, shadow=False, source="Schwab_CSV", asset_class="US Equity"):
    db.execute("INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, currency, "
               "account, source_system, is_shadow) VALUES (?, ?, ?, ?, 1000, 'USD', 'T', ?, ?)",
               [snap, asset, asset, qty, source, shadow])
    db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?) "
               "ON CONFLICT DO NOTHING", [asset, asset, asset_class])


def _hint(db):
    row = db.execute("SELECT value FROM sync_state WHERE key = ?", [RECOMPUTE_FROM_KEY]).fetchone()
    return json.loads(row[0])["from"] if row and row[0] else None


def _us(close, adj=None, spread=0.01):
    """A day's bar: ``adj`` is the dividend-adjusted close, the range is close +/- ``spread``."""
    ratio = (adj or close) / close
    return lambda day: DayClose(day, close, close * (1 - spread) * ratio, close * (1 + spread))


# ── the Yahoo download ───────────────────────────────────────────────────────

def _frame(ticker_rows):
    """yf.download(group_by="ticker"): {ticker: [(day, close, adj, high, low, split)]}."""
    parts = {}
    for ticker, rows in ticker_rows.items():
        parts[ticker] = pd.DataFrame(
            [{"Close": c, "Adj Close": a, "High": h, "Low": lo, "Stock Splits": s} for _, c, a, h, lo, s in rows],
            index=pd.to_datetime([r[0] for r in rows]))
    return pd.concat(parts, axis=1)


def _download(frame):
    lib = MagicMock()
    lib.download.return_value = frame
    return lib, patch.object(yf, "_yfinance", return_value=lib)


def test_a_later_dividend_does_not_lower_the_close():
    lib, patched = _download(_frame({"BOND": [("2026-06-01", 100.0, 99.0, 100.5, 99.5, 0.0),
                                              ("2026-07-01", 100.2, 100.2, 100.5, 99.9, 0.0)]}))
    with patched:
        bars = yf.fetch_us_closes(["BOND"], D(2026, 6, 1), today=TODAY)["BOND"]
    assert [b.close for b in bars] == [100.0, 100.2]
    assert bars[0].low == pytest.approx(99.5 * 0.99) and bars[0].high == 100.5  # holds the adjusted 99.0
    kwargs = lib.download.call_args[1]
    assert kwargs["auto_adjust"] is False and kwargs["actions"] is True


def test_the_download_runs_through_tomorrow():
    """``end`` is exclusive and also cuts split events: a split effective today must be in the answer."""
    lib, patched = _download(_frame({"AAA": [("2026-11-16", 10.0, 10.0, 10.0, 10.0, 0.0)]}))
    with patched:
        yf.fetch_us_closes(["AAA"], D(2026, 11, 1), today=TODAY)
    assert lib.download.call_args[1]["end"] > TODAY + timedelta(days=1)


@pytest.mark.parametrize("ratio, stored_scale", [(2.0, 2.0), (1 / 3, 1 / 3)])
def test_later_splits_are_undone(ratio, stored_scale):
    """Yahoo rewrites the past for a split: a day before it is shown on the new basis. The split day is on it."""
    lib, patched = _download(_frame({"SPL": [
        ("2026-10-05", 60.0, 60.0, 61.0, 59.0, 0.0),
        ("2026-10-06", 61.0, 61.0, 62.0, 60.0, ratio),
        ("2026-10-07", 62.0, 62.0, 63.0, 61.0, 0.0)]}))
    with patched:
        bars = yf.fetch_us_closes(["SPL"], D(2026, 10, 1), today=TODAY)["SPL"]
    assert bars[0].close == pytest.approx(60.0 * stored_scale)
    assert bars[0].low == pytest.approx(59.0 * stored_scale)
    assert [b.close for b in bars[1:]] == [61.0, 62.0]


def test_a_ticker_without_data_is_absent_and_gaps_are_dropped():
    nan = float("nan")
    frame = _frame({"AAA": [("2026-11-02", 10.0, 10.0, 10.0, 10.0, 0.0), ("2026-11-03", nan, nan, nan, nan, nan)],
                    "BRK-B": [("2026-11-02", nan, nan, nan, nan, nan), ("2026-11-03", 500.0, 500.0, 501.0, 499.0, 0.0)],
                    "GONE": [("2026-11-02", nan, nan, nan, nan, nan), ("2026-11-03", nan, nan, nan, nan, nan)]})
    _, patched = _download(frame)
    with patched:
        out = yf.fetch_us_closes(["AAA", "BRK-B", "GONE", "OTHER"], D(2026, 11, 1), today=TODAY)
    assert {k: [b.close for b in v] for k, v in out.items()} == {"AAA": [10.0], "BRK-B": [500.0]}


# ── which codes ──────────────────────────────────────────────────────────────

def test_codes_come_from_held_and_traded_assets(db):
    _hold(db, "US_STK_BRK-B", "2026-11-16")
    _hold(db, "RSU_EMP", "2026-11-16", source="RSU_Excel")
    _hold(db, "ALTS_Paper_Gold", "2026-11-16", source="Gold_Excel", asset_class="Gold")
    _hold(db, "CN_FUND_900001", "2026-11-16", source="CN_Fund_Excel", asset_class="CN Equity")
    _hold(db, "CN_FUND_900009", "2026-11-16", source="CN_Fund_Excel", asset_class="Money Market")  # price 1
    _hold(db, "US_STK_SOLD", "2026-02-10", shadow=True)
    _hold(db, "US_STK_OLD", "2025-06-30", shadow=True)                                           # before the start
    _hold(db, "CASH_USD", "2026-11-16", asset_class="Cash")
    _hold(db, "INS_Policy", "2026-11-16", source="Insurance_Excel", asset_class="Insurance")
    assert needed_codes(db, TODAY) == {
        "BRK-B": ("us", TODAY), "EMP": ("us", TODAY), "Gold": ("gold", TODAY), "900001": ("cn_fund", TODAY),
        "SOLD": ("us", D(2026, 3, 17))}


def test_first_run_starts_at_the_history_start_and_reads_older_stored_days(db):
    _hold(db, "US_STK_AAA", "2026-11-16")
    _hold(db, "US_STK_BBB", "2026-11-16")
    _close(db, "BBB", "2025-10-01", 49.9)
    asked = []

    def fetch(codes, start):
        asked.append((codes, start))
        day = D(2025, 10, 1)
        return {c: [_us(50.0)(day), _us(51.0)(D(2025, 12, 31))] for c in codes}

    out = complete_closes(db, today=TODAY, fetch_us=fetch)
    assert asked == [(["AAA", "BBB"], D(2025, 10, 1))]
    assert _closes(db, "AAA") == {D(2025, 12, 31): 51.0}                           # inserted from the start on
    assert _closes(db, "BBB") == {D(2025, 10, 1): 50.0, D(2025, 12, 31): 51.0}     # an older stored day corrected
    assert (out.asked, out.stored, out.inserted, out.changed, out.warnings) == (2, 2, 2, 1, [])


@pytest.mark.parametrize("confirmed, through, today, due", [
    (None, D(2026, 11, 17), D(2026, 11, 17), True),
    (D(2026, 11, 13), D(2026, 11, 17), D(2026, 11, 17), False),   # fresh enough
    (D(2026, 11, 9), D(2026, 11, 17), D(2026, 11, 17), True),     # more than a week
    (D(2026, 10, 29), D(2026, 11, 2), D(2026, 11, 2), True),      # the last month end is missing
    (D(2026, 10, 30), D(2026, 11, 2), D(2026, 11, 2), False),     # 10-31 is a Saturday: Friday is enough
    (D(2026, 3, 17), D(2026, 3, 17), D(2026, 11, 17), False),     # sold and complete
])
def test_when_a_code_is_asked_for_again(confirmed, through, today, due):
    assert ch._due(confirmed, through, today) is due


def test_a_second_run_asks_for_nothing_and_changes_nothing(db):
    _hold(db, "US_STK_AAA", "2026-11-16")
    _close(db, "AAA", "2026-11-13", 9.9)
    fetch = MagicMock(return_value={"AAA": [_us(10.0)(D(2026, 11, 13)), _us(10.1)(D(2026, 11, 16))]})
    complete_closes(db, today=TODAY, fetch_us=fetch)
    before = (_closes(db, "AAA"), _archive(db))
    again = complete_closes(db, today=TODAY, fetch_us=fetch)
    assert fetch.call_count == 1 and again == ch.Summary()
    assert before == (_closes(db, "AAA"), _archive(db))


# ── what is written ──────────────────────────────────────────────────────────

def test_an_adjusted_close_is_corrected_and_archived(db):
    _close(db, "BOND", "2026-06-01", 98.0)
    res = store_closes(db, "BOND", "us", [_us(100.0, adj=98.0, spread=0.001)(D(2026, 6, 1))], today=TODAY)
    assert (res.changed, res.inserted, res.skipped, res.refused) == (1, 0, [], None)
    assert _closes(db, "BOND") == {D(2026, 6, 1): 100.0}
    assert _archive(db) == [("BOND", D(2026, 6, 1), 98.0, 100.0, "yfinance")]


def test_the_archive_keeps_the_first_close(db):
    """One row per code and day, so it cannot outgrow market_daily and a reversal restores the original."""
    _close(db, "AAA", "2026-06-01", 99.0, "old")
    store_closes(db, "AAA", "us", [_us(100.0, spread=0.05)(D(2026, 6, 1))], today=TODAY)
    store_closes(db, "AAA", "us", [_us(101.0, spread=0.05)(D(2026, 6, 1))], today=TODAY)
    assert _closes(db, "AAA") == {D(2026, 6, 1): 101.0}
    assert _archive(db) == [("AAA", D(2026, 6, 1), 99.0, 100.0, "old")]
    db.execute("UPDATE market_daily SET close = a.old_close, data_source = a.old_data_source "
               "FROM market_daily_close_archive a WHERE a.code = market_daily.code AND a.date = market_daily.date")
    assert _closes(db, "AAA") == {D(2026, 6, 1): 99.0}


def test_an_intraday_quote_is_replaced_once_the_day_is_over(db):
    _hold(db, "US_STK_AAA", "2026-11-02")
    _close(db, "AAA", "2026-11-02", 10.2)  # stored at 14:00, the close was 10.0
    bars = {"AAA": [_us(10.0, spread=0.05)(D(2026, 11, 2)), _us(10.5, spread=0.05)(D(2026, 11, 3))]}
    complete_closes(db, today=D(2026, 11, 3), fetch_us=lambda codes, start: bars)
    assert _closes(db, "AAA") == {D(2026, 11, 2): 10.0}  # the bar of "today" is never a close
    assert confirmed_dates(db) == {"AAA": D(2026, 11, 2)}


def test_one_unexplained_day_is_left_and_does_not_block_the_code(db):
    days = [D(2026, 6, 1) + timedelta(days=k) for k in range(5)]
    for d in days:
        _close(db, "AAA", d, 10.0)
    db.execute("UPDATE market_daily SET close = 42 WHERE date = ?", [days[2]])
    res = store_closes(db, "AAA", "us", [_us(10.01)(d) for d in days], today=TODAY)
    assert res.skipped == ["2026-06-03"] and res.changed == 4 and res.refused is None
    assert _closes(db, "AAA")[days[2]] == 42.0
    assert confirmed_dates(db)["AAA"] == days[-1]


def test_a_split_the_source_applied_refuses_the_whole_code(db):
    """Yahoo rescaled the past and sent no split event: nothing is written, the code is asked for again."""
    _hold(db, "US_STK_AAA", "2026-11-16")
    days = [D(2026, 11, 9) + timedelta(days=k) for k in range(5)]
    for d in days:
        _close(db, "AAA", d, 30.0)
    bars = {"AAA": [_us(10.0)(d) for d in days] + [_us(10.1)(D(2026, 11, 16))]}
    out = complete_closes(db, today=TODAY, fetch_us=lambda codes, start: bars)
    assert out.refused == ["AAA (5 of 5 days)"] and "refused" in out.warnings[0]
    assert set(_closes(db, "AAA").values()) == {30.0} and _archive(db) == [] and confirmed_dates(db) == {}


@pytest.mark.parametrize("stored, expected", [(1.05, 1.0), (1.2, 1.2)])
def test_funds_and_gold_are_corrected_within_ten_percent(db, stored, expected):
    _close(db, "900001", "2026-06-01", stored, "akshare_fund")
    store_closes(db, "900001", "cn_fund", [DayClose(D(2026, 6, 1), 1.0)], today=TODAY)
    assert _closes(db, "900001") == {D(2026, 6, 1): expected}


def test_rounding_is_not_a_correction(db):
    _close(db, "AAA", "2026-06-01", 40.4)
    res = store_closes(db, "AAA", "us", [_us(40.400001)(D(2026, 6, 1))], today=TODAY)
    assert res.changed == 0 and _archive(db) == []


def test_a_failed_write_changes_nothing(db):
    _close(db, "AAA", "2026-06-01", 9.9)
    bars = [_us(10.0)(D(2026, 6, 1)), _us(10.0)(D(2026, 6, 2))]
    with patch.object(ch, "_save_confirmed", side_effect=RuntimeError("stopped")), pytest.raises(RuntimeError):
        store_closes(db, "AAA", "us", bars, today=TODAY)
    assert _closes(db, "AAA") == {D(2026, 6, 1): 9.9} and _archive(db) == [] and _hint(db) is None
    assert store_closes(db, "AAA", "us", bars, today=TODAY).changed == 1


# ── the recompute hint ───────────────────────────────────────────────────────

def test_an_inserted_late_close_asks_for_its_month(db):
    """A QDII price published after the sync of the 1st: the month end took an older close until now."""
    for d in ("2026-10-28", "2026-10-29", "2026-11-03"):
        _close(db, "900001", d, 1.0, "akshare_fund")
    res = store_closes(db, "900001", "cn_fund", [DayClose(D(2026, 10, 30), 1.02)], today=TODAY)
    assert res.recompute_from == D(2026, 10, 1) and _hint(db) == "2026-10-01"


def test_a_close_no_month_end_uses_asks_for_nothing(db):
    for d in ("2026-10-30", "2026-11-13"):
        _close(db, "AAA", d, 10.0)
    res = store_closes(db, "AAA", "us", [_us(10.1, spread=0.05)(D(2026, 10, 14)),
                                         _us(10.1, spread=0.05)(D(2026, 11, 13))], today=TODAY)
    assert (res.inserted, res.changed, res.recompute_from) == (1, 1, None) and _hint(db) is None


def test_an_earlier_pending_hint_wins(db):
    db.execute("INSERT INTO sync_state (key, value) VALUES (?, ?)",
               [RECOMPUTE_FROM_KEY, json.dumps({"from": "2026-02-01", "by": "other"})])
    store_closes(db, "AAA", "us", [_us(10.0)(D(2026, 6, 30))], today=TODAY)
    assert _hint(db) == "2026-02-01"


# ── failures ─────────────────────────────────────────────────────────────────

def _three_kinds(db):
    _hold(db, "US_STK_AAA", "2026-11-16")
    _hold(db, "ALTS_Paper_Gold", "2026-11-16", source="Gold_Excel", asset_class="Gold")
    for code in ("900001", "900002"):
        _hold(db, f"CN_FUND_{code}", "2026-11-16", source="CN_Fund_Excel", asset_class="CN Equity")


def test_each_source_fails_alone_and_is_named(db):
    _three_kinds(db)

    def fund(code):
        if code == "900001":
            raise ConnectionError("down")
        return [DayClose(D(2026, 11, 16), 1.5)]

    out = complete_closes(db, today=TODAY, fetch_us=lambda codes, start: {},
                          fetch_gold=lambda: [DayClose(D(2026, 11, 16), 800.0)], fetch_cn=fund)
    assert out.failed == ["AAA (no closes)", "900001 (ConnectionError)"] and out.stored == 2
    assert out.warnings == ["Close history, not downloaded: AAA (no closes), 900001 (ConnectionError)"]
    assert set(confirmed_dates(db)) == {"Gold", "900002"}  # the others are asked for again

    out = complete_closes(db, today=TODAY, fetch_us=MagicMock(side_effect=OSError("x")),
                          fetch_gold=MagicMock(side_effect=AssertionError), fetch_cn=lambda c: fund("900002"))
    assert out.failed == ["AAA (OSError)"] and out.asked == 2


def test_the_time_budget_leaves_the_rest_for_the_next_sync(db):
    _three_kinds(db)
    fund = MagicMock(side_effect=AssertionError("not reached"))
    with patch.object(ch.time, "monotonic", side_effect=[0.0, 1.0, 61.0, 61.0]):
        out = complete_closes(db, today=TODAY, fetch_cn=fund,
                              fetch_us=lambda codes, start: {"AAA": [_us(10.0)(D(2026, 11, 16))]},
                              fetch_gold=lambda: [DayClose(D(2026, 11, 16), 800.0)])
    assert out.unreached == ["900001", "900002"] and out.stored == 2 and out.failed == []
    assert set(confirmed_dates(db)) == {"AAA", "Gold"}
    out = complete_closes(db, today=TODAY, fetch_cn=lambda code: [DayClose(D(2026, 11, 16), 1.5)])
    assert (out.asked, out.stored) == (2, 2)


def test_without_priced_assets_no_source_is_asked(db):
    never = MagicMock(side_effect=AssertionError("no request expected"))
    assert complete_closes(db, today=TODAY, fetch_us=never, fetch_cn=never, fetch_gold=never) == ch.Summary()


def test_the_sync_step_reports_failures_and_goes_on(db):
    from src.sync import orchestrator as orch
    from src.sync.orchestrator import SyncResult

    summary = ch.Summary(asked=3, stored=2, inserted=7, changed=1, failed=["900001 (ConnectionError)"])
    for returned, status, error in ((summary, "failed", "900001 (ConnectionError)"),
                                    (ch.Summary(), "ok", None)):
        result = SyncResult(success=True)
        with patch("src.market_data.refresh_guard.run_guarded_refresh", return_value={}), \
                patch("src.services.money.fx.update_rates",
                      return_value={"message": "FX", "warnings": [], "error": None}), \
                patch.object(ch, "complete_closes", return_value=returned):
            orch._run_phase3_price_refresh(db, result)
        step = next(s for s in result.steps if s.name == "P3.c_close_history")
        assert (step.status, step.error, step.critical) == (status, error, False) and result.success
        assert ("Close history: 2 of 3 code(s) checked, 7 close(s) added, 1 corrected"
                in result.info_messages) is (returned is summary)
        assert result.steps[-1].name == "P3.d_boundary_prices"
