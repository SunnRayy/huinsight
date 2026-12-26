"""Currency-effect fields on the existing P&L endpoints (docs/api-specs/fx-effect.md A6).

Nothing is re-derived here: the summary takes the period-``all`` total of
``compute_fx_effect`` and the per-asset surfaces (gains, WealthOS, by-class) take its
asset rows (A2, the remainder on ``CASH_USD``). The engine runs in the request's reporting
currency R (``ctx``, fx-effect.md A10.9): a USD reader's currency effect is computed, never the
CNY figure divided by a rate. The added fields are ``fx_effect`` (in R, positive = gain),
``fx_effect_reason`` (set when it is ``null``) and ``total_including_fx`` (the row's lifetime
P&L in R + ``fx_effect``).

Per asset, in this order (A10.9): a not-included fund (QDII, A9.10) is ``null`` /
``not_included``; an asset with an effect row takes it; an asset whose exposure currency
(A10.1, from the config: a workbook USD deposit stored as CNY is USD) is R is a measured ``0``;
anything else is ``null`` / ``not_configured``. In the CNY view this is exactly Phase 1. Only
period ``all`` is defined: another period is ``null`` / ``period_not_supported``.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, FrozenSet, Iterable, Optional, Tuple

from src.services.fx_effect.methods import NOT_CONFIGURED, NOT_INCLUDED, PERIOD_NOT_SUPPORTED, r2

logger = logging.getLogger(__name__)

Effect = Tuple[Optional[float], Optional[str]]  # (fx_effect, reason when null)


def _plus(lifetime: Optional[float], fx: Optional[float]) -> Optional[float]:
    if lifetime is None or fx is None:
        return None
    return r2(float(lifetime) + float(fx))


def _fields(fx: Optional[float], reason: Optional[str], lifetime: Optional[float]) -> dict:
    return {"fx_effect": fx, "fx_effect_reason": None if fx is not None else reason,
            "total_including_fx": _plus(lifetime, fx)}


def summary_fields(db, *, lifetime: Optional[float], all_time: bool, cfg=None,
                   today: Optional[date] = None, ctx=None) -> dict:
    """``/performance/summary``: the total currency effect, period ``all``.

    A total that is not complete (a group unknown) is ``null`` with that group's reason:
    a partial sum shown as the total would be a fabricated figure.
    """
    if not all_time:
        return _fields(None, PERIOD_NOT_SUPPORTED, lifetime)
    try:
        from src.services.fx_effect.engine import compute_fx_effect
        response = compute_fx_effect(db, period="all", group_by="account", cfg=cfg, today=today,
                                     ctx=ctx)
    except Exception as exc:  # inputs absent (pre-DCY DB): unknown, never 0
        logger.warning("summary fx_effect unavailable (%s)", type(exc).__name__, exc_info=True)
        return _fields(None, NOT_CONFIGURED, lifetime)
    total = response["total"]
    if total["currency_effect"] is not None and total["complete"]:
        return _fields(total["currency_effect"], None, lifetime)
    reasons = [r["reason"] for r in response["rows"] if r["currency_effect"] is None and r["reason"]]
    return _fields(None, total["reason"] or (reasons[0] if reasons else NOT_CONFIGURED), lifetime)


@dataclass(frozen=True)
class AssetEffects:
    """Period-``all`` currency effect per asset, as the P&L surfaces look it up."""

    rows: Dict[str, Effect]
    not_included: FrozenSet[str] = frozenset()
    unavailable: Optional[str] = None  # one reason for every asset (period, failure)
    reporting: str = "CNY"                                   # the served R
    exposure: Dict[str, str] = field(default_factory=dict)   # config overrides (A10.1)

    def effect(self, asset_id: str, currency: Optional[str]) -> Effect:
        if self.unavailable:
            return None, self.unavailable
        if asset_id in self.not_included:
            return None, NOT_INCLUDED
        if asset_id in self.rows:
            return self.rows[asset_id]
        if self.exposure.get(asset_id, (currency or "CNY").upper()) == self.reporting:
            return 0.0, None  # a measured zero: no currency risk for a reader in R
        return None, NOT_CONFIGURED

    def fields(self, asset_id: str, currency: Optional[str], lifetime: Optional[float]) -> dict:
        fx, reason = self.effect(asset_id, currency)
        return _fields(fx, reason, lifetime)


def asset_effects(db, *, all_time: bool = True, cfg=None,
                  today: Optional[date] = None, ctx=None) -> AssetEffects:
    """One ``compute_fx_effect(period='all', group_by='asset')`` per request, in R."""
    if not all_time:
        return AssetEffects({}, unavailable=PERIOD_NOT_SUPPORTED)
    try:
        from src.services.fx_effect.engine import _exposure, compute_fx_effect, not_included_values
        from src.services.fx_effect.inputs import Inputs
        today = today or date.today()
        cfg = _exposure(db, cfg)
        response = compute_fx_effect(db, period="all", group_by="asset", cfg=cfg, today=today,
                                     ctx=ctx)
        excluded = frozenset(not_included_values(Inputs(db, cfg, today)))
        exposure = {a.asset_id: g.currency for g in cfg.groups.values() for a in g.assets}
    except Exception as exc:  # inputs absent (pre-DCY DB): unknown, never 0
        logger.warning("asset fx_effect unavailable (%s)", type(exc).__name__, exc_info=True)
        return AssetEffects({}, unavailable=NOT_CONFIGURED)
    rows: Dict[str, Effect] = {}
    for row in response["rows"]:
        value, reason = row["currency_effect"], row["reason"]
        key = row["key"]
        if key in rows:  # the same asset in two groups: unknown if either is
            prev, prev_reason = rows[key]
            rows[key] = (None, prev_reason or reason) if prev is None or value is None \
                else (r2(prev + value), None)
        else:
            rows[key] = (value, reason if value is None else None)
    return AssetEffects(rows, excluded, reporting=response["reporting_currency"], exposure=exposure)


def class_fields(members: Iterable[Effect], lifetime: Optional[float]) -> dict:
    """By-class row: Σ its assets' effects; ``null`` if any member is ``null`` other than
    ``not_included`` (those are left out); every member not included → ``not_included``.
    """
    total, reason, counted = 0.0, None, 0
    for fx, why in members:
        if fx is None and why == NOT_INCLUDED:
            continue
        counted += 1
        if fx is None:
            reason = reason or why or NOT_CONFIGURED
        else:
            total += fx
    if reason is not None:
        return _fields(None, reason, lifetime)
    if counted == 0:
        return _fields(None, NOT_INCLUDED, lifetime)
    return _fields(r2(total), None, lifetime)
