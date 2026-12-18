"""Native listings state their currency (text-outputs-currency.md T8, T17 item 8).

- ``/decisions/timeline`` trade items: ``metadata.currency`` = the trade's own, else the asset registry's
  base currency, else null (never assumed CNY); ``content`` ends with it; ``metadata.amount`` is unchanged.
- ``/operations/asset-case-file`` ``source_trace`` events: ``currency`` of the amount each quotes.
- ``/ai-advisor/trades/pending-verification`` (row 31): ``amount`` is native, ``amount_cny`` is gone.
"""
from __future__ import annotations

from datetime import date

import pytest

from tests.api import _tier_d_fixture as td

TRADES = [  # (id, asset, currency, amount, expected currency)
    (101, "US_STK_VTI", "USD", 1100.0, "USD"),          # the row's own
    (102, "US_STK_VTI", "  ", 2200.0, "USD"),           # blank -> the registry's base currency
    (103, "CN_FUND_1", None, 3300.0, "CNY"),            # NULL -> the registry
    (104, "NOT_IN_REGISTRY", None, 4400.0, None),       # unknown: null, never assumed CNY
]


def _seed(db, **kw):
    td.seed_tier_d(db, **kw)
    db.execute("UPDATE asset_registry SET base_currency = 'USD' WHERE canonical_id = 'US_STK_VTI'")
    for tid, asset, cur, amount, _ in TRADES:
        db.execute("INSERT INTO trade_logs (id, log_date, asset_id, asset_name, action, price, quantity, amount, "
                   "currency, decision_reason, verification_status) VALUES (?, ?, ?, ?, 'BUY', 10.5, 4, ?, ?, "
                   "'typed reason', 'pending')", [tid, date(2026, 11, 15), asset, asset, amount, cur])


@pytest.fixture(scope="module")
def db_path(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("timeline_currency"), seed=_seed)


@pytest.fixture
def client(db_path, monkeypatch):
    return td.client_for(monkeypatch, db_path,
                         paths=["/decisions/timeline", "/operations/asset-case-file?asset_id=US_STK_VTI"])


def _trade(client, tid):
    items = client.get("/decisions/timeline", params={"type": "trade", "limit": 100}).json()["items"]
    return next(i for i in items if i["id"] == f"trade_{tid}")


@pytest.mark.parametrize("tid,asset,cur,amount,expected", TRADES)
def test_timeline_trade_states_its_currency(client, tid, asset, cur, amount, expected):
    item = _trade(client, tid)
    assert item["metadata"]["currency"] == expected
    assert item["metadata"]["amount"] == amount                         # native, unchanged
    assert item["content"] == "BUY 4.0 units @ 10.5" + (f" {expected}" if expected else "")


def test_timeline_has_no_envelope(client):
    body = client.get("/decisions/timeline").json()
    assert "reporting_currency" not in body and "currency_meta" not in body


def test_case_file_events_carry_the_currency_of_their_amount(client, db_path):
    import duckdb

    con = duckdb.connect(str(db_path), read_only=True)
    tx_currencies = {c for (c,) in con.execute(
        "SELECT currency FROM transactions WHERE asset_id = 'US_STK_VTI'").fetchall()}
    con.close()
    body = client.get("/operations/asset-case-file", params={"asset_id": "US_STK_VTI"}).json()
    events = body["source_trace"]
    assert events and all("currency" in e for e in events)
    by_type = {}
    for e in events:
        by_type.setdefault(e["evidence_type"], set()).add(e["currency"])
    assert by_type.get("transaction", set()) <= tx_currencies and by_type.get("transaction")
    for kind in ("reader snapshot", "legacy snapshot"):
        assert by_type.get(kind, {"CNY"}) == {"CNY"}                    # a snapshot prints the stored CNY value
    for kind in ("audit run", "sync warning"):
        assert by_type.get(kind, {None}) == {None}                      # a run quotes no amount


def test_pending_verification_amount_is_native_and_renamed(client):
    rows = client.get("/ai-advisor/trades/pending-verification", params={"since": "2020-01-01"}).json()
    rows = rows if isinstance(rows, list) else rows.get("items", rows.get("trades", []))
    row = next(r for r in rows if r["id"] == 2)                          # the fixture's USD sell
    assert row["amount"] == 1075.0 and row["currency"] == "USD"
    assert all("amount_cny" not in r for r in rows)
    nullcur = next(r for r in rows if r["id"] == 3)
    assert nullcur["amount"] == 615.0 and nullcur["currency"] is None   # native, no currency claimed
