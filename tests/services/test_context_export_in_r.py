"""The AI-context export in the reporting currency (text-outputs-currency.md T12, T17 item 11; WS-5e 5e-6).

Synthetic Tier D fixture (``tests/api/_tier_d_fixture.py``): today 2026-11-20 at 6.60; the persona's USD
liability ($500.00 native, no CNY ÷ rate), a CNY-only mortgage (¥355,000 at the 2026-10-31 rate), VTI with a
native value, one USD row with no native (``US_STK_NONAT``). The CNY text is pinned by
``tests/api/test_export_cny_golden.py``.
"""
from __future__ import annotations

import re
from datetime import date

import pytest

from src.services.context_export_in_r import ExportR
from tests.api import _money_fixture as fx
from tests.api import _tier_d_fixture as td

PATH = "/export/ai-context"


@pytest.fixture(scope="module")
def tier_d_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("export_in_r"))


@pytest.fixture
def client(tier_d_db, monkeypatch):
    return td.client_for(monkeypatch, tier_d_db, paths=[PATH])


def get(client, **params):
    resp = client.get(PATH, params=params)
    assert resp.status_code == 200, resp.text[:300]
    return resp, resp.content.decode("utf-8")


def section(text: str, title: str) -> str:
    start = text.index(title)
    nxt = re.search(r"\n#{2,3} ", text[start + len(title):])
    return text[start: start + len(title) + nxt.start()] if nxt else text[start:]


def test_the_usd_export_states_its_currency_and_the_headers_agree(client):
    resp, text = get(client, currency="USD")
    first = next(line for line in text.split("\n") if line.startswith("Amounts in "))
    assert first.startswith("Amounts in USD; USD/CNY 6.6000 (2026-11-20, stored).")
    assert resp.headers["X-Reporting-Currency"] == "USD"
    assert resp.headers["X-FX-Rate"] == "6.6" and resp.headers["X-FX-As-Of"] == "2026-11-20"
    assert f"USD/CNY {float(resp.headers['X-FX-Rate']):.4f} ({resp.headers['X-FX-As-Of']}" in first


def test_the_cny_export_states_cny_and_has_no_unknown_cell(client):
    resp, text = get(client)
    assert any(line.startswith("Amounts in CNY; USD/CNY ") for line in text.split("\n"))
    assert resp.headers["X-Reporting-Currency"] == "CNY"
    assert "unknown (" not in text and "$" not in text.replace("US$", "")


def test_no_stored_rate_serves_cny_in_text_and_headers(tmp_path, monkeypatch):
    client = td.client_for(monkeypatch, td.build_db(tmp_path, with_rates=False), paths=[PATH])
    resp, text = get(client, currency="USD")
    assert resp.headers["X-Reporting-Currency"] == "CNY"
    assert "Amounts in CNY" in text and "$" not in text


def test_an_unsupported_currency_is_a_422(client):
    assert client.get(PATH, params={"currency": "EUR"}).status_code == 422


def test_liabilities_in_usd_come_from_the_native_sibling(client):
    """Short-term: the $500.00 native, not ¥3,3xx ÷ rate; long-term: the CNY-only mortgage at the month end."""
    _, text = get(client, currency="USD")
    long_term = round(td.MORTGAGE_CNY / fx.path_rate(date(2026, 10, 31)))
    line = next(ln for ln in text.split("\n") if ln.startswith("- Liabilities (Financial Summary"))
    assert f"(long-term ${long_term:,}, short-term $500)" in line
    assert f"${long_term + 500:,}" in line
    _, cny = get(client)
    cny_line = next(ln for ln in cny.split("\n") if ln.startswith("- Liabilities (Financial Summary"))
    assert "(long-term ¥355,000," in cny_line


def test_per_asset_rows_are_native_first(client):
    """VTI is a USD asset with a native value: its row is the native figures, not CNY ÷ 6.60."""
    _, text = get(client, currency="USD")
    row = next(ln for ln in text[text.index("## 4. Holdings Details"):].split("\n") if ln.startswith("| US_STK_VTI"))
    cells = [c.strip() for c in row.strip("|").split("|")]
    assert cells[3:7] == ["$11,000", "$10,000", "$1,000", "10.00%"]
    fund = next(ln for ln in text.split("\n") if ln.startswith("| CN_FUND_1 |") and "CN Equity" in ln
                and "Realized" not in ln)
    assert f"${round(12500 / 6.6):,}" in fund                 # the CNY fund converted at today's rate


def test_a_row_with_no_native_amount_is_unknown_never_zero(client):
    _, text = get(client, currency="USD")
    row = next(ln for ln in text.split("\n") if ln.startswith("| US_STK_NONAT |"))
    assert "unknown (missing_native)" in row and "$0 " not in row.split("|")[4]
    assert "- Investable Assets: unknown (missing_native)" in text
    net_worth = next(ln for ln in text.split("\n") if ln.startswith("- Net Worth"))
    assert "unknown (missing_native)" in net_worth
    # known classes keep their sums; the class that holds the unknown row is unknown
    assert re.search(r"\| Equity \| \$13,727 \|", section(text, "### 1.2"))
    assert re.search(r"\| Intl Equity \| unknown \(missing_native\) \|", section(text, "### 1.2"))
    assert text.count("unknown (missing_native)") >= 10


def test_the_xirr_roll_ups_are_price_only_in_both_views(client):
    """C9 item 1: the account and class tables are identical in both views; only the flow phrase changes."""
    _, usd = get(client, currency="USD")
    _, cny = get(client)
    tables = lambda t: [ln for ln in section(t, "### 2.4").split("\n") if ln.startswith("|")]  # noqa: E731
    assert tables(usd) == tables(cny)
    assert "convert every non-USD flow at today's rate" in usd
    assert "convert every USD flow at today's rate" in cny


def test_the_fx_note_names_the_served_currency(client):
    _, usd = get(client, currency="USD")
    _, cny = get(client)
    assert "converted into USD at today's rate" in usd and "native gain converted at today's USD/CNY" not in usd
    assert "native gain converted at today's USD/CNY" in cny


def test_none_prints_a_dash_never_a_zero_in_either_view(client, tier_d_db, monkeypatch):
    from src.database.connector import DatabaseConnector
    from src.services.context_generator import MarkdownContextGenerator
    from src.services.money.reporting import build_context, resolve_choice

    td.isolate(monkeypatch, tier_d_db)
    db = DatabaseConnector(str(tier_d_db))
    try:
        for choice in ("CNY", "USD"):
            gen = MarkdownContextGenerator(db, ctx=build_context(db, resolve_choice(db, choice), usd_ready=True))
            assert gen.format_currency(None) == "—"
            assert gen.format_currency(None, "missing_rate") == "unknown (missing_rate)"
            assert gen.format_currency(float("nan")) .startswith("unknown (")
            assert gen.format_pct(None) == "N/A" and gen.format_pct(None, "missing_native") == "unknown (missing_native)"
    finally:
        db.close()


def test_div_pct_keeps_an_unknown_unknown():
    nan = float("nan")
    assert ExportR.div_pct(1.0, 4.0) == 25.0 and ExportR.div_pct(1.0, 0.0) == 0.0
    assert ExportR.div_pct(1.0, 0.5, at_least=1, default=None) is None
    assert ExportR.div_pct(nan, 4.0) != ExportR.div_pct(nan, 4.0)       # NaN, not the CNY default 0.0
    assert ExportR.div_pct(1.0, nan) != ExportR.div_pct(1.0, nan)
