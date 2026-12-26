"""Synthetic portfolio, frozen clock and no-network patches for the Tier A money endpoints.

Used by the reporting-currency tests (docs/api-specs/reporting-currency.md C5-C8): the golden
bodies of ``tests/api/money_endpoints.py`` are captured on this DB. Persona numbers only (the
ADR-030 worked example extended: USD 11,000 in at about 7.24, the rate now 6.60), no owner
data, no network: every live-rate entry point raises if a request path reaches it.

The DB is a copy of the session's migrated template (``tests/_db_isolation.py``) with the rows
below, served through the real ``get_db`` (``UIS_DB_PATH``), so a test sees exactly the
connections a request opens.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

FROZEN_TODAY = date(2026, 11, 20)
FROZEN_NOW = datetime(2026, 11, 20, 9, 30, 0)
BUY_DAY = date(2025, 3, 3)
RATE_START, RATE_FIRST, RATE_STEP = date(2025, 1, 1), 7.30, -0.00099
TODAY_RATE = 6.60
ATTRIBUTION_MONTH = date(2026, 10, 1)  # the stored attribution month (seed_money)

# asset_id: (source, currency, registry class, qty, cost unit, price unit)
POSITIONS = {
    "US_STK_VTI": ("Schwab_CSV", "USD", "US Equity", 50, 200.0, 220.0),
    "CASH_USD": ("Schwab_CSV", "USD", "Cash Checking", 1000, 1.0, 1.0),
    "CN_FUND_1": ("CN_Fund_Excel", "CNY", "CN Equity", 10000, 1.0, 1.25),
    "CASH_Deposit_CNY": ("Financial_Summary_Excel", "CNY", "Cash Deposit", 1, None, 50000.0),
    "Property_HOME": ("Financial_Summary_Excel", "CNY", "Property", 1, None, 300000.0),
}


def path_rate(day: date) -> float:
    """The synthetic official USDCNY path (7.30 on 2025-01-01, falling ~0.001 a day)."""
    return round(RATE_FIRST + RATE_STEP * (day - RATE_START).days, 6)


# ── DB ───────────────────────────────────────────────────────────────────────

def _template(work: Path) -> Path:
    """The session's migrated empty DB; bootstrapped here when the session has none."""
    template = os.environ.get("UIS_TEST_TEMPLATE_DB")
    if template and os.path.isfile(template):
        return Path(template)
    from src.database.connector import DatabaseConnector
    from src.database.schema import bootstrap_database

    target = work / "template.duckdb"
    if not target.exists():
        # Without the example seed pack, as the session template (tests/_db_isolation.py): under
        # ``--full`` there is no session template and the pack's mistakes-log row would otherwise
        # reach this DB only in that mode (the North Star panel golden, 5d-5).
        seed_profile = os.environ.pop("UIS_SEED_PROFILE", None)
        conn = DatabaseConnector(str(target))
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                bootstrap_database(conn)
        finally:
            conn.close()
            if seed_profile is not None:
                os.environ["UIS_SEED_PROFILE"] = seed_profile
    return target


def build_db(work: Path, *, with_rates: bool = True, seed=None) -> Path:
    """Copy the template to ``work/money.duckdb`` and insert the synthetic portfolio."""
    from src.database.connector import DatabaseConnector

    work.mkdir(parents=True, exist_ok=True)
    path = work / "money.duckdb"
    shutil.copyfile(_template(work), path)
    conn = DatabaseConnector(str(path))
    try:
        (seed or seed_money)(conn, with_rates=with_rates)
    finally:
        conn.close()
    return path


