"""Book value per share, and the vendor's P/B (valuation-d1-engine.md F4).

The only module that reads the vendor's ``bookValue`` and ``priceToBook`` (AGENTS.md Rule 24; guarded by
tests/services/valuation/test_book_value.py). For BRK-B the vendor gives the book value of one class **A**
share and divides the class **B** price by it, 1,500 times too small.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Dict, Mapping, Optional, Tuple
from zoneinfo import ZoneInfo

from src.services.valuation import d1_config as cfg
from src.services.valuation.d1_errors import D1FetchError
from src.services.valuation.fetchers.d1_http import RunBudget, d1_get, json_body

logger = logging.getLogger(__name__)

PB_BOUNDS: Tuple[float, float] = (0.1, 50.0)
SHARE_CLASS_RATIO: Dict[str, int] = {"BRK-B": 1500}   # 1 class A share = 1,500 class B shares
_ALIASES = {"BRK.B": "BRK-B"}
_SEC_CIK = {"BRK-B": "0001067983"}
_SEC_URL = "https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/us-gaap/StockholdersEquity.json"


@dataclass(frozen=True)
class BookValue:
    value: float                   # per share of the quoted class, in the report's currency
    as_of: Optional[date]          # report date
    share_class_ratio: int         # 1500 when an A-share figure was converted, else 1


@dataclass(frozen=True)
class AnchorQuote:
    price: float                   # native listing currency
    price_date: date
    currency: Optional[str]
    financial_currency: Optional[str]
    book: Optional[BookValue]
    sec_check: str                 # "verified" | "mismatch" | "unavailable" | "not_applicable"


def normalize_ticker(ticker: str) -> str:
    """``BRK/B`` and ``BRK.B`` → ``BRK-B``. Other dots stay: they are exchange suffixes (``.L``)."""
    text = ticker.strip().upper().replace("/", "-")
    return _ALIASES.get(text, text)


def _number(raw: Any) -> Optional[float]:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _price(info: Mapping[str, Any]) -> Optional[float]:
    return _number(info.get("currentPrice")) or _number(info.get("regularMarketPrice"))


def _raw_pb(info: Mapping[str, Any]) -> Optional[float]:
    vendor = _number(info.get("priceToBook"))
    if vendor is not None:
        return vendor
    price, book = _price(info), _number(info.get("bookValue"))
    return price / book if price and book else None


def _epoch_day(raw: Any, zone: Any = timezone.utc) -> Optional[date]:
    seconds = _number(raw)
    return None if seconds is None else datetime.fromtimestamp(seconds, zone).date()


def per_share_book_value(ticker: str, info: Mapping[str, Any]) -> Optional[BookValue]:
    """Book value of the quoted share class, or None when the figure cannot be trusted.

    For a ticker in ``SHARE_CLASS_RATIO`` exactly one of the raw and the converted P/B must lie within the
    bounds, and that one is used, so a vendor that corrects its figure needs no code change.
    """
    symbol = normalize_ticker(ticker)
    book, raw_pb = _number(info.get("bookValue")), _raw_pb(info)
    if book is None or book <= 0 or raw_pb is None:
        return None
    ratios = (1, SHARE_CLASS_RATIO[symbol]) if symbol in SHARE_CLASS_RATIO else (1,)
    fitting = [ratio for ratio in ratios if PB_BOUNDS[0] <= raw_pb * ratio <= PB_BOUNDS[1]]
    if len(fitting) != 1:
        logger.warning("Book value of %s not used: P/B %s fits %s of the unit readings", symbol, raw_pb, len(fitting))
        return None
    return BookValue(book / fitting[0], _epoch_day(info.get("mostRecentQuarter")), fitting[0])


def vendor_pb_ratio(ticker: str, info: Mapping[str, Any]) -> Optional[float]:
    """The vendor's P/B as it is, except for a ticker in ``SHARE_CLASS_RATIO``. The caller checks bounds."""
    if normalize_ticker(ticker) not in SHARE_CLASS_RATIO:
        return _number(info.get("priceToBook"))
    book, raw_pb = per_share_book_value(ticker, info), _raw_pb(info)
    return None if book is None or raw_pb is None else raw_pb * book.share_class_ratio


def sec_check(ticker: str, book: Optional[BookValue], shares: Any, budget: RunBudget) -> str:
    """Compare with the filed equity of the same quarter end, divided by the class-B-equivalent shares.

    The share count is current and the equity is from quarter end; the 2 % tolerance covers that. Unit: the
    concept is in USD.
    """
    cik = _SEC_CIK.get(normalize_ticker(ticker))
    if cik is None:
        return "not_applicable"
    count = _number(shares)
    if book is None or book.as_of is None or not count:
        return "unavailable"
    try:
        # see docs/architecture/data-sources.md Change Log
        response = d1_get(_SEC_URL.format(cik=cik), source="sec", budget=budget,
                          headers={"User-Agent": cfg.sec_user_agent()})
        entries = json_body(response, "sec")["units"]["USD"]
        same_quarter = [e for e in entries if e["end"] == book.as_of.isoformat() and e["form"] in ("10-Q", "10-K")]
        if not same_quarter:
            return "unavailable"
        filed = float(max(same_quarter, key=lambda e: e["filed"])["val"]) / count
    except (D1FetchError, KeyError, TypeError, ValueError) as exc:
        logger.warning("SEC check of %s unavailable: %s", ticker, type(exc).__name__)
        return "unavailable"
    if filed <= 0:
        return "unavailable"
    return "verified" if abs(book.value / filed - 1) <= float(cfg.SEC_TOLERANCE) else "mismatch"


def fetch_anchor_quote(ticker: str, budget: RunBudget) -> AnchorQuote:
    """Price with its date, currencies and book value. The caller judges how old they are."""
    budget.read_timeout(cfg.MIN_REQUEST_SECONDS)   # yfinance keeps its own client: only the start is checked
    try:
        import yfinance as yf
        # see docs/architecture/data-sources.md Change Log
        info = yf.Ticker(ticker).info or {}
    except Exception as exc:
        name = type(exc).__name__
        logger.warning("yfinance failed for %s: %s", ticker, exc)
        code = "rate_limited" if "RateLimit" in name else "timeout" if "Timeout" in name else "network_error"
        raise D1FetchError(code, name) from exc
    price = _price(info)
    try:
        zone: Any = ZoneInfo(info["exchangeTimezoneName"])
    except Exception:  # missing or unknown name: the UTC day of a market's close is its own day nearly everywhere
        zone = timezone.utc
    price_date = _epoch_day(info.get("regularMarketTime"), zone)
    if price is None or price <= 0 or price_date is None:
        raise D1FetchError("bad_payload", f"no dated price for {ticker}")
    currency, financial = info.get("currency"), info.get("financialCurrency")
    book = None
    if not (currency and financial and currency != financial):   # never divide across currencies
        book = per_share_book_value(ticker, info)
    return AnchorQuote(price, price_date, currency, financial, book,
                       sec_check(ticker, book, info.get("impliedSharesOutstanding"), budget))
