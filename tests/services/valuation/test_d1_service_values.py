"""Hang Seng source 1, expiry and manual values of the D1 service (valuation-d1-engine.md F3, Q1–Q4)."""
from datetime import date, timedelta

import pytest

from src.database.connector import connect_readonly_with_retry, connect_writable_with_retry
from src.services.valuation import d1_config as cfg
from src.services.valuation import d1_service
from src.services.valuation import d1_store as store
from src.services.valuation.d1_engine import RawPoint
from src.services.valuation.d1_errors import D1FetchError, D1ValidationError
from tests.services.valuation import _d1_fixture as fx
from tests.services.valuation._d1_fixture import FRIDAY, TODAY, YESTERDAY, manual, outcomes, panel, series, source

NOVEMBER_END, DECEMBER_END = date(2026, 11, 30), date(2026, 12, 21)


@pytest.fixture
def path(tmp_path):
    return fx.build_db(tmp_path / "d1.duckdb")


@pytest.fixture
def net():
    return fx.FakeNet()


@pytest.fixture
def refresh(path, net, monkeypatch):
    yield from fx.refresher(path, net, monkeypatch)


# ── Hang Seng source 1 ───────────────────────────────────────────────────────

def official(path, **kwargs):
    return source(panel(path, **kwargs), "hsi_official")


def stop_eniu(net, *month_ends, share=58.0, last=FRIDAY):
    """Eniu stopped publishing on ``last``; the official file goes on. The tail repeats Eniu's last value."""
    net.eniu, net.month_end = series(share, last=last, fingerprints=False), None
    value = net.eniu[-1].pe
    net.month_end = net._month_ends() + [RawPoint(day, value) for day in month_ends]


def test_month_ends_extend_eniu_and_the_gap_is_published(path, refresh, net):
    stop_eniu(net, NOVEMBER_END, DECEMBER_END)
    refresh()
    auto = official(path)["auto"]
    assert (auto["as_of_date"], auto["latest_point_source"], auto["gap_missing_days"]) == (
        DECEMBER_END.isoformat(), "hsi_month_end", 34)
    n, le = auto["sample_count"], auto["count_le"]
    assert auto["uncertainty_band"] == [round(100 * le / (n + 34), 2), round(100 * (le + 34) / (n + 34), 2)]
    assert auto["uncertainty_band"][0] < auto["percentile"] < auto["uncertainty_band"][1]
    assert auto["unusable_reason"] is None and official(path)["recheck_reasons"] == []
    with connect_readonly_with_retry(path) as db:
        assert DECEMBER_END in store.load_series(db, cfg.HSI_MONTH_END)
        assert DECEMBER_END not in store.load_series(db, cfg.HSI_ENIU)


@pytest.mark.parametrize("share,crosses", [(74.8, True), (73.0, False), (79.0, False)])
def test_a_band_across_a_line_forces_a_recheck(path, refresh, net, share, crosses):
    stop_eniu(net, NOVEMBER_END, DECEMBER_END, share=share)
    refresh()
    row = official(path)
    assert row["in_use"] == "auto" and ("gap_band" in row["recheck_reasons"]) is crosses
    assert row["needs_recheck"] is bool(row["recheck_reasons"])


@pytest.mark.parametrize("last,missing,usable", [(date(2026, 9, 18), 65, True), (date(2026, 9, 17), 66, False)])
def test_a_gap_over_65_weekdays_makes_source_1_unusable(path, refresh, net, last, missing, usable):
    stop_eniu(net, DECEMBER_END, last=last)
    result = refresh()
    row = official(path)
    assert row["auto"]["gap_missing_days"] == missing
    assert row["auto"]["percentile"] is not None                                       # on show either way
    if usable:
        assert (row["in_use"], outcomes(result)["hsi_official"]) == ("auto", ("refreshed", None))
        return
    assert (row["in_use"], row["not_in_use_reason"], row["auto"]["unusable_reason"]) == (None, "series_gap", "series_gap")
    assert outcomes(result)["hsi_official"] == ("refreshed", "series_gap") and result["status"] == "partial"
    assert panel(path)["hsi"]["veto_gate"] == "incomplete"
    net.eniu, net.month_end = series(58, fingerprints=False), None                     # Eniu publishes again
    refresh(force_refresh=True)
    assert official(path)["in_use"] == "auto"


