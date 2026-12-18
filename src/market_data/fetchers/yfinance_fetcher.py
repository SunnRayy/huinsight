from datetime import date, datetime, timedelta, timezone
import logging
from typing import Optional

def _yfinance():
    """Import yfinance on first use: it was ~0.1 s of every cold start at module import."""
    patched = globals().get("yfinance")  # set by tests via mock.patch
    if patched is not None:
        return patched
    try:
        import yfinance
    except ImportError as e:
        raise ImportError(
            "yfinance is required for YfinanceFetcher. "
            "Install it with: pip install yfinance"
        ) from e
    return yfinance


def __getattr__(name):
    # Keeps `src.market_data.fetchers.yfinance_fetcher.yfinance` resolvable (tests patch through it)
    # without importing the library when this module loads.
    if name == "yfinance":
        return _yfinance()
    raise AttributeError(name)

import pandas as pd

from src.market_data.fetchers.base import BaseFetcher, NoDataError, ProviderError, UnsupportedCodeError
from src.market_data.fetchers.types import DayClose, OHLCVBar, RealtimeQuote

logger = logging.getLogger(__name__)

# Strip these prefixes to get the raw ticker symbol
_PREFIX_MAP = {
    "US_STK_": "",
    "US_ETF_": "",
    "RSU_": "",
}


def fetch_live_fx_quotes() -> dict:
    """Live same-day USD/CNY and HKD/CNY quotes that were actually fetched.

    Returns ``{"USD": (6.6704, "yfinance"), "HKD": (0.8571, "google")}``; a
    currency neither source answered is absent. Never includes configured
    defaults (docs/api-specs/fx-rate.md A2).
    Unit: CNY per 1 unit of the foreign currency (Yahoo ``USDCNY=X`` /
    ``HKDCNY=X`` quote convention; Google Finance ``get_exchange_rate(X, "CNY")``).

    Resolution chain:
      1. yfinance fast_info (USDCNY=X, HKDCNY=X) — fast, no historical API call.
      2. Google Finance connector (via yfinance history) — for any currency yfinance
         did NOT return a valid (>0) price for.
    """
    yfinance = _yfinance()
    pairs = (("USDCNY=X", "USD"), ("HKDCNY=X", "HKD"))
    quotes: dict = {}

    # Step 1: yfinance fast_info
    try:
        for pair, key in pairs:
            ticker = yfinance.Ticker(pair)
            fast_info = getattr(ticker, "fast_info", {}) or {}
            price = fast_info.get("lastPrice") or fast_info.get("last_price")
            if price is not None and float(price) > 0:
                quotes[key] = (round(float(price), 4), "yfinance")
                logger.info("FX %s/CNY = %.4f (source: yfinance fast_info)", key, quotes[key][0])
    except Exception as e:
        logger.warning("yfinance fast_info FX fetch failed: %s", e)

    # Step 2: Google Finance fallback for any currency missing from yfinance
    missing = [key for (_, key) in pairs if key not in quotes]
    if missing:
        try:
            from src.data_manager.connectors.google_finance_connector import (
                get_google_finance_connector,
            )
            connector = get_google_finance_connector()
            for key in missing:
                gf_rate = connector.get_exchange_rate(key, "CNY")
                if gf_rate and float(gf_rate) > 0:
                    quotes[key] = (round(float(gf_rate), 4), "google")
                    logger.info(
                        "FX %s/CNY = %.4f (source: Google Finance fallback)", key, quotes[key][0]
                    )
        except Exception as e:
            logger.warning("Google Finance FX fallback failed: %s", e)
    return quotes


def _normalize_code(code: str) -> str:
    """Strip known Huinsight prefixes to obtain a Yahoo Finance ticker.

    Raises:
        UnsupportedCodeError: if the code cannot be mapped to a ticker
    """
    for prefix in _PREFIX_MAP:
        if code.startswith(prefix):
            return code[len(prefix):]

    # Bare uppercase alpha ticker (e.g., "AMZN", "NVDA") — use as-is
    if code.isalpha() and code.isupper() and len(code) <= 5:
        return code

    raise UnsupportedCodeError(
        f"YfinanceFetcher cannot map code {code!r} to a ticker symbol"
    )


