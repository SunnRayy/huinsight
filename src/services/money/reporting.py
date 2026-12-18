"""The reporting currency of one request or job (docs/api-specs/reporting-currency.md A3-A6;
docs/api-specs/money-conversion-layer.md A2).

- ``resolve_choice(db, raw_query)``: ``?currency=`` → ``user_profile.reporting_currency`` → CNY.
- ``build_context(db, choice, usd_ready)``: the served currency R and today's rate, resolved
  once and memoised for the request. USD is served only by an endpoint marked ``usd_ready``
  and only when a stored USDCNY row exists; otherwise CNY with a reason.
- ``with_envelope(payload, ctx)``: the four envelope keys on an object body.

No FastAPI here (scheduled jobs use the same code through ``context_for_job``), no network
and no writes: the context reads ``fx_daily`` and ``user_profile`` on the connection it is
given. The pipeline never takes a context; stored tables stay CNY (AGENTS.md Rule 2).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, Literal, Optional

from src.services.money import fx
from src.services.money.rate_series import RateSeries
from src.services.money.convert import Conversion, convert

logger = logging.getLogger(__name__)

SUPPORTED_REPORTING = ("CNY", "USD")
ENVELOPE_PAIR = "USDCNY"
ERROR_CODE = "ERR_REPORTING_CURRENCY"
ERROR_MESSAGE = "Unsupported reporting currency; use CNY or USD"

Basis = Literal["stored", "stale", "config_fallback", "none"]


class ReportingCurrencyError(ValueError):
    """A requested reporting currency other than CNY/USD (422, ``ERR_REPORTING_CURRENCY``).

    The rejected value is deliberately not kept: the error body never echoes it.
    """

    code = ERROR_CODE

    def __init__(self) -> None:
        super().__init__(ERROR_MESSAGE)


class EnvelopeCollision(RuntimeError):
    """A response already has an envelope key with a different value (a programming error)."""


@dataclass(frozen=True)
class CurrencyChoice:
    requested: Literal["CNY", "USD"]
    requested_from: Literal["query", "profile", "default"]


@dataclass(frozen=True)
class TodayRate:
    pair: str                     # "USDCNY" | "HKDCNY"
    rate: Optional[float]         # CNY per 1 unit; None only with basis "none"
    date: Optional[date]          # fx_daily.date; None with basis "config_fallback" | "none"
    source: Optional[str]         # fx_daily.source, or "config"
    basis: Basis


def parse_currency(raw: Any) -> Optional[str]:
    """``CNY``/``USD`` (trimmed, upper-cased); None for absent or empty; else the 422 error."""
    if raw is None:
        return None
    code = str(raw).strip().upper()
    if not code:
        return None
    if code not in SUPPORTED_REPORTING:
        raise ReportingCurrencyError()
    return code


def read_stored_currency(db) -> Optional[str]:
    """``user_profile.reporting_currency`` when it holds CNY/USD; None otherwise (never raises)."""
    try:
        row = db.execute("SELECT reporting_currency FROM user_profile WHERE id = 1").fetchone()
    except Exception as exc:  # column missing on an old DB, a transient lock
        logger.warning("reporting currency: profile read failed (%s); using CNY", type(exc).__name__)
        return None
    value = row[0] if row else None
    if value is None:
        return None
    code = str(value).strip().upper()
    if code in SUPPORTED_REPORTING:
        return code
    logger.warning("reporting currency: stored value is not CNY or USD; using CNY")
    return None


def resolve_choice(db, raw_query: Any = None) -> CurrencyChoice:
    """Requested currency: query → profile → CNY (A3). An invalid query value raises."""
    queried = parse_currency(raw_query)
    if queried is not None:
        return CurrencyChoice(queried, "query")
    stored = read_stored_currency(db)
    if stored is not None:
        return CurrencyChoice(stored, "profile")
    return CurrencyChoice("CNY", "default")


@dataclass
class ReportingContext:
    currency: Literal["CNY", "USD"]          # served R
    choice: CurrencyChoice                   # requested + requested_from
    reason: Optional[str]                    # None | "endpoint_not_converted" | "rate_unavailable" | "cny_by_design"
    today: date
    db: Any = field(repr=False)              # the request's connection; never opened here
    _memo: Dict[tuple, Any] = field(default_factory=dict, repr=False)

    def _latest(self, pair: str) -> Optional[fx.FxRate]:
        key = ("latest", pair)
        if key not in self._memo:
            try:
                self._memo[key] = fx.latest(self.db, pair, self.today)
            except Exception as exc:  # e.g. a DB without fx_daily: no stored row
                logger.warning("reporting context: %s lookup failed (%s)", pair, type(exc).__name__)
                self._memo[key] = None
        return self._memo[key]

    def today_rate(self, pair: str = ENVELOPE_PAIR) -> TodayRate:
        """Newest stored row on or before today, resolved once per context (A2)."""
        key = ("today", pair)
        if key in self._memo:
            return self._memo[key]
        row = self._latest(pair)
        if row is not None:
            basis = "stored" if (self.today - row.date).days <= fx.LOOKBACK_DAYS else "stale"
            today = TodayRate(pair, row.rate, row.date, row.source, basis)
        elif self.currency == "CNY":
            from src.data_manager.currency_converter import get_default_rate

            today = TodayRate(pair, get_default_rate(pair), None, "config", "config_fallback")
        else:  # never reached for USDCNY: a USD context requires a stored row
            today = TodayRate(pair, None, None, None, "none")
        self._memo[key] = today
        return today

    def usd_cny_today(self) -> float:
        """Today's USD/CNY rate for the existing float paths (the configured fallback when the
        CNY view has no stored row): the one rate of a request (WS-5r, A5)."""
        rate = self.today_rate(ENVELOPE_PAIR).rate
        if rate is None:
            raise RuntimeError("no USD/CNY rate in a USD-served context")
        return rate

    def rate(self, pair: str, on) -> Optional[fx.FxRate]:
        """Dated rate (``fx.rate``: newest row within 5 days of ``on``), memoised."""
        day = fx._as_date(on)
        key = ("dated", pair, day)
        if key not in self._memo:
            series = self._memo.get(("series", pair))
            if series is not None:  # the pair's rows are already read: no query (B18)
                self._memo[key] = series.rate(day)
                return self._memo[key]
            try:
                self._memo[key] = fx.rate(self.db, pair, day)
            except Exception as exc:
                logger.warning("reporting context: dated %s lookup failed (%s)", pair, type(exc).__name__)
                self._memo[key] = None
        return self._memo[key]

    def preload_rates(self, pair: str, start, end) -> int:
        """Fill the dated memo for every calendar day of ``[start, end]`` from **one** ``fx_daily``
        query (returns-in-usd.md A5): the ``fx.rate`` rule, newest row with ``rate > 0`` at most
        5 days back, else unknown (None). Days already memoised are kept, and a range inside one
        already loaded issues no query. Returns the number of queries issued (0 or 1)."""
        first, last = fx._as_date(start), fx._as_date(end)
        if self._memo.get(("series", pair)) is not None:
            return 0  # ``rate_series`` already read every row of the pair; rate() answers from it
        loaded = self._memo.setdefault(("preloaded", pair), [])
        if last < first or any(a <= first and last <= b for a, b in loaded):
            return 0
        try:
            days = fx.daily_rates(self.db, pair, first, last)
        except Exception as exc:  # leave the memo alone: rate() then looks each day up itself
            logger.warning("reporting context: %s preload failed (%s)", pair, type(exc).__name__)
            return 1
        for day, found in days:
            self._memo.setdefault(("dated", pair, day), found)
        loaded.append((first, last))
        return 1

    def rate_series(self, pair: str) -> Optional[RateSeries]:
        """Every stored row of ``pair`` from **one** ``fx_daily`` query, read once per request
        (BACKLOG B18). Answers the ``fx.rate`` and ``fx.latest`` rules for any day; once read,
        ``rate`` and ``preload_rates`` use it too. None when the read fails (no ``fx_daily``):
        callers then look each day up themselves, as before."""
        key = ("series", pair)
        if key not in self._memo:
            try:
                self._memo[key] = RateSeries.load(self.db, pair)
            except Exception as exc:
                logger.warning("reporting context: %s series failed (%s)", pair, type(exc).__name__)
                self._memo[key] = None
        return self._memo[key]

    def cached(self, key: tuple, build):
        """A per-request value built once by ``build()`` (the account window's rows in R, read
        once for every Returns window of the request). Never shared across requests."""
        slot = ("cached",) + tuple(key)
        if slot not in self._memo:
            self._memo[slot] = build()
        return self._memo[slot]

    def to_r(self, amount, native: str, on: Optional[date] = None) -> Conversion:
        return convert(self.db, amount, native, on, self.currency, ctx=self)

    def _envelope_rate(self) -> TodayRate:
        return self._memo.get(("today", ENVELOPE_PAIR)) or TodayRate(ENVELOPE_PAIR, None, None, None, "none")

    def envelope(self) -> dict:
        """The A5 keys. Reports the USDCNY today rate, ``none`` when nothing asked for it."""
        today = self._envelope_rate()
        return {
            "reporting_currency": self.currency,
            "fx_rate": today.rate,
            "fx_as_of": today.date.isoformat() if today.date else None,
            "currency_meta": {
                "requested": self.choice.requested,
                "requested_from": self.choice.requested_from,
                "fx_pair": ENVELOPE_PAIR,
                "fx_source": today.source,
                "fx_basis": today.basis,
                "reason": self.reason,
            },
        }

    def headers(self) -> Dict[str, str]:
        """``X-Reporting-Currency``, ``X-FX-Rate``, ``X-FX-As-Of`` (the carrier for array bodies)."""
        today = self._envelope_rate()
        return {
            "X-Reporting-Currency": self.currency,
            "X-FX-Rate": "" if today.rate is None else repr(float(today.rate)),
            "X-FX-As-Of": today.date.isoformat() if today.date else "",
        }


def build_context(db, choice: CurrencyChoice, usd_ready: bool = False, today=None, *,
                  cny_by_design: bool = False) -> ReportingContext:
    """Served R = the requested one when the endpoint is ``usd_ready`` and (R is CNY or a stored
    USDCNY row exists); else CNY with ``endpoint_not_converted`` / ``rate_unavailable``.
    ``cny_by_design`` (text-outputs-currency.md T2): stored audit records are CNY in every view,
    so a USD request is served CNY with the reason ``cny_by_design``."""
    ctx = ReportingContext("CNY", choice, None, fx._today(today), db)
    if choice.requested == "USD":
        if cny_by_design:
            ctx.reason = "cny_by_design"
        elif not usd_ready:
            ctx.reason = "endpoint_not_converted"
        elif ctx._latest(ENVELOPE_PAIR) is None:
            ctx.reason = "rate_unavailable"  # the configured fallback never serves USD
        else:
            ctx.currency = "USD"
    return ctx


def cny_context(db, today=None) -> ReportingContext:
    """The CNY default for a service called without ``ctx``, and for tests."""
    return build_context(db, CurrencyChoice("CNY", "default"), usd_ready=False, today=today)


def context_for_job(db, usd_ready: bool = False, today=None) -> ReportingContext:
    """Scheduled and background work: profile → CNY, then as ``build_context``."""
    return build_context(db, resolve_choice(db, None), usd_ready=usd_ready, today=today)


def ensure_context(db, ctx=None) -> ReportingContext:
    """``ctx`` when it is a context, else ``cny_context(db)`` (money-conversion-layer.md A3).

    Covers a service called without one and a route function called directly from Python,
    whose ``ctx`` is FastAPI's ``Depends`` marker.
    """
    return ctx if isinstance(ctx, ReportingContext) else cny_context(db)


def with_envelope(payload, ctx):
    """``payload`` plus the envelope keys, for an object body served through a context.

    Unchanged for an array body (the headers carry it), an error response, or a route function
    called directly from Python without a context (its ``ctx`` is FastAPI's ``Depends`` marker).
    A key already present with a different value raises ``EnvelopeCollision``.
    """
    if not isinstance(ctx, ReportingContext) or not isinstance(payload, dict):
        return payload
    envelope = ctx.envelope()
    for key, value in envelope.items():
        if key in payload and payload[key] != value:
            raise EnvelopeCollision(f"response key {key!r} collides with the reporting envelope")
    return {**payload, **envelope}
