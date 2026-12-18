"""Currency block of the AI context (Program DCY, docs/api-specs/fx-effect.md A8).

Facts only: the USD/CNY rate and its moves, the foreign-currency share of net worth and the
currency effect (CNY) for this month, year to date and all time. Every figure comes from the
engine (``fx_effect.compute_fx_effect``, ``money.fx``); nothing is derived a second way. An
unknown figure prints ``unknown (reason)``, never 0. The block is facts only: it gives no advice or suggestion.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any, Dict, Optional

from src.services.ai_advisor.context_money import Money
from src.services.money import fx

logger = logging.getLogger(__name__)

CURRENCY_LABELS: Dict[str, Dict[str, str]] = {
    "currency_header": {
        "zh-CN": "汇率（美元兑人民币 {rate}，{as_of}，{source}）：",
        "en": "Currency (USD/CNY {rate}, {as_of}, {source}):",
    },
    "currency_header_unknown": {
        "zh-CN": "汇率：未知（{reason}）",
        "en": "Currency: unknown ({reason})",
    },
    "currency_source_live": {"zh-CN": "实时", "en": "live"},
    "currency_rate_change": {
        "zh-CN": "  汇率变动：近1月 {m1}，年初至今 {ytd}，近1年 {y1}",
        "en": "  rate change: 1M {m1}, YTD {ytd}, 1Y {y1}",
    },
    "currency_exposure": {
        "zh-CN": "  外币敞口：占净资产 {parts}；未计入（QDII基金）：{excluded}",
        "en": "  foreign exposure: {parts} of net worth; not included (QDII funds): {excluded}",
    },
    "currency_effect": {
        "zh-CN": "  汇率影响：本月 {month}；年初至今 {ytd}；累计 {all}{estimate}",
        "en": "  currency effect: this month {month}; YTD {ytd}; all time {all}{estimate}",
    },
    "currency_estimate_note": {
        "zh-CN": "（存款和债券为估算）",
        "en": " (estimate for deposits and bonds)",
    },
    "currency_price_terms_note": {
        "zh-CN": "  资产盈亏按当地货币价格口径计算；汇率影响单独列示。",
        "en": "  asset P&L figures are in local-currency price terms; the currency effect is reported separately.",
    },
    "currency_unknown": {"zh-CN": "未知（{reason}）", "en": "unknown ({reason})"},
}

_MINUS = "−"


def _text(key: str, language: str, **kw: Any) -> str:
    variants = CURRENCY_LABELS[key]
    return (variants.get(language) or variants["en"]).format(**kw)


def _unknown(language: str, reason: Optional[str]) -> str:
    return _text("currency_unknown", language, reason=reason or "unavailable")


def _pct(value: Optional[float], language: str, reason: str = "missing_rate") -> str:
    if value is None:
        return _unknown(language, reason)
    return f"{_MINUS if value < 0 else ''}{abs(value):.1f}%"


def _change(db, basis: str, today: date) -> Optional[float]:
    change = fx.change(db, "USDCNY", basis, today)
    return None if change is None else change.change_pct


def _effect(db, period: str, today: date, ctx=None) -> Dict[str, Any]:
    from src.services.fx_effect.engine import compute_fx_effect
    try:
        return compute_fx_effect(db, period=period, group_by="account", today=today, ctx=ctx)
    except Exception as exc:  # inputs absent: unknown, never 0
        logger.warning("currency context %s unavailable (%s)", period, type(exc).__name__)
        return {"failed": True}


def _total(response: Dict[str, Any]):
    """``(currency_effect, reason, method)``: an incomplete total is unknown, never partial."""
    if response.get("failed"):
        return None, "not_configured", None
    total = response["total"]
    if total["currency_effect"] is not None and total["complete"]:
        return total["currency_effect"], None, total["method"]
    reasons = [r["reason"] for r in response["rows"] if r["currency_effect"] is None and r["reason"]]
    return None, total["reason"] or (reasons[0] if reasons else "not_configured"), None


def _exposure(response: Dict[str, Any], net_worth: Optional[float], language: str) -> str:
    excluded_text = _unknown(language, "not_configured")
    if response.get("failed"):
        parts = _unknown(language, "not_configured")
    elif not net_worth or net_worth <= 0:
        parts = _unknown(language, "net_worth_unavailable")
        excluded_text = parts
    else:
        by_ccy: Dict[str, Optional[float]] = {}
        reasons: Dict[str, Optional[str]] = {}
        for row in response["rows"]:
            ccy = row["currency"]
            if row["value_end"] is None or by_ccy.get(ccy, 0.0) is None:
                by_ccy[ccy], reasons[ccy] = None, row["reason"] or "missing_native"
            else:
                by_ccy[ccy] = by_ccy.get(ccy, 0.0) + row["value_end"]
        pieces = [
            f"{ccy} " + (_unknown(language, reasons[ccy]) if v is None else f"{v / net_worth * 100:.0f}%")
            for ccy, v in sorted(by_ccy.items(), reverse=True)
        ]
        parts = (", ".join(pieces) if pieces else _unknown(language, "not_configured"))
        excluded_text = f"{response['not_included']['value'] / net_worth * 100:.0f}%"
    return _text("currency_exposure", language, parts=parts, excluded=excluded_text)


def build_currency_block(db, language: str, net_worth: Optional[float],
                         today: Optional[date] = None, *, ctx=None) -> str:
    """The Currency block (A8) as text; never raises. In R (text-outputs-currency.md T10.3): the effects print
    in R, the exposure lists the positions whose currency is not R (CNY in a USD view) as a share of the R net
    worth; the rate header and rate changes stay USD/CNY. ``ctx`` None: CNY, as before."""
    today = today or date.today()
    money = Money(ctx, language)
    try:
        latest = fx.latest(db, "USDCNY", today)
    except Exception as exc:
        logger.warning("currency context rate unavailable (%s)", type(exc).__name__)
        latest = None
    if latest is None:
        return _text("currency_header_unknown", language, reason="no_rate_stored")
    source = _text("currency_source_live", language) if latest.is_live else latest.source
    lines = [
        _text("currency_header", language, rate=f"{latest.rate:.4f}",
              as_of=latest.date.isoformat(), source=source),
        _text("currency_rate_change", language, m1=_pct(_change(db, "1m", today), language),
              ytd=_pct(_change(db, "ytd", today), language), y1=_pct(_change(db, "1y", today), language)),
    ]
    everything = _effect(db, "all", today, ctx)
    lines.append(_exposure(everything, net_worth, language))
    month, month_reason, _ = _total(_effect(db, "this_month", today, ctx))
    ytd, ytd_reason, _ = _total(_effect(db, "ytd", today, ctx))
    total, total_reason, method = _total(everything)
    lines.append(_text(
        "currency_effect", language,
        month=money.signed(month, month_reason), ytd=money.signed(ytd, ytd_reason),
        all=money.signed(total, total_reason),
        estimate=_text("currency_estimate_note", language) if method in ("estimate", "mixed") else ""))
    lines.append(_text("currency_price_terms_note", language))
    return "\n".join(lines)
