"""Small value and SQL formatting helpers shared by the context blocks."""

from __future__ import annotations

import json
from typing import Any

from src.services.ai_advisor._context_builder import facade
from src.services.ai_advisor._context_builder.labels import _DEFAULT_CONTEXT_LANGUAGE


def _insight_date(value: Any) -> str:
    """The insight's last-update day, YYYY-MM-DD (a raw DB timestamp reads as
    noise in the context: "2026-10-25 11:00:42.155538")."""
    if value is None:
        return "—"
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    return text[:10] if len(text) >= 10 and text[4] == "-" and text[7] == "-" else text


def _escape_like(s: str) -> str:
    """Escape backslash, percent, and underscore for use in SQL LIKE/ILIKE patterns."""
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _coerce_directives(key_directives) -> list[str]:
    """Best-effort parse of a strategy_memos.key_directives value into a list.

    The column is JSON; DuckDB may hand it back as a Python list or a JSON string.
    Returns [] for None / empty / unparseable input.
    """
    if not key_directives:
        return []
    if isinstance(key_directives, list):
        return [str(d) for d in key_directives if str(d).strip()]
    try:
        parsed = json.loads(key_directives)
    except (TypeError, ValueError):
        return []
    if isinstance(parsed, list):
        return [str(d) for d in parsed if str(d).strip()]
    return []


def _format_analysis_age(created_at, language: str = _DEFAULT_CONTEXT_LANGUAGE) -> str:
    """Return a short age string for recent technical analyses."""
    f = facade()
    if isinstance(created_at, str):
        created_at = f.datetime.fromisoformat(created_at)
    if getattr(created_at, "tzinfo", None) is not None:
        created_at = created_at.replace(tzinfo=None)

    total_seconds = max(0, (f.datetime.now() - created_at).total_seconds())
    if total_seconds < 3600:
        return f._label("minutes_ago", language).format(n=int(total_seconds // 60))
    return f._label("hours_ago", language).format(n=int(total_seconds // 3600))


def _transaction_timeframe_sql(timeframe: str) -> tuple[str, list[Any]]:
    mapping = {
        "14d": "CURRENT_DATE - INTERVAL '14' DAY",
        "30d": "CURRENT_DATE - INTERVAL '30' DAY",
        "6m": "CURRENT_DATE - INTERVAL '6' MONTH",
        "1y": "CURRENT_DATE - INTERVAL '1' YEAR",
    }
    if timeframe == "all":
        return "", []
    start_expr = mapping.get(timeframe, mapping["14d"])
    return f"WHERE tl.log_date >= {start_expr}", []


def _format_trade_label(asset_id: str, display_name: str | None) -> str:
    f = facade()
    symbol = f.extract_symbol(asset_id)
    name = (display_name or "").strip()
    if not name or name.lower() == asset_id.lower():
        return symbol or asset_id
    if symbol and name.lower() != symbol.lower():
        return f"{name} ({symbol})"
    return name


def _format_quantity(value: Any) -> str:
    """Trade quantity without Decimal noise ("0E-8", trailing zeros); "—" when none."""
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if abs(number) < 1e-9:
        return "—"
    return f"{number:,.4f}".rstrip("0").rstrip(".")


def _format_numeric_value(value: Any) -> str:
    if value is None:
        return ""
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return "N/A"


def _format_currency_value(currency: str, value: Any) -> str:
    f = facade()
    numeric = f._format_numeric_value(value)
    if not numeric:
        return f"{currency} N/A"
    return f"{currency} {numeric}"


def _infer_trade_currency(asset_id: str, currency_hint: str | None = None) -> str:
    if currency_hint and str(currency_hint).strip():
        return str(currency_hint).strip().upper()
    if asset_id.startswith(("RSU_", "US_STK_", "US_ETF_", "US_")):
        return "USD"
    if asset_id.startswith("HK_"):
        return "HKD"
    if asset_id.startswith("CN_"):
        return "CNY"
    return "CNY"
