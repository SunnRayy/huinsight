"""Current holdings and the rebalanceable scope: one query, one filter (docs/api-specs/ratio-management.md R2).

``build_compass_allocation`` and the ratio service both read holdings here, so the Allocation report and the
investable denominator cannot drift apart. The rows are the latest of each asset (AGENTS.md Rule 3), never the
latest day of the table. Values stay as SQL returns them: the caller turns them into the served currency with
``value_in_r(ctx, holding.value_cny, holding.sums)``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, FrozenSet, List, Optional, Tuple

from src.services.money.holdings_value import r_sums_sql
from src.services.portfolio_helpers import get_display_name
from src.services.rebalanceable_filter import fetch_non_rebalanceable_asset_ids


@dataclass(frozen=True)
class RebalanceableScope:
    """What is outside the rebalanceable scope. The class names include their display names."""

    excluded_asset_ids: FrozenSet[str] = frozenset()
    excluded_classes: FrozenSet[str] = frozenset()

    def includes(self, asset_id: Any, top_class: Any, sub_class: Any) -> bool:
        return not (asset_id in self.excluded_asset_ids or top_class in self.excluded_classes
                    or sub_class in self.excluded_classes)


@dataclass(frozen=True)
class ActiveHolding:
    asset_id: str
    top_class: str                 # "Unclassified" when the asset has no class
    sub_class: str                 # "Other" when the asset has no class
    value_cny: Any                 # SUM(market_value), None when no row has a value
    sums: Tuple[Any, ...]          # the ``r_sums_sql`` columns, empty in the CNY view
    snapshot_date: Optional[date]
    asset_class: Optional[str]     # as registered, None when unregistered or unclassified


def load_rebalanceable_scope(db: Any) -> RebalanceableScope:
    """A failed read raises: an empty scope would count property and insurance as investable."""
    excluded_ids = fetch_non_rebalanceable_asset_ids(db)
    rows = db.execute("SELECT name FROM taxonomy_classes WHERE is_rebalanceable = FALSE").fetchall()
    names = {row[0] for row in rows if row[0]}
    names.update({get_display_name(name) for name in names})
    return RebalanceableScope(frozenset(excluded_ids), frozenset(names))


def fetch_active_holdings(db: Any, ctx: Any) -> List[ActiveHolding]:
    """Every asset's latest non-shadow holding, in and out of scope, sold ones at value 0 included."""
    rows = db.execute(
        f"""
        WITH latest_per_asset AS (
            SELECT asset_id, MAX(snapshot_date) AS latest_date
            FROM holdings
            WHERE is_shadow = FALSE
            GROUP BY asset_id
        )
        SELECT
            h.asset_id,
            COALESCE(parent_tc.name, tc.name, r.asset_class, 'Unclassified') AS top_class,
            COALESCE(tc.name, r.asset_class, 'Other') AS sub_class,
            MAX(h.snapshot_date) AS snapshot_date,
            MAX(r.asset_class) AS registered_class,
            SUM(h.market_value) AS val{r_sums_sql(ctx)}
        FROM holdings h
        JOIN latest_per_asset lpa
            ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
        LEFT JOIN asset_registry r ON h.asset_id = r.canonical_id
        LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
        LEFT JOIN taxonomy_classes parent_tc ON tc.parent_id = parent_tc.id
        WHERE h.is_shadow = FALSE
        GROUP BY 1, 2, 3
        """
    ).fetchall()
    return [ActiveHolding(asset_id=row[0], top_class=str(row[1] or "Unclassified"), sub_class=str(row[2] or "Other"),
                          snapshot_date=row[3], asset_class=row[4], value_cny=row[5], sums=tuple(row[6:]))
            for row in rows]
