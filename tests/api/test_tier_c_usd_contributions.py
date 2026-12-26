"""Contributions and North Star flows in the reporting currency (goals-target-currency.md G5.2-G5.4;
acceptance G9 items 7, 8, 10; field-renames-cny.md row 26, C1-C4).

``/north-star/contributions``, ``/north-star/flows/unclassified``, ``/north-star/flows/classified`` and
the two tag writes serve USD for ``?currency=USD`` (WS-5d session 2). Synthetic Tier C fixture
(``tests/api/_tier_c_fixture.py``): today 2026-11-20 at 6.60, a stored rate every calendar day.
The CNY bodies are pinned by ``test_tier_c_golden.py`` and ``test_money_envelope_golden.py``.
"""
from __future__ import annotations

import json
from datetime import date

import pytest

from src.database.connector import DatabaseConnector
from src.services.money.reporting import CurrencyChoice, build_context, cny_context
from tests.api import _money_fixture as fx
from tests.api import _returns_fixture as rf
from tests.api import _tier_c_fixture as tc

PATHS = ["/north-star/contributions", "/north-star/flows/unclassified", "/north-star/flows/classified"]


@pytest.fixture(scope="module")
def tier_c_db(tmp_path_factory):
    return tc.build_db(tmp_path_factory.mktemp("tier_c_usd"))


@pytest.fixture
def client(tier_c_db, monkeypatch):
    return tc.client_for(monkeypatch, tier_c_db, paths=PATHS)


def _get(client, path, currency=None, **params):
    return client.get(path, params={**params, **({"currency": currency} if currency else {})}).json()


def _rows(body, **match):
    return [r for r in body if all(r.get(k) == v for k, v in match.items())]


def _contexts(db_path):
    """A read-only connection on the fixture and both contexts on it (today frozen)."""
    db = DatabaseConnector(str(db_path), read_only=True)
    usd = build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=fx.FROZEN_TODAY)
    return db, usd, cny_context(db, today=fx.FROZEN_TODAY)


# ── G9 item 10: the envelope of each flipped row ─────────────────────────────

@pytest.mark.parametrize("path", PATHS)
def test_each_flipped_row_answers_usd(client, path):
    resp = client.get(path, params={"currency": "USD"})
    assert resp.status_code == 200 and resp.headers["X-Reporting-Currency"] == "USD"
    assert resp.headers["X-FX-Rate"] == "6.6" and resp.headers["X-FX-As-Of"] == "2026-11-20"
    body = resp.json()
    if isinstance(body, dict):
        assert body["reporting_currency"] == "USD" and body["currency_meta"]["reason"] is None


@pytest.mark.parametrize("path", PATHS)
def test_no_stored_rate_serves_cny_with_rate_unavailable(tmp_path, monkeypatch, path):
    client = tc.client_for(monkeypatch, tc.build_db(tmp_path, with_rates=False), paths=PATHS)
    resp = client.get(path, params={"currency": "USD"})
    assert resp.status_code == 200 and resp.headers["X-Reporting-Currency"] == "CNY"
    body, cny = resp.json(), client.get(path).json()
    if isinstance(body, dict):
        assert body["currency_meta"]["reason"] == "rate_unavailable"
    assert fx.canonical(body, strip_envelope=True) == fx.canonical(cny, strip_envelope=True)


# ── row 26: the rename (C1, C4) ──────────────────────────────────────────────

@pytest.mark.parametrize("path", PATHS[1:])
def test_flow_rows_carry_amount_and_no_old_name(client, path):
    for currency in (None, "USD"):
        rows = _get(client, path, currency)
        assert rows and all("amount" in r and "amount_cny" not in r for r in rows)


# ── G9 item 7: flow rows in R ────────────────────────────────────────────────

def test_a_usd_transaction_row_times_today_rate_is_its_cny_figure(client):
    for path in PATHS[1:]:
        cny, usd = _get(client, path), _get(client, path, "USD")
        for row in _rows(cny, source_table="transactions"):
            twin = _rows(usd, source_row_key=row["source_row_key"])[0]
            if row["asset_id"] in ("CASH_USD", "RSU_ACME"):          # USD rows: native, × u_today = CNY
                assert twin["amount"] * fx.TODAY_RATE == row["amount"]
            else:                                                    # CNY rows ÷ u_today
                assert twin["amount"] == row["amount"] / fx.TODAY_RATE
    usd = _get(client, "/north-star/flows/unclassified", "USD")
    assert _rows(usd, asset_id="CASH_USD")[0]["amount"] == 800.0


