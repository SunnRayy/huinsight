"""D1 method, step by step (docs/api-specs/valuation-d1-engine.md F2). Synthetic series only."""
from datetime import date, timedelta

import pytest

from src.services.valuation import d1_config as cfg
from src.services.valuation import d1_engine as engine
from src.services.valuation.d1_engine import RawPoint, SeriesPoint
from src.services.valuation.d1_errors import D1FetchError

MON = date(2026, 6, 1)


def raw(day, pe, close=None, volume=None):
    return RawPoint(day, pe, (close if close is not None else day.toordinal(), volume or day.toordinal()))


def pts(*pairs):
    return [SeriesPoint(day, pe) for day, pe in pairs]


def weekdays(start, count):
    day, out = start, []
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day)
        day += timedelta(days=1)
    return out


# ── cleaning ─────────────────────────────────────────────────────────────────

def test_empty_values_and_weekends_are_dropped_and_values_rounded():
    days = [MON + timedelta(days=i) for i in range(7)]
    rows = [raw(days[0], None), raw(days[1], ""), raw(days[2], "-"), raw(days[3], "12.346"),
            raw(days[4], 12.344), raw(days[5], 9.0), raw(days[6], 9.0)]
    assert engine.clean_points(rows, MON, days[-1]) == pts((days[3], 12.35), (days[4], 12.34))


def test_weekend_points_stay_when_the_source_has_make_up_days():
    saturday = date(2026, 6, 6)
    assert engine.clean_points([RawPoint(saturday, 10)], MON, saturday, drop_weekends=False) == pts((saturday, 10.0))


def test_holiday_filler_repeats_close_and_volume():
    rows = [raw(MON, 10, 100, 5), raw(MON + timedelta(days=1), 10, 100, 5), raw(MON + timedelta(days=2), 10, 100, 6)]
    assert [p.day for p in engine.clean_points(rows, MON, MON + timedelta(days=5))] == [MON, MON + timedelta(days=2)]


@pytest.mark.parametrize("bad", [0, -3, 500.01, "abc", float("nan"), float("inf")])
def test_a_bad_value_inside_the_range_fails_the_series(bad):
    with pytest.raises(D1FetchError) as err:
        engine.clean_points([raw(MON, 10), raw(MON + timedelta(days=1), bad)], MON, MON + timedelta(days=5))
    assert err.value.code == "bad_payload"


def test_a_bad_value_before_the_range_does_not_count():
    old = date(1973, 5, 31)
    assert engine.clean_points([raw(old, -1), raw(MON, 10)], MON, MON) == pts((MON, 10.0))


@pytest.mark.parametrize("start", [date(2024, 1, 1), date(2026, 5, 1)])   # a yearly segment, and a holiday start
def test_an_invented_first_row_is_dropped_and_the_real_day_kept(start):
    real = start + timedelta(days=1)
    rows = [raw(start, 11, 100, 5), raw(real, 11, 100, 5), raw(real + timedelta(days=1), 12)]
    kept = engine.drop_invented_first_row(rows, start)
    assert [p.day for p in kept] == [real, real + timedelta(days=1)]
    assert engine.drop_invented_first_row(rows, start - timedelta(days=1)) == rows   # not the requested start
    distinct = [raw(start, 11), raw(real, 11)]
    assert engine.drop_invented_first_row(distinct, start) == distinct


# ── calendar ─────────────────────────────────────────────────────────────────

def test_a_filler_with_a_slightly_different_close_is_removed_by_the_calendar():
    days = weekdays(MON, 3)
    series = {"csi_000300": pts((days[0], 10), (days[2], 11)), "csi_000905": pts((days[0], 20), (days[1], 20), (days[2], 21))}
    calendar = engine.build_calendar(series)
    kept, dropped, missing = engine.apply_calendar(series["csi_000905"], calendar)
    assert (calendar.source, [p.day for p in kept], dropped, missing) == ("csi300", [days[0], days[2]], [days[1]], [])


