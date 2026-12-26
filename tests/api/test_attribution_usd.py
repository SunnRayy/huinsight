"""Monthly Attribution read path in the reporting currency (attribution.md AM.5-AM.7; AM.10 items 6, 7,
9-11).

``/attribution/monthly``, ``/attribution/asset/{asset_id}`` and ``/attribution/summary`` read the store of
the served currency: ``attribution_monthly`` for CNY, the USD partition of ``attribution_monthly_in_r`` for
USD (WS-5d session 3). Synthetic window of ``tests/api/_attribution_fixture.py`` (2026-08 → 2026-10,
today 2026-11-20); its writer stored both currencies. The CNY bodies are pinned by
``test_attribution_golden.py`` and ``test_money_envelope_golden.py``.
"""
from __future__ import annotations

from datetime import date

import pytest

from src.database.connector import DatabaseConnector
from tests.api import _attribution_fixture as af

PATHS = ["/attribution/monthly", "/attribution/asset/" + af.US_STOCK, "/attribution/summary"]
SEP = {"month": "2026-09"}
EFFECTS = ("price_effect", "fx_effect", "trade_effect", "transfer_effect", "income_effect", "residual")
SUM_MONEY = ("delta",) + EFFECTS


@pytest.fixture(scope="module")
def attribution_db(tmp_path_factory):
    return af.build_db(tmp_path_factory.mktemp("attribution_usd"))


@pytest.fixture
def client(attribution_db, monkeypatch):
    return af.client_for(monkeypatch, attribution_db, paths=["/attribution/summary"])


def _db_client(tmp_path, monkeypatch, sql=(), with_rates=True):
    """A private copy of the window with ``sql`` applied (rows made unknown, not separated, removed)."""
    path = af.build_db(tmp_path, with_rates=with_rates)
    conn = DatabaseConnector(str(path))
    try:
        for statement, params in sql:
            conn.execute(statement, params)
    finally:
        conn.close()
    return af.client_for(monkeypatch, path, paths=["/attribution/summary"])


def _get(client, path, currency=None, **params):
    resp = client.get(path, params={**params, **({"currency": currency} if currency else {})})
    assert resp.status_code == 200, resp.text[:300]
    return resp.json()


def _row(body, key):
    return next(r for r in body["rows"] if r["key"] == key)


def _identity(row):
    """delta = price + fx + trade + transfer + income + residual, NULL read as 0 (to the cent)."""
    parts = sum(row[k] or 0.0 for k in EFFECTS)
    assert row["delta"] == pytest.approx(parts, abs=0.011), row


# ── AM.10 item 9: envelope, the store of the view, rate_unavailable ─────────

@pytest.mark.parametrize("path", PATHS)
def test_each_route_answers_usd_from_the_usd_store(client, path):
    resp = client.get(path, params={"currency": "USD", **(SEP if path.endswith("monthly") else {})})
    assert resp.status_code == 200 and resp.headers["X-Reporting-Currency"] == "USD"
    body = resp.json()
    assert body["reporting_currency"] == "USD" and body["fx_rate"] == 7.00
    assert body["currency_meta"]["reason"] is None
    assert body["available"] is True and body["unavailable_reason"] is None


def test_usd_rows_are_native_first_never_cny_divided(client, attribution_db):
    usd = _get(client, "/attribution/monthly", "USD", level="asset", **SEP)
    stock, fund = _row(usd, af.US_STOCK), _row(usd, af.CN_FUND)
    assert (stock["mv_start"], stock["mv_end"]) == (5200.0, 5610.0)  # 100 × 52, 110 × 51 (native)
    assert stock["fx_effect"] == 0.0
    assert fund["mv_start"] == pytest.approx(round(1100 * 10.20 / 7.15, 2), abs=0.005)
    assert fund["mv_end"] == pytest.approx(round(1100 * 10.50 / 7.10, 2), abs=0.005)
    db = DatabaseConnector(str(attribution_db), read_only=True)
    try:
        stored = dict(db.execute(
            "SELECT asset_id, CAST(price_effect AS DOUBLE) FROM attribution_monthly_in_r "
            "WHERE reporting_currency = 'USD' AND month = '2026-09-01'").fetchall())
    finally:
        db.close()
    assert {r["asset_id"]: r["price_effect"] for r in usd["rows"]} == stored
    for row in usd["rows"] + [usd["totals"]]:
        _identity(row)


