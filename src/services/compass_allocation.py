from __future__ import annotations

from datetime import date, timedelta
import logging
from typing import Any, Optional

from src.services.allocation_targets import load_active_profile_targets
from src.services.decision_definitions import _columns as _table_columns
from src.services.money.holdings_value import plus, round2, share_pct, sort_key, value_in_r
from src.services.money.reporting import ReportingContext, ensure_context
from src.services.rebalanceable_holdings import RebalanceableScope, fetch_active_holdings, load_rebalanceable_scope

logger = logging.getLogger(__name__)

# Asset-class display names come from portfolio_helpers, which owns the single
# definition. This module used to carry a verbatim copy of the 36-entry table —
# two copies of one table that must agree, which is the shape this codebase
# keeps getting caught by. Re-exported here because callers import
# `get_display_name` from this module.
from src.services.portfolio_helpers import DISPLAY_MAP, get_display_name  # noqa: F401


def _compute_pending_overlay(
    db: Any, sub_to_parent: dict[str, str], ctx: Optional[ReportingContext] = None,
) -> tuple[dict[str, float], int]:
    """Query trade_logs for pending/pending_window trades and compute per-top-class deltas in R.

    Returns:
        class_deltas: dict mapping top-class display name → net delta in the served currency R
            (Buy=+, Sell=-); None for a class with a trade whose amount in R is unknown
        pending_count: total number of pending trades processed

    Rules:
        - Only verification_status IN ('pending', 'pending_window') — verified trades are
          already in holdings and must NOT be included (no double-counting).
        - Amount computed as: trade.amount if available, else quantity * price.
        - CNY view: USD trades converted to CNY at the request's stored today rate
          (``ctx.usd_cny_today()``, money-conversion-layer.md A5 row 6).
        - Other views: the native trade amount → R at today's rate,
          ``ctx.to_r(amount, trade_currency)`` (money-conversion-layer.md §A9 item 9).
        - Asset class resolved via asset_registry → taxonomy_classes (same join as builder).
        - Uses taxonomy_classes.is_rebalanceable (Rule 7) — no write to DB.
    """
    try:
        tl_cols = _table_columns(db, "trade_logs")
        h_cols = _table_columns(db, "holdings")
        ar_cols = _table_columns(db, "asset_registry")
        cur_legs = ["NULLIF(TRIM(tl.currency), '')"]
        if {"asset_id", "currency", "snapshot_date"} <= h_cols:
            shadow_ord = "COALESCE(_ch.is_shadow, FALSE) ASC, " if "is_shadow" in h_cols else ""
            cur_legs.append(
                f"(SELECT NULLIF(TRIM(_ch.currency), '') FROM holdings _ch "
                f"WHERE _ch.asset_id = tl.asset_id AND NULLIF(TRIM(_ch.currency), '') IS NOT NULL "
                f"ORDER BY {shadow_ord}_ch.snapshot_date DESC LIMIT 1)"
            )
        if "base_currency" in ar_cols:
            if "asset_id" in h_cols:
                cur_legs.append(
                    "CASE WHEN NOT EXISTS (SELECT 1 FROM holdings _che WHERE _che.asset_id = tl.asset_id) "
                    "THEN NULLIF(TRIM(r.base_currency), '') END"
                )
            else:
                cur_legs.append("NULLIF(TRIM(r.base_currency), '')")
        currency_expr = cur_legs[0] if len(cur_legs) == 1 else f"COALESCE({', '.join(cur_legs)})"
        extra_filters: list[str] = []
        query_params: list[Any] = []
        # Exclude already-linked trades: a fill matched to a broker transaction is already
        # reflected in synced holdings and must never be double-counted in the overlay.
        if "linked_transaction_id" in tl_cols:
            extra_filters.append("AND tl.linked_transaction_id IS NULL")
        # Already-judged trades are no longer provisional.
        if "verdict" in tl_cols:
            extra_filters.append("AND tl.verdict IS NULL")
        # Bound provisional overlay to recent unsettled trades so ancient pre-2026-04-11
        # pending rows (intentionally skipped by _mark_stale_pending_as_unmatched) never
        # inflate current holdings. Uses date.today() so freeze_clock tests stay hermetic.
        if "log_date" in tl_cols:
            extra_filters.append("AND tl.log_date >= ?")
            query_params.append(date.today() - timedelta(days=30))
        extra_where = "\n              ".join(extra_filters)
        sql = f"""
            SELECT
                tl.asset_id,
                tl.action,
                tl.quantity,
                tl.price,
                tl.amount,
                {currency_expr},
                COALESCE(parent_tc.name, tc.name, r.asset_class, 'Unclassified') AS top_class,
                COALESCE(tc.name, r.asset_class, 'Other') AS sub_class
            FROM trade_logs tl
            LEFT JOIN asset_registry r ON tl.asset_id = r.canonical_id
            LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
            LEFT JOIN taxonomy_classes parent_tc ON tc.parent_id = parent_tc.id
            WHERE tl.verification_status IN ('pending', 'pending_window')
              {extra_where}
            """
        pending_rows = (
            db.execute(sql, query_params).fetchall()
            if query_params
            else db.execute(sql).fetchall()
        )
    except Exception:
        logger.exception("compass_allocation: failed to query pending trade_logs; skipping overlay")
        return {}, 0

    if not pending_rows:
        return {}, 0

    # Lazy-load FX rate only when there are pending USD trades
    usd_cny_rate: float | None = None
    rctx = ensure_context(db, ctx)

    class_deltas: dict[str, float] = {}
    pending_count = 0

    for row in pending_rows:
        if len(row) < 8:
            continue
        asset_id, action, quantity, price, amount, currency, top_class, sub_class = row[:8]

        # Compute trade amount in native currency
        native_amount: float = 0.0
        if amount is not None and float(amount) != 0.0:
            native_amount = abs(float(amount))
        elif quantity is not None and price is not None:
            native_amount = abs(float(quantity)) * abs(float(price))

        if native_amount == 0.0:
            logger.warning(
                "compass_allocation: pending trade for asset_id=%s has no usable amount; skipping",
                asset_id,
            )
            continue

        # Convert to R: the CNY view as before, other views native first (§A9 item 9)
        trade_currency = str(currency or "CNY").upper()
        if rctx.currency != "CNY":
            native_amount = rctx.to_r(native_amount, trade_currency).amount
        elif trade_currency == "USD":
            if usd_cny_rate is None:
                # Newest stored row; the configured fallback when none is stored.
                usd_cny_rate = rctx.usd_cny_today()
            native_amount *= usd_cny_rate

        top_class_str = str(top_class or "Unclassified")
        top_class_display = get_display_name(top_class_str)

        action_str = str(action or "").upper()
        if action_str in ("BUY", "LONG"):
            delta = native_amount
        elif action_str in ("SELL", "SHORT"):
            delta = None if native_amount is None else -native_amount
        else:
            logger.warning(
                "compass_allocation: unknown trade action=%s for asset_id=%s; skipping",
                action,
                asset_id,
            )
            continue

        class_deltas[top_class_display] = plus(class_deltas.get(top_class_display, 0.0), delta)
        pending_count += 1

    return class_deltas, pending_count


