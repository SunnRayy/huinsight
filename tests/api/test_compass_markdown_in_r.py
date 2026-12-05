"""``GET /compass/markdown`` in the reporting currency (text-outputs-currency.md T13, T16; WS-5e 5e-6).

The tables hold percentages only and gain no line: in either view they are the Compass page's shares
(``/compass/allocation``) in that view. An object body now: the envelope keys ride in it. The CNY body is
pinned by ``tests/api/test_export_cny_golden.py``.
"""
from __future__ import annotations

import re

import pytest

from tests.api import _tier_d_fixture as td
from tests.api.money_endpoints import MONEY_ENDPOINTS

PATH = "/compass/markdown"


def _seed_all_native(db, *, with_rates: bool = True) -> None:
    """The Tier D portfolio with the native-less USD row given its native amount (every share is known)."""
    td.seed_tier_d(db, with_rates=with_rates)
    db.execute("UPDATE holdings SET market_value_native = 1000.0 WHERE asset_id = ?", [td.NO_NATIVE_ASSET])


@pytest.fixture(scope="module")
def tier_d_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("compass_md"))


@pytest.fixture(scope="module")
def known_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("compass_md_known"), seed=_seed_all_native)


def client_for(monkeypatch, db):
    return td.client_for(monkeypatch, db, paths=[PATH, "/compass/allocation"])


def shares(markdown: str) -> dict:
    """``{class: current %}`` of a table (the first column is the class, the next numeric one the share)."""
    out = {}
    for line in markdown.split("\n")[2:]:
        cells = [c.strip() for c in line.strip("|").split("|")]
        out[cells[0]] = next(c for c in cells[1:] if c.endswith("%") or c.startswith("unknown"))
    return out


def test_the_registry_row_is_flipped():
    assert (PATH, {}, "D", True) in MONEY_ENDPOINTS


def test_usd_markdown_carries_the_envelope(tier_d_db, monkeypatch):
    resp = client_for(monkeypatch, tier_d_db).get(PATH, params={"currency": "USD"})
    body = resp.json()
    assert resp.status_code == 200 and body["reporting_currency"] == "USD"
    assert body["fx_rate"] == 6.6 and body["currency_meta"]["reason"] is None
    assert resp.headers["X-Reporting-Currency"] == "USD" and resp.headers["X-FX-Rate"] == "6.6"
    assert set(body) >= {"top_level_table", "sub_class_table", "generated_at"}


def test_cny_markdown_carries_the_cny_envelope(tier_d_db, monkeypatch):
    body = client_for(monkeypatch, tier_d_db).get(PATH).json()
    assert body["reporting_currency"] == "CNY" and body["currency_meta"]["reason"] is None


def test_shares_equal_the_compass_pages_in_each_view(known_db, monkeypatch):
    client = client_for(monkeypatch, known_db)
    for view in ("CNY", "USD"):
        md = client.get(PATH, params={"currency": view}).json()
        page = client.get("/compass/allocation", params={"currency": view}).json()
        assert all(row["current_pct"] is not None for row in page)
        want_top = {r["asset_class"]: f"{r['current_pct']:.2f}%" for r in page if r["is_top_level"]}
        want_sub = {r["asset_class"]: f"{r['current_pct']:.2f}%" for r in page if not r["is_top_level"]}
        assert shares(md["top_level_table"]) == want_top
        assert shares(md["sub_class_table"]) == want_sub


def test_the_usd_shares_are_a_complete_split_of_the_same_classes(known_db, monkeypatch):
    client = client_for(monkeypatch, known_db)
    cny = shares(client.get(PATH).json()["top_level_table"])
    usd = shares(client.get(PATH, params={"currency": "USD"}).json()["top_level_table"])
    assert cny.keys() == usd.keys()
    assert sum(float(v[:-1]) for v in usd.values()) == pytest.approx(100.0, abs=0.1)


def test_an_unknown_share_is_unknown_never_a_number(tier_d_db, monkeypatch):
    md = client_for(monkeypatch, tier_d_db).get(PATH, params={"currency": "USD"}).json()
    for table in (md["top_level_table"], md["sub_class_table"]):
        rows = table.split("\n")[2:]
        assert rows and all("unknown (missing_native)" in row for row in rows)
        assert not re.search(r"\| \d+\.\d\d% \|[^|]*\| [+-]\d", rows[0])
    assert "— no target" not in md["top_level_table"]   # the unknown status replaces it, never a fabricated 0.00%


def test_an_unknown_share_prints_its_own_reason_not_a_fixed_one(tier_d_db, monkeypatch):
    """B25: the allocation rows carry ``current_pct_reason`` and the markdown prints it (a missing rate is not
    labelled ``missing_native``)."""
    from src.services import compass_allocation
    from src.services.money.holdings_value import RValue

    monkeypatch.setattr(compass_allocation, "value_in_r", lambda *_a, **_k: RValue(None, "missing_rate"))
    client = client_for(monkeypatch, tier_d_db)
    rows = client.get("/compass/allocation", params={"currency": "USD"}).json()
    assert rows and all(r["current_pct"] is None and r["current_pct_reason"] == "missing_rate" for r in rows)
    md = client.get(PATH, params={"currency": "USD"}).json()
    for table in (md["top_level_table"], md["sub_class_table"]):
        body = table.split("\n")[2:]
        assert body and all("unknown (missing_rate)" in row for row in body)
        assert not any("missing_native" in row for row in body)


def test_known_shares_carry_no_reason_key(known_db, monkeypatch):
    rows = client_for(monkeypatch, known_db).get("/compass/allocation", params={"currency": "USD"}).json()
    assert rows and all("current_pct_reason" not in r for r in rows)


def test_no_stored_rate_serves_cny_with_rate_unavailable(tmp_path, monkeypatch):
    client = client_for(monkeypatch, td.build_db(tmp_path, with_rates=False))
    body = client.get(PATH, params={"currency": "USD"}).json()
    assert body["reporting_currency"] == "CNY" and body["currency_meta"]["reason"] == "rate_unavailable"
