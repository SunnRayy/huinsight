
"""Configured fallback FX rates (the only home of a rate literal, docs/api-specs/fx-rate.md A4).

The live-rate chain that lived here (``CurrencyConverterService``) and ``fetch_fx_rates`` were deleted in
Program DCY WS-7: a rate comes from ``src.services.money.fx`` (stored ``fx_daily`` and the run's stored rate);
this module only answers "what is the configured last resort for a pair".
"""

import logging

logger = logging.getLogger(__name__)


def get_default_usd_cny_rate() -> float:
    """Single source of truth for the USD→CNY fallback rate (Program OSR
    WS-2 step 3). Previously six independent hardcoded ``7.0`` literals
    scattered across src/sources/hooks/{rsu,schwab,ibkr}.py and
    yfinance_fetcher.py's own local fallback dict — this is the one place
    a self-hoster changes to alter the default.

    Reads config/settings.yaml's ``currency.fallback_rates.USD_CNY`` — the
    key ``get_default_rate`` reads. Falls back to the historical constant 7.0 if
    config loading fails for any reason (missing file, bad YAML, no
    'currency' section), so a broken or absent config can never break FX
    conversion — this function must always return a usable float.
    """
    return get_default_rate("USDCNY")


# Program DCY (docs/api-specs/fx-rate.md A4): the config block
# currency.fallback_rates and these last-resort constants are the only place a
# rate literal may remain. Only fx.resolve_run_rates and the compatibility
# wrappers use them; every other caller treats a missing rate as unknown.
_FALLBACK_CONFIG_KEY = {"USDCNY": "USD_CNY", "HKDCNY": "HKD_CNY"}
_LAST_RESORT_RATE = {"USDCNY": 7.0, "HKDCNY": 0.9}  # CNY per 1 unit of the base currency


def get_default_rate(pair: str) -> float:
    """Configured fallback rate (CNY per 1 unit) for ``pair`` (USDCNY or HKDCNY).

    Reads ``currency.fallback_rates.{USD_CNY,HKD_CNY}`` from config/settings.yaml;
    if config cannot be read or lacks the key, returns the last-resort constant.
    Raises ValueError for any other pair.
    """
    if pair not in _FALLBACK_CONFIG_KEY:
        raise ValueError(f"no fallback rate for pair {pair!r}")
    try:
        from src.config import load_config
        config = load_config()
        raw = (config or {}).get("currency", {}).get("fallback_rates", {}).get(
            _FALLBACK_CONFIG_KEY[pair])
        if raw is not None:
            return float(raw)
    except Exception as e:
        logger.warning(
            "get_default_rate(%s): config unavailable, using last-resort "
            "fallback %s: %s", pair, _LAST_RESORT_RATE[pair], e,
        )
    return _LAST_RESORT_RATE[pair]