def build_compass_allocation(
    db: Any,
    include_non_rebalanceable: bool = False,
    include_pending: bool = False,
    *,
    ctx: Optional[ReportingContext] = None,
) -> list[dict[str, Any]] | dict[str, Any]:
    """Allocation rows in the served currency R (row ``currency`` = R; values native first,
    money-conversion-layer.md §A9 items 2, 7; unknown values are None, never 0)."""
    ctx = ensure_context(db, ctx)
    cur = ctx.currency
    profile_targets = load_active_profile_targets(
        db, include_non_rebalanceable=include_non_rebalanceable
    )
    sub_targets = profile_targets.sub_targets
    top_targets = profile_targets.top_targets
    sub_to_parent = profile_targets.sub_to_parent
    non_rebalanceable_classes = profile_targets.non_rebalanceable_classes
    name_cn = profile_targets.name_cn

    scope = RebalanceableScope() if include_non_rebalanceable else load_rebalanceable_scope(db)

    hierarchy: dict[str, dict[str, Any]] = {}
    total_net_worth = 0.0
    total_reason: Optional[str] = None

    for holding in fetch_active_holdings(db, ctx):
        top_class, sub_class = holding.top_class, holding.sub_class
        if not scope.includes(holding.asset_id, top_class, sub_class):
            continue
        part = value_in_r(ctx, holding.value_cny, holding.sums)
        value = float(part.value or 0.0) if part.known else None
        hierarchy.setdefault(top_class, {"val": 0.0, "currency": cur, "children": {}})
        hierarchy[top_class]["val"] = plus(hierarchy[top_class]["val"], value)
        child = hierarchy[top_class]["children"].setdefault(sub_class, {"val": 0.0, "currency": cur})
        child["val"] = plus(child["val"], value)
        total_net_worth = plus(total_net_worth, value)
        if part.reason is not None:  # the first reason a part was unknown, kept with every sum it made unknown
            hierarchy[top_class].setdefault("reason", part.reason)
            child.setdefault("reason", part.reason)
            total_reason = total_reason or part.reason

    for sub_key in sub_targets:
        parent = sub_to_parent.get(sub_key)
        if not include_non_rebalanceable and (
            sub_key in non_rebalanceable_classes or parent in non_rebalanceable_classes
        ):
            continue
        if parent and parent not in non_rebalanceable_classes:
            hierarchy.setdefault(parent, {"val": 0.0, "currency": cur, "children": {}})
            hierarchy[parent]["children"].setdefault(sub_key, {"val": 0.0, "currency": cur})
        elif sub_key not in hierarchy:
            hierarchy.setdefault(sub_key, {"val": 0.0, "currency": cur, "children": {}})

    all_top_keys = set(hierarchy.keys())
    target_scale = profile_targets.rescale_factor()

    response: list[dict[str, Any]] = []
    for top_key in all_top_keys:
        top_data = hierarchy.get(top_key, {"val": 0.0, "currency": cur, "children": {}})
        has_target = top_key in top_targets
        target_pct_val = float(top_targets[top_key]) * target_scale if has_target else 0.0
        target_info = {"target": target_pct_val, "tolerance": 5.0}

        current_pct = share_pct(top_data["val"], total_net_worth)
        drift_pct = None if current_pct is None else current_pct - target_info["target"]
        status = "within_range" if current_pct is not None else "unknown"
        if current_pct is None:
            pass  # a share of an unknown value (USD view, missing native): no status
        elif not has_target:
            # No target was ever set for this class. That is not the same fact
            # as "the target is 0%", and reporting it as one is what made a
            # fresh install flag 100% of a sensible portfolio as over target.
            # Drift against a target nobody set is not a number, so it is not
            # reported as one — see the `has_target` note on the payload below.
            status = "no_target"
            drift_pct = 0.0
        elif abs(drift_pct) > target_info["tolerance"]:
            status = "over" if drift_pct > 0 else "under"

        response.append(
            {
                "asset_class": get_display_name(top_key),
                "class_name": top_key,
                "class_name_cn": name_cn.get(top_key),
                "current_value": round2(top_data["val"]),
                "currency": cur,
                "current_pct": round2(current_pct),
                "target_pct": round(target_info["target"], 2),
                "drift_pct": round2(drift_pct),
                "tolerance_pct": target_info["tolerance"],
                "status": status,
                # `target_pct` and `drift_pct` stay numeric on the wire even
                # when no target exists, because every consumer formats them
                # unconditionally and a null would crash the report rather than
                # explain it. `has_target` is the field that carries the truth:
                # when it is False the two numbers above are placeholders and
                # must be rendered as "—", never as 0.00%.
                "has_target": has_target,
                "is_top_level": True,
                "parent_class": None,
            }
        )
        if current_pct is None:  # why the share is unknown (never a guess: the part's own reason)
            response[-1]["current_pct_reason"] = top_data.get("reason") or total_reason

        sorted_children = sorted(
            top_data["children"].items(),
            key=lambda item: sort_key(item[1]["val"]),
            reverse=True,
        )
        for sub_key, sub_data in sorted_children:
            if sub_key == top_key and len(top_data["children"]) == 1:
                continue

            sub_has_target = sub_key in sub_targets
            sub_target_info = {
                "target": float(sub_targets.get(sub_key, 0.0)) * target_scale,
                "tolerance": 5.0,
            }
            sub_current_pct = share_pct(sub_data["val"], total_net_worth)
            sub_drift_pct = None if sub_current_pct is None else sub_current_pct - sub_target_info["target"]
            sub_status = "within_range" if sub_current_pct is not None else "unknown"
            if sub_current_pct is None:
                pass
            elif not sub_has_target:
                sub_status = "no_target"
                sub_drift_pct = 0.0
            elif abs(sub_drift_pct) > sub_target_info["tolerance"]:
                sub_status = "over" if sub_drift_pct > 0 else "under"

            response.append(
                {
                    "asset_class": get_display_name(sub_key),
                    "class_name": sub_key,
                    "class_name_cn": name_cn.get(sub_key),
                    "current_value": round2(sub_data["val"]),
                    "currency": cur,
                    "current_pct": round2(sub_current_pct),
                    "target_pct": round(sub_target_info["target"], 2),
                    "drift_pct": round2(sub_drift_pct),
                    "tolerance_pct": sub_target_info["tolerance"],
                    "status": sub_status,
                    "has_target": sub_has_target,
                    "is_top_level": False,
                    "parent_class": get_display_name(top_key),
                }
            )
            if sub_current_pct is None:
                response[-1]["current_pct_reason"] = sub_data.get("reason") or total_reason

    final_list: list[dict[str, Any]] = []
    parents = [row for row in response if row["is_top_level"]]
    parents.sort(key=lambda row: sort_key(row["current_pct"]), reverse=True)
    for parent in parents:
        final_list.append(parent)
        children = [row for row in response if not row["is_top_level"] and row["parent_class"] == parent["asset_class"]]
        children.sort(key=lambda row: sort_key(row["current_pct"]), reverse=True)
        final_list.extend(children)

    # Return the plain list (byte-for-byte identical to prior behavior) unless the caller
    # EXPLICITLY opted into the provisional overlay. Strict `is not True` guards against the
    # common footgun of a FastAPI Query(default=False) object (truthy!) leaking in when the
    # route function is invoked directly rather than through HTTP — that must not silently
    # flip the return shape to an envelope. See /compass/markdown direct call + tests.
    if include_pending is not True:
        return final_list

    # ── Provisional overlay ──────────────────────────────────────────────────
    # Query pending/pending_window trade_logs and compute per-top-class CNY deltas.
    # sub_to_parent is already built above and passed here for asset-class resolution.
    class_deltas, pending_count = _compute_pending_overlay(db, sub_to_parent, ctx)

    # Compute provisional total net worth (base + net Buy/Sell deltas across all classes)
    total_delta = 0.0
    for class_delta in class_deltas.values():
        total_delta = plus(total_delta, class_delta)
    provisional_total = plus(total_net_worth, total_delta)

    # Annotate each row with provisional fields
    for row in final_list:
        asset_class_key = row["asset_class"]
        # Only top-level classes receive the provisional delta directly; sub-classes
        # inherit proportionally from their parent (see note below).
        # For simplicity and correctness: provisional delta is tracked at top-class level
        # and applied to each row by asset_class display name.
        delta = class_deltas.get(asset_class_key, 0.0)
        prov_value = plus(row["current_value"], delta)
        prov_pct = share_pct(prov_value, provisional_total)
        row["provisional_value"] = round2(prov_value)
        row["provisional_pct"] = round2(prov_pct)
        row["provisional_delta"] = round2(delta)

    return {
        "allocation": final_list,
        "meta": {
            "pending_trade_count": pending_count,
            "is_provisional": True,
        },
    }