def test_one_component_failing_is_partial(path, refresh, net):
    refresh()
    net.month_end = D1FetchError("http_error")
    result = refresh(force_refresh=True, targets=["hsi"])
    assert outcomes(result)["hsi_official"] == ("refreshed", "http_error") and result["status"] == "partial"
    row = official(path)
    assert (row["in_use"], row["last_attempt"]["status"], row["last_attempt"]["error_code"]) == ("auto", "partial", "http_error")


def test_month_ends_alone_are_no_reading(path, refresh, net):
    net.eniu = D1FetchError("timeout")
    assert outcomes(refresh())["hsi_official"] == ("failed", "timeout")
    assert official(path)["auto"] is None


def test_a_mismatch_disables_the_source_until_both_agree_again(path, refresh, net):
    refresh()
    good, value = net.eniu, official(path)["auto"]
    net.month_end = net._month_ends()[:-2] + [RawPoint(NOVEMBER_END, 99.0)]
    result = refresh(force_refresh=True, targets=["hsi"])
    assert outcomes(result)["hsi_official"] == ("failed", "official_mismatch")
    row = official(path)
    assert (row["in_use"], row["not_in_use_reason"]) == (None, "official_mismatch")    # at once, whatever its age
    assert row["auto"]["percentile"] == value["percentile"]
    assert source(panel(path, end_date=TODAY), "hsi_official")["in_use"] is None
    with connect_readonly_with_retry(path) as db:
        assert 99.0 not in store.load_series(db, cfg.HSI_MONTH_END).values()

    net.eniu = net.month_end = D1FetchError("timeout")                                 # a later failure
    refresh(force_refresh=True, targets=["hsi"])
    assert official(path)["not_in_use_reason"] == "official_mismatch"
    net.eniu = good                                                                    # only one side is fresh
    refresh(force_refresh=True, targets=["hsi"])
    assert official(path)["not_in_use_reason"] == "official_mismatch"
    manual(path, "hsi_official", 55.5)
    assert official(path)["in_use"] == "manual"
    with connect_writable_with_retry(path) as db:
        d1_service.clear_manual_override(db, "hsi_official")
    net.month_end = None                                                               # both fresh, and they agree
    refresh(force_refresh=True, targets=["hsi"])
    row = official(path)
    assert (row["in_use"], row["auto"]["unusable_reason"], row["last_attempt"]["status"]) == ("auto", None, "ok")


# ── expiry and manual values ─────────────────────────────────────────────────

@pytest.mark.parametrize("age,expired", [(14, False), (15, True)])
def test_a_value_expires_after_14_days_without_any_refresh(path, refresh, age, expired):
    refresh()
    shown = panel(path, today=YESTERDAY + timedelta(days=age))
    for row in shown["csi"] + shown["hsi"]["sources"][:1]:
        assert (row["auto"]["age_days"], row["auto"]["is_expired"]) == (age, expired)
        assert row["not_in_use_reason"] == ("auto_expired" if expired else None)
    assert shown["csi"][0]["veto_gate"] == ("incomplete" if expired else "pass")
    assert shown["hsi"]["veto_gate"] == ("incomplete" if expired else "pass")


def test_hang_seng_uses_the_later_value_and_csi_the_automatic_one(path, refresh, net):
    net.csi["000300"] = net.csi["000905"] = series(50, last=date(2026, 12, 18))
    stop_eniu(net, date(2026, 12, 18), share=40)
    refresh()
    row = manual(path, "hsi_official", 55.5, date(2026, 12, 18))
    assert row["in_use"] == "auto" and row["manual"]["source_label"] == "Synthetic screen"          # a tie
    row = manual(path, "hsi_official", 55.5, date(2026, 12, 21))
    assert (row["in_use"], row["is_manual"], row["auto"]["percentile"] is not None) == ("manual", True, True)
    shown = panel(path)
    assert shown["hsi"]["uses_manual"] is True and shown["hsi"]["veto_gate"] == "pass"
    assert manual(path, "csi_000300", 90, date(2026, 12, 21))["in_use"] == "auto"
    later = panel(path, today=date(2027, 1, 4))                                        # auto 17 days old, manual 14
    assert source(later, "csi_000300")["in_use"] == "manual"
    assert source(later, "csi_000300")["veto_gate"] == "vetoed"


