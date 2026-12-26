"""Valuation anchors: how far a security is from the owner's own lines (valuation-d1-engine.md A5, F4).

The lines are owner data. They live in ``valuation_anchors`` only and are never written into code, tests or
documents.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import Any, Dict, Mapping, Optional, Tuple

from src.database.connector import DatabaseConnector
from src.services.valuation import d1_config as cfg
from src.services.valuation import d1_store as store
from src.services.valuation.d1_errors import D1ValidationError
from src.services.valuation.d1_values import (
    as_float, check_day, check_notes, check_number, iso_day, iso_utc, shanghai_today,
)
from src.services.valuation.fetchers.book_value import normalize_ticker

_TICKER = re.compile(r"[A-Z0-9][A-Z0-9.\-]{0,14}")
_MAX_LINE = 10_000_000             # fits DECIMAL(12,4)
_MAX_DENOMINATOR = 1_000_000_000_000


@dataclass(frozen=True)
class AnchorSettings:
    invalidation_threshold: Optional[Decimal] = None
    recovery_threshold: Optional[Decimal] = None
    historical_median: Optional[Decimal] = None
    manual_denominator: Optional[Decimal] = None
    denominator_as_of: Optional[date] = None
    notes: Optional[str] = None


@dataclass(frozen=True)
class AnchorObservation:
    """What is known without the owner. ``close`` is the ticker's latest (date, close) in ``market_daily``."""

    close: Optional[Tuple[date, Decimal]] = None
    price: Optional[Decimal] = None
    price_date: Optional[date] = None
    currency: Optional[str] = None
    financial_currency: Optional[str] = None
    denominator: Optional[Decimal] = None
    denominator_as_of: Optional[date] = None
    share_class_ratio: Optional[int] = None
    sec_check: Optional[str] = None


# ── Evaluation (pure) ────────────────────────────────────────────────────────

def _latest_price(seen: AnchorObservation) -> Tuple[Optional[Decimal], Optional[date], Optional[str]]:
    """The later of the two prices; ``market_daily`` on a tie."""
    options = []
    if seen.close is not None:
        options.append((seen.close[0], 1, seen.close[1], "market_daily"))
    if seen.price is not None and seen.price_date is not None:
        options.append((seen.price_date, 0, seen.price, "yfinance"))
    if not options:
        return None, None, None
    day, _, price, source = max(options, key=lambda option: option[:2])
    return price, day, source


def _denominator(settings: AnchorSettings, seen: AnchorObservation,
                 today: date) -> Tuple[Optional[Dict[str, Any]], Optional[Decimal], Optional[str]]:
    """(published block, exact value, reason when there is none)."""
    manual = settings.manual_denominator
    auto = None if seen.sec_check == "mismatch" or not seen.denominator else seen.denominator
    later_quarter = bool(seen.denominator_as_of and settings.denominator_as_of
                         and seen.denominator_as_of > settings.denominator_as_of)
    if auto is not None and (manual is None or later_quarter):
        value, as_of = auto, seen.denominator_as_of
        source, ratio, check = "yfinance", seen.share_class_ratio or 1, seen.sec_check or "unavailable"
    elif manual is not None:
        value, as_of, source, ratio, check = manual, settings.denominator_as_of, "manual", 1, "not_applicable"
    else:
        mixed = seen.currency and seen.financial_currency and seen.currency != seen.financial_currency
        return None, None, ("denominator_mismatch" if seen.sec_check == "mismatch"
                            else "currency_mismatch" if mixed else "denominator_missing")
    stale = as_of is None or (today - as_of).days > cfg.REPORT_STALE_DAYS
    return {"value": as_float(value, 4), "as_of": iso_day(as_of), "source": source, "share_class_ratio": ratio,
            "is_stale": stale, "sec_check": check}, value, None


def _distance(line: Optional[Decimal], current: Optional[Fraction],
              denominator: Optional[Decimal]) -> Optional[Dict[str, float]]:
    if line is None or current is None or denominator is None:
        return None
    return {"distance_pct": as_float((Fraction(line) / current - 1) * 100, 2),
            "target_price": as_float(Fraction(line) * Fraction(denominator), 2)}


def _status(settings: AnchorSettings, current: Fraction) -> str:
    """First match wins, on the exact ratio."""
    if settings.invalidation_threshold is not None:
        line = Fraction(settings.invalidation_threshold)
        if current >= line:
            return "invalidated"
        if line / current - 1 <= cfg.NEAR_INVALIDATION:
            return "near_invalidation"
    if settings.recovery_threshold is not None and current <= Fraction(settings.recovery_threshold):
        return "below_recovery"
    return "neutral"


