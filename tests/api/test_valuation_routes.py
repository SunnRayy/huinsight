"""API smoke tests for /valuation endpoints using mocked DB."""
import pytest
from unittest.mock import MagicMock
from fastapi.testclient import TestClient

from tests.services import _ratio_fixture as ratio


@pytest.fixture
def mock_db():
    db = MagicMock()
    # Default: empty table
    db.execute.return_value.df.return_value = __import__("pandas").DataFrame()
    db.execute.return_value.fetchall.return_value = []
    db.execute.return_value.fetchone.return_value = None
    return db


@pytest.fixture
def client(mock_db):
    from src.api.main import app
    from src.api.dependencies import get_db
    app.dependency_overrides[get_db] = lambda: mock_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_get_latest_snapshots_empty(client):
    resp = client.get("/valuation/snapshot/latest")
    assert resp.status_code == 200
    assert resp.json() == []


def test_get_latest_snapshots_query_requests_phase1_fields(client, mock_db):
    resp = client.get("/valuation/snapshot/latest")
    assert resp.status_code == 200

    query = mock_db.execute.call_args[0][0]
    assert "display_name" in query
    assert "row_kind" in query
    assert "linked_ticker" in query
    assert "GROUP BY ticker, row_kind" in query


def test_get_reference_empty(client, mock_db):
    mock_db.execute.return_value.fetchall.return_value = []
    resp = client.get("/valuation/reference")
    assert resp.status_code == 200
    assert resp.json() == []


def test_get_macro_fallback(client, mock_db):
    mock_db.execute.return_value.fetchone.return_value = None
    resp = client.get("/valuation/macro")
    assert resp.status_code == 200
    data = resp.json()
    assert "us10y" in data
    assert "rate_adjustment_factor" in data
    assert data["fallback_used"] is True


def test_macro_fx_stored_rate_not_labelled_fallback_when_us10y_missing(client, mock_db, monkeypatch):
    # No cached US 10Y -> the yield is a fallback, but the FX rate is a stored row.
    from datetime import date
    from src.services.money.fx import FxRate

    mock_db.execute.return_value.fetchone.return_value = None
    monkeypatch.setattr("src.services.money.fx.latest",
                        lambda db, pair, as_of=None: FxRate(pair, date(2026, 11, 13), 6.6606, "FRED:DEXCHUS"))
    data = client.get("/valuation/macro").json()
    assert data["fallback_used"] is True
    assert data["usd_cny"] == 6.6606
    assert data["usd_cny_date"] == "2026-11-13"
    assert data["usd_cny_source"] == "FRED:DEXCHUS"
    assert data["usd_cny_fallback"] is False


def test_macro_fx_no_stored_rate_is_null(client, mock_db, monkeypatch):
    mock_db.execute.return_value.fetchone.return_value = None
    monkeypatch.setattr("src.services.money.fx.latest", lambda db, pair, as_of=None: None)
    data = client.get("/valuation/macro").json()
    assert data["usd_cny"] is None
    assert data["usd_cny_date"] is None
    assert data["usd_cny_source"] is None
    assert data["usd_cny_fallback"] is True


def test_put_reference_invalid_thresholds(client):
    resp = client.put(
        "/valuation/reference/MSFT/pe_forward",
        json={"low_threshold": 30.0, "high_threshold": 10.0}
    )
    assert resp.status_code == 422


def test_get_snapshot_history(client):
    resp = client.get("/valuation/snapshot/history?ticker=MSFT&days=90")
    assert resp.status_code == 200


def test_get_watchlist_empty(client):
    resp = client.get("/valuation/watchlist")
    assert resp.status_code == 200
    assert resp.json() == []


def test_get_percentile_endpoint_exists(client):
    resp = client.get("/valuation/percentile/000300/pe_ttm")
    assert resp.status_code == 200


