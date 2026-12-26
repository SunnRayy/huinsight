"""Canonical active risk-profile target loader (B59 consolidation)."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Optional

import duckdb

from src.services.portfolio_helpers import get_display_name
from src.services.rebalanceable_holdings import load_rebalanceable_scope

logger = logging.getLogger(__name__)
_SCHEMA_ERRORS = (duckdb.BinderException, duckdb.CatalogException)


@dataclass(frozen=True)
class ActiveProfileTargets:
    profile_id: Optional[int]
    profile_name: Optional[str]
    has_targets: bool
    sub_targets: dict[str, float]
    top_targets: dict[str, float]
    included_target_total: float
    excluded_target_total: float
    sub_to_parent: dict[str, str]
    non_rebalanceable_classes: frozenset[str]
    name_cn: dict[str, str]
    name_en: dict[str, str]

    def rescale_factor(self) -> float:
        return 100.0 / self.included_target_total if (self.excluded_target_total > 0 and self.included_target_total > 0) else 1.0

    def top_targets_with_zero_parents(self) -> dict[str, float]:
        out = dict(self.top_targets)
        for sub_key in sorted(self.sub_targets):
            out.setdefault(self.sub_to_parent.get(sub_key, sub_key), 0.0)
        return out


def _table_columns(db: Any, table_name: str) -> set[str]:
    try:
        rows = db.execute(f"PRAGMA table_info('{table_name}')").fetchall()
    except Exception:
        return set()
    return {str(r[1]).lower() for r in rows if r and len(r) > 1 and r[1]}


def _load_excluded_classes(db: Any) -> frozenset[str]:
    try:
        return load_rebalanceable_scope(db).excluded_classes
    except _SCHEMA_ERRORS:
        logger.warning("allocation_targets: load_rebalanceable_scope schema fallback", exc_info=True)
        try:
            rows = db.execute("SELECT name FROM taxonomy_classes WHERE is_rebalanceable = FALSE").fetchall()
            names = {str(r[0]) for r in rows if r and r[0]}
            names.update({get_display_name(n) for n in names})
            return frozenset(names)
        except _SCHEMA_ERRORS:
            logger.warning("allocation_targets: taxonomy is_rebalanceable missing; excluding none", exc_info=True)
            return frozenset()


def _load_class_names(db: Any) -> tuple[dict[str, str], dict[str, str]]:
    tc_cols = _table_columns(db, "taxonomy_classes")
    out: list[dict[str, str]] = [{}, {}]
    for idx, col in enumerate(("name_cn", "name_en")):
        if col not in tc_cols:
            continue
        try:
            out[idx] = {
                str(r[0]): str(r[1]).strip()
                for r in db.execute(f"SELECT name, {col} FROM taxonomy_classes").fetchall()
                if r and len(r) >= 2 and r[0] and r[1] and str(r[1]).strip()
            }
        except Exception:
            logger.warning("allocation_targets: failed to load taxonomy %s", col, exc_info=True)
    return out[0], out[1]


def _resolve_active_profile(db: Any, active_rows: list[Any]) -> tuple[Optional[int], Optional[str]]:
    rp_cols = _table_columns(db, "risk_profiles")
    if "id" in rp_cols:
        col = "name" if "name" in rp_cols else "NULL"
        try:
            row = db.execute(f"SELECT id, {col} FROM risk_profiles WHERE is_active = TRUE ORDER BY id ASC LIMIT 1").fetchone()
            return (None, None) if (not row or row[0] is None) else (int(row[0]), str(row[1]) if row[1] is not None else None)
        except _SCHEMA_ERRORS:
            logger.warning("allocation_targets: risk_profiles schema fallback", exc_info=True)
    valid_pids = [int(r[0]) for r in active_rows if r and len(r) >= 3 and r[0] is not None]
    return (min(valid_pids) if valid_pids else None), None


def _is_excluded(cls_name: str, sub_to_parent: dict[str, str], excluded: frozenset[str]) -> bool:
    parent = sub_to_parent.get(cls_name)
    return bool(excluded) and (
        cls_name in excluded or get_display_name(cls_name) in excluded
        or (parent is not None and (parent in excluded or get_display_name(parent) in excluded))
    )


def _rollup_top_targets(targets_map: dict[str, float], sub_to_parent: dict[str, str]) -> dict[str, float]:
    children: dict[str, list[float]] = {}
    own_top: dict[str, float] = {}
    for cls_name, pct in targets_map.items():
        parent = sub_to_parent.get(cls_name)
        if parent:
            children.setdefault(parent, []).append(pct)
        else:
            own_top[cls_name] = pct
    out: dict[str, float] = {}
    for top in sorted(set(own_top) | set(children)):
        if top in children:
            child_sum = sum(children[top])
            if child_sum > 0:
                out[top] = child_sum
            elif top in own_top:
                out[top] = own_top[top]
        else:
            out[top] = own_top[top]
    return out


def load_active_profile_targets(db: Any, *, include_non_rebalanceable: bool = False) -> ActiveProfileTargets:
    """Load the active risk profile's targets using one canonical scope and B59 rule."""
    active_rows = db.execute(
        "SELECT rp.id, tc.name, rpa.target_pct "
        "FROM risk_profile_allocations rpa "
        "JOIN taxonomy_classes tc ON rpa.class_id = tc.id "
        "JOIN risk_profiles rp ON rpa.profile_id = rp.id "
        "WHERE rp.is_active = TRUE ORDER BY rp.id ASC"
    ).fetchall()
    tc_rows = db.execute(
        "SELECT tc.name, parent.name "
        "FROM taxonomy_classes tc "
        "JOIN taxonomy_classes parent ON tc.parent_id = parent.id"
    ).fetchall()
    sub_to_parent = {str(r[0]): str(r[1]) for r in tc_rows if r and len(r) >= 2 and r[0] and r[1]}
    non_rebalanceable = frozenset() if include_non_rebalanceable else _load_excluded_classes(db)
    name_cn, name_en = _load_class_names(db)
    profile_id, profile_name = _resolve_active_profile(db, active_rows)

    raw_targets = {
        str(r[1]): float(r[2])
        for r in active_rows
        if profile_id is not None and r and len(r) >= 3 and r[0] is not None
        and int(r[0]) == profile_id and r[1] and r[2] is not None
    }
    in_scope = {k: v for k, v in raw_targets.items() if include_non_rebalanceable or not _is_excluded(k, sub_to_parent, non_rebalanceable)}
    excluded = {k: v for k, v in raw_targets.items() if k not in in_scope}
    if not any(pct > 0 for pct in in_scope.values()):
        return ActiveProfileTargets(profile_id, profile_name, False, {}, {}, 0.0, 0.0, sub_to_parent, non_rebalanceable, name_cn, name_en)

    top_targets = _rollup_top_targets(in_scope, sub_to_parent)
    excluded_top = _rollup_top_targets(excluded, sub_to_parent) if excluded else {}
    return ActiveProfileTargets(
        profile_id, profile_name, True, dict(in_scope), top_targets,
        sum(top_targets.values()), sum(excluded_top.values()),
        sub_to_parent, non_rebalanceable, name_cn, name_en,
    )
