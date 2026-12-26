"""Currency split of Monthly Attribution (Program DCY WS-3c; docs/api-specs/fx-effect.md A7).

Per (month, asset), with native unit prices ``p0 = native_start/qty0``, ``p1 = native_end/qty1``,
``r0``/``r1`` the rates of the boundary rows (``Σ market_value / Σ native``, so ``p·r`` is the
stored CNY unit value and the split adds up to the stored values), and per qty event signed
quantity ``sq``, native price ``e`` and the dated rate ``r_i = fx.rate(trade date)``::

    price_effect  = qty0·(p1 − p0)·r1 + Σ sq·(p1 − e)·r1
    fx_effect     = qty0·p0·(r1 − r0) + Σ sq·e·(r1 − r_i)
    trade_effect  = Σ ±|amount_net|·r_i
    income_effect = Σ vest qty·e·r_i + Σ reinvested dividend qty·e·r_i (|amount_net| without a price; B54)
    transfer      = Σ ±qty·market_price_unit·r1 (dated month-end rate when r1 is unknown)

Full exit (backlog B34): a close of 0 units has no ``p1``, but ``q0 + Σ sq`` is then 0, so the
held formula no longer depends on ``p1``: ``price + fx = −q0·p0·r0 − Σ sq·e·r_i``, the realised
gain. It is applied with ``q1 = 0``, ``r1`` the asset's dated month-end rate and ``p1`` the
transfer price (else the last event price, which only values a leftover within
``EXIT_QTY_TOLERANCE``): exactly the limit of a partial sale. When the units do not reconcile
(an event without a price or a dated rate, a unit event the effects do not value), the gain stays
in the residual as before.

CNY assets: ``r = 1``, ``fx_effect = 0``. A needed ``r0``/``r1`` unknown, or a valuation-source
change: ``fx_effect = None`` and ``price_effect`` keeps the combined term. An unknown ``r_i``
sends that event's terms to the residual (``fx_rate_missing``). Workbook exposure assets
(estimate groups of ``config/fx_exposure.yaml``) take the monthly estimate of the fx_effect
engine. Read only: nothing here writes.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Dict, Iterable, List, Optional, Tuple

from src.services.money import fx

logger = logging.getLogger(__name__)

RECOMPUTE_FLAG = "dcy_attribution_recomputed_v1"
FX_RATE_MISSING = "fx_rate_missing"

_TRADE_BUY = ("buy",)
# B54: a reinvested dividend is the fund paying out, not money put in: income, its units revalued like a vest.
_REINVEST = ("dividend_reinvest",)
_TRADE_SELL = ("sell",)
_TRANSFER_IN = ("transfer_in",)
_TRANSFER_OUT = ("transfer_out",)
_VEST = ("vest",)
_REVAL_TYPES = ("buy", "sell", "vest") + _REINVEST  # events revalued to the month-end price
# B34: units left after a full exit's events (same as attribution_close.QTY_TOLERANCE, the
# stale-reader liquidation tolerance; not imported, attribution_close imports this module).
EXIT_QTY_TOLERANCE = 0.01


def _code(currency: Optional[str]) -> str:
    return (currency or "CNY").upper()


class RateBook:
    """Dated rates, memoized per (currency, day): units of ``to`` per 1 unit of the currency.

    ``to="CNY"`` (the CNY writer, unchanged): the stored pair rate, CNY 1. ``to="USD"``
    (attribution.md AM.2): USD 1, CNY ``1 ÷ USDCNY(t)``, HKD ``HKDCNY(t) ÷ USDCNY(t)`` with both
    legs on day t. Unknown is None (``fx.rate``: 5-day lookback); never the configured fallback.
    """

    def __init__(self, db, to: str = "CNY"):
        self.db = db
        self.to = _code(to)
        if self.to != "CNY" and self.to not in fx.CURRENCY_PAIR:
            raise ValueError(f"RateBook: unsupported target currency {self.to}")
        self._cache: Dict[Tuple[str, date], Optional[float]] = {}

    def cny(self, currency: Optional[str], day) -> Optional[float]:
        """CNY per 1 unit of ``currency`` on ``day`` (the stored pair rate; CNY is 1)."""
        code = _code(currency)
        if code == "CNY":
            return 1.0
        key = (code, fx._as_date(day))
        if key not in self._cache:
            try:
                found = fx.rate_for_currency(self.db, code, key[1])
            except Exception as exc:  # no fx_daily table on an old DB
                logger.warning("attribution: rate lookup failed (%s)", type(exc).__name__)
                found = None
            self._cache[key] = found.rate if found is not None else None
        return self._cache[key]

    def get(self, currency: Optional[str], day) -> Optional[float]:
        code = _code(currency)
        if code == self.to:
            return 1.0
        if self.to == "CNY":
            return self.cny(code, day)
        leg, base = self.cny(code, day), self.cny(self.to, day)
        if leg is None or not base:
            return None
        return leg / base

    def preload(self, start, end, currencies: Iterable[str] = ("USD", "HKD")) -> int:
        """Memoize every day of ``[start, end]`` from one ``fx_daily`` query per pair, with the
        ``fx.rate`` rule (newest row with ``rate > 0`` at most 5 days back, else None). Days
        already memoized are kept. Returns the number of queries issued."""
        first, last = fx._as_date(start), fx._as_date(end)
        issued = 0
        for code in currencies:
            pair = fx.CURRENCY_PAIR.get(_code(code))
            if pair is None or last < first:
                continue
            try:
                days = fx.daily_rates(self.db, pair, first, last)
            except Exception as exc:  # lookups then go one day at a time
                logger.warning("attribution: %s preload failed (%s)", pair, type(exc).__name__)
                continue
            issued += 1
            for day, found in days:
                self._cache.setdefault((_code(code), day), found.rate if found is not None else None)
        return issued


def combine_native(rows: Iterable[dict]) -> Tuple[Optional[float], Optional[float]]:
    """``(native, rate)`` of the boundary rows summed for one asset.

    native = Σ market_value_native (None when a non-empty row has none); rate = Σ market_value
    / native when every row with a native amount carries a stored ``fx_rate``, else None.
    CNY rows: native = Σ market_value, rate 1. Mixed currencies: unknown.
    """
    rows = list(rows)
    if not rows:
        return None, None
    codes = {_code(r.get("currency")) for r in rows}
    if len(codes) != 1:
        return None, None
    if codes == {"CNY"}:
        return sum(r["market_value"] for r in rows), 1.0
    native, rated = 0.0, True
    for r in rows:
        value = r.get("market_value_native")
        if value is None:
            if r["quantity"] or r["market_value"]:
                return None, None
            continue
        native += value
        if value and r.get("fx_rate") is None:
            rated = False
    mv = sum(r["market_value"] for r in rows)
    if not rated or not native:
        return native, None
    rate = mv / native
    return native, (rate if rate > 0 else None)


def asset_effects(start: Optional[dict], end: Optional[dict], events: List[dict], rates: RateBook,
                  *, source_transition: bool, rate_day: date, allow_split: bool = True,
                  reporting: str = "CNY") -> dict:
    """Effects of one asset-month (unrounded). ``held`` = the held-quantity term was computed.

    ``reporting`` is the currency of the boundary values and of ``rates`` (attribution.md AM.2):
    the caller passes boundary rows whose ``market_value`` and ``fx_rate`` are in it; an asset
    whose currency is ``reporting`` has no currency effect. CNY: the Phase 1 path, unchanged.
    """
    boundary = end or start
    # B34: an asset with no boundary row (a round trip in the month) takes its trades' currency.
    currency = _code(boundary.get("currency") if boundary else next((e["currency"] for e in events), None))
    foreign = currency != _code(reporting)
    mv0 = start["market_value"] if start else 0.0
    mv1 = end["market_value"] if end else 0.0
    q0 = start["quantity"] if start else 0.0
    q1 = end["quantity"] if end else 0.0
    p0_cny = (mv0 / q0) if (start and q0) else None
    p1_cny = (mv1 / q1) if (end and q1) else None
    n0, r0 = (start.get("native"), start.get("fx_rate")) if start else (None, None)
    n1, r1 = (end.get("native"), end.get("fx_rate")) if end else (None, None)
    held = bool(not source_transition and p0_cny is not None and p1_cny is not None and q0)
    # B34: a close of 0 units (and 0 value) after a position or a round trip in the month.
    closing_zero = bool(not source_transition and p1_cny is None and not round(mv1, 2)
                        and (p0_cny is not None or not (q0 or round(mv0, 2))))

    trade = transfer = income = 0.0
    missing = 0
    xfer_units = 0.0  # B34: signed units of the transfers valued below
    reval: List[Tuple[float, float, float]] = []  # (sq, e in CNY at r_i, r_i of the asset currency)
    xfer_native_price = None
    for info in (end, start):
        if info and info.get("market_price_unit") is not None:
            xfer_native_price = info["market_price_unit"]
            break
    for ev in events:
        ttype, qty = ev["type"], ev["quantity"]
        gold_interest = ttype == "interest" and ev.get("source_system") == "Gold_Excel"
        if ttype in _TRANSFER_IN + _TRANSFER_OUT:
            sign = 1.0 if ttype in _TRANSFER_IN else -1.0
            if xfer_native_price is not None:
                r_x = 1.0 if not foreign else (r1 if r1 is not None else rates.get(currency, rate_day))
                if r_x is None:
                    missing += 1
                else:
                    transfer += sign * abs(qty) * xfer_native_price * r_x
                    xfer_units += sign * abs(qty)
            continue
        is_income = ttype in _VEST + _REINVEST or (gold_interest and qty > 0)
        if ttype not in _TRADE_BUY + _TRADE_SELL and not is_income:
            continue
        r_ev = rates.get(ev["currency"], ev["date"])
        r_ia = rates.get(currency, ev["date"]) if foreign else 1.0
        if r_ev is None or r_ia is None:
            missing += 1  # the event's terms stay in the residual
            continue
        if ttype in _TRADE_BUY:
            trade += abs(ev["amount_net"]) * r_ev
            sq = abs(qty)
        elif ttype in _TRADE_SELL:
            trade -= abs(ev["amount_net"]) * r_ev
            sq = -abs(qty)
        elif ttype in _REINVEST and ev["price_unit"] is None:
            income += abs(ev["amount_net"] or 0.0) * r_ev  # no unit price: the recorded amount
            sq = abs(qty)
        else:
            income += abs(qty) * (ev["price_unit"] if ev["price_unit"] is not None else 0.0) * r_ev
            sq = abs(qty)
        if (sq and not source_transition and (p1_cny is not None or closing_zero)
                and ev["price_unit"] is not None and (ttype in _REVAL_TYPES or gold_interest)):
            reval.append((sq, ev["price_unit"] * r_ev, r_ia))

    exit_ = None
    if closing_zero and (q0 or reval):
        r_close = 1.0 if not foreign else (r1 if r1 is not None else rates.get(currency, rate_day))
        exit_ = _exit_close(q0, reval, xfer_units, xfer_native_price, r_close)
    if exit_ is not None:
        held = bool(q0)  # the opening units' term, with q1 = 0
        p1_cny, p1_exit, r1_exit = exit_
    elif p1_cny is None:
        reval = []  # no close price and no clean exit: as before, the move stays in the residual

    combined = (q0 * (p1_cny - p0_cny) if held else 0.0) + sum(sq * (p1_cny - e) for sq, e, _ in reval)
    if not foreign:
        price, fx_effect = combined, 0.0
    else:
        needs_r1 = held or bool(reval)
        # In R the caller passes known natives (unknown rows never get here): a zero is a zero.
        zero_ok = _code(reporting) != "CNY"
        close_known = (r1_exit is not None if exit_ is not None
                       else r1 is not None and (n1 or zero_ok) and q1)
        can_split = (allow_split and not source_transition
                     and (not held or (r0 is not None and (n0 or zero_ok) and q0))
                     and (not needs_r1 or close_known))
        if not can_split:
            price, fx_effect = combined, None
        elif not needs_r1:
            price, fx_effect = 0.0, 0.0
        else:
            if exit_ is not None:
                p1, r1 = p1_exit, r1_exit
            else:
                p1 = n1 / q1
            price = fx_effect = 0.0
            if held:
                p0 = n0 / q0
                price += q0 * (p1 - p0) * r1
                fx_effect += q0 * p0 * (r1 - r0)
            for sq, e_cny, r_i in reval:
                e = e_cny / r_i  # native price in the asset's currency
                price += sq * (p1 - e) * r1
                fx_effect += sq * e * (r1 - r_i)
    return {"price": price, "fx": fx_effect, "trade": trade, "transfer": transfer,
            "income": income, "fx_rate_missing": missing, "held": held, "exit": exit_ is not None}


def _exit_close(q0: float, reval: List[Tuple[float, float, float]], xfer_units: float,
                xfer_native_price: Optional[float], r_close: Optional[float]
                ) -> Optional[Tuple[float, float, Optional[float]]]:
    """B34: ``(p1 in the reporting currency, native p1, r1)`` for a clean full exit, else None.

    Clean: the close is 0 units and every opening or traded unit left through a valued event
    (``|q0 + Σ sq + Σ transfers| ≤ EXIT_QTY_TOLERANCE``). With the units reconciled the effects
    no longer depend on ``p1``; it is the transfer price when a transfer moved units (the
    transfer effect values them there, so nothing is left over), else the last event price. ``r1``
    (``r_close``) is the dated month-end rate of the asset currency, 1 at home; unknown → None,
    and the split then keeps the combined term with an unknown currency effect.
    """
    if abs(q0 + sum(sq for sq, _, _ in reval) + xfer_units) > EXIT_QTY_TOLERANCE:
        return None
    if xfer_units:  # valued transfers imply a transfer price
        p1 = xfer_native_price
    elif reval:
        _, e_cny, r_i = reval[-1]
        p1 = e_cny / r_i
    else:
        return None
    if r_close is not None:
        return p1 * r_close, p1, r_close
    if xfer_units:  # unreachable: a transfer with no rate is not valued
        return None
    return reval[-1][1], p1, None


# ── workbook exposure assets (estimate groups) ──────────────────────────────

def exposure_estimates(db, asset_ids: Iterable[str], prev_end: date, m_end: date,
                       today: Optional[date] = None, cfg=None, *, currency: str = "CNY",
                       inputs=None) -> Dict[str, Optional[float]]:
    """Monthly currency effect, in ``currency``, of each estimate-group asset in ``asset_ids``
    (None = unknown). The groups are those listed for that currency (fx-effect.md A10.1): CNY
    the ``accounts`` estimate groups (unchanged); USD the estimate groups whose exposure currency
    is not USD (``hkd_deposit``, ``cny_balances``), never the constant-value insurance group."""
    from src.services.fx_effect.groups import Point, estimate_asset
    from src.services.fx_effect.inputs import Inputs
    from src.services.money.exposure import load_exposure

    if cfg is None:
        cfg = inputs.cfg if inputs is not None else load_exposure(db)
    r = _code(currency)
    groups = (list(cfg.groups.values()) if r == "CNY" else
              [g for g in cfg.all_groups() if g.currency != r and not g.value_source])
    wanted = set(asset_ids)
    members = [(g, a) for g in groups if g.method == "estimate"
               for a in g.assets if a.asset_id in wanted]
    if not members:
        return {}
    today = today or date.today()
    if inputs is None:
        inputs = Inputs(db, cfg, today, r)
    point0 = Point("month_end", prev_end)
    point1 = Point("now", today) if m_end >= today else Point("month_end", m_end)
    out: Dict[str, Optional[float]] = {}
    for group, asset in members:
        try:
            calc = estimate_asset(inputs, group, asset, point0, point1)
        except Exception:  # unknown, never a guessed zero
            logger.warning("attribution: currency estimate failed for %s", asset.asset_id,
                           exc_info=True)
            out[asset.asset_id] = None
            continue
        out[asset.asset_id] = calc.currency_effect if calc.known else None
    return out