def test_create_watchlist_item(client):
    resp = client.post(
        "/valuation/watchlist",
        json={
            "ticker": "QQQ",
            "display_name": "Nasdaq 100 ETF",
            "asset_type": "US_INDEX",
            "note": "Monitor for buy-in window",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ticker"] == "QQQ"
    assert data["status"] in {"created", "exists"}
    assert data["backfill_status"] in {"seeded", "deferred", "unsupported"}


def test_delete_watchlist_item_is_idempotent(client):
    resp = client.delete("/valuation/watchlist/QQQ")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ticker"] == "QQQ"
    assert data["status"] in {"deleted", "not_found"}


# ---------------------------------------------------------------------------
# F4.2 — VOO/SP500 canonical signal dedup (PRD 2026-07-07)
# ---------------------------------------------------------------------------

def _snapshot_row(ticker, row_kind, valuation_signal, percentile_value=None, pct_years=None):
    return {
        "id": 1, "snapshot_date": "2026-07-02", "ticker": ticker,
        "display_name": ticker, "row_kind": row_kind, "linked_ticker": None,
        "asset_id": ticker, "asset_class": "US_ETF" if row_kind == "holding" else "US_INDEX",
        "pe_ttm": 24.1, "pe_forward": 24.1, "pb_ratio": None, "peg_ratio": None,
        "fcf_yield": None, "dividend_yield": None, "ev_ebitda": None, "sec_yield": None,
        "percentile_value": percentile_value, "percentile_metric": "pe_ttm",
        "pct_years": pct_years,
        "valuation_signal": valuation_signal, "signal_basis": "test-basis",
        "rate_adjustment_factor": 1.0, "data_source": "test", "is_estimable": True,
        "notes": None, "created_at": "2026-07-02",
    }


def test_voo_row_displays_canonical_sp500_signal(client, mock_db):
    """PRD F4.2 acceptance: VOO row shows the SP500 canonical signal; no
    conflicting pair exists in the API output."""
    import pandas as pd

    rows = pd.DataFrame([
        _snapshot_row("VOO", "holding", "HIGH"),
        _snapshot_row("S&P500", "tracked_index", "FAIR", percentile_value=69.0, pct_years=10),
    ])
    mock_db.execute.return_value.df.return_value = rows

    resp = client.get("/valuation/snapshot/latest")
    assert resp.status_code == 200
    data = resp.json()

    voo = next(r for r in data if r["ticker"] == "VOO")
    sp500 = next(r for r in data if r["ticker"] == "S&P500")

    assert voo["valuation_signal"] == "FAIR", "VOO must mirror the canonical SP500 signal"
    assert voo["canonical_underlying"] == "SP500"
    assert voo["signal_source_series"] == "S&P500"

    # Invariant: no two instruments mapped to the same canonical underlying
    # may carry different signal values.
    by_canonical: dict[str, set[str]] = {}
    for row in data:
        canonical = row.get("canonical_underlying")
        if canonical:
            by_canonical.setdefault(canonical, set()).add(row["valuation_signal"])
    for canonical_id, signals in by_canonical.items():
        assert len(signals) == 1, f"{canonical_id} has conflicting signals: {signals}"

    assert sp500["valuation_signal"] == "FAIR"


# ---------------------------------------------------------------------------
# F4.5 — bucket-aware signal suppression (PRD 2026-07-07, Batch B5)
# ---------------------------------------------------------------------------

def test_amzn_compliance_row_shows_execution_progress_not_signal(client, mock_db):
    """RSU_AMZN (compliance bucket, sell) never shows a valuation signal —
    execution_progress instead (no LOW/HIGH signal leaks through)."""
    import pandas as pd

    amzn_row = _snapshot_row("AMZN", "holding", "LOW", percentile_value=12.0, pct_years=10)
    amzn_row["asset_id"] = "RSU_AMZN"
    mock_db.execute.return_value.df.return_value = pd.DataFrame([amzn_row])
    mock_db.execute.return_value.fetchall.return_value = []

    resp = client.get("/valuation/snapshot/latest")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    row = data[0]

    assert row["display_mode"] == "execution_progress"
    assert row["valuation_signal"] is None
    assert row["signal_basis"] is None
    assert row["percentile_value"] is None
    assert "execution_progress" in row


BAND_POSITION_KEYS = {"group_key", "group_name", "current_pct", "asset_pct", "denominator_basis", "target_band",
                      "status", "status_reason"}
RATIO_TICKERS = ("DEMO_METAL", "DEMO_ALT_A", "DEMO_ALT_B")
ALT_GROUP = {**ratio.ALT, "target_pct": 5, "sell_above_pct": 8, "exception_high_pct": 10}


def _seed_ratio_rows(db, *, with_rates=True):
    """CNY 1,000,000 investable, a home outside it, and one valuation row for each holding."""
    ratio.seed_rate(db)
    for asset_id, asset_class, value, ticker, signal in (
            ("DEMO_METAL", "Gold", 60000, "DEMO_METAL", "HIGH"), ("DEMO_ALT_A", "Alternative", 10000, "DEMO_ALT_A", "LOW"),
            ("DEMO_ALT_B", "Alternative", 8000, "DEMO_ALT_B", "FAIR"), ("DEMO_EQ", "US Equity", 922000, "DEMO_EQ", "HIGH")):
        ratio.add(db, asset_id, asset_class, value)
        db.execute("INSERT INTO valuation_snapshots (snapshot_date, ticker, display_name, row_kind, asset_id, asset_class, "
                   "pe_ttm, pe_ttm_pct, pct_years, valuation_signal, signal_basis) "
                   "VALUES (?, ?, ?, 'holding', ?, 'US_ETF', 24.1, 69.0, 10, ?, 'test-basis')",
                   [ratio.TODAY, ticker, ticker, asset_id, signal])
    ratio.add(db, "Property_DEMO", "Property", 250000)


class _FailingQuery:
    """The real connection, except that a query containing ``needle`` raises."""

    def __init__(self, inner, needle):
        self._inner, self._needle = inner, needle

    def execute(self, query, params=()):
        if self._needle in query:
            raise RuntimeError("forced failure in /secret/x.duckdb")
        return self._inner.execute(query, params)

    def __getattr__(self, name):
        return getattr(self._inner, name)


@pytest.fixture
def ratio_rows(tmp_path, monkeypatch):
    """``rows(denominator, groups, failing=)``: saves the settings, then reads the list. ticker -> row."""
    from src.api.dependencies import get_db
    from src.api.main import app
    from src.database.connector import DatabaseConnector

    ratio.pin_ratio_bucket(monkeypatch, RATIO_TICKERS)
    path = str(ratio.build_db(tmp_path, seed=_seed_ratio_rows))

    def rows(denominator=None, groups=(), failing=None):
        with DatabaseConnector(path) as db:
            ratio.configure(db, denominator, groups)

        def _db():
            with DatabaseConnector(path, read_only=True) as db:
                yield _FailingQuery(db, failing) if failing else db
        app.dependency_overrides[get_db] = _db
        resp = TestClient(app).get("/valuation/snapshot/latest")
        assert resp.status_code == 200, resp.text[:300]
        found = {row["ticker"]: row for row in resp.json()}
        assert set(found) == {*RATIO_TICKERS, "DEMO_EQ"}
        assert (found["DEMO_EQ"]["display_mode"], found["DEMO_EQ"]["valuation_signal"]) == ("signal", "HIGH")
        assert "band_position" not in found["DEMO_EQ"]
        for ticker in RATIO_TICKERS:
            row = found[ticker]
            assert row["display_mode"] == "band_position" and set(row["band_position"]) == BAND_POSITION_KEYS
            for name in ("valuation_signal", "signal_basis", "percentile_value", "percentile_metric", "pct_years"):
                assert row[name] is None, name
        return {ticker: found[ticker]["band_position"] for ticker in RATIO_TICKERS}

    yield rows
    app.dependency_overrides.pop(get_db, None)


def test_ratio_bucket_rows_show_band_position_only(ratio_rows):
    """Assets in the ratio bucket never show a valuation signal. Without a ratio group they show their own
    share of the investable denominator (the home is not in it) and no verdict."""
    rows = ratio_rows()
    assert rows["DEMO_METAL"] == {
        "group_key": None, "group_name": None, "current_pct": 6.0, "asset_pct": 6.0, "target_band": None, "status": None,
        "denominator_basis": "gross_investable_ef_unset", "status_reason": "no_ratio_group"}
    assert (rows["DEMO_ALT_A"]["current_pct"], rows["DEMO_ALT_B"]["current_pct"]) == (1.0, 0.8)


def test_ratio_bucket_rows_carry_the_group_that_covers_them(ratio_rows):
    """The numbers are those of GET /ratio-management/status: the group's share beside the asset's own."""
    rows = ratio_rows({"mode": "fixed_amount", "fixed_amount": 200000, "fixed_currency": "CNY"}, [ALT_GROUP])
    assert rows["DEMO_ALT_A"] == {
        "group_key": "alt_sleeve", "group_name": "Alt Sleeve", "current_pct": 2.25, "asset_pct": 1.25,
        "denominator_basis": "net_of_emergency_fund", "status": "hold", "status_reason": None,
        "target_band": {"target_pct": 5.0, "buy_below_pct": 2.0, "sell_above_pct": 8.0, "exception_low_pct": 1.0,
                        "exception_high_pct": 10.0}}
    assert rows["DEMO_ALT_B"] == {**rows["DEMO_ALT_A"], "asset_pct": 1.0}
    assert [rows["DEMO_METAL"][k] for k in ("group_key", "current_pct", "status_reason")] == [None, 7.5, "no_ratio_group"]


def test_ratio_bucket_rows_outside_the_denominator_have_no_share(ratio_rows):
    rows = ratio_rows({"mode": "linked_assets", "linked_asset_ids": ["DEMO_METAL"]}, [ALT_GROUP])
    assert [rows["DEMO_METAL"][k] for k in ("asset_pct", "status", "status_reason")] == [None, None, "not_investable"]
    assert (rows["DEMO_ALT_A"]["status"], rows["DEMO_ALT_A"]["denominator_basis"]) == ("buy", "net_of_emergency_fund")
    rows = ratio_rows({"mode": "linked_assets", "linked_asset_ids": ["DEMO_GONE"]})
    assert {(r["current_pct"], r["denominator_basis"], r["status_reason"]) for r in rows.values()} == {
        (None, "unavailable", "no_matching_assets")}
    assert (rows["DEMO_ALT_A"]["status"], rows["DEMO_METAL"]["status"]) == ("unknown", None)


@pytest.mark.parametrize("failing", ["ratio_groups", "portfolio_denominator_settings", "latest_per_asset"])
def test_a_failing_ratio_service_loses_only_its_own_field(ratio_rows, caplog, failing):
    """A failed query inside the service, or a database from before V232: the list still answers."""
    rows = ratio_rows(None, [ALT_GROUP], failing=failing)
    for row in rows.values():
        assert row == {"group_key": None, "group_name": None, "current_pct": None, "asset_pct": None,
                       "denominator_basis": "unavailable", "target_band": None, "status": "unknown",
                       "status_reason": "ratio_service_error"}
    assert "the ratio service failed" in caplog.text


def test_value_bucket_row_keeps_signal_display_mode(client, mock_db):
    """A value-bucket instrument (e.g. VOO, not in bucket_map) keeps
    display_mode='signal' and its signal fields unchanged."""
    import pandas as pd

    voo_row = _snapshot_row("VOO", "holding", "HIGH")
    mock_db.execute.return_value.df.return_value = pd.DataFrame([voo_row])
    mock_db.execute.return_value.fetchall.return_value = []

    resp = client.get("/valuation/snapshot/latest")
    assert resp.status_code == 200
    data = resp.json()
    assert data[0]["display_mode"] == "signal"
    assert data[0]["valuation_signal"] == "HIGH"


# P19 — D1 overlay on GET /valuation/snapshot/latest for the 3 legacy CSI indexes
def test_snapshot_latest_overlays_three_csi_indexes_from_d1(tmp_path):
    """P19: 2-decimal D1 percentiles for the 3 CSI indexes; honest absence when unfetched."""
    from datetime import timedelta
    from src.api.dependencies import get_db
    from src.api.main import app
    from src.database.connector import DatabaseConnector, connect_readonly_with_retry
    from src.services.valuation import d1_service
    from src.services.valuation.d1_values import shanghai_today
    from tests.services.valuation import _d1_fixture as d1fx

    today, path = shanghai_today(), d1fx.build_db(tmp_path / "val_p19.duckdb")
    yday = (today - timedelta(days=1)).isoformat()
    with DatabaseConnector(path) as db:
        db.execute("CREATE TABLE valuation_snapshots (id INTEGER, snapshot_date DATE, ticker VARCHAR, "
                   "display_name VARCHAR, row_kind VARCHAR, linked_ticker VARCHAR, asset_id VARCHAR, "
                   "asset_class VARCHAR, pe_ttm DOUBLE, pe_forward DOUBLE, pb_ratio DOUBLE, peg_ratio DOUBLE, "
                   "fcf_yield DOUBLE, dividend_yield DOUBLE, ev_ebitda DOUBLE, sec_yield DOUBLE, pe_ttm_pct DOUBLE, "
                   "pe_fwd_pct DOUBLE, pb_pct DOUBLE, pct_years DOUBLE, valuation_signal VARCHAR, signal_basis VARCHAR, "
                   "rate_adjustment_factor DOUBLE, data_source VARCHAR, is_estimable BOOLEAN, notes VARCHAR, created_at TIMESTAMP)")
        for i, (t, cls, pct) in enumerate([("沪深300", "CN_INDEX", 51.0), ("中证500", "CN_INDEX", 61.0),
                                           ("上证50", "CN_INDEX", 75.0), ("VOO", "US_ETF", 68.0)], start=1):
            db.execute("INSERT INTO valuation_snapshots VALUES (?,?,?,?,'tracked_index',NULL,NULL,?,12.0,NULL,1.4,"
                       "NULL,NULL,NULL,NULL,NULL,?,NULL,NULL,10.0,'FAIR','legacy',1.0,'legacy',TRUE,NULL,NOW())",
                       [i, yday, t, t, cls, pct])
        d1_service.set_manual_override(db, "csi_000300", pe_ttm=13.24, percentile=25.43, as_of_date=yday, source_label="Synthetic", today=today)
        d1_service.set_manual_override(db, "csi_000905", pe_ttm=24.10, percentile=74.85, as_of_date=yday, source_label="Synthetic", today=today)

    def _ro():
        with connect_readonly_with_retry(path) as ro_db:
            yield ro_db

    app.dependency_overrides[get_db] = _ro
    try:
        resp = TestClient(app).get("/valuation/snapshot/latest")
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert resp.status_code == 200, resp.text
    rows = {r["ticker"]: r for r in resp.json()}
    assert (rows["沪深300"]["percentile_value"], rows["沪深300"]["valuation_signal"], rows["沪深300"]["pb_ratio"]) == (25.43, "LOW", 1.4)
    assert (rows["中证500"]["percentile_value"], rows["中证500"]["valuation_signal"], rows["中证500"]["d1_in_use"]) == (74.85, "HIGH", "manual")
    assert (rows["上证50"]["percentile_value"], rows["上证50"]["valuation_signal"], rows["上证50"]["d1_not_in_use_reason"]) == (None, "N/A", "no_value")
    assert rows["VOO"]["percentile_value"] == 68.0 and "percentile_method" not in rows["VOO"]


def test_snapshot_latest_lazy_d1_lookup_skips_when_no_csi_rows(client, mock_db, monkeypatch):
    import pandas as pd
    from src.services.valuation import d1_service

    called = []
    monkeypatch.setattr(d1_service, "get_d1_panel", lambda *a, **k: called.append(1))
    mock_db.execute.return_value.df.return_value = pd.DataFrame([_snapshot_row("VOO", "holding", "HIGH")])
    assert client.get("/valuation/snapshot/latest").status_code == 200 and called == []
