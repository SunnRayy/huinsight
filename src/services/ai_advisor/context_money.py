"""Money in the AI context, in the reporting currency R (docs/api-specs/text-outputs-currency.md T10.1-T10.3).

``use_currency(builder, raw)`` gives a ``ContextBuilder`` its ``_ctx`` (a ``ReportingContext`` on the builder's
own connection); not called, the builder is CNY and every call it makes is exactly the call it made before.
``Money(ctx, language)`` formats the figures: the R symbol plus ``{x:,.0f}`` (``¥`` output byte-identical to
before in the CNY view); an unknown figure prints ``unknown (reason)`` / ``未知（reason）``, never ``$0`` or
``¥0``. The T10.2 amounts line states R, the USD/CNY rate and its basis at the top of every rendered context.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from src.services.money.holdings_value import RValue, r_sums_sql, share_pct, value_in_r
from src.services.money.reporting import (
    ENVELOPE_PAIR, ReportingContext, build_context, ensure_context, resolve_choice,
)

logger = logging.getLogger(__name__)

SYMBOLS = {"CNY": "¥", "USD": "$"}
NAMES = {"CNY": {"en": "CNY", "zh-CN": "人民币"}, "USD": {"en": "USD", "zh-CN": "美元"}}

MONEY_LABELS: Dict[str, Dict[str, str]] = {
    "amounts_line": {
        "en": "Amounts in {currency}; USD/CNY {rate}. Trade prices and trade amounts are in each asset's own currency.",
        "zh-CN": "金额单位：{currency}；美元兑人民币 {rate}。交易价格和交易金额为各资产本身的币种。",
    },
    "amounts_line_no_rate": {
        "en": "Amounts in {currency}. Trade prices and trade amounts are in each asset's own currency.",
        "zh-CN": "金额单位：{currency}。交易价格和交易金额为各资产本身的币种。",
    },
    "rate_stored": {"en": "{rate} ({as_of}, stored)", "zh-CN": "{rate}（{as_of}，已存储）"},
    "rate_stale": {"en": "{rate} ({as_of}, stale)", "zh-CN": "{rate}（{as_of}，已过期）"},
    "rate_config": {"en": "{rate} (configured rate, not a market rate)", "zh-CN": "{rate}（配置汇率，非市场汇率）"},
    "unknown": {"en": "unknown ({reason})", "zh-CN": "未知（{reason}）"},
}


def _text(key: str, language: str, **kw: Any) -> str:
    variants = MONEY_LABELS[key]
    return (variants.get(language) or variants["zh-CN"]).format(**kw)


def use_currency(builder: Any, raw_currency: Optional[str] = None) -> None:
    """Serve the builder's amounts in R: ``?currency=`` → profile → CNY (T10.1). USD needs a stored rate,
    else the context is CNY (``reason rate_unavailable``). An unsupported value raises
    ``ReportingCurrencyError`` (the route answers 422). The context reads the builder's connection and is
    never used after ``builder.close()`` except for its memoised envelope."""
    db = getattr(builder, "_db", None)             # a test stand-in may have none: the profile reads as unset
    builder._ctx = context_on(db, raw_currency)


def context_on(db: Any, raw_currency: Optional[str] = None) -> ReportingContext:
    """The generation's context on ``db`` (``use_currency``'s rule): ``?currency=`` → profile → CNY."""
    ctx = build_context(db, resolve_choice(db, raw_currency), usd_ready=True)
    ctx.today_rate(ENVELOPE_PAIR)
    return ctx


def asset_value_in_r(ctx: Any, market_value_cny: Any, currency: Any, native: Any) -> RValue:
    """One holdings row's value in R, native first (``holdings_value.value_in_r`` on that single row):
    an R row contributes its native amount (unknown, ``missing_native``, when it has none); any other row
    its CNY value converted at today's rate. The CNY view returns the CNY value unchanged."""
    if ctx is None or ctx.currency == "CNY":
        return RValue(market_value_cny)
    is_r = str(currency or "CNY").upper() == ctx.currency
    missing = int(is_r and native is None and float(market_value_cny or 0.0) != 0.0)
    return value_in_r(ctx, market_value_cny,
                      (native if is_r else None, market_value_cny if is_r else None, missing))