def evaluate_anchor(settings: AnchorSettings, observation: AnchorObservation, *, today: date) -> Dict[str, Any]:
    """The evaluation fields of ``ValuationAnchor``."""
    price, price_date, price_source = _latest_price(observation)
    block, denominator, no_denominator = _denominator(settings, observation, today)
    reason = no_denominator
    if price is None:
        reason = "price_missing"
    if settings.invalidation_threshold is None and settings.recovery_threshold is None:
        reason = "thresholds_not_set"
    current = Fraction(price) / Fraction(denominator) if price is not None and denominator is not None else None
    return {
        "current_value": as_float(current, 2),
        "price": as_float(price, 4),
        "price_currency": observation.currency,
        "price_date": iso_day(price_date),
        "price_source": price_source,
        "price_is_stale": price_date is not None and (today - price_date).days > cfg.PRICE_STALE_DAYS,
        "denominator": block,
        "invalidation": _distance(settings.invalidation_threshold, current, denominator),
        "recovery": _distance(settings.recovery_threshold, current, denominator),
        "status": _status(settings, current) if reason is None and current is not None else None,
        "status_reason": reason,
    }


# ── Stored anchors ───────────────────────────────────────────────────────────

def check_key(ticker: Any, metric: Any) -> Tuple[str, str]:
    if metric not in cfg.ANCHOR_METRICS:
        raise D1ValidationError("anchor_metric_unsupported")
    symbol = normalize_ticker(str(ticker or ""))
    if not _TICKER.fullmatch(symbol):
        raise D1ValidationError("anchor_ticker_invalid")
    return symbol, metric


def _published(db: DatabaseConnector, row: Mapping[str, Any], today: date) -> Dict[str, Any]:
    settings = AnchorSettings(**{name: row[name] for name in store.ANCHOR_SETTING_COLUMNS})
    seen = AnchorObservation(
        close=store.latest_close(db, row["ticker"]), price=row["auto_price"], price_date=row["auto_price_date"],
        currency=row["auto_currency"], financial_currency=row["auto_financial_currency"],
        denominator=row["auto_denominator"], denominator_as_of=row["auto_denominator_as_of"],
        share_class_ratio=row["auto_share_class_ratio"], sec_check=row["auto_sec_check"])
    published = {name: as_float(value, 4) if isinstance(value, Decimal) else value
                 for name, value in asdict(settings).items()}
    published["denominator_as_of"] = iso_day(settings.denominator_as_of)
    return {
        "ticker": row["ticker"], "metric": row["metric"], **published,
        **evaluate_anchor(settings, seen, today=today),
        "last_attempt": {"status": row["auto_status"] or "never", "error_code": row["auto_error_code"],
                         "attempted_at": iso_utc(row["auto_attempted_at"])},
    }


def get_anchors(db: DatabaseConnector, *, today: Optional[date] = None) -> Dict[str, Any]:
    """``{"anchors": [...]}``, sorted by ticker and metric."""
    on = today or shanghai_today()
    return {"anchors": [_published(db, row, on) for row in store.load_anchors(db)]}


def _check_settings(settings: Mapping[str, Any], today: date) -> Dict[str, Any]:
    def number(name: str, code: str, high: float) -> Optional[Decimal]:
        value = settings.get(name)
        if value is None:
            return None
        return round(Decimal(str(check_number(value, code, above=0, high=high))), 4)

    lines = {name: number(name, "anchor_lines_invalid", _MAX_LINE)
             for name in ("invalidation_threshold", "recovery_threshold", "historical_median")}
    top, bottom = lines["invalidation_threshold"], lines["recovery_threshold"]
    if (top is None and bottom is None) or (top is not None and bottom is not None and bottom >= top):
        raise D1ValidationError("anchor_lines_invalid")
    if any(value is not None and value <= 0 for value in lines.values()):      # below 0.0001
        raise D1ValidationError("anchor_lines_invalid")
    manual, as_of = settings.get("manual_denominator"), settings.get("denominator_as_of")
    if (manual is None) != (as_of is None):
        raise D1ValidationError("anchor_denominator_incomplete")
    if manual is not None:
        manual = number("manual_denominator", "anchor_denominator_incomplete", _MAX_DENOMINATOR)
        as_of = check_day(as_of, "anchor_denominator_incomplete")
        if manual <= 0 or as_of > today:
            raise D1ValidationError("anchor_denominator_incomplete")
    return {**lines, "manual_denominator": manual, "denominator_as_of": as_of,
            "notes": check_notes(settings.get("notes"))}


def validate_anchor_payload(
    ticker: Any,
    metric: Any,
    settings: Mapping[str, Any],
    *,
    today: Optional[date] = None,
) -> Tuple[str, str, Dict[str, Any]]:
    """Validate and normalize anchor key and all six settings without writing."""
    symbol, name = check_key(ticker, metric)
    on = today or shanghai_today()
    return symbol, name, _check_settings(settings, on)


def upsert_anchor(db: DatabaseConnector, ticker: str, metric: str, settings: Mapping[str, Any], *,
                  today: Optional[date] = None) -> Dict[str, Any]:
    """Replace all six settings (a missing one becomes null) and return the evaluated anchor. No fetch."""
    on = today or shanghai_today()
    symbol, name, clean = validate_anchor_payload(ticker, metric, settings, today=on)
    store.write_anchor_settings(db, symbol, name, clean, store.utc_now())
    return _published(db, store.load_anchors(db, symbol, name)[0], on)


def delete_anchor(db: DatabaseConnector, ticker: str, metric: str) -> bool:
    symbol, name = check_key(ticker, metric)
    return store.delete_anchor(db, symbol, name)