def test_a_cny_fs_cash_delta_is_divided_by_the_month_end_rate(client):
    usd = _get(client, "/north-star/flows/classified", "USD")
    october = _rows(usd, source_row_key="fscash:CASH_Deposit_CNY|2026-10")[0]
    assert october["amount"] == round(49000.0 / fx.path_rate(date(2026, 10, 31)), 2)
    november = _rows(_get(client, "/north-star/flows/unclassified", "USD"),
                     source_row_key="fscash:CASH_Deposit_CNY|2026-11")[0]
    assert november["amount"] == round(1000.0 / fx.TODAY_RATE, 2)       # month end capped at today


def test_a_usd_deposit_fs_cash_delta_is_its_native_delta(client):
    cny = {r["source_row_key"]: r for r in _get(client, "/north-star/flows/classified")
           + _get(client, "/north-star/flows/unclassified")}
    usd = {r["source_row_key"]: r for r in _get(client, "/north-star/flows/classified", "USD")
           + _get(client, "/north-star/flows/unclassified", "USD")}
    expected = {"2026-01": 1000.0, "2026-03": 2000.0, "2026-06": -500.0, "2026-08": 1500.0}
    for month, native in expected.items():
        key = f"fscash:{tc.BANK_B_ASSET}|{month}"
        assert usd[key]["amount"] == native
        # never the stored CNY delta ÷ the month-end rate (it mixes in the owner's rate move)
        assert usd[key]["amount"] != round(cny[key]["amount"] / fx.path_rate(rf.month_end(
            date.fromisoformat(month + "-01"))), 2)


def test_tag_writes_return_r_and_store_cny(tmp_path, monkeypatch):
    """Writers stay CNY: the stored tag amount after a USD-view PUT is the CNY figure (G5.3)."""
    db_path = tc.build_db(tmp_path)
    client = tc.client_for(monkeypatch, db_path, paths=PATHS)
    tx = _rows(_get(client, "/north-star/flows/unclassified"), asset_id="CASH_USD")[0]
    fs_key = f"fscash:{tc.BANK_B_ASSET}|2026-08"
    fs_cny = _rows(_get(client, "/north-star/flows/unclassified"), source_row_key=fs_key)[0]["amount"]

    resp = client.put("/north-star/flows/tag", params={"currency": "USD"}, json={
        "source_table": "transactions", "source_row_key": tx["source_row_key"],
        "classification": "external_contribution"})
    body = resp.json()
    assert resp.status_code == 200 and body["amount"] == 800.0 and "amount_cny" not in body
    assert body["reporting_currency"] == "USD" and body["fx_rate"] == fx.TODAY_RATE
    resp = client.put("/north-star/flows/tag", params={"currency": "USD"}, json={
        "source_table": "fs_cash_delta", "source_row_key": fs_key, "classification": "external_contribution"})
    assert resp.json()["amount"] == 1500.0
    bulk = client.put("/north-star/flows/tag/bulk", params={"currency": "USD"}, json={
        "items": [{"source_table": "transactions", "source_row_key": _rows(
            _get(client, "/north-star/flows/unclassified"), asset_id="RSU_ACME")[0]["source_row_key"]}],
        "classification": "income_reinvested"}).json()
    assert bulk["tagged"] == 1 and bulk["reporting_currency"] == "USD"

    db = DatabaseConnector(str(db_path), read_only=True)
    try:
        stored = dict(db.execute("SELECT source_table || ':' || CAST(flow_date AS VARCHAR), "
                                 "CAST(amount_cny AS DOUBLE) FROM cash_flow_tags").fetchall())
    finally:
        db.close()
    assert stored["transactions:2026-10-05"] == 800.0 * fx.TODAY_RATE
    assert stored["fs_cash_delta:2026-08-01"] == fs_cny
    assert stored["transactions:2025-08-15"] == pytest.approx(560.0 * fx.TODAY_RATE)


def test_cny_tag_write_response_is_unchanged(tmp_path, monkeypatch):
    client = tc.client_for(monkeypatch, tc.build_db(tmp_path), paths=PATHS)
    tx = _rows(_get(client, "/north-star/flows/unclassified"), asset_id="CN_FUND_1")[0]
    body = client.put("/north-star/flows/tag", json={
        "source_table": "transactions", "source_row_key": tx["source_row_key"],
        "classification": "internal_transfer"}).json()
    assert body["amount"] == 0.0 and body["reporting_currency"] == "CNY"