def format_in(code: str, value: Optional[float], language: str, reason: Optional[str] = None) -> str:
    """``¥1,234`` / ``$1,234`` for the currency ``code``; an unknown prints ``unknown (reason)`` /
    ``未知（reason）`` (a stored row's own currency, not a live context)."""
    if value is None:
        return _text("unknown", language, reason=reason or "unavailable")
    return f"{SYMBOLS.get(code, '')}{float(value):,.0f}"


def _r_view(ctx: Any) -> bool:
    return ctx is not None and ctx.currency != "CNY"


def native_column(ctx: Any) -> str:
    """``, h.market_value_native`` in an R view that needs it, else nothing (the CNY query is unchanged)."""
    return ", h.market_value_native" if _r_view(ctx) else ""


def total_sums_sql(ctx: Any) -> str:
    """The R-row sums appended to the portfolio total's ``SUM(h.market_value)`` (``""`` in the CNY view)."""
    return r_sums_sql(ctx, "h") if _r_view(ctx) else ""


def asset_position(ctx: Any, row: tuple) -> tuple:
    """``(position dict, RValue)`` of the asset analysis' holdings row ``(asset_id, name, quantity, cost,
    market_value, price, currency[, market_value_native])`` (text-outputs-currency.md T10.4, row 32): the
    value in R, native first, under ``market_value`` with ``value_currency``; unknown is ``None`` with
    ``market_value_reason``. The CNY view's figures are the stored ones."""
    _, _, quantity, cost_price_unit, market_value, market_price_unit, currency = row[:7]
    value = asset_value_in_r(ctx, float(market_value or 0), currency, row[7] if len(row) > 7 else None)
    code = ctx.currency if ctx is not None else "CNY"
    position = {
        "quantity": float(quantity or 0),
        "cost_price_unit": float(cost_price_unit or 0),
        "market_value": value.value,
        "value_currency": code,
        "market_price_unit": float(market_price_unit or 0),
        "currency": currency,
    }
    if value.reason:
        position["market_value_reason"] = value.reason
    if str(currency or "").upper() != code:
        position["market_value_note"] = f"market_value is in {code}"
    return position, value


def asset_allocation(ctx: Any, position: Optional[RValue], total_row: Optional[tuple]) -> Optional[dict]:
    """The position's share of the portfolio, both in R (``None`` when there is no position or no value);
    an unknown share is ``current_pct None`` with ``current_pct_reason``."""
    if position is None or not total_row:
        return None
    total = value_in_r(ctx, total_row[0], tuple(total_row[1:])) if _r_view(ctx) else RValue(total_row[0])
    unknown = position.reason or total.reason
    if unknown:
        return {"current_pct": None, "current_pct_reason": unknown, "target_pct": None, "drift_pct": None}
    if not total.value or float(total.value) <= 0:
        return None
    return {"current_pct": round(share_pct(float(position.value), float(total.value)), 2),
            "target_pct": None, "drift_pct": None}


def written_keys(ctx: Any) -> Dict[str, Any]:
    """The three keys a generation stores beside ``language`` (T11): R, the USD/CNY rate and its date
    (the context's envelope values; CNY with nulls when the generation had no context)."""
    if not isinstance(ctx, ReportingContext):
        return {"reporting_currency": "CNY", "fx_rate": None, "fx_as_of": None}
    env = ctx.envelope()
    return {key: env[key] for key in ("reporting_currency", "fx_rate", "fx_as_of")}


