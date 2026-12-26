"""Hang Seng gate, gap band, cross-check and which value is in use (valuation-d1-engine.md F3)."""
from datetime import date, timedelta
from itertools import product

import pytest

from src.services.valuation import d1_config as cfg
from src.services.valuation import d1_engine as engine
from src.services.valuation.d1_engine import SeriesPoint

FRI = date(2026, 10, 30)


def pts(*pairs):
    return [SeriesPoint(day, pe) for day, pe in pairs]


@pytest.mark.parametrize("a,b,gate", [
    (74.99, 74.99, "pass"), (75.0, 10.0, "vetoed"), (10.0, 75.0, "vetoed"), (75.0, 75.0, "vetoed"),
    (75.0, None, "vetoed"), (None, 95.0, "vetoed"), (74.99, None, "incomplete"), (None, 74.99, "incomplete"),
    (None, None, "incomplete")])
def test_veto_gate(a, b, gate):
    assert engine.hsi_gates(a, b).veto_gate == gate


@pytest.mark.parametrize("a,b,pause", [
    (75.01, 75.01, True), (75.0, 95.0, False), (95.0, 75.0, False), (75.0, 75.0, False),
    (75.0, None, False), (None, 10.0, False), (75.01, None, None), (None, 75.01, None), (None, None, None)])
def test_dca_pause(a, b, pause):
    assert engine.hsi_gates(a, b).dca_pause is pause


def test_pass_needs_two_usable_values_and_the_gate_is_symmetric():
    for a, b in product([None, 0, 50, 74.99, 75, 75.01, 100], repeat=2):
        gates = engine.hsi_gates(a, b)
        assert gates == engine.hsi_gates(b, a)
        if gates.veto_gate == "pass":
            assert a is not None and b is not None and a < 75 and b < 75
        if gates.dca_pause:
            assert a is not None and b is not None and a > 75 and b > 75


OLD, NEW = date(2026, 12, 10), date(2026, 12, 20)


@pytest.mark.parametrize("auto,manual,latest,auto_first", [
    (NEW, OLD, "auto", "auto"), (OLD, NEW, "manual", "auto"), (NEW, NEW, "auto", "auto"),
    (NEW, None, "auto", "auto"), (None, OLD, "manual", "manual"), (None, None, None, None)])
def test_which_value_is_in_use(auto, manual, latest, auto_first):
    assert engine.pick_value("latest", auto, manual) == latest
    assert engine.pick_value("auto_first", auto, manual) == auto_first


def test_the_rules_are_assigned_as_ruled():
    assert {r.pick_rule for r in cfg.HSI_READINGS} == {"latest"}
    assert {r.pick_rule for r in cfg.CSI_READINGS} == {"auto_first"}
    assert {r.max_age_days for r in cfg.READINGS.values()} == {14}


@pytest.mark.parametrize("a,b,split", [
    (74.99, 75.0, True), (75.0, 75.01, True), (75.01, 85.0, False), (10, 74.99, False), (81, 99, False), (60, 90, True)])
def test_split_across_the_veto_or_pause_line(a, b, split):
    assert engine.splits_lines(a, b) is split
    assert engine.splits_lines(b, a) is split


def test_month_end_tail_starts_after_enius_last_date():
    eniu = pts((FRI - timedelta(days=1), 13), (FRI, 13))
    official = pts((date(2026, 9, 30), 12), (FRI, 13), (date(2026, 11, 30), 12.5))
    assert engine.month_end_tail(eniu, official) == pts((date(2026, 11, 30), 12.5))
    assert engine.month_end_tail([], official) == []


def test_missing_weekdays_leave_out_the_month_ends_themselves():
    assert engine.missing_weekdays(FRI, []) == 0
    assert engine.missing_weekdays(FRI, pts((date(2026, 11, 2), 12))) == 0       # the next weekday: nothing missing
    assert engine.missing_weekdays(FRI, pts((date(2026, 11, 30), 12))) == 20
    assert engine.missing_weekdays(FRI, pts((date(2026, 11, 30), 12), (date(2026, 12, 31), 12))) == 42


def test_gap_band_is_none_or_all_of_the_missing_days():
    assert engine.gap_band(5, 10, 0) is None
    band = engine.gap_band(1305, 2250, 20)
    assert (round(float(band.low), 2), round(float(band.high), 2), band.crosses_line) == (57.49, 58.37, False)


@pytest.mark.parametrize("count_le,n,missing,crosses", [
    (740, 990, 10, True),     # 74.0 – 75.0: 75 exactly vetoes
    (739, 990, 10, False),    # 73.9 – 74.9
    (750, 990, 10, True),     # 75.0 – 76.0: 75 exactly does not pause, 76 does
    (751, 990, 10, False)])   # 75.1 – 76.1
def test_gap_band_uses_the_gates_own_comparisons(count_le, n, missing, crosses):
    assert engine.gap_band(count_le, n, missing).crosses_line is crosses


