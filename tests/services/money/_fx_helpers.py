"""Row and FRED-response helpers for the rate-service tests (synthetic values only).

Today's rate on a request path (money-conversion-layer.md A5): seed a stored row with
``seed_today_rate`` (hand-built test DBs get the ``fx_daily`` table too), or pin the
context's rate with ``pinned_today_rate``; a dated path with ``seed_rate_path``;
``refuse_live_chain`` proves no call reaches the live quote chain.
"""
from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import Mock

_FX_DAILY_DDL = (
    "CREATE TABLE IF NOT EXISTS fx_daily (date DATE, pair VARCHAR, rate DECIMAL(20,10) NOT NULL, "
    "source VARCHAR NOT NULL, PRIMARY KEY(date, pair))"
)


def put(conn, day, pair, rate, source):
    conn.execute("INSERT INTO fx_daily VALUES (?, ?, ?, ?)", [day, pair, rate, source])


def seed_today_rate(conn, rate, day=None, pair="USDCNY", source="FRED:DEXCHUS"):
    """One stored row, dated today unless ``day`` is given (creates ``fx_daily`` if absent)."""
    conn.execute(_FX_DAILY_DDL)
    put(conn, day or date.today(), pair, rate, source)


def seed_rate_path(conn, path, pair="USDCNY", source="FRED:DEXCHUS"):
    """Business-day rows for ``{date: rate}`` (returns-in-usd.md C2): a weekend date is written
    on the Friday before it, so the 5-day lookup on that date finds its rate (creates the table)."""
    conn.execute(_FX_DAILY_DDL)
    for day, rate in sorted(path.items()):
        day = date.fromisoformat(day) if isinstance(day, str) else day
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        put(conn, day, pair, rate, source)


def _refuse(*_args, **_kwargs):
    raise AssertionError("a request path reached the live FX chain")


def refuse_live_chain(monkeypatch, record=None):
    """The live quote chain raises (or, with ``record`` a list, returns 7.77 and logs the call)."""
    def live(*_args, **_kwargs):
        if record is None:
            _refuse()
        record.append(1)
        return 7.77

    monkeypatch.setattr("src.market_data.fetchers.yfinance_fetcher.fetch_live_fx_quotes", live)


def pinned_today_rate(monkeypatch, rate, as_of=None, source="test"):
    """Pin ``ReportingContext.today_rate("USDCNY")`` to ``rate`` (basis "stored"); other pairs
    keep the real lookup. For tests whose DB cannot hold an ``fx_daily`` row."""
    from src.services.money import reporting

    real = reporting.ReportingContext.today_rate
    day = date.fromisoformat(as_of) if isinstance(as_of, str) else (as_of or date.today())

    def today_rate(self, pair=reporting.ENVELOPE_PAIR):
        if pair != reporting.ENVELOPE_PAIR:
            return real(self, pair)
        key = ("today", pair)
        if key not in self._memo:
            self._memo[key] = reporting.TodayRate(pair, float(rate), day, source, "stored")
        return self._memo[key]

    monkeypatch.setattr(reporting.ReportingContext, "today_rate", today_rate)


def rows(conn, pair=None):
    sql = "SELECT CAST(date AS VARCHAR), pair, CAST(rate AS DOUBLE), source FROM fx_daily"
    params = []
    if pair:
        sql += " WHERE pair = ?"
        params.append(pair)
    return conn.execute(sql + " ORDER BY date, pair", params).fetchall()


def csv_response(series_id: str, lines) -> Mock:
    response = Mock()
    response.text = "observation_date," + series_id + "\n" + "\n".join(lines) + "\n"
    return response


def api_response(observations) -> Mock:
    response = Mock()
    response.json.return_value = {"observations": [
        {"date": d, "value": v} for d, v in observations]}
    return response
