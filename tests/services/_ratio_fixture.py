"""The invented portfolio of the ratio management tests (docs/api-specs/ratio-management.md A2, Section C).

CNY 1,350,000 in all: 1,100,000 investable and a home of 250,000. The one USD row was valued at 7.10 and today's
stored rate is 7.00, so its native value and its CNY value ÷ 7.00 differ.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Optional

from src.services import ratio_management as service
from src.services.money.reporting import CurrencyChoice, ReportingContext, build_context
from src.services.valuation import bucket_suppression
from src.services.verification_config import BucketMapEntry, VerificationConfig
from tests.api import _money_fixture as fx

TODAY, OLDER = date(2026, 12, 22), date(2026, 12, 18)
RATE = 7.00

METAL = {"group_key": "metal_basket", "name": "Metal Basket", "name_cn": "贵金属篮子", "target_pct": 7,
         "buy_below_pct": 6, "sell_above_pct": 8, "exception_low_pct": 4, "exception_high_pct": 11,
         "rounding_step": 100, "match_classes": ["Gold"], "funding_source_note": "Cash reserve account"}
ALT = {"group_key": "alt_sleeve", "name": "Alt Sleeve", "name_cn": "另类组合", "target_pct": 3, "buy_below_pct": 2,
       "sell_above_pct": 4, "exception_low_pct": 1, "exception_high_pct": 6.5, "rounding_step": 100,
       "match_asset_ids": ["DEMO_ALT_A", "DEMO_ALT_B"], "funding_source_note": "Unallocated short-term bond ETF"}
FIXED = {"mode": "fixed_amount", "fixed_amount": 100000, "fixed_currency": "CNY", "notes": "Reserve buffer"}


def add(db, asset_id: str, asset_class: Optional[str], cny, *, usd: Optional[float] = None, day: date = TODAY,
        registered: bool = True, name: Optional[str] = None, source: str = "Manual") -> None:
    """A current holding. ``usd`` makes it a USD row, ``registered=False`` leaves it out of the registry."""
    if registered:
        db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, ?)",
                   [asset_id, name or asset_id, asset_class])
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, quantity, market_value, currency, source_system, "
        "is_shadow, market_value_native) VALUES (?, ?, ?, 1, ?, ?, ?, FALSE, ?)",
        [day, asset_id, asset_id, cny, "CNY" if usd is None else "USD", source, cny if usd is None else usd])


def seed_rate(db) -> None:
    db.execute("INSERT INTO fx_daily VALUES (?, 'USDCNY', ?, 'FRED:DEXCHUS')", [TODAY, RATE])


def seed(db, *, with_rates: bool = True) -> None:
    if with_rates:
        seed_rate(db)
    add(db, "DEMO_METAL_01", "Gold", 68500, name="Sample Metal Trust")
    add(db, "DEMO_ALT_A", "Crypto", 9500, name="Sample Alt Fund A")
    add(db, "DEMO_ALT_B", "Crypto", 6950, name="Sample Alt Fund B")
    add(db, "DEMO_US_FUND", "US Equity", 710000, usd=100000)
    add(db, "DEMO_BOND", "CN Bonds", 305050, day=OLDER)
    add(db, "Property_DEMO", "Property", 250000, day=date(2026, 6, 30))


def seed_nothing(db, *, with_rates: bool = True) -> None:
    if with_rates:
        seed_rate(db)


def build_db(work: Path, *, with_rates: bool = True, seed=seed) -> Path:
    return fx.build_db(work, with_rates=with_rates, seed=seed)


def pin_ratio_bucket(monkeypatch, tickers) -> None:
    """Exactly these tickers are managed by a ratio in the valuation list, whatever config/verification*.yaml says."""
    entries = tuple(BucketMapEntry(ticker, ("buy", "sell")) for ticker in tickers)
    pinned = VerificationConfig(bucket_map={"ratio": entries})
    monkeypatch.setattr(bucket_suppression, "load_verification_config", lambda *_args, **_kwargs: pinned)


def configure(db, denominator=None, groups=()) -> None:
    if denominator is not None:
        service.update_denominator_settings(db, denominator)
    for group in groups:
        service.create_ratio_group(db, group)


def context(db, currency: str) -> ReportingContext:
    return build_context(db, CurrencyChoice(currency, "query"), usd_ready=True, today=TODAY)


def status(db, currency: str = "CNY") -> dict:
    return service.get_ratio_management_status(db, ctx=context(db, currency))
