"""Today's Gold or RSU holdings rows from the ledger (light-web-ledger.md §3.3 item 3).

One rule for a web write, a revert and a sync that finds a difference. Every asset of the source gets its row on
the same day: the pipeline's sweep hides any row older than the source's newest one, so a sale of one stock must
not leave the others behind.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Collection, Dict, List, Optional

from src.services.light_ledger.authority import GOLD, SOURCES
from src.services.light_ledger.ledger import LedgerRow, held, ledger, unit_cost
from src.services.money import fx

MARKET, OWN_PRICE = "market_daily", "web_ledger"
_TYPES = {GOLD: "Alternative"}
_KEPT = ("asset_name", "asset_type", "unit", "account", "cost_price_unit")


@dataclass(frozen=True)
class Price:
    unit: Optional[float]
    source: Optional[str]
    day: Optional[date]


def stored_rates(db, today: date) -> fx.RunRates:
    """USDCNY as stored. A request must not wait for a rate provider while it holds the write lock."""
    from src.services.money.run_rates import fallback_run_rates

    rate = fx.latest(db, "USDCNY", today)
    if rate is None:
        return fallback_run_rates()
    basis = "today" if rate.date == today else "stale"
    return fx.RunRates({"USDCNY": fx.RunRate("USDCNY", rate.rate, rate.date, rate.source, basis)})


def latest_price(db, asset_id: str, rows: List[LedgerRow], today: date) -> Price:
    """The newest market close, else what the owner last paid or received per unit."""
    from src.validation.reader_validator import extract_symbol

    market = db.execute("SELECT close, date FROM market_daily WHERE code = ? AND close > 0 "
                        "ORDER BY date DESC LIMIT 1", [extract_symbol(asset_id)]).fetchone()
    if market:
        return Price(float(market[0]), MARKET, min(market[1], today))
    traded = [r for r in rows if r.price and r.price > 0]
    return Price(traded[-1].price, OWN_PRICE, traded[-1].day) if traded else Price(None, None, None)


def _newest_rows(db, source: str) -> Dict[str, dict]:
    columns = ", ".join(_KEPT)
    return {r[0]: dict(zip(_KEPT, r[1:])) for r in db.execute(
        f"SELECT asset_id, {columns} FROM holdings WHERE source_system = ? "
        "QUALIFY ROW_NUMBER() OVER (PARTITION BY asset_id ORDER BY snapshot_date DESC, id DESC) = 1",
        [source]).fetchall()}


def _name(db, source: str, asset_id: str) -> str:
    row = db.execute("SELECT display_name FROM asset_registry WHERE canonical_id = ?", [asset_id]).fetchone()
    if row and row[0]:
        return row[0]
    return "Paper Gold" if source == GOLD else asset_id


def derive_holdings(db, source: str, today: date, *, changed: Collection[str] = (),
                    rates: Optional[fx.RunRates] = None) -> List[str]:
    """Write today's row of every asset of ``source``; the caller owns the transaction. Returns the asset ids.

    An asset that has holdings but no ledger row at all keeps its newest figures, unless it is in ``changed``
    (its last entry has just been removed). Shadow flags follow in ``settle_shadows``, after any restatement.
    """
    from src.sync.phases._common import _default_account

    spec, books, prior = SOURCES[source], ledger(db, source), _newest_rows(db, source)
    rates = rates or stored_rates(db, today)
    assets = sorted(set(books) | set(prior) | set(changed))
    for asset_id in assets:
        rows, kept = books.get(asset_id, []), prior.get(asset_id, {})
        if not rows and asset_id not in changed:
            _carry_forward(db, source, asset_id, today)
            continue
        units = held(rows)
        price = latest_price(db, asset_id, rows, today) if units else Price(None, None, None)
        native = round(units * price.unit, 2) if units and price.unit is not None else (0.0 if not units else None)
        value, rate, rate_day = fx.convert_row(native, spec.currency, rates)
        if not units:
            value, rate, rate_day = 0.0, (1.0 if spec.currency == "CNY" else None), None
        cost = unit_cost(source, asset_id, rows) if units else None
        if units and cost is None:
            cost = kept.get("cost_price_unit")         # an old ledger that cannot be replayed keeps its cost
        _upsert(db, [today, asset_id, kept.get("asset_name") or _name(db, source, asset_id),
                     kept.get("asset_type") or _TYPES.get(source, "Equity Compensation"), units,
                     kept.get("unit") or spec.unit, cost, price.unit, value, spec.currency,
                     kept.get("account") or _default_account(source), source, source, price.source, price.day,
                     native, rate, rate_day])
    return assets


def _upsert(db, values: list) -> None:
    db.execute(
        """INSERT INTO holdings (snapshot_date, asset_id, asset_name, asset_type, quantity, unit, cost_price_unit,
               market_price_unit, market_value, currency, account, source_system, authority_source, price_source,
               price_updated_at, market_value_native, fx_rate, fx_date, is_shadow)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, FALSE)
           ON CONFLICT (snapshot_date, asset_id, source_system) DO UPDATE SET
               quantity = EXCLUDED.quantity, cost_price_unit = EXCLUDED.cost_price_unit,
               market_price_unit = EXCLUDED.market_price_unit, market_value = EXCLUDED.market_value,
               currency = EXCLUDED.currency, price_source = EXCLUDED.price_source,
               price_updated_at = EXCLUDED.price_updated_at, market_value_native = EXCLUDED.market_value_native,
               fx_rate = EXCLUDED.fx_rate, fx_date = EXCLUDED.fx_date, is_shadow = FALSE,
               updated_at = now()""", values)


def _carry_forward(db, source: str, asset_id: str, today: date) -> None:
    db.execute(
        """INSERT INTO holdings (snapshot_date, asset_id, asset_name, asset_type, quantity, unit, cost_price_unit,
               market_price_unit, market_value, currency, account, source_system, authority_source, price_source,
               price_updated_at, market_value_native, fx_rate, fx_date, is_shadow)
           SELECT ?, asset_id, asset_name, asset_type, quantity, unit, cost_price_unit, market_price_unit,
                  market_value, currency, account, source_system, authority_source, price_source, price_updated_at,
                  market_value_native, fx_rate, fx_date, FALSE
           FROM holdings WHERE source_system = ? AND asset_id = ? AND is_shadow = FALSE AND snapshot_date <= ?
           ORDER BY snapshot_date DESC LIMIT 1
           ON CONFLICT (snapshot_date, asset_id, source_system) DO NOTHING""", [today, source, asset_id, today])


def settle_shadows(db, source: str, today: date, assets: List[str]) -> None:
    """Only today's row counts for an asset still held. For one sold out, its newest row with units is shown again:
    integrity check 6 looks at the source's newest row with units, and an earlier write of today may have hidden
    it already."""
    for asset_id in assets:
        row = db.execute("SELECT COALESCE(quantity, 0) FROM holdings WHERE source_system = ? AND asset_id = ? "
                         "AND snapshot_date = ?", [source, asset_id, today]).fetchone()
        if row is None:
            continue
        if row[0] != 0:
            db.execute("UPDATE holdings SET is_shadow = TRUE WHERE source_system = ? AND asset_id = ? "
                       "AND snapshot_date < ? AND is_shadow = FALSE", [source, asset_id, today])
            continue
        db.execute(
            """UPDATE holdings SET is_shadow = FALSE
               WHERE source_system = ? AND asset_id = ? AND is_shadow = TRUE AND snapshot_date = (
                   SELECT MAX(snapshot_date) FROM holdings WHERE source_system = ? AND asset_id = ?
                     AND snapshot_date < ? AND COALESCE(quantity, 0) <> 0)""",
            [source, asset_id, source, asset_id, today])


def price_reopened_rows(db, source: str, asset_id: str, first: date) -> None:
    """A day restated from zero back to some units has no price of its own, and a USD one no rate either. It takes
    the newest close (else trade price) and the stored rate up to that day; without them its value is unknown."""
    from src.validation.reader_validator import extract_symbol

    currency = SOURCES[source].currency
    for snap, units in db.execute(
            "SELECT snapshot_date, quantity FROM holdings WHERE source_system = ? AND asset_id = ? "
            "AND snapshot_date >= ? AND quantity <> 0 "
            "AND (COALESCE(market_price_unit, 0) = 0 OR fx_rate IS NULL)", [source, asset_id, first]).fetchall():
        found = db.execute(
            """SELECT price, day, origin FROM (
                   SELECT close AS price, date AS day, ? AS origin, 0 AS rank FROM market_daily
                   WHERE code = ? AND date <= ? AND close > 0
                   UNION ALL
                   SELECT price_unit, transaction_date, ?, 1 FROM transactions
                   WHERE source_system = ? AND asset_id = ? AND transaction_date <= ? AND price_unit > 0)
               ORDER BY rank, day DESC LIMIT 1""",
            [MARKET, extract_symbol(asset_id), snap, OWN_PRICE, source, asset_id, snap]).fetchone()
        price, day, origin = (float(found[0]), found[1], found[2]) if found else (None, None, None)
        native = None if price is None else round(float(units) * price, 2)
        value, rate, rate_day = fx.convert_row(native, currency, stored_rates(db, snap))
        db.execute("UPDATE holdings SET market_price_unit = ?, price_source = ?, price_updated_at = ?, "
                   "market_value_native = ?, market_value = ?, fx_rate = ?, fx_date = ?, "
                   "updated_at = CURRENT_TIMESTAMP WHERE source_system = ? AND asset_id = ? AND snapshot_date = ?",
                   [price, origin, day, native, value, rate, rate_day, source, asset_id, snap])