def test_totals_are_the_sum_of_the_usd_rows(client):
    for params in (SEP, {"month": "2026-08", "month_to": "2026-10"}):
        usd = _get(client, "/attribution/monthly", "USD", level="asset", **params)
        for key in ("trade_effect", "transfer_effect", "income_effect", "residual", "delta"):
            assert usd["totals"][key] == pytest.approx(sum(r[key] for r in usd["rows"]), abs=0.011)
        cny = _get(client, "/attribution/monthly", level="asset", **params)
        assert usd["totals"]["delta"] != pytest.approx(cny["totals"]["delta"] / 7.00, abs=1.0)


def test_no_stored_rate_serves_cny_with_rate_unavailable(tmp_path, monkeypatch):
    client = _db_client(tmp_path, monkeypatch, with_rates=False)
    for path in PATHS:
        params = SEP if path.endswith("monthly") else {}
        cny, usd = _get(client, path, **params), _get(client, path, "USD", **params)
        assert usd["reporting_currency"] == "CNY" and usd["currency_meta"]["reason"] == "rate_unavailable"
        strip = ("currency_meta", "fx_rate", "fx_as_of", "reporting_currency", "computed_at")
        assert {k: v for k, v in usd.items() if k not in strip} == {k: v for k, v in cny.items() if k not in strip}


# ── AM.5: a month with CNY rows only is not_computed (never computed on request) ─

def test_month_without_usd_rows_is_not_computed(tmp_path, monkeypatch):
    client = _db_client(tmp_path, monkeypatch, sql=[(
        "DELETE FROM attribution_monthly_in_r WHERE month = ?", ["2026-09-01"])])
    for params in (SEP, {"month": "2026-08", "month_to": "2026-10"}):
        body = _get(client, "/attribution/monthly", "USD", **params)
        assert body["available"] is False and body["unavailable_reason"] == "not_computed"
        assert body["rows"] == [] and body["totals"] is None
        assert _get(client, "/attribution/monthly", **params)["available"] is True  # CNY untouched
    assert _get(client, "/attribution/monthly", "USD", month="2026-10")["available"] is True
    summary = _get(client, "/attribution/summary", "USD")
    assert summary["available"] is False and summary["months"] == []
    assert summary["unavailable_reason"] == "not_computed"


def test_asset_without_usd_rows_is_not_computed_and_unknown_asset_is_404(tmp_path, monkeypatch):
    client = _db_client(tmp_path, monkeypatch, sql=[(
        "DELETE FROM attribution_monthly_in_r WHERE asset_id = ?", [af.US_STOCK])])
    body = _get(client, "/attribution/asset/" + af.US_STOCK, "USD")
    assert body["available"] is False and body["unavailable_reason"] == "not_computed" and body["months"] == []
    assert client.get("/attribution/asset/NOPE", params={"currency": "USD"}).status_code == 404


# ── AM.3 / AM.10 item 6: the QDII roll-up rule ───────────────────────────────

def test_qdii_does_not_null_its_group_or_the_total(client):
    usd = _get(client, "/attribution/monthly", "USD", level="sub_class", **SEP)
    group = _row(usd, "US Equity")  # the USD stock + the QDII fund
    assets = _get(client, "/attribution/monthly", "USD", level="asset", **SEP)
    qdii, stock = _row(assets, af.QDII), _row(assets, af.US_STOCK)
    assert qdii["fx_effect"] is None and qdii["fx_not_included"] == 1
    assert group["fx_effect"] == stock["fx_effect"] and group["fx_not_included"] == 1
    assert group["price_effect"] == pytest.approx(stock["price_effect"] + qdii["price_effect"], abs=0.011)
    assert usd["totals"]["fx_effect"] is not None and usd["totals"]["fx_not_included"] == 1
    _identity(group)
    _identity(usd["totals"])
    rng = _get(client, "/attribution/monthly", "USD", level="sub_class", month="2026-08", month_to="2026-10")
    assert _row(rng, "US Equity")["fx_effect"] is not None and rng["totals"]["fx_not_included"] == 1
    rng_assets = _get(client, "/attribution/monthly", "USD", level="asset", month="2026-08", month_to="2026-10")
    assert _row(rng_assets, af.QDII)["fx_effect"] is None
    for month in _get(client, "/attribution/summary", "USD")["months"]:
        assert month["fx_effect"] is not None and month["fx_not_included"] == 1
    cny = _get(client, "/attribution/monthly", level="sub_class", **SEP)
    assert _row(cny, "US Equity")["fx_not_included"] == 0  # the CNY view has no not-included rows


def test_a_not_separated_member_still_nulls_the_group(tmp_path, monkeypatch):
    client = _db_client(tmp_path, monkeypatch, sql=[(
        "UPDATE attribution_monthly_in_r SET price_effect = price_effect + fx_effect, fx_effect = NULL, "
        "fx_basis = 'not_separated' WHERE asset_id = ? AND month = ?", [af.US_STOCK, "2026-09-01"])])
    usd = _get(client, "/attribution/monthly", "USD", level="sub_class", **SEP)
    assert _row(usd, "US Equity")["fx_effect"] is None and usd["totals"]["fx_effect"] is None
    _identity(_row(usd, "US Equity"))