@pytest.mark.parametrize("percentile,split", [(75.0, True), (74.99, False), (12.0, False)])
def test_values_on_both_sides_of_a_line_force_a_recheck(path, refresh, percentile, split):
    refresh()                                                                          # automatic: 58
    row = manual(path, "hsi_official", percentile, YESTERDAY)
    assert row["in_use"] == "auto" and ("auto_manual_split" in row["recheck_reasons"]) is split


def test_a_manual_value_near_a_line_needs_a_recheck(path):
    row = manual(path, "hsi_danjuan", 74.95)
    assert row["manual"]["near_decision_lines"] == [75] and row["recheck_reasons"] == ["near_line"]
    assert row["at_or_above_veto_line"] is False


@pytest.mark.parametrize("key,reason,multiplier", [("csi_931139", "short_history", None), ("csi_000510", "short_history", None),
                                                   ("csi_000016", None, 1.0)])
def test_a_short_index_never_gets_a_multiplier(path, refresh, net, key, reason, multiplier):
    row = manual(path, key, 20.0)                                                      # never fetched: judged by its start
    assert (row["veto_gate"], row["dca_reason"], row["dca_multiplier"]) == ("pass", reason, multiplier)
    net.csi["931139"] = series(20, first=date(2019, 3, 7))
    net.csi["000510"] = series(20, first=date(2024, 9, 3))
    net.csi["000016"] = series(20)
    refresh()
    row = source(panel(path), key)
    assert (row["in_use"], row["dca_reason"], row["dca_multiplier"]) == ("auto", reason, multiplier)


def test_both_missing_or_expired(path):
    manual(path, "hsi_official", 50.0)
    row = source(panel(path, today=YESTERDAY + timedelta(days=15)), "hsi_official")
    assert (row["in_use"], row["not_in_use_reason"], row["manual"]["is_expired"]) == (None, "manual_expired", True)


@pytest.mark.parametrize("change,code", [
    ({"pe_ttm": 0}, "override_value_invalid"), ({"pe_ttm": 500.1}, "override_value_invalid"),
    ({"pe_ttm": None}, "override_value_invalid"), ({"pe_ttm": "x"}, "override_value_invalid"),
    ({"pe_ttm": True}, "override_value_invalid"), ({"pe_ttm": 0.001}, "override_value_invalid"),
    ({"percentile": -0.01}, "override_value_invalid"), ({"percentile": 100.01}, "override_value_invalid"),
    ({"percentile": float("nan")}, "override_value_invalid"),
    ({"as_of_date": "2026-12-24"}, "override_date_out_of_range"), ({"as_of_date": "2026-12-08"}, "override_date_out_of_range"),
    ({"as_of_date": None}, "override_date_out_of_range"), ({"as_of_date": "soon"}, "override_date_out_of_range"),
    ({"source_label": "  "}, "override_label_invalid"), ({"source_label": "x" * 81}, "override_label_invalid"),
    ({"notes": "x" * 501}, "notes_too_long")])
def test_manual_value_checks(path, change, code):
    values = {"pe_ttm": 12.4, "percentile": 55.5, "as_of_date": "2026-12-09", "source_label": "Synthetic", **change}
    with connect_writable_with_retry(path) as db:
        with pytest.raises(D1ValidationError) as err:
            d1_service.set_manual_override(db, "hsi_official", today=TODAY, **values)
        assert store.latest_override(db, "hsi_official", TODAY) is None
    assert err.value.code == code


def test_clearing(path):
    manual(path, "hsi_official", 50.0, date(2026, 12, 10))
    manual(path, "hsi_official", 60.0, date(2026, 12, 20))
    with connect_writable_with_retry(path) as db:
        clear = d1_service.clear_manual_override
        assert clear(db, "hsi_official") == {"source_key": "hsi_official", "cleared": True, "removed": 1, "remaining": 1}
        assert clear(db, "hsi_official", scope="all")["remaining"] == 0
        assert clear(db, "hsi_official")["cleared"] is False
        for call, code in ((lambda: clear(db, "other"), "unknown_source"), (lambda: clear(db, "hsi_official", scope="x"), "clear_scope_invalid")):
            with pytest.raises(D1ValidationError) as err:
                call()
            assert err.value.code == code


