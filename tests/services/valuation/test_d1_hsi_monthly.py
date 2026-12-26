"""B73: Hang Seng D1 source 1 Official Month-End Fallback Mode end-to-end service tests."""
from datetime import date, timedelta

import pytest

from src.services.valuation import d1_config as cfg
from src.services.valuation.d1_engine import RawPoint
from src.services.valuation.d1_errors import D1FetchError
from tests.services.valuation import _d1_fixture as fx
from tests.services.valuation._d1_fixture import FRIDAY, outcomes, panel, series, source

HIST_START = date(2016, 1, 4)
NOV_26 = date(2026, 11, 30)
DEC_26 = date(2026, 12, 31)
JAN_27 = date(2027, 1, 29)
FEB_27 = date(2027, 2, 26)
MAR_27 = date(2027, 3, 31)
APR_27 = date(2027, 4, 30)
MAY_27 = date(2027, 5, 31)


@pytest.fixture
def path(tmp_path):
    return fx.build_db(tmp_path / "d1_monthly.duckdb")


@pytest.fixture
def net():
    return fx.FakeNet()


@pytest.fixture
def refresh(path, net, monkeypatch):
    yield from fx.refresher(path, net, monkeypatch)


def _setup_stopped_eniu(net, month_ends, *, eniu_share=58.0, tail_pe=None, danjuan_share=40.0, eval_day=date(2027, 3, 5)):
    """Eniu frozen at 2026-10-30; HSIL publishes the given month-ends; Danjuan stays independent & fresh."""
    net.eniu = series(eniu_share, first=HIST_START, last=FRIDAY, fingerprints=False)
    pe = net.eniu[-1].pe if tail_pe is None else tail_pe
    overlap = net._month_ends()
    combined = overlap + [RawPoint(day, pe) for day in month_ends]
    net.month_end = combined[-12:]                                             # realistic 12-row hsi.xls
    net.danjuan = series(danjuan_share, first=HIST_START, last=eval_day - timedelta(days=1), fingerprints=False, step=5)
    return pe


def test_daily_mode_preserved_when_eniu_gap_within_65_weekdays(path, refresh, net):
    eval_day = date(2027, 2, 5)
    _setup_stopped_eniu(net, [NOV_26, DEC_26, JAN_27], eval_day=eval_day)      # 62 missing weekdays <= 65
    result = refresh(today=eval_day, targets=["hsi"])
    assert outcomes(result)["hsi_official"] == ("refreshed", None)
    shown = panel(path, today=eval_day)
    auto = source(shown, "hsi_official")["auto"]
    assert (auto["frequency"], auto["data_source"], auto["latest_point_source"]) == (
        "daily", cfg.HSI_OFFICIAL_DAILY_SOURCE, "hsi_month_end")
    assert auto["gap_missing_days"] == 62 and auto["uncertainty_band"] is not None
    assert auto["max_age_days"] == 45 and auto["unusable_reason"] is None
    assert shown["hsi"]["veto_gate"] == "pass"


def test_feb_to_may_2027_transitions_cleanly_to_official_monthly_mode(path, refresh, net):
    """Simulates crossing the Feb–Mar 2027 65-weekday cliff and continuing through May 2027."""
    schedule = [
        ([NOV_26, DEC_26, JAN_27, FEB_27], date(2027, 3, 5)),
        ([NOV_26, DEC_26, JAN_27, FEB_27, MAR_27], date(2027, 4, 6)),
        ([NOV_26, DEC_26, JAN_27, FEB_27, MAR_27, APR_27], date(2027, 5, 6)),
        ([NOV_26, DEC_26, JAN_27, FEB_27, MAR_27, APR_27, MAY_27], date(2027, 6, 4)),
    ]
    for month_ends, eval_day in schedule:
        _setup_stopped_eniu(net, month_ends, eval_day=eval_day)
        result = refresh(today=eval_day, targets=["hsi"])
        assert result["status"] == "ok"
        assert outcomes(result)["hsi_official"] == ("refreshed", None)
        shown = panel(path, today=eval_day)
        row = source(shown, "hsi_official")
        auto = row["auto"]
        assert (auto["frequency"], auto["data_source"], auto["latest_point_source"]) == (
            "monthly", cfg.HSI_OFFICIAL_MONTHLY_SOURCE, "hsi_month_end")
        assert (auto["as_of_date"], auto["gap_missing_days"], auto["uncertainty_band"]) == (
            month_ends[-1].isoformat(), 0, None)
        assert (auto["max_age_days"], auto["unusable_reason"], auto["is_expired"]) == (45, None, False)
        assert 119 <= auto["sample_count"] <= 121
        assert (row["in_use"], row["not_in_use_reason"], shown["hsi"]["veto_gate"]) == ("auto", None, "pass")
        # Stored snapshot matches end_date recompute field-for-field.
        recomputed = source(panel(path, today=eval_day, end_date=eval_day), "hsi_official")["auto"]
        assert auto == recomputed

    # Even if Eniu stops responding later, stored Eniu + fresh HSIL keep monthly mode usable (attempt=partial).
    net.eniu = D1FetchError("timeout")
    june_later = date(2027, 6, 5)
    res = refresh(today=june_later, force_refresh=True, targets=["hsi"])
    assert outcomes(res)["hsi_official"] == ("refreshed", "timeout")
    row = source(panel(path, today=june_later), "hsi_official")
    assert (row["in_use"], row["auto"]["frequency"], row["last_attempt"]["status"]) == ("auto", "monthly", "partial")

    # If Eniu resumes cleanly later, source 1 automatically returns to daily mode.
    net.eniu = series(58.0, first=HIST_START, last=date(2027, 6, 4), fingerprints=False)
    net.month_end = None
    refresh(today=date(2027, 6, 6), force_refresh=True, targets=["hsi"])
    back = source(panel(path, today=date(2027, 6, 6)), "hsi_official")["auto"]
    assert (back["frequency"], back["data_source"], back["latest_point_source"], back["max_age_days"]) == (
        "daily", cfg.HSI_OFFICIAL_DAILY_SOURCE, "eniu", 14)