def test_missing_dates_are_listed_and_not_filled():
    days = weekdays(MON, 4)
    series = {"csi_000300": pts(*[(d, 10) for d in days]), "csi_000510": pts((days[1], 5), (days[3], 6))}
    kept, dropped, missing = engine.apply_calendar(series["csi_000510"], engine.build_calendar(series))
    assert ([p.day for p in kept], dropped, missing) == ([days[1], days[3]], [], [days[2]])


def test_stored_csi300_dates_are_the_calendar_and_majority_decides_newer_days_only():
    days = weekdays(MON, 5)
    everywhere = {key: pts(*[(d, 10) for d in days]) for key in ("csi_000905", "csi_000016", "csi_000510")}
    stored = [days[0], days[2]]            # CSI 300 did not trade on days[1], although all three others say so
    calendar = engine.build_calendar(everywhere, stored)
    assert calendar.source == "csi300_stored"
    assert sorted(calendar.days) == [days[0], days[2], days[3], days[4]]


def test_a_day_only_one_series_has_loses_the_majority_vote():
    days = weekdays(MON, 4)
    series = {"csi_000905": pts(*[(d, 10) for d in days]), "csi_000016": pts((days[0], 9), (days[3], 9)),
              "csi_000510": pts((days[0], 8), (days[1], 8), (days[3], 8))}
    calendar = engine.build_calendar(series)
    assert (calendar.source, sorted(calendar.days)) == ("majority", [days[0], days[1], days[3]])


def test_majority_counts_only_series_whose_range_covers_the_day():
    days = weekdays(MON, 4)
    series = {"csi_000905": pts(*[(d, 10) for d in days]), "csi_000510": pts((days[2], 8), (days[3], 8))}
    assert sorted(engine.build_calendar(series).days) == days


# ── window and reading ───────────────────────────────────────────────────────

def test_window_start_is_the_same_day_ten_years_earlier():
    assert engine.window_start(date(2026, 11, 5)) == date(2016, 11, 5)
    assert engine.window_start(date(2028, 2, 29)) == date(2018, 2, 28)
    assert engine.history_start(date(2028, 2, 29)) == date(2017, 2, 28)


def test_both_window_ends_count_and_the_day_before_does_not():
    end = date(2026, 6, 1)
    reading = engine.compute_reading(pts((date(2016, 5, 31), 1), (date(2016, 6, 1), 1), (end, 5)), end)
    assert (reading.sample_count, reading.first_date) == (2, date(2016, 6, 1))


def test_the_window_hangs_on_the_run_date_not_on_the_last_data_date():
    last, run = date(2026, 6, 1), date(2026, 6, 3)
    series = pts((date(2016, 6, 1), 1), (date(2016, 6, 2), 1), (date(2016, 6, 3), 9), (last, 5))
    by_run, by_last = engine.compute_reading(series, run), engine.compute_reading(series, last)
    assert (by_run.sample_count, by_run.percentile) == (2, 50.0)
    assert (by_last.sample_count, by_last.percentile) == (4, 75.0)
    assert by_run.as_of == last and by_run.window_end == run


def test_ties_count_as_at_or_below():
    days = weekdays(MON, 4)
    reading = engine.compute_reading(pts((days[0], 5), (days[1], 7), (days[2], 9), (days[3], 7)), days[3])
    assert (reading.count_le, reading.percentile) == (3, 75.0)


def test_no_point_in_the_window_is_no_reading():
    assert engine.compute_reading([], MON) is None
    assert engine.compute_reading(pts((date(2000, 1, 3), 5)), MON) is None


@pytest.mark.parametrize("days,years,short", [(3598, 9.9, False), (3597, 9.8, True), (840, 2.3, True)])
def test_short_history_is_marked_and_still_computed(days, years, short):
    reading = engine.compute_reading(pts((MON - timedelta(days=days), 5), (MON, 6)), MON)
    assert (reading.actual_years, reading.is_short_history, reading.percentile) == (years, short, 100.0)


