"""North Star flow rows and their sums in the reporting currency R (goals-target-currency.md G5.3).

Each field keeps the rate basis its CNY value already has (G5), native first:

| Row | CNY view (unchanged) | Another view |
|---|---|---|
| a transaction | ``abs(amount_net)`` × today's rate if USD, else as is | USD: ``abs(amount_net)``; CNY: ÷ today's rate (basis T) |
| an FS-cash delta of a CNY asset | the stored CNY delta | the delta ÷ USDCNY(month end of the later month) (basis D) |
| an FS-cash delta of a workbook exposure asset (``config/fx_exposure.yaml`` ``accounts``) | the stored CNY delta | the delta of its **native** column between the two month ends, → R at the later month end |

Direction stays as today: magnitudes for transactions (AGENTS.md Rule 26), the genuine sign for
FS-cash deltas. A row unknown in R is ``None`` with ``missing_rate`` / ``missing_native``
(``missing_value`` when no balance is stored for the month, in every view); the
first reason of a request is kept on ``FlowAmounts.unknown_reason``. **Writers never use this
module**: stored tag amounts, the classifier, the matching tolerance and the contamination status
stay CNY whatever the view (G5.3). The CNY view returns the CNY figure itself.
"""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Dict, Iterable, Optional, Tuple

from src.services.money.holdings_value import MISSING_NATIVE
from src.services.money.reporting import ReportingContext, ensure_context
from src.services.returns_in_r import CURRENCY_PAIRS, month_end

CNY = "CNY"
MISSING_VALUE = "missing_value"     # no balance is stored for the month


def ctx_is_foreign(ctx) -> bool:
    """True for a context that serves a currency other than CNY."""
    return isinstance(ctx, ReportingContext) and ctx.currency != CNY


def _code(currency) -> str:
    return "USD" if str(currency or CNY).upper() == "USD" else CNY


def total_today_in_view(db, pairs: Iterable[Tuple[Any, Any]], ctx) -> float:
    """Σ ``(amount, currency)`` in the context's currency at today's rate (basis T), signs kept.

    CNY view: exactly the CNY figure (USD × the stored "today" rate, anything else as CNY). Another
    view: a USD amount is the identity in USD, anything else (CNY) ÷ today's rate. A USD-served
    context always has a stored today rate (reporting-currency.md A6).
    """
    ctx = ensure_context(db, ctx)
    if ctx.currency == CNY:
        fx_rate = ctx.usd_cny_today()
        return sum((float(a) * fx_rate if _code(c) == "USD" else float(a)) if a is not None else 0.0
                   for a, c in pairs)
    total = 0.0
    for amount, currency in pairs:
        converted = ctx.to_r(float(amount) if amount is not None else 0.0, _code(currency))
        if converted.amount is None:
            raise RuntimeError(f"no today rate in a {ctx.currency}-served context")
        total += converted.amount
    return total


def plus(total: Optional[float], amount: Optional[float]) -> Optional[float]:
    """``total + amount``; unknown (None) once either is."""
    return None if total is None or amount is None else total + amount


def round_or_none(value: Optional[float], ndigits: int = 2) -> Optional[float]:
    return None if value is None else round(value, ndigits)