def test_official_mismatch_still_disables_source_1_in_monthly_mode(path, refresh, net):
    eval_day = date(2027, 3, 5)
    _setup_stopped_eniu(net, [NOV_26, DEC_26, JAN_27, FEB_27], eval_day=eval_day)
    refresh(today=eval_day, targets=["hsi"])
    assert source(panel(path, today=eval_day), "hsi_official")["auto"]["frequency"] == "monthly"

    # Corrupt an overlapping date (FRIDAY = 2026-10-30) in HSIL file → must disable immediately.
    good_month_ends = list(net.month_end)
    net.month_end = [RawPoint(p.day, 99.0 if p.day == FRIDAY else p.pe) for p in good_month_ends]
    result = refresh(today=eval_day, force_refresh=True, targets=["hsi"])
    assert outcomes(result)["hsi_official"] == ("failed", "official_mismatch")
    shown = panel(path, today=eval_day)
    row = source(shown, "hsi_official")
    assert (row["in_use"], row["not_in_use_reason"], row["auto"]["unusable_reason"]) == (
        None, "official_mismatch", "official_mismatch")
    assert shown["hsi"]["veto_gate"] == "incomplete"
    assert source(panel(path, today=eval_day, end_date=eval_day), "hsi_official")["in_use"] is None

    # Disagreement clears only when both components succeed and agree again.
    net.month_end = good_month_ends
    refresh(today=eval_day, force_refresh=True, targets=["hsi"])
    recovered = source(panel(path, today=eval_day), "hsi_official")
    assert (recovered["in_use"], recovered["auto"]["frequency"], recovered["auto"]["unusable_reason"]) == (
        "auto", "monthly", None)


@pytest.mark.parametrize("missing_tail", [
    [NOV_26, DEC_26, FEB_27],                                                   # 1 month missing (Jan 2027)
    [NOV_26, FEB_27],                                                           # 2 months missing (Dec, Jan)
    [FEB_27],                                                                   # 3 months missing
])
def test_missing_intermediate_month_ends_still_trigger_series_gap(path, refresh, net, missing_tail):
    eval_day = date(2027, 3, 5)
    _setup_stopped_eniu(net, missing_tail, eval_day=eval_day)
    result = refresh(today=eval_day, targets=["hsi"])
    assert outcomes(result)["hsi_official"] == ("refreshed", "series_gap")
    shown = panel(path, today=eval_day)
    row = source(shown, "hsi_official")
    assert (row["in_use"], row["not_in_use_reason"], row["auto"]["unusable_reason"]) == (
        None, "series_gap", "series_gap")
    assert row["auto"]["frequency"] == "daily" and row["auto"]["gap_missing_days"] > cfg.HSI_MAX_MISSING_DAYS
    assert shown["hsi"]["veto_gate"] == "incomplete"


@pytest.mark.parametrize("age,expired", [(45, False), (46, True)])
def test_stale_official_month_end_still_expires_in_monthly_mode(path, refresh, net, age, expired):
    eval_day = FEB_27 + timedelta(days=age)
    _setup_stopped_eniu(net, [NOV_26, DEC_26, JAN_27, FEB_27], eval_day=eval_day)
    refresh(today=eval_day, targets=["hsi"])
    shown = panel(path, today=eval_day)
    row = source(shown, "hsi_official")
    assert (row["auto"]["frequency"], row["auto"]["max_age_days"], row["auto"]["age_days"]) == ("monthly", 45, age)
    assert row["auto"]["is_expired"] is expired
    assert row["in_use"] == (None if expired else "auto")
    assert row["not_in_use_reason"] == ("auto_expired" if expired else None)
    assert shown["hsi"]["veto_gate"] == ("incomplete" if expired else "pass")


def test_danjuan_stays_strictly_independent_when_source_1_is_monthly(path, refresh, net):
    """Two Hang Seng sources are never merged or averaged: vetoed/pause gates use both independently."""
    eval_day = date(2027, 3, 5)
    # Push source 1 above the pause line while Danjuan stays at 40th → vetoed, dca_pause=False.
    _setup_stopped_eniu(net, [NOV_26, DEC_26, JAN_27, FEB_27], tail_pe=99.0, danjuan_share=40.0, eval_day=eval_day)
    refresh(today=eval_day, targets=["hsi"])
    shown = panel(path, today=eval_day)
    s1, s2 = source(shown, "hsi_official"), source(shown, "hsi_danjuan")
    assert (s1["auto"]["frequency"], s1["auto"]["data_source"], s1["at_or_above_veto_line"]) == (
        "monthly", "hsi_month_end", True)
    assert (s2["auto"]["frequency"], s2["auto"]["data_source"], s2["at_or_above_veto_line"]) == (
        "weekly", "danjuan", False)
    assert s1["auto"]["percentile"] == 100.0 and s2["auto"]["percentile"] < 45.0
    assert (shown["hsi"]["veto_gate"], shown["hsi"]["dca_pause"]) == ("vetoed", False)