def test_writers_are_identical_in_both_views(tier_c_db, monkeypatch):
    """The classifier and the contamination status read CNY whatever the view (G5.3)."""
    from src.services.north_star_flows import classify_flows_heuristic, flow_contamination_status

    tc.isolate(monkeypatch, tier_c_db)
    db, usd, cny = _contexts(tier_c_db)
    try:
        assert flow_contamination_status(db, ctx=usd) == flow_contamination_status(db, ctx=cny)
        assert classify_flows_heuristic(db, dry_run=True, ctx=usd) == classify_flows_heuristic(db, dry_run=True, ctx=cny)
    finally:
        db.close()


# ── G5.2: contributions in R ─────────────────────────────────────────────────

def test_contributions_fields_keep_their_rate_basis(client):
    usd, cny = _get(client, "/north-star/contributions", "USD"), _get(client, "/north-star/contributions")
    # basis T: RSU lots native (9 × $150 + 10 × $160), × u_today = the CNY figure
    assert usd["rsu"]["retained_ttm"] == 2950.0 and cny["rsu"]["retained_ttm"] == round(2950.0 * fx.TODAY_RATE, 2)
    assert usd["investment"]["rsu_retained_ttm"] == 2950.0
    assert usd["rsu"]["vest_gross_ttm"] == 3100.0
    assert usd["rsu"]["retained_shares"] == cny["rsu"]["retained_shares"]
    # basis D: the Schwab column is its sibling natives, the fund column ÷ each month-end rate
    window = [k for k, label in enumerate(tc.LEDGER_LABELS) if label >= date(2025, 11, 1)]
    assert usd["investment"]["by_destination_ttm"]["us_schwab"] == sum(tc.SCHWAB_NATIVE[k] for k in window)
    fund = sum(tc.FUND_CNY[k] / fx.path_rate(rf.month_end(tc.LEDGER_LABELS[k])) for k in window)
    assert usd["investment"]["by_destination_ttm"]["cn_fund"] == round(fund, 2)
    assert usd["investment"]["window_start_month"] == cny["investment"]["window_start_month"]
    assert usd["investment"]["months_with_contribution"] == cny["investment"]["months_with_contribution"]
    assert usd["unclassified_count"] == cny["unclassified_count"]
    # tag-based sums: per row, then summed
    classified = _get(client, "/north-star/flows/classified", "USD", classification="external_contribution")
    trailing = [r["amount"] for r in classified if r["flow_date"] >= "2025-11-20"]
    assert usd["trailing_12m_sum"] == round(sum(trailing), 2)
    assert usd["by_classification"]["external_contribution"] == pytest.approx(sum(trailing), abs=0.02)


def test_an_unknown_native_is_null_with_its_reason(tmp_path, monkeypatch):
    """A tagged exposure delta whose native is missing: the row and the sums it reaches are null."""
    def seed(db, *, with_rates=True):
        tc.seed_tier_c(db, with_rates=with_rates)
        raw = db.execute("SELECT payload FROM balance_sheet_monthly WHERE snapshot_date = '2026-03-01'").fetchone()[0]
        data = json.loads(raw) if isinstance(raw, str) else raw
        data.pop(tc.BANK_B_NATIVE)
        db.execute("UPDATE balance_sheet_monthly SET payload = ? WHERE snapshot_date = '2026-03-01'",
                   [json.dumps(data, ensure_ascii=False)])

    client = tc.client_for(monkeypatch, tc.build_db(tmp_path, seed=seed), paths=PATHS)
    key = f"fscash:{tc.BANK_B_ASSET}|2026-03"
    row = _rows(_get(client, "/north-star/flows/classified", "USD"), source_row_key=key)[0]
    assert row["amount"] is None and row["amount_reason"] == "missing_native"
    usd = _get(client, "/north-star/contributions", "USD")
    assert usd["unavailable_reason"] == "missing_native"
    assert usd["ytd_sum"] is None and usd["trailing_12m_sum"] is None
    assert usd["by_classification"]["external_contribution"] is None
    assert usd["by_classification"]["internal_transfer"] is not None
    cny = _get(client, "/north-star/contributions")
    assert "unavailable_reason" not in cny and cny["ytd_sum"] is not None