def seed_portfolio(db, *, with_rates: bool = True) -> None:
    if with_rates:
        rows, day = [], RATE_START
        while day < FROZEN_TODAY:
            rows.append((day, "USDCNY", path_rate(day), "FRED:DEXCHUS"))
            day += timedelta(days=1)
        rows.append((FROZEN_TODAY, "USDCNY", TODAY_RATE, "live:yfinance"))
        db.executemany("INSERT INTO fx_daily VALUES (?, ?, ?, ?)", rows)
    buy_rate = path_rate(BUY_DAY)
    db.execute(
        "INSERT INTO investment_external_flows (flow_id, event_date, amount_cny, original_amount, "
        "original_currency, fx_date, fx_cny_per_native, source, kind, evidence_status) "
        "VALUES ('F1', ?, ?, 11000, 'USD', ?, ?, 'Schwab', 'external_contribution', 'test')",
        [BUY_DAY, round(11000 * buy_rate, 2), BUY_DAY, buy_rate])
    db.execute("INSERT INTO investment_twr_source (id, coverage_start, coverage_end, quality, "
               "source_sha256) VALUES (1, ?, ?, 'test', 'x')", [date(2025, 1, 31), FROZEN_TODAY])
    trades = [
        (BUY_DAY, "US_STK_VTI", "buy", 50, 200.0, -10000.0, "Schwab_CSV", "USD"),
        (BUY_DAY, "CN_FUND_1", "buy", 12000, 1.0, -12000.0, "CN_Fund_Excel", "CNY"),
        (date(2026, 6, 1), "CN_FUND_1", "sell", 2000, 1.2, 2400.0, "CN_Fund_Excel", "CNY"),
        (date(2025, 4, 1), "US_STK_SOLD", "buy", 20, 50.0, -1000.0, "Schwab_CSV", "USD"),
        (date(2026, 2, 2), "US_STK_SOLD", "sell", 20, 60.0, 1200.0, "Schwab_CSV", "USD"),
    ]
    db.executemany(
        "INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
        "price_unit, amount_net, source_system, currency, is_provisional) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, FALSE)",
        [(d, a, a, t, q, p, n, s, c) for d, a, t, q, p, n, s, c in trades])
    registry = {aid: cls for aid, (_, _, cls, *_rest) in POSITIONS.items()}
    registry["US_STK_SOLD"] = "US Equity"
    for aid, cls in registry.items():
        db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class, "
                   "is_rebalanceable) VALUES (?, ?, ?, ?)", [aid, aid, cls, cls != "Property"])
    month_end = date(2026, 10, 31)
    for aid, (source, currency, _cls, qty, cost, price) in POSITIONS.items():
        for snap, unit, shadow in ((month_end, price * 0.98, True), (FROZEN_TODAY, price, False)):
            native = round(qty * unit, 2)
            rate = (path_rate(snap) if snap != FROZEN_TODAY else TODAY_RATE) if currency == "USD" else None
            db.execute(
                "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, cost_price_unit, "
                "market_price_unit, market_value, currency, account, source_system, is_shadow, "
                "market_value_native, fx_rate, fx_date) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'T', ?, ?, ?, ?, ?)",
                [snap, aid, aid, qty, cost, unit, round(native * rate, 2) if rate else native, currency,
                 source, shadow, native, rate if rate else 1.0, snap if rate else None])
    for code, first, last in (("VTI", 210.0, 220.0), ("1", 1.20, 1.25)):
        day, n = date(2026, 9, 1), (FROZEN_TODAY - date(2026, 9, 1)).days
        for k in range(n + 1):
            db.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES (?, ?, ?, 'test')",
                       [code, day + timedelta(days=k), round(first + (last - first) * k / n, 4)])
    for cls, value in (("US Equity", 72600.0), ("Cash Checking", 6600.0), ("CN Equity", 12500.0),
                       ("Cash Deposit", 50000.0), ("Property", 300000.0)):
        db.execute("INSERT INTO current_allocations (asset_class, market_value, snapshot_date) "
                   "VALUES (?, ?, ?)", [cls, value, FROZEN_TODAY])
    for cls, target in (("股票", 60.0), ("现金", 20.0), ("固定收益", 20.0)):
        db.execute("INSERT INTO target_allocations (asset_class, target_pct, tolerance_pct, "
                   "effective_date) VALUES (?, ?, 5, ?)", [cls, target, date(2025, 1, 1)])
    db.execute(
        "INSERT INTO sync_audit_reports (id, created_at, report_type, net_worth_after, "
        "by_source_after) VALUES ('s1', ?, 'sync', 1, ?)",
        [FROZEN_NOW, json.dumps({"Schwab_CSV": {"count": 2, "value": 1}})])
    db.execute(
        "INSERT INTO trade_logs (id, log_date, asset_id, asset_name, action, price, quantity, amount, "
        "currency, verification_status) VALUES (1, ?, 'CN_FUND_1', 'CN_FUND_1', 'BUY', 1.25, 800, "
        "1000, 'CNY', 'pending')", [FROZEN_TODAY])
    # Ratio management (ratio-management.md G1), invented: 41,700 of the 141,700 investable is the emergency fund.
    # CASH_USD is 6.60 % of the rest (hold), CN_FUND_1 12.50 % (exception_high, 8,500 above its line).
    db.execute("INSERT INTO portfolio_denominator_settings (id, mode, fixed_amount, fixed_currency, updated_at) "
               "VALUES (1, 'fixed_amount', 41700, 'CNY', ?)", [FROZEN_NOW])
    for order, (key, name, ids, classes, bands) in enumerate((
            ("metal_basket", "Metal Basket", ["CASH_USD"], [], (7, 6, 8, 4, 11)),
            ("alt_sleeve", "Alt Sleeve", [], ["CN Equity"], (3, 2, 4, 1, 6.5)))):
        db.execute("INSERT INTO ratio_groups (group_key, name, match_asset_ids_json, match_classes_json, target_pct, "
                   "buy_below_pct, sell_above_pct, exception_low_pct, exception_high_pct, sort_order, created_at, "
                   "updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   [key, name, json.dumps(ids), json.dumps(classes), *bands, order, FROZEN_NOW, FROZEN_NOW])
    # One CNY goal (WS-5d 5d-4): the /analytics/goals rows of the registry; created_at fixed.
    db.execute("INSERT INTO goals (name, target_amount, target_date, goal_type, status, created_at) "
               "VALUES ('Persona goal', 500000, ?, 'retirement', 'active', ?)", [date(2036, 1, 1), FROZEN_NOW])


def seed_money(db, *, with_rates: bool = True) -> None:
    """The default DB: ``seed_portfolio`` plus Monthly Attribution of 2026-10 written by the engine
    in both stores (WS-5d 5d-3: the three /attribution rows of the registry). 2026-10 ends before
    today, so the rows do not depend on the clock; the exposure config is the test template."""
    from unittest.mock import patch

    from tests.services.fx_effect._helpers import make_cfg

    seed_portfolio(db, with_rates=with_rates)
    with patch("src.services.money.exposure.load_exposure", lambda *a, **k: make_cfg("us_brokers")):
        from src.services.attribution import compute_month

        compute_month(db, ATTRIBUTION_MONTH)
    for table in ("attribution_monthly", "attribution_monthly_in_r"):  # a fixed write time for the goldens
        db.execute(f"UPDATE {table} SET computed_at = ?", [FROZEN_NOW])
    seed_sync_rows(db)


def _sync_metrics(as_of: date, rate: float, vti: float, nw: float, pl: float, years_nw: float) -> dict:
    flags = {"top_class": "Equity", "rebalanceable": True}
    return {
        "snapshot_date": (as_of - timedelta(days=1)).isoformat(),
        "rebalanceable": {"net_worth": nw, "lifetime_pl": pl, "unrealized_pl": pl, "realized_pl": 0.0},
        "all_assets": {"net_worth": nw + 300000.0, "lifetime_pl": pl, "unrealized_pl": pl,
                       "realized_pl": 0.0},
        "fx_snapshot": {
            "as_of": as_of.isoformat(),
            "rates": {"USDCNY": {"rate": rate, "date": as_of.isoformat(), "source": "live:yfinance"}},
            "groups": {"us_brokers": {"native": vti + 1000.0}},
            "assets": {"US_STK_VTI": {"native": vti, "group": "us_brokers", **flags},
                       "CASH_USD": {"native": 1000.0, "group": "us_brokers",
                                    "top_class": "Cash", "rebalanceable": True}}},
        "forecast_base": {"evaluation_currency": "CNY", "current_nw": years_nw, "current_nw_reason": None,
                          "monthly_contribution": 2000.0, "run_rate_status": "available",
                          "expected_return": 0.06, "volatility": 0.12, "return_basis": "assumption",
                          "target": 500000.0, "years_to_target": None, "crossing_years": {"p50": 9.5}},
    }


def seed_sync_rows(db) -> None:
    """Two full syncs a week apart (since-last-sync.md): VTI 10,500 → 11,000 USD at 6.70 → 6.60."""
    for recorded, metrics in (
            (datetime(2026, 11, 13, 9, 0), _sync_metrics(date(2026, 11, 13), 6.70, 10500.0, 157000.0, 18000.0, 157000.0)),
            (datetime(2026, 11, 20, 9, 0), _sync_metrics(date(2026, 11, 20), 6.60, 11000.0, 160000.0, 20000.0, 160000.0))):
        db.execute("INSERT INTO sync_metrics_log (recorded_at, trigger, ledger_hashes, metrics) "
                   "VALUES (?, 'sync', '{}', ?)", [recorded, json.dumps(metrics)])


# ── Patches ──────────────────────────────────────────────────────────────────

def _refuse(*_a, **_k):
    raise AssertionError("a request path reached the live FX chain")


def isolate(monkeypatch, db_path: Path) -> None:
    """Serve ``db_path`` through the real get_db; no network, no owner config."""
    from tests.services.fx_effect._helpers import make_cfg

    monkeypatch.setenv("UIS_DB_PATH", str(db_path))
    monkeypatch.setenv("UIS_DB_MIN_FILE_BYTES", "0")
    for var in ("UIS_AUTH_TOKEN", "UIS_GCS_BUCKET", "UIS_AGENT_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("src.market_data.fetchers.yfinance_fetcher.fetch_live_fx_quotes", _refuse)
    monkeypatch.setattr("src.services.money.exposure.load_exposure",
                        lambda *a, **k: make_cfg("us_brokers"))

    import src.config as config_mod
    real_resolve = config_mod._resolve_config_file

    def example_only(config_file):  # the committed template, never the machine's own config
        example = Path(config_file).with_suffix(f".example{Path(config_file).suffix}")
        return example if example.exists() else real_resolve(config_file)

    monkeypatch.setattr(config_mod, "_resolve_config_file", example_only)


class _DateMeta(type):
    def __instancecheck__(cls, obj):
        return isinstance(obj, _REAL_DATE)


class _DateTimeMeta(type):
    def __instancecheck__(cls, obj):
        return isinstance(obj, _REAL_DATETIME)


_REAL_DATE, _REAL_DATETIME = date, datetime


class FrozenDate(date, metaclass=_DateMeta):
    @classmethod
    def today(cls):
        return FROZEN_TODAY


class FrozenDateTime(datetime, metaclass=_DateTimeMeta):
    @classmethod
    def now(cls, tz=None):
        return FROZEN_NOW if tz is None else FROZEN_NOW.replace(tzinfo=tz)

    @classmethod
    def today(cls):
        return FROZEN_NOW


def freeze_clock(monkeypatch) -> None:
    """``date.today()``/``datetime.now()`` = 2026-11-20 in every loaded ``src`` module.

    Modules bind ``date``/``datetime`` at import, so call this after one warm-up request has
    imported the lazily loaded services.
    """
    for name, module in list(sys.modules.items()):
        if not (name == "src" or name.startswith("src.")) or module is None:
            continue
        if getattr(module, "date", None) is _REAL_DATE:
            monkeypatch.setattr(module, "date", FrozenDate)
        if getattr(module, "datetime", None) is _REAL_DATETIME:
            monkeypatch.setattr(module, "datetime", FrozenDateTime)


ENVELOPE_KEYS = ("reporting_currency", "fx_rate", "fx_as_of", "currency_meta")


def canonical(body, strip_envelope: bool = False):
    """JSON body with every list sorted (several Tier A lists follow set or GROUP BY order)."""
    if isinstance(body, dict):
        return {k: canonical(v) for k, v in body.items()
                if not (strip_envelope and k in ENVELOPE_KEYS)}
    if isinstance(body, list):
        items = [canonical(v) for v in body]
        return sorted(items, key=lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False))
    return body
