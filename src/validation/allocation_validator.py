"""Validate allocation drift for rebalanceable assets."""

from dataclasses import dataclass
from typing import List, Optional
from src.database.connector import DatabaseConnector
from src.services.allocation_targets import load_active_profile_targets


@dataclass
class AllocationDrift:
    """Details of allocation drift."""
    asset_class: str
    asset_subclass: Optional[str]
    current_pct: float
    target_pct: float
    drift_pct: float
    recommendation: str  # 'reduce', 'add', 'hold'


def validate_allocations(
    connector: DatabaseConnector,
    threshold_pct: float = 5.0
) -> List[AllocationDrift]:
    """
    Validate current allocations against targets for rebalanceable assets.

    Args:
        connector: Database connector
        threshold_pct: Minimum drift % to flag

    Returns:
        List of AllocationDrift for assets exceeding threshold
    """
    targets = load_active_profile_targets(connector, include_non_rebalanceable=False)
    if not targets.has_targets:
        return []

    results = connector.execute("""
        SELECT
            ca.asset_class,
            ca.asset_subclass,
            ca.current_pct
        FROM current_allocations ca
        WHERE ca.is_rebalanceable = TRUE
        AND ca.snapshot_date = (SELECT MAX(snapshot_date) FROM current_allocations)
    """).fetchall()

    drifts = []

    for asset_class, asset_subclass, current_pct in results:
        if asset_class not in targets.sub_targets or current_pct is None:
            continue
        cur_pct = float(current_pct)
        target_pct = targets.sub_targets[asset_class]
        drift_pct = cur_pct - target_pct

        if abs(drift_pct) >= threshold_pct:
            recommendation = 'reduce' if drift_pct > 0 else 'add'

            drifts.append(AllocationDrift(
                asset_class=asset_class,
                asset_subclass=asset_subclass,
                current_pct=cur_pct,
                target_pct=target_pct,
                drift_pct=drift_pct,
                recommendation=recommendation
            ))

    return drifts
