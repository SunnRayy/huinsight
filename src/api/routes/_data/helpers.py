"""Period, class-name and file helpers shared by the ``Data`` endpoints."""

from __future__ import annotations

import os
from datetime import date, timedelta

from src.api.routes._data import facade


def _db_exists(path: str) -> bool:
    return os.path.exists(path)


def _normalize_period(period: str) -> str:
    period_key = (period or "all_time").strip().lower()
    aliases = {
        "all": "all_time",
        "all_time": "all_time",
        "36m": "last_36m",
        "last_36m": "last_36m",
        "12m": "last_12m",
        "last_12m": "last_12m",
    }
    return aliases.get(period_key, "all_time")


def _period_start_date(period: str):
    f = facade()
    normalized = f._normalize_period(period)
    today = date.today()
    if normalized == "last_36m":
        return (today - timedelta(days=365 * 3)).isoformat()
    if normalized == "last_12m":
        return (today - timedelta(days=365)).isoformat()
    return None


def _balance_sheet_non_balanceable_adjustment(payload: dict) -> float:
    f = facade()
    return f.adjust_balance_sheet_payload(payload)


def map_class(cls_name):
    """Map asset class names (English or Chinese) to Chinese category names."""
    if not cls_name:
        return "另类投资"
    c = cls_name.upper()

    # English mappings
    if "EQUITY" in c or "STOCK" in c or "ETF" in c:
        return "股票"
    if "BOND" in c or "FIXED" in c or "DEBT" in c:
        return "固定收益"
    if "CASH" in c or "DEPOSIT" in c or "MONEY" in c:
        return "现金"
    if "GOLD" in c or "COMMODITY" in c:
        return "商品"
    if "REIT" in c or "ESTATE" in c or "PROPERTY" in c:
        return "房地产"

    # Chinese mappings (exact keyword matches from asset_registry)
    if "股票" in cls_name or "权益" in cls_name:
        return "股票"
    if "债券" in cls_name or "固定收益" in cls_name:
        return "固定收益"
    if "现金" in cls_name or "货币" in cls_name:
        return "现金"
    if "商品" in cls_name or "黄金" in cls_name:
        return "商品"
    if "地产" in cls_name or "房产" in cls_name:
        return "房地产"

    return "另类投资"