def _coerce_market_date(raw_value) -> Optional[date]:
    """Convert provider metadata timestamps to a trading date.

    Returns None for weekend dates (post/pre-market UTC rollover from Friday evening)
    so the caller falls back to the last OHLCV bar date instead.
    """
    if raw_value in (None, ""):
        return None
    try:
        if isinstance(raw_value, str):
            raw_value = float(raw_value)
        if isinstance(raw_value, (int, float)):
            result = datetime.fromtimestamp(float(raw_value), tz=timezone.utc).date()
            # Reject weekend dates — post/pre-market UTC can roll Friday 8pm ET into Saturday
            if result.weekday() >= 5:
                return None
            return result
    except Exception:
        return None
    return None


def fetch_us_closes(tickers, start: date, today: Optional[date] = None) -> dict:
    """Daily closes as traded: ``ticker -> [DayClose]`` from ``start`` (BACKLOG B49; docs/architecture/data-sources.md).

    ``auto_adjust=False``: Yahoo's adjusted close lowers every past close by each later dividend, so it is
    not what the fund traded at. Yahoo also rewrites past prices for later splits even when unadjusted, so
    each bar is multiplied by the ratios of the splits after its day (1-for-3 reverse split = 1/3). The
    download runs through tomorrow: ``end`` is exclusive and also cuts split events, and a split effective
    today has already changed the past closes. The caller drops the bar of the current day.
    ``low`` carries the dividend adjustment, so ``[low, high]`` holds any close stored before B49.
    A ticker without data is absent from the result. One call for all tickers.
    """
    tickers = sorted(set(tickers))
    if not tickers:
        return {}
    end = (today or datetime.now(timezone.utc).date()) + timedelta(days=2)
    try:
        df = _yfinance().download(tickers, start=start, end=end, auto_adjust=False, actions=True,
                                  group_by="ticker", progress=False)
    except Exception as e:
        raise ProviderError(f"yfinance.download failed for {len(tickers)} tickers: {e}") from e
    if df is None or df.empty:
        raise NoDataError("yfinance returned no data")
    out = {}
    for ticker in tickers:
        if isinstance(df.columns, pd.MultiIndex):
            if ticker not in df.columns.get_level_values(0):
                continue
            one = df[ticker]
        else:
            one = df  # a single ticker without the ticker level
        if "Close" not in one.columns:
            continue
        bars, later = [], 1.0
        for ts, row in one.iloc[::-1].iterrows():  # newest first: ``later`` = splits after this day
            close = row["Close"]
            if pd.notna(close) and float(close) > 0:
                close, high, low, adj = float(close), row.get("High"), row.get("Low"), row.get("Adj Close")
                ratio = min(float(adj) / close, 1.0) if pd.notna(adj) else 1.0
                bars.append(DayClose(
                    date=ts.date(), close=close * later,
                    low=float(low) * ratio * later if pd.notna(low) else None,
                    high=float(high) * later if pd.notna(high) else None))
            split = row.get("Stock Splits")
            if pd.notna(split) and float(split) > 0:
                later *= float(split)
        if bars:
            out[ticker] = bars[::-1]
    return out