def test_cross_check_compares_the_last_value_on_or_before_the_month_end():
    eniu = pts((date(2026, 8, 28), 14.00), (date(2026, 9, 30), 13.79), (FRI, 13.05))
    good = pts((date(2026, 8, 31), 14.05), (date(2026, 9, 30), 13.79), (FRI, 13.04), (date(2026, 11, 30), 99.0))
    assert engine.official_mismatches(eniu, good) == (3, [])                    # 0.05 exactly is accepted
    bad = pts((date(2026, 8, 31), 14.06), (date(2026, 9, 30), 13.79))
    assert engine.official_mismatches(eniu, bad) == (2, [date(2026, 8, 31)])
    assert engine.official_mismatches(eniu, pts((date(2026, 8, 10), 5.0))) == (0, [])  # nothing within 5 days
    assert engine.official_mismatches([], good) == (0, [])


# ── B73: Official Month-End Fallback Mode ────────────────────────────────────

def _month_ends_between(start_year: int, start_month: int, count: int, *, pe_base: float = 10.0):
    """Build ``count`` consecutive calendar month-end SeriesPoints (last weekday of each month)."""
    out = []
    y, m = start_year, start_month
    for i in range(count):
        nxt = date(y + (m // 12), (m % 12) + 1, 1)
        day = nxt - timedelta(days=1)
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        out.append(SeriesPoint(day, round(pe_base + 0.05 * i, 2)))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def test_missing_calendar_months_counts_holes_between_consecutive_points():
    seq = _month_ends_between(2026, 8, 6)
    assert engine.missing_calendar_months(seq) == 0
    assert engine.missing_calendar_months([seq[0], seq[2], seq[5]]) == 3        # Sep, Nov, Dec missing
    assert engine.missing_calendar_months([seq[0]]) == 0
    assert engine.missing_calendar_months([]) == 0


def test_monthly_official_series_takes_official_over_eniu_in_overlapping_month():
    eniu = pts(
        (date(2026, 9, 29), 11.0), (date(2026, 9, 30), 11.5),
        (date(2026, 10, 15), 12.0), (date(2026, 10, 30), 12.2),
        (date(2026, 11, 10), 12.4),                                             # Eniu stopped mid-Nov
    )
    official = pts((date(2026, 11, 30), 12.8), (date(2026, 12, 31), 13.0))
    merged = engine.monthly_official_series(eniu, official, date(2027, 1, 5))
    assert merged == pts(
        (date(2026, 9, 30), 11.5),
        (date(2026, 10, 30), 12.2),
        (date(2026, 11, 30), 12.8),                                             # official wins over mid-month Eniu
        (date(2026, 12, 31), 13.0),
    )


def test_official_reading_switches_to_monthly_only_when_gap_exceeds_65_and_months_continuous():
    eniu = _month_ends_between(2017, 1, 118, pe_base=9.0)                       # 2017-01 .. 2026-10 (118 months)
    tail_jan = _month_ends_between(2026, 11, 3, pe_base=14.0)                   # Nov, Dec, Jan → 62 missing weekdays
    daily_res = engine.official_reading(eniu, tail_jan, date(2027, 2, 5))
    assert daily_res is not None
    assert (daily_res.frequency, daily_res.missing_days, daily_res.ends_on_month_end) == ("daily", 62, True)

    tail_feb = _month_ends_between(2026, 11, 4, pe_base=14.0)                   # Nov..Feb → 81 weekdays > 65, 0 missing months
    monthly_res = engine.official_reading(eniu, tail_feb, date(2027, 3, 5))
    assert monthly_res is not None
    assert (monthly_res.frequency, monthly_res.missing_days, monthly_res.ends_on_month_end) == ("monthly", 0, True)
    assert (monthly_res.stats.as_of, monthly_res.stats.sample_count) == (tail_feb[-1].day, 120)

    # Drop Jan 2027 → 1 missing calendar month → stays daily with missing_days > 65 so panel marks series_gap.
    with_hole = [tail_feb[0], tail_feb[1], tail_feb[3]]
    gap_res = engine.official_reading(eniu, with_hole, date(2027, 3, 5))
    assert gap_res is not None
    assert gap_res.frequency == "daily" and gap_res.missing_days > cfg.HSI_MAX_MISSING_DAYS


def test_official_monthly_reading_rejects_no_newer_month_and_short_official_only():
    eniu = _month_ends_between(2017, 1, 118, pe_base=9.0)                       # ends 2026-10
    same_month = [eniu[-1]]
    assert engine.official_monthly_reading(eniu, same_month, date(2027, 3, 5)) is None
    assert engine.official_monthly_reading([], _month_ends_between(2026, 3, 12), date(2027, 3, 5)) is None
    full_official = _month_ends_between(2017, 3, 120, pe_base=10.0)             # 10 full years of official month-ends
    res = engine.official_reading([], full_official, date(2027, 3, 5))
    assert res is not None and res.frequency == "monthly" and res.stats.sample_count == 120