# ── AM.2 / AM.5 / AM.10 item 7: an unknown member nulls every roll-up holding it ──

def test_unknown_row_nulls_its_group_range_total_and_summary_month(tmp_path, monkeypatch):
    money = ", ".join(f"{k} = NULL" for k in ("mv_start", "mv_end", "price_effect", "fx_effect", "trade_effect",
                                               "transfer_effect", "income_effect", "residual"))
    client = _db_client(tmp_path, monkeypatch, sql=[(
        f"UPDATE attribution_monthly_in_r SET {money}, unknown_reason = 'missing_rate' "
        "WHERE asset_id = ? AND month = ?", [af.CN_FUND, "2026-09-01"])])
    assets = _get(client, "/attribution/monthly", "USD", level="asset", **SEP)
    fund = _row(assets, af.CN_FUND)
    assert fund["unknown_reason"] == "missing_rate" and fund["unknown_assets"] == 1
    assert all(fund[k] is None for k in ("mv_start", "mv_end") + SUM_MONEY)
    assert assets["rows"][-1]["asset_id"] == af.CN_FUND  # unknown rows sort last
    for body in (_get(client, "/attribution/monthly", "USD", level="sub_class", **SEP),
                 _get(client, "/attribution/monthly", "USD", level="total", **SEP),
                 _get(client, "/attribution/monthly", "USD", level="sub_class", month="2026-08", month_to="2026-10")):
        group, totals = _row(body, "CN Equity" if body["level"] == "sub_class" else "Total"), body["totals"]
        for item in (group, totals):
            assert item["unknown_assets"] == 1 and item["unknown_reason"] == "missing_rate"
            assert all(item[k] is None for k in SUM_MONEY)
    month = next(m for m in _get(client, "/attribution/summary", "USD")["months"] if m["month"] == "2026-09")
    assert month["delta"] is None and month["unknown_assets"] == 1
    history = _get(client, "/attribution/asset/" + af.CN_FUND, "USD")["months"]
    assert next(m for m in history if m["delta"] is None)["unknown_reason"] == "missing_rate"
    cny = _get(client, "/attribution/monthly", level="sub_class", **SEP)
    assert _row(cny, "CN Equity")["unknown_assets"] == 0 and _row(cny, "CN Equity")["delta"] is not None


# ── AM.5 / AM.10 item 10: the summary's flows in USD, dated, native first ────

def test_summary_flows_in_usd(client):
    usd = {m["month"]: m for m in _get(client, "/attribution/summary", "USD")["months"]}
    cny = {m["month"]: m for m in _get(client, "/attribution/summary")["months"]}
    aug, sep = usd["2026-08"], usd["2026-09"]
    assert aug["flows"]["external_in"] == pytest.approx(round(1030.0 / 7.18, 2))  # a CNY trade ÷ its day's rate
    assert sep["flows"]["external_in"] == 505.0                                  # a USD trade: native magnitude
    delta_cny = af.CNY_CASH_CNY[2] - af.CNY_CASH_CNY[1]                            # the FS-cash tag (CNY asset)
    assert sep["flows"]["external_out"] == pytest.approx(round(delta_cny / 7.10, 2))
    assert sep["flows"]["net_external"] == pytest.approx(505.0 + round(delta_cny / 7.10, 2), abs=0.011)
    assert sep["invest_ratio"] == 1.0 and aug["invest_ratio"] == 1.0
    assert sep["flows_reason"] is None and cny["2026-09"]["flows_reason"] is None
    assert cny["2026-09"]["flows"]["external_in"] == round(505 * 7.12, 2)       # the stored CNY tag, unchanged
    assert usd["2026-10"]["flows"] is None and cny["2026-10"]["flows"] is None    # no tag: unknown, both views


def test_summary_flows_exposure_asset_uses_its_native_delta(tmp_path, monkeypatch):
    from src.services.north_star_flows import _compose_fs_cash_key

    native = af.USD_DEPOSIT_NATIVE[2] - af.USD_DEPOSIT_NATIVE[1]  # 2,000 → 2,500 USD in 2026-09
    stored = round(af.USD_DEPOSIT_NATIVE[2] * 7.10 - af.USD_DEPOSIT_NATIVE[1] * 7.15, 2)
    client = _db_client(tmp_path, monkeypatch, sql=[(
        "INSERT INTO cash_flow_tags (source_table, source_row_key, classification, tagged_by, amount_cny, "
        "flow_date) VALUES ('fs_cash_delta', ?, 'external_contribution', 'owner', ?, ?)",
        [_compose_fs_cash_key(af.USD_DEPOSIT, "2026-09"), stored, date(2026, 9, 30)])])
    sep = next(m for m in _get(client, "/attribution/summary", "USD")["months"] if m["month"] == "2026-09")
    assert sep["flows"]["external_in"] == pytest.approx(505.0 + native)