class FlowAmounts:
    """One request's flow-row amounts in R: exposure map, payloads and rates read once (A5)."""

    def __init__(self, db, ctx):
        self.db, self.ctx = db, ensure_context(db, ctx)
        self.cny = self.ctx.currency == CNY
        self.unknown_reason: Optional[str] = None   # the request's first unknown row
        self.last_reason: Optional[str] = None      # the last row's, None when it was known
        self._assets: Optional[Dict[str, tuple]] = None
        self._natives: Optional[Dict[str, dict]] = None
        self._preloaded = False

    # ── rows ──────────────────────────────────────────────────────────────────
    def transaction(self, cny_amount: float, amount_net, currency) -> float:
        """A transaction row (basis T): the CNY magnitude unchanged in CNY, else native first."""
        self.last_reason = None
        if self.cny:
            return cny_amount
        return total_today_in_view(self.db, [(abs(float(amount_net)) if amount_net is not None else None,
                                              currency)], self.ctx)

    def fs_cash(self, info: dict) -> Optional[float]:
        """An FS-cash delta row (basis D, G5.3)."""
        self.last_reason = None
        if info["amount_cny"] is None:      # a covered month's tag without a stored balance (B76)
            return self._unknown(MISSING_VALUE)
        if self.cny:
            return info["amount_cny"]
        month = str(info["flow_date"])[:7]
        day = month_end(date.fromisoformat(month + "-01"), self.ctx.today)
        self._preload()
        asset = self._exposure_assets().get(info.get("asset_id"))
        if asset is None:
            converted = self.ctx.to_r(info["amount_cny"], CNY, day)
        else:
            delta = self._native_delta(asset[0], month, info.get("prev_month"))
            if delta is None:
                return self._unknown(MISSING_NATIVE)
            converted = self.ctx.to_r(delta, asset[1], day)
        if converted.reason is not None:
            return self._unknown(converted.reason)
        return round(converted.amount, 2)

    def dated(self, amount: float, currency: str, day: date) -> Optional[float]:
        """A dated flow the owner logged, at its own day's rate in every view (light-web-ledger.md §2.2)."""
        self.last_reason = None
        converted = self.ctx.to_r(amount, currency, min(day, self.ctx.today))
        return self._unknown(converted.reason) if converted.reason is not None else round(converted.amount, 2)

    def ledger_net(self, payload_json, month, cny_net: float) -> Optional[float]:
        """A ledger month's net (a tag on ``income_expense_monthly``; basis D, G5.1)."""
        self.last_reason = None
        if self.cny:
            return cny_net
        from src.services.ie_ledger import default_ie_column_mapping, payload_dict  # noqa: PLC0415 — lazy
        from src.services.ie_ledger_in_r import payload_in_r  # noqa: PLC0415
        from src.services.north_star_flows import _income_expense_net  # noqa: PLC0415 — cycle

        mapping = default_ie_column_mapping()
        converted, reason = payload_in_r(payload_dict(payload_json), mapping, month, self.ctx)
        return self._unknown(reason) if converted is None else _income_expense_net(converted, mapping)

    def row(self, source_table: str, info: dict) -> Optional[float]:
        """A candidate-universe row (``_candidate_universe``) in R."""
        if source_table == "fs_cash_delta":
            return self.fs_cash(info)
        return self.transaction(info["amount_cny"], info.get("amount_net"), info.get("currency"))

    def fields(self, amount: Optional[float]) -> dict:
        """The response keys of the row just converted: ``amount``, plus ``amount_reason`` when R
        made it unknown (an orphaned row's null amount carries none: its flag says why)."""
        if amount is None and self.last_reason:
            return {"amount": None, "amount_reason": self.last_reason}
        return {"amount": amount}

    def with_reason(self, body: dict, *parts: dict) -> dict:
        """``body`` plus ``unavailable_reason`` when a row of its sums (or of ``parts``, bodies already
        built this way) was unknown in R; absent otherwise, so the CNY body is unchanged."""
        reason = self.unknown_reason or next((p["unavailable_reason"] for p in parts if p.get("unavailable_reason")),
                                             None)
        return {**body, "unavailable_reason": reason} if reason else body

    # ── internals ─────────────────────────────────────────────────────────────
    def _unknown(self, reason: str) -> None:
        self.unknown_reason = self.unknown_reason or reason
        self.last_reason = reason
        return None

    def _exposure_assets(self) -> Dict[str, tuple]:
        """``{asset_id: (ExposureAsset, currency)}`` of the foreign estimate groups (never a name guess)."""
        if self._assets is None:
            from src.services.money import exposure  # noqa: PLC0415 — config file read once

            cfg = exposure.load_exposure()
            self._assets = {a.asset_id: (a, g.currency) for g in cfg.groups.values() for a in g.assets
                            if g.currency in CURRENCY_PAIRS}
        return self._assets

    def _preload(self) -> None:
        if self._preloaded:
            return
        from src.services.north_star_flows import FS_CASH_FLOW_FLOOR_MONTH  # noqa: PLC0415 — cycle

        first = date.fromisoformat(FS_CASH_FLOW_FLOOR_MONTH + "-01")
        pairs = {"USDCNY", *(CURRENCY_PAIRS[c] for _a, c in self._exposure_assets().values())}
        for pair in sorted(pairs):
            self.ctx.preload_rates(pair, first, self.ctx.today)
        self._preloaded = True

    def _payloads(self) -> Dict[str, dict]:
        """``{YYYY-MM: balance-sheet payload}``, read once on the first exposure row."""
        if self._natives is None:
            rows = self.db.execute("SELECT snapshot_date, payload FROM balance_sheet_monthly "
                                   "WHERE snapshot_date IS NOT NULL").fetchall()
            self._natives = {}
            for day, raw in rows:
                data = json.loads(raw) if isinstance(raw, str) else raw
                if isinstance(data, dict):
                    self._natives[str(day)[:7]] = data
        return self._natives

    def _native_at(self, asset, month: Optional[str]) -> Optional[float]:
        """The native balance at a month end (``returns_in_r.column_in_r``'s rule): a blank native is
        0 only while the CNY column is 0 too; one side zero and the other not is unknown."""
        if month is None:
            return 0.0  # the asset's first month: the implicit zero baseline of the CNY delta
        payload = self._payloads().get(month)
        if payload is None:
            return None
        cny, native = _number(payload.get(asset.cny_column)), _number(payload.get(asset.native_column))
        if native is None:
            return 0.0 if not cny else None
        return None if (not cny) != (native == 0) else native

    def _native_delta(self, asset, month: str, prev_month: Optional[str]) -> Optional[float]:
        now, before = self._native_at(asset, month), self._native_at(asset, prev_month)
        return None if now is None or before is None else now - before


def _number(value) -> Optional[float]:
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
