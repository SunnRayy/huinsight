"""What dated flows change in the contribution report of one asset (light-web-ledger.md §2.2 item 7). Reads only."""
from __future__ import annotations

from typing import Any, Dict, Optional

from src.services.light_ledger.flow_feed import FlowFeed


def before_after_impact(db, asset_id: str, ctx=None) -> Optional[Dict[str, Any]]:
    """The asset's contributions from its tagged balance changes, and what they are once its dated flows count
    from the opening month on. None when it had no tag, or has no opening. In the currency of ``ctx`` (CNY).

    A total with an amount that has no stored rate is None with ``reason``, never a partial sum."""
    from src.services.money.reporting import ensure_context
    from src.services.north_star_flows import _parse_fs_cash_key, fs_cash_flow_candidates
    from src.services.north_star_flows_in_r import FlowAmounts

    feed, ctx = FlowFeed(db), ensure_context(db, ctx)
    tracked = feed.tracking.get(asset_id)
    if tracked is None:
        return None
    tags = []
    for key, classification in db.execute(
            "SELECT source_row_key, classification FROM cash_flow_tags "
            "WHERE source_table = 'fs_cash_delta'").fetchall():
        parsed = _parse_fs_cash_key(key)
        if parsed is not None and parsed["asset_id"] == asset_id:
            tags.append((parsed["month"], key, classification))
    if not tags:
        return None

    amounts, candidates = FlowAmounts(db, ctx), fs_cash_flow_candidates(db, include_replaced=True)
    prior, projected, reason = 0.0, 0.0, None
    for month, key, classification in tags:
        info = candidates.get(("fs_cash_delta", key))
        if classification != "external_contribution" or info is None:      # not in the report today either
            continue
        value = amounts.fs_cash(info)
        if value is None:
            reason = amounts.last_reason or "missing_rate"
            continue
        prior += value
        projected += 0.0 if feed.replaces(asset_id, month) else value
    for flow in (f for f in feed.external_flows() if f.asset_id == asset_id):
        value = amounts.dated(flow.amount, flow.currency, flow.day)
        if value is None:
            reason = amounts.last_reason or "missing_rate"
            continue
        projected += value
    replaced = sorted(m for m, _, _ in tags if feed.replaces(asset_id, m))
    return {"currency": ctx.currency, "opening_month": f"{tracked.opening.day:%Y-%m}",
            "historical_tags_preserved": len(tags) - len(replaced), "replaced_months": replaced,
            "prior_contribution_total": None if reason else round(prior, 2),
            "projected_contribution_total": None if reason else round(projected, 2), "reason": reason}