class YfinanceFetcher(BaseFetcher):
    """Fetches US equity / ETF / RSU data via the yfinance library."""

    name = "yfinance"

    def fetch_ohlcv(self, code: str, days: int) -> list:
        """Fetch historical OHLCV bars from Yahoo Finance.

        Returns:
            list[OHLCVBar]

        Raises:
            UnsupportedCodeError: code cannot be mapped to a ticker
            NoDataError: ticker exists but returned no data
            ProviderError: network / API error
        """
        yfinance = _yfinance()
        ticker = _normalize_code(code)  # may raise UnsupportedCodeError

        today = datetime.now().date()
        start_date = today - timedelta(days=int(days * 1.5))

        try:
            df = yfinance.download(
                ticker,
                start=start_date,
                end=today,
                auto_adjust=True,
                progress=False,
            )
        except Exception as e:
            raise ProviderError(
                f"yfinance.download failed for {ticker}: {e}"
            ) from e

        if df is None or df.empty:
            raise NoDataError(f"yfinance returned no data for ticker {ticker!r}")

        # Flatten MultiIndex columns produced by yfinance >= 0.2 when downloading a single ticker
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)

        # Normalise column names
        col_map = {
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
        df = df.rename(columns=col_map)

        # Ensure we have a 'close' column
        if "close" not in df.columns:
            raise NoDataError(
                f"yfinance result for {ticker!r} is missing a 'Close' column"
            )

        # Convert timezone-aware index to plain date objects
        if hasattr(df.index, "tz") and df.index.tz is not None:
            df.index = df.index.tz_convert(None)
        df.index = pd.to_datetime(df.index)
        df["_date"] = df.index.map(lambda ts: ts.date())

        # Keep only the most recent `days` bars
        df = df.tail(days).reset_index(drop=True)

        bars: list[OHLCVBar] = []
        for i, row in df.iterrows():
            prev_close = df.at[i - 1, "close"] if i > 0 else None
            pct_chg: Optional[float] = None
            if prev_close is not None and prev_close != 0:
                pct_chg = (row["close"] - prev_close) / prev_close * 100

            bars.append(
                OHLCVBar(
                    code=code,
                    date=row["_date"],
                    open=float(row["open"]) if "open" in df.columns and pd.notna(row.get("open")) else None,
                    high=float(row["high"]) if "high" in df.columns and pd.notna(row.get("high")) else None,
                    low=float(row["low"]) if "low" in df.columns and pd.notna(row.get("low")) else None,
                    close=float(row["close"]),
                    volume=float(row["volume"]) if "volume" in df.columns and pd.notna(row.get("volume")) else None,
                    pct_chg=pct_chg,
                    source="yfinance",
                )
            )

        return bars

    def fetch_realtime(self, code: str) -> RealtimeQuote:
        """Fetch realtime quote via yfinance fast_info.

        Returns:
            RealtimeQuote

        Raises:
            UnsupportedCodeError: code cannot be mapped
            NoDataError: price unavailable
            ProviderError: network / API error
        """
        yfinance = _yfinance()
        ticker = _normalize_code(code)  # may raise UnsupportedCodeError

        try:
            ticker_obj = yfinance.Ticker(ticker)
            fast_info = ticker_obj.fast_info
            price = fast_info.get("lastPrice") or fast_info.get("last_price")
        except Exception as e:
            raise ProviderError(
                f"yfinance.Ticker({ticker!r}).fast_info failed: {e}"
            ) from e

        if price is None or (isinstance(price, float) and price != price):  # NaN check
            raise NoDataError(f"yfinance has no realtime price for {ticker!r}")

        # Attempt to get change_pct and volume — these may not always be present
        try:
            change_pct = fast_info.get("regularMarketChangePercent") or fast_info.get("regular_market_change_percent")
            volume = fast_info.get("regularMarketVolume") or fast_info.get("regular_market_volume")
        except Exception:
            change_pct = None
            volume = None

        try:
            info = ticker_obj.info or {}
        except Exception:
            info = {}

        as_of_date = None
        for metadata in (fast_info, info if isinstance(info, dict) else None):
            if metadata is None:
                continue
            for key in ("regularMarketTime", "postMarketTime", "preMarketTime"):
                as_of_date = _coerce_market_date(metadata.get(key))
                if as_of_date is not None:
                    break
            if as_of_date is not None:
                break
        if as_of_date is None:
            # Metadata missing — avoid a second network call just to stamp the quote.
            logger.debug(f"No market date in metadata for {ticker!r}; falling back to local date")
            as_of_date = datetime.now().date()

        return RealtimeQuote(
            code=code,
            price=float(price),
            change_pct=float(change_pct) if change_pct is not None else None,
            volume=float(volume) if volume is not None else None,
            timestamp=datetime.now(),
            source="yfinance",
            as_of_date=as_of_date,
        )