# ── G5.4 / G9 item 8: the run-rate ───────────────────────────────────────────

def test_run_rate_is_the_contributions_figures_over_twelve(client, tier_c_db):
    from src.services.north_star_glide import _contribution_run_rate

    db, usd_ctx, cny_ctx = _contexts(tier_c_db)
    try:
        for currency, ctx in (("USD", usd_ctx), (None, cny_ctx)):
            body = _get(client, "/north-star/contributions", currency)
            value, status = _contribution_run_rate(db, ctx=ctx)
            assert status == "available"
            assert value == round((body["investment"]["net_external_ttm"] + body["rsu"]["retained_ttm"]) / 12, 2)
        assert _contribution_run_rate(db) == _contribution_run_rate(db, ctx=cny_ctx)
    finally:
        db.close()


def test_the_run_rate_guard_fires_in_both_views(tmp_path, monkeypatch):
    """Invested far above income in the trailing year: implausible in CNY and in USD alike."""
    from src.services.north_star_glide import _contribution_run_rate

    today = date.today()
    labels = [date(today.year - (k > today.month - 1), (today.month - 1 - k) % 12 + 1, 1) for k in range(1, 4)]

    def seed(db, *, with_rates=True):
        db.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', 6.6, 'test')", [today])
        for label in labels:
            db.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', 6.8, 'test')", [rf.month_end(label)])
            db.execute("INSERT INTO income_expense_monthly (record_key, transaction_date, payload) VALUES (?, ?, ?)",
                       [label.isoformat(), label, json.dumps({tc.SALARY: 10000, tc.FUND_INVESTED: 90000},
                                                             ensure_ascii=False)])

    db_path = fx.build_db(tmp_path, seed=seed)
    tc.isolate(monkeypatch, db_path)
    db = DatabaseConnector(str(db_path), read_only=True)
    try:
        usd = build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=today)
        for ctx in (usd, cny_context(db, today=today)):
            assert _contribution_run_rate(db, ctx=ctx) == (None, "run-rate implausible — check flow tagging")
    finally:
        db.close()


# ── the HKD rule (G5.3): native delta × HKDCNY ÷ USDCNY at the later month end ──

def test_an_hkd_deposit_delta_converts_through_both_legs(tmp_path, monkeypatch):
    from src.services.money.exposure import parse_exposure
    from src.services.north_star_flows_in_r import FlowAmounts

    cfg = json.loads(json.dumps(tc.EXPOSURE))
    cfg["accounts"]["hkd_deposit"] = {"currency": "HKD", "assets": [
        {"asset_id": "CASH_Deposit_BankC_HKD", "cny_column": "HKD_Deposit_BankC",
         "native_column": "HKD_Deposit_BankC_HKD"}]}
    monkeypatch.setattr("src.services.money.exposure.load_exposure", lambda *a, **k: parse_exposure(cfg))

    def seed(db, *, with_rates=True):
        fx.seed_portfolio(db, with_rates=with_rates)
        db.execute("INSERT INTO fx_daily VALUES ('2026-03-31', 'HKDCNY', 0.92, 'test'), "
                   "('2026-04-30', 'HKDCNY', 0.91, 'test')")
        for label, native in ((date(2026, 3, 1), 10000.0), (date(2026, 4, 1), 25000.0)):
            db.execute("INSERT INTO balance_sheet_monthly (record_key, snapshot_date, payload) VALUES (?, ?, ?)",
                       [label.isoformat(), label, json.dumps({"HKD_Deposit_BankC": native * 0.93,
                                                              "HKD_Deposit_BankC_HKD": native})])

    db_path = fx.build_db(tmp_path, seed=seed)
    db = DatabaseConnector(str(db_path), read_only=True)
    try:
        usd = build_context(db, CurrencyChoice("USD", "query"), usd_ready=True, today=fx.FROZEN_TODAY)
        info = {"asset_id": "CASH_Deposit_BankC_HKD", "flow_date": date(2026, 4, 1), "amount_cny": 13950.0,
                "prev_month": "2026-03"}
        amount = FlowAmounts(db, usd).fs_cash(info)
        assert amount == round(15000.0 * 0.91 / fx.path_rate(date(2026, 4, 30)), 2)
        assert FlowAmounts(db, cny_context(db, today=fx.FROZEN_TODAY)).fs_cash(info) == 13950.0
    finally:
        db.close()
