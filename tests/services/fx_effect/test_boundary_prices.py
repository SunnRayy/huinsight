"""Fund prices missing at a currency-effect period start (BACKLOG C11, fx-effect.md A10.4).

The synthetic platform of ``test_quantity_roll.py``: one CNY fund and one QDII fund.
"""
from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pandas as pd

from src.market_data.service import MarketDataService
from src.services.fx_effect.boundary_prices import missing_closes
from tests.services.fx_effect._helpers import TODAY, make_cfg
from tests.services.fx_effect.test_quantity_roll import FUND, QDII, Y1_T0, YTD_T0, _body, _cfg, _platform


def _drop_qdii_closes(db):
    db.execute("UPDATE market_daily SET code = 'other' WHERE code = '000002'")


def _wanted(db):
    return missing_closes(db, today=TODAY, cfg=_cfg())


def _cn_funds(db, period):
    return next(r for r in _body(db, period, group_by="account")["rows"] if r["key"] == "cn_funds")


def test_lists_the_starts_where_the_calculation_stopped(db):
    _platform(db)
    # S2 (2026-08-31) is the newest reader row before the "this month" start 2026-10-31
    assert (QDII, Y1_T0) not in _wanted(db) and (QDII, YTD_T0) not in _wanted(db)
    _drop_qdii_closes(db)
    wanted = _wanted(db)
    assert (QDII, Y1_T0) in wanted and (QDII, YTD_T0) in wanted
    assert FUND not in {asset for asset, _ in wanted}          # only the funds that are taken out
    assert [day for _, day in wanted] == sorted(day for _, day in wanted)


def test_a_fund_not_held_at_the_start_is_not_asked_for(db):
    _platform(db)
    _drop_qdii_closes(db)
    db.execute("UPDATE transactions SET transaction_date = DATE '2026-03-02' WHERE asset_id = ?", [QDII])
    days = {day for asset, day in _wanted(db) if asset == QDII}
    assert Y1_T0 not in days and YTD_T0 not in days


def test_no_fund_platform_in_the_config_asks_for_nothing(db):
    _platform(db)
    _drop_qdii_closes(db)
    assert missing_closes(db, today=TODAY, cfg=make_cfg("us_brokers")) == []


def test_fetched_prices_make_ytd_and_1y_known_and_are_not_fetched_again(db):
    _platform(db)
    _drop_qdii_closes(db)
    assert _cn_funds(db, "ytd")["reason"] == "not_included_unseparable"
    history = pd.DataFrame([{"date": d, "close": c, "currency": "CNY"} for d, c in (
        (Y1_T0, 10.0), (YTD_T0, 11.0), (date(2026, 10, 30), 12.0))])
    service = MarketDataService()
    with patch.object(service, "get_market_data", return_value=history) as fetch:
        assert service.backfill_trade_window_prices(db, _wanted(db)) == 1
        assert fetch.call_count == 1                            # one request per fund, oldest start first
    for period in ("ytd", "1y"):
        row = _cn_funds(db, period)
        assert row["reason"] is None and row["currency_effect"] is not None
    assert _wanted(db) == []
