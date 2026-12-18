"""U4: fx.daily_rates is fx.rate for every day of a range, from one query."""

from datetime import date, timedelta

import duckdb

from src.services.money import fx


def _db():
    db = duckdb.connect(":memory:")
    db.execute("CREATE TABLE fx_daily (date DATE, pair VARCHAR, rate DECIMAL(20,10) NOT NULL, "
               "source VARCHAR NOT NULL, PRIMARY KEY(date, pair))")
    rows = [("2026-01-02", 7.1), ("2026-01-05", 7.2), ("2026-01-06", 0), ("2026-01-20", 7.3)]
    for day, rate in rows:
        db.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', ?, 'official')", [day, rate])
    return db


def test_daily_rates_match_rate_on_every_day():
    db = _db()
    start, end = date(2025, 12, 30), date(2026, 1, 28)
    days = fx.daily_rates(db, "USDCNY", start, end)
    assert [d for d, _ in days] == [start + timedelta(days=n) for n in range((end - start).days + 1)]
    for day, found in days:
        assert found == fx.rate(db, "USDCNY", day), day


def test_lookback_gap_is_unknown_and_empty_range_is_empty():
    db = _db()
    days = dict(fx.daily_rates(db, "USDCNY", "2026-01-10", "2026-01-12"))
    assert days[date(2026, 1, 10)].rate == 7.2           # 5 days after 01-05: still known
    assert days[date(2026, 1, 11)] is None               # 6 days: unknown (the 0 row never counts)
    assert fx.daily_rates(db, "USDCNY", "2026-01-12", "2026-01-10") == []