def test_summary_flow_with_no_rate_is_unknown(tmp_path, monkeypatch):
    client = _db_client(tmp_path, monkeypatch, sql=[(
        "UPDATE cash_flow_tags SET flow_date = ? WHERE source_row_key LIKE ?", [date(2026, 8, 6), "%CN_FUND_SYN%"])])
    aug = next(m for m in _get(client, "/attribution/summary", "USD")["months"] if m["month"] == "2026-08")
    assert aug["flows"] is None and aug["invest_ratio"] is None and aug["flows_reason"] == "missing_rate"


def test_summary_ttm_fields_are_contributions_in_the_view(client, attribution_db):
    from src.services.investment_contributions import contributions_summary_v2
    from src.services.money.reporting import CurrencyChoice, build_context
    from tests.api import _money_fixture as fx

    usd = _get(client, "/attribution/summary", "USD")
    db = DatabaseConnector(str(attribution_db), read_only=True)
    try:
        ctx = build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=fx.FROZEN_TODAY)
        expected = contributions_summary_v2(db, ctx=ctx)
    finally:
        db.close()
    for key in ("net_external_ttm", "income_basis_ttm", "rsu_retained_ttm", "savings_rate_ttm"):
        assert usd[key] == expected[key]
    assert "ttm_unavailable_reason" not in usd


# ── AM.7 / AM.10 item 11: events native, magnitude, currency; dq text symbol ─

def test_events_are_native_magnitudes_with_their_currency(tmp_path, monkeypatch):
    client = _db_client(tmp_path, monkeypatch, sql=[(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
        "price_unit, amount_net, amount_gross, source_system, currency, is_provisional) "
        "VALUES (?, ?, ?, 'buy', 1, 54.0, -54.0, 54.0, 'Schwab_CSV', 'USD', FALSE)",
        [date(2026, 10, 20), af.US_STOCK, af.US_STOCK])])
    for currency in (None, "USD"):
        newest = _get(client, "/attribution/asset/" + af.US_STOCK, currency)["months"][0]
        assert newest["events"] == [{"date": "2026-10-20", "type": "buy", "qty": 1.0, "amount_native": 54.0,
                                     "currency": "USD", "price": 54.0}]
        assert "amount_cny" not in newest["events"][0]


def test_snapshot_lag_text_uses_the_transactions_currency(tmp_path):
    from src.services.attribution import _derive_dq_reason

    path = af.build_db(tmp_path)
    db = DatabaseConnector(str(path))
    try:
        for snap, qty in ((date(2026, 9, 30), 10), (date(2026, 10, 20), 10)):
            db.execute(
                "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_price_unit, "
                "market_value, currency, account, source_system, is_shadow, market_value_native, fx_rate, fx_date) "
                "VALUES (?, 'US_STK_LAG', 'US_STK_LAG', ?, NULL, ?, 'USD', 'T', 'Schwab_CSV', FALSE, ?, 7.1, ?)",
                [snap, qty, qty * 71.0, qty * 10.0, snap])
        insert = ("INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
                  "price_unit, amount_net, amount_gross, source_system, currency, is_provisional) "
                  "VALUES (?, 'US_STK_LAG', 'US_STK_LAG', 'buy', 2, 10, ?, 20, 'Schwab_CSV', ?, FALSE)")
        db.execute(insert, [date(2026, 10, 30), -20.0, "USD"])
        lag = _derive_dq_reason(db, "US_STK_LAG", date(2026, 10, 1))
        assert lag["dq_detail"]["kind"] == "snapshot_lag"
        assert lag["dq_detail"]["post_snapshot_tx_currency"] == "USD"
        assert lag["dq_detail"]["post_snapshot_tx_sum"] == 20.0
        assert "$20" in lag["dq_reason"] and "¥" not in lag["dq_reason"]
        db.execute(insert, [date(2026, 10, 31), 30.0, "CNY"])
        mixed = _derive_dq_reason(db, "US_STK_LAG", date(2026, 10, 1))["dq_detail"]
        assert mixed["post_snapshot_tx_currency"] is None and mixed["post_snapshot_tx_sum"] is None
    finally:
        db.close()