def written_keys_for_db(db_path: str, raw_currency: Optional[str] = None) -> Dict[str, Any]:
    """``written_keys`` for a generation that renders no context (an owner-reviewed prompt): the currency
    the request names, resolved on a short read-only connection that is closed before the LLM call."""
    from src.database.connector import connect_readonly_with_retry

    try:
        db = connect_readonly_with_retry(db_path)
    except Exception as exc:                      # no readable DB: nothing can be converted, the save fails too
        logger.warning("written currency: no readable DB (%s); CNY", type(exc).__name__)
        resolve_choice(None, raw_currency)        # still refuses an unsupported ?currency=
        return written_keys(None)
    try:
        return written_keys(context_on(db, raw_currency))
    finally:
        db.close()


def written_fields(config: Optional[dict]) -> Dict[str, Any]:
    """The read routes' ``written_currency`` / ``written_fx_rate`` / ``written_fx_as_of`` from a stored
    config (or portfolio context): the stored keys, else CNY and null (every row before WS-5e was CNY, T0)."""
    config = config if isinstance(config, dict) else {}
    return {"written_currency": config.get("reporting_currency") or "CNY",
            "written_fx_rate": config.get("fx_rate"), "written_fx_as_of": config.get("fx_as_of")}


class Money:
    """Figures in the served currency of one builder (``ctx`` None = CNY, the default)."""

    def __init__(self, ctx: Any, language: str) -> None:
        self.ctx = ctx if isinstance(ctx, ReportingContext) else None
        self.language = language
        self.code = self.ctx.currency if self.ctx else "CNY"
        self.symbol = SYMBOLS[self.code]

    @property
    def ctx_kw(self) -> dict:
        """``{"ctx": ctx}`` once ``use_currency`` ran, else ``{}`` (the callee's own CNY default)."""
        return {"ctx": self.ctx} if self.ctx else {}

    def unknown(self, reason: Optional[str] = None) -> str:
        return _text("unknown", self.language, reason=reason or "unavailable")

    def fmt(self, value: Optional[float], reason: Optional[str] = None) -> str:
        """``¥1,234`` / ``$1,234``; ``None`` prints ``unknown (reason)``."""
        return self.unknown(reason) if value is None else f"{self.symbol}{float(value):,.0f}"

    def amount(self, value: Optional[float], reason: Optional[str] = None) -> str:
        """``fmt`` for a figure whose CNY contract is "absent counts as 0" (an unknown has a reason)."""
        return self.unknown(reason) if reason else f"{self.symbol}{float(value or 0.0):,.0f}"

    def signed(self, value: Optional[float], reason: Optional[str] = None) -> str:
        """``−¥1,234`` (the Currency block's sign style); ``None`` prints ``unknown (reason)``."""
        if value is None:
            return self.unknown(reason)
        return f"{'−' if value < 0 else ''}{self.symbol}{abs(value):,.0f}"

    def pct(self, value: Optional[float], reason: Optional[str] = None, digits: int = 1,
            blank: str = "—") -> str:
        """``12.3%``; unknown with a reason, ``blank`` for a ratio that is simply not defined."""
        if value is not None:
            return f"{float(value):.{digits}f}%"
        return self.unknown(reason) if reason else blank

    def amounts_line(self, db: Any) -> str:
        """The T10.2 line: R, today's USD/CNY rate, its date and basis."""
        name = NAMES[self.code][self.language if self.language in ("en", "zh-CN") else "zh-CN"]
        today = ensure_context(db, self.ctx).today_rate(ENVELOPE_PAIR)
        if today.rate is None:
            return _text("amounts_line_no_rate", self.language, currency=name)
        rate, as_of = f"{today.rate:.4f}", today.date.isoformat() if today.date else ""
        key = {"stored": "rate_stored", "stale": "rate_stale"}.get(today.basis, "rate_config")
        return _text("amounts_line", self.language, currency=name,
                     rate=_text(key, self.language, rate=rate, as_of=as_of))

    # -- table rows and lines (the builder's ¥ f-strings, moved here) ---------------------------

    def allocation_line(self, class_name: str, row: dict) -> str:
        value = self.amount(row.get("current_value"), row.get("value_reason"))
        pct = row.get("current_pct")
        if pct is None and row.get("pct_reason"):
            return f"- {class_name}: {self.unknown(row['pct_reason'])} ({value})"
        return f"- {class_name}: {float(pct or 0.0):.1f}% ({value})"

    def excluded(self, items) -> str:
        parts = []
        for item in items:
            name, value, reason = (tuple(item) + (None,))[:3]
            parts.append(f"{name} {self.amount(value, reason)}")
        return ", ".join(parts)

    @staticmethod
    def holdings_total(rows) -> tuple:
        """``(total market value, None)`` of the table's rows; ``(None, reason)`` when one is unknown."""
        for row in rows:
            if row.get("market_value_reason"):
                return None, row["market_value_reason"]
        return sum(float(row.get("market_value") or 0.0) for row in rows) or 1.0, None

    def holding_row(self, label: str, row: dict, total_value: Optional[float], total_reason=None) -> str:
        """One holdings-table row; ``row`` carries R figures and ``<field>_reason`` for unknown ones."""
        market_value = row.get("market_value")
        if market_value is None and not row.get("market_value_reason"):
            market_value = 0.0                      # the CNY contract: a missing value is 0
        cost = row.get("cost_basis")
        unrl_pct = row.get("unrealized_pct")
        # A residual cost under 100 (in R units, ruling L9) has no meaningful unrealized %; lifetime % is on
        # total invested, so it stays.
        if cost is not None and abs(float(cost)) < 100:
            unrl_pct = None
        if market_value is None or total_value is None:
            weight = self.unknown(row.get("market_value_reason") or total_reason)
        else:
            weight = f"{float(market_value) / total_value * 100.0:.1f}%"
        pl = row.get("lifetime_pl")
        pl_cell = self.fmt(pl, row.get("lifetime_pl_reason")) if pl is not None or row.get("lifetime_pl_reason") else "—"
        return (f"| {label} | {self.fmt(market_value, row.get('market_value_reason'))} | {pl_cell} | "
                f"{self.pct(unrl_pct, row.get('unrealized_pct_reason'))} | "
                f"{self.pct(row.get('lifetime_return_pct'), row.get('lifetime_return_pct_reason'))} | {weight} |")

    def performance_lines(self, perf: dict) -> list:
        """The five summary lines of the performance block from ``summary_semantics`` (CNY) or
        ``summary_semantics_in_r`` (``perf["reasons"]`` names the unknown ones)."""
        reasons = perf.get("reasons") or {}

        def money(field: str) -> str:
            return self.amount(perf.get(field), reasons.get(f"{field}_reason"))

        pct_reason = reasons.get("unrealized_pl_pct_reason")
        pct = self.unknown(pct_reason) if pct_reason else f"{float(perf.get('unrealized_pl_pct') or 0.0):.2f}%"
        return [f"- Net Worth: {money('net_worth')}",
                f"- Cost Basis: {money('total_cost_basis')}",
                f"- Unrealized P&L: {money('total_unrealized_pl')} ({pct})",
                f"- Realized P&L: {money('total_realized_pl')}",
                f"- Lifetime P&L: {money('total_lifetime_pl')}"]


def amounts_line(builder: Any, language: str) -> str:
    """The T10.2 line for a builder (or a test stand-in); never raises, never empty."""
    try:
        return Money(getattr(builder, "_ctx", None), language).amounts_line(getattr(builder, "_db", None))
    except Exception as exc:  # the line is a note, not data: a failed rate lookup must not lose the context
        logger.warning("amounts line without a rate (%s)", type(exc).__name__)
        return _text("amounts_line_no_rate", language, currency=NAMES["CNY"].get(language, NAMES["CNY"]["zh-CN"]))