def test_young_index_rule_ends_by_itself():
    assert engine.starts_short(None, MON) is False
    assert engine.starts_short(date(2024, 9, 3), MON) is True
    assert engine.starts_short(date(2024, 9, 3), date(2034, 9, 3)) is False


# ── replacing history ────────────────────────────────────────────────────────

def test_diff_writes_only_changes_and_removes_only_inside_the_response():
    days = weekdays(MON, 6)
    stored = {days[0]: 1.0, days[1]: 2.0, days[2]: 3.0, days[3]: 4.0, days[5]: 6.0}
    diff = engine.diff_series(stored, pts((days[1], 2.0), (days[3], 4.5), (days[4], 5.0)))
    assert diff.changed == pts((days[3], 4.5), (days[4], 5.0))
    assert diff.removed == [days[2]]
    assert diff.merged == pts((days[0], 1.0), (days[1], 2.0), (days[3], 4.5), (days[4], 5.0), (days[5], 6.0))
    assert engine.diff_series(stored, []).removed == []


def test_largest_gap():
    assert engine.largest_gap_days(pts((MON, 1), (MON + timedelta(days=9), 1), (MON + timedelta(days=11), 1))) == 9
    assert engine.largest_gap_days([]) == 0


# ── derived fields ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("line", cfg.DECISION_LINES)
@pytest.mark.parametrize("sign", [-1, 1])
@pytest.mark.parametrize("hundredths,near", [(9, True), (10, False), (11, False)])
def test_near_lines_on_the_exact_share(line, sign, hundredths, near):
    count = 100 * line + sign * hundredths                 # of 10,000 days: 0.01 pp each
    assert engine.near_decision_lines(count, 10_000) == ([line] if near else [])
    assert engine.near_lines_of_percentile(count / 100) == ([line] if near else [])


def test_near_uses_the_unrounded_share():
    assert engine.near_decision_lines(7493, 30_000) == [25]        # 24.9767 → 0.023 away
    assert engine.near_decision_lines(7478, 9_971) == [75]         # 74.99749, published as 75.00


@pytest.mark.parametrize("percentile,multiplier", [
    (0, 1.0), (24.99, 1.0), (25, 1.0), (50, 1.0), (75, 1.0), (75.01, 1.0), (100, 1.0)])
def test_multiplier_ladder(percentile, multiplier):
    assert engine.dca_multiplier(percentile) == multiplier


def test_every_percentile_has_exactly_one_step():
    for hundredths in range(0, 10_001):
        assert sum(step.holds(hundredths / 100) for step in cfg.DCA_LADDER) == 1


@pytest.mark.parametrize("percentile,gate", [(74.99, "pass"), (75.0, "pass"), (75.01, "vetoed"), (None, "incomplete")])
def test_csi_gate(percentile, gate):
    assert engine.csi_veto_gate(percentile) == gate


def test_published_method_agrees_with_what_the_engine_computes():
    method = engine.method_metadata()
    compare = {"gt": lambda p, line: p > line, "gte": lambda p, line: p >= line}
    csi, hsi, pause = method["veto_rules"]["csi"], method["veto_rules"]["hsi"], method["dca_pause_rule"]
    for p in (0, 24.99, 25, 50, 74.99, 75, 75.01, 100):
        steps = [s for s in method["dca_ladder"]
                 if (s["min"] is None or p > s["min"] or (s["min_inclusive"] and p == s["min"]))
                 and (s["max"] is None or p < s["max"] or (s["max_inclusive"] and p == s["max"]))]
        assert [s["multiplier"] for s in steps] == [engine.dca_multiplier(p)]
        assert compare[csi["vetoed_when"]](p, csi["line"]) == (engine.csi_veto_gate(p) == "vetoed")
        assert compare[hsi["vetoed_when"]](p, hsi["line"]) == (engine.hsi_gates(p, p).veto_gate == "vetoed")
        assert compare[pause["paused_when"]](p, pause["line"]) == engine.hsi_gates(p, p).dca_pause
    assert (method["window_years"], method["near_pp"], method["decision_lines"]) == (10, 0.1, [25, 50, 75])
