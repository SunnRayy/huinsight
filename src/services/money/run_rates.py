"""The sync's run rates: resolve once, fall back, record (docs/api-specs/native-values.md A3, A5).

One ``RunRates`` per sync (``SyncResult.run_rates``, resolved at the start of P2); a writer
outside a sync resolves its own once per call with ``ensure_run_rates``. Conversion itself is
``fx.convert_row``.
"""
from __future__ import annotations

import logging
from typing import List, Optional, Tuple

from src.services.money import fx
from src.services.money.fx import RunRate, RunRates

logger = logging.getLogger(__name__)


def fallback_run_rates() -> RunRates:
    """The configured fallback for every pair (``resolve_run_rates``' last tier), no DB needed."""
    from src.data_manager.currency_converter import get_default_rate

    return RunRates({p: RunRate(p, get_default_rate(p), None, "config", "config_fallback")
                     for p in fx.PAIRS})


def ensure_run_rates(db, rates: Optional[RunRates] = None) -> RunRates:
    """``rates`` when given (inside a sync); otherwise resolve once for this call (native-values A3).

    A writer outside a sync (API refresh, scheduler, import adapter) calls this once per call.
    When resolving itself fails (no ``fx_daily`` table, a closed connection), the configured
    fallback is used and says so through its basis — the same last tier as ``resolve_run_rates``.
    """
    if rates is not None:
        return rates
    try:
        return fx.resolve_run_rates(db)
    except Exception as exc:
        logger.warning("Run rates could not be resolved (%s); using the configured fallback",
                       type(exc).__name__)
        return fallback_run_rates()


def _label(run: RunRate) -> str:
    if run.basis == "config_fallback":
        return "configured fallback"
    return "live" if run.source.startswith(fx.LIVE_PREFIX) else run.source


def fx_used(rates: Optional[RunRates]) -> Optional[dict]:
    """JSON-ready record of a sync's run rates (``metrics.fx_used``, native-values A5)."""
    if rates is None:
        return None
    return {pair: {"rate": run.rate, "date": run.date.isoformat() if run.date else None,
                   "source": run.source, "basis": run.basis}
            for pair, run in sorted(rates.rates.items())}


def run_rate_messages(rates: RunRates) -> Tuple[str, List[str]]:
    """The sync's info line and warning lines for its run rates (native-values A5)."""
    parts, warnings = [], []
    for pair in fx.PAIRS:
        run = rates.rates.get(pair)
        if run is None:
            continue
        name = f"{pair[:3]}/{pair[3:]}"
        when = run.date.isoformat() if run.date else "no date"
        parts.append(f"{name} {run.rate:.4f} ({when}, {_label(run)})")
        if run.basis == "stale":
            warnings.append(f"FX for this sync: {name} has no rate for today; using the stored "
                            f"rate of {when} ({run.rate:.4f}, {run.source})")
        elif run.basis == "config_fallback":
            warnings.append(f"FX for this sync: {name} has no stored rate; using the configured "
                            f"fallback {run.rate:.4f} (rate date unknown)")
    return "FX for this sync: " + "; ".join(parts), warnings
