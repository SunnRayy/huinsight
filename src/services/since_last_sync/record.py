"""What each sync records for "since last sync" (docs/api-specs/since-last-sync.md A3.1).

``annotate_snapshot`` adds ``top_class`` and ``rebalanceable`` to every asset of a sync's
``fx_snapshot``. ``rebalanceable`` answers "does this asset count in ``metrics.rebalanceable``?" by
the headline-metrics rule itself (guardrail 3): ``fetch_non_rebalanceable_asset_ids`` plus the
name filter of ``pnl.aggregate.is_excluded_value``, on the same ``compute_portfolio_pnl`` assets.
An asset outside that portfolio gets the same rule on its taxonomy class. Never the bare
``taxonomy_classes.is_rebalanceable``.
"""
from __future__ import annotations

from datetime import date
from typing import Dict, Iterable, Optional


def scope_flags(db, asset_ids: Iterable[str], portfolio_assets=None,
                excluded_ids: Optional[set] = None) -> Dict[str, dict]:
    """``{asset_id: {"top_class", "rebalanceable"}}`` by the headline-metrics rule."""
    from src.services.fx_effect.inputs import Inputs
    from src.services.pnl.aggregate import is_excluded_value
    from src.services.portfolio_helpers import is_non_balanceable_class
    from src.services.rebalanceable_filter import fetch_non_rebalanceable_asset_ids

    ids = sorted({a for a in asset_ids if a})
    if excluded_ids is None:
        excluded_ids = fetch_non_rebalanceable_asset_ids(db, strict=False)
    by_id = {a.asset_id: a for a in (portfolio_assets or [])}
    missing = [a for a in ids if a not in by_id]
    classes = Inputs(db, None, date.today()).classes(missing) if missing else {}
    out: Dict[str, dict] = {}
    for aid in ids:
        asset = by_id.get(aid)
        if asset is not None:
            out[aid] = {"top_class": asset.top_class,
                        "rebalanceable": not is_excluded_value(asset, excluded_ids, True)}
            continue
        sub, top = classes.get(aid, (None, "Unclassified"))
        excluded = aid in excluded_ids or is_non_balanceable_class(top) or (
            sub is not None and is_non_balanceable_class(sub))
        out[aid] = {"top_class": top, "rebalanceable": not excluded}
    return out


def annotate_snapshot(db, snapshot: dict, portfolio_assets=None) -> dict:
    """``snapshot`` with ``top_class`` and ``rebalanceable`` on every asset (in place, returned)."""
    assets = snapshot.get("assets") or {}
    flags = scope_flags(db, assets.keys(), portfolio_assets)
    for aid, entry in assets.items():
        if isinstance(entry, dict) and aid in flags:
            entry.update(flags[aid])
    return snapshot