# ── B71: Hang Seng source 1 month-end freshness (45-day window) ──────────────

@pytest.mark.parametrize("age,expired", [(15, False), (45, False), (46, True)])
def test_hsi_month_end_uses_45_day_freshness_window(path, refresh, net, age, expired):
    """B71: month-end fallback stays usable through day 45 and expires on day 46;
    when fresh alongside a fresh Danjuan reading below the line, the HSI veto gate resolves to pass."""
    eval_day = NOVEMBER_END + timedelta(days=age)
    stop_eniu(net, NOVEMBER_END, share=58.0, last=FRIDAY)
    net.danjuan = series(40, last=eval_day - timedelta(days=1), fingerprints=False, step=5)
    refresh(today=eval_day)
    shown = panel(path, today=eval_day)
    row = source(shown, "hsi_official")
    assert row["max_age_days"] == 14                                                   # outer reading/manual limit unchanged
    assert (row["auto"]["latest_point_source"], row["auto"]["max_age_days"]) == ("hsi_month_end", 45)
    assert (row["auto"]["age_days"], row["auto"]["is_expired"]) == (age, expired)
    if expired:
        assert (row["in_use"], row["not_in_use_reason"]) == (None, "auto_expired")
        assert shown["hsi"]["veto_gate"] == "incomplete"
    else:
        assert (row["in_use"], row["not_in_use_reason"]) == ("auto", None)
        assert shown["hsi"]["veto_gate"] == "pass"


def test_hsi_eniu_daily_still_expires_at_day_15(path, refresh):
    """B71: daily Eniu reading keeps the 14-day freshness window and expires on day 15."""
    refresh()
    row = source(panel(path, today=YESTERDAY + timedelta(days=15)), "hsi_official")
    assert (row["auto"]["latest_point_source"], row["auto"]["max_age_days"]) == ("eniu", 14)
    assert (row["auto"]["is_expired"], row["in_use"], row["not_in_use_reason"]) == (True, None, "auto_expired")


def test_hsi_month_end_manual_override_beats_older_auto_and_triggers_split(path, refresh, net):
    """B71: with a valid month-end auto reading (23d old <= 45), a newer manual override
    (2d old <= 14) still wins via pick_rule='latest', still expires at day 15, and still
    triggers auto_manual_split when the two straddle a line."""
    stop_eniu(net, NOVEMBER_END, share=58.0, last=FRIDAY)
    refresh()
    # Day 23 after NOVEMBER_END: auto is fresh under 45-day window.
    row_auto = official(path)
    assert (row_auto["in_use"], row_auto["auto"]["age_days"], row_auto["auto"]["is_expired"]) == ("auto", 23, False)

    # Newer manual override (2d old) on the opposite side of the line wins and triggers split.
    manual_day = date(2026, 12, 21)
    row = manual(path, "hsi_official", 75.0, manual_day)
    assert (row["in_use"], row["is_manual"]) == ("manual", True)
    assert "auto_manual_split" in row["recheck_reasons"] and row["needs_recheck"] is True
    assert panel(path)["hsi"]["uses_manual"] is True

    # Manual override expires at day 15 (not 45), falling back to the still-valid month-end auto (age 36 <= 45).
    after_manual_expiry = manual_day + timedelta(days=15)
    later_row = source(panel(path, today=after_manual_expiry), "hsi_official")
    assert later_row["manual"]["is_expired"] is True
    assert later_row["auto"]["is_expired"] is False
    assert (later_row["in_use"], later_row["is_manual"]) == ("auto", False)


def test_hsi_month_end_gap_over_65_still_unusable_within_45_days(path, refresh, net):
    """B71: extending freshness to 45 days never overrides the 65-weekday series_gap guard."""
    stop_eniu(net, NOVEMBER_END, last=date(2026, 8, 27))
    refresh()
    row = official(path)
    assert row["auto"]["age_days"] == 23 and row["auto"]["is_expired"] is False
    assert row["auto"]["gap_missing_days"] == 66
    assert (row["in_use"], row["auto"]["unusable_reason"], row["not_in_use_reason"]) == (None, "series_gap", "series_gap")
