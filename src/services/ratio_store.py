"""All SQL of the ratio settings (V232) and the names they refer to (docs/api-specs/ratio-management.md F1).

Every function borrows the caller's connection. Rows come back as the dataclasses of ``ratio_engine`` with
their timestamps, which are stored in UTC without a zone.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import duckdb

from src.database.connector import DatabaseConnector
from src.services.ratio_engine import DenominatorSettings, RatioConflictError, RatioGroup

_GROUP_COLUMNS = (
    "group_key", "name", "name_cn", "match_asset_ids_json", "match_classes_json", "target_pct", "buy_below_pct",
    "sell_above_pct", "exception_low_pct", "exception_high_pct", "rounding_step", "funding_source_note", "notes",
)
_SELECT_GROUPS = f"SELECT {', '.join(_GROUP_COLUMNS)}, sort_order, created_at, updated_at FROM ratio_groups "


@dataclass(frozen=True)
class StoredDenominator:
    settings: DenominatorSettings
    updated_at: Optional[datetime]      # None: never saved


@dataclass(frozen=True)
class StoredGroup:
    group: RatioGroup
    sort_order: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class TaxonomyClass:
    name: str
    name_cn: Optional[str]
    parent_name: Optional[str]


def utc_now() -> datetime:
    """UTC, without a zone: the form the TIMESTAMP columns hold."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


# ── Denominator ──────────────────────────────────────────────────────────────

def load_denominator(db: DatabaseConnector) -> StoredDenominator:
    """The one settings row, or ``unset`` when nothing was saved yet."""
    row = db.execute("SELECT mode, fixed_amount, fixed_currency, linked_asset_ids_json, notes, updated_at "
                     "FROM portfolio_denominator_settings WHERE id = 1").fetchone()
    if row is None:
        return StoredDenominator(DenominatorSettings(), None)
    mode, amount, currency, linked, notes, updated_at = row
    return StoredDenominator(DenominatorSettings(mode, amount, currency, _names(linked), notes), updated_at)


def save_denominator(db: DatabaseConnector, settings: DenominatorSettings) -> None:
    db.execute(
        """
        INSERT INTO portfolio_denominator_settings
            (id, mode, fixed_amount, fixed_currency, linked_asset_ids_json, notes, updated_at)
        VALUES (1, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (id) DO UPDATE SET
            mode = EXCLUDED.mode, fixed_amount = EXCLUDED.fixed_amount, fixed_currency = EXCLUDED.fixed_currency,
            linked_asset_ids_json = EXCLUDED.linked_asset_ids_json, notes = EXCLUDED.notes,
            updated_at = EXCLUDED.updated_at
        """,
        [settings.mode, settings.fixed_amount, settings.fixed_currency,
         _json(settings.linked_asset_ids) if settings.linked_asset_ids else None, settings.notes, utc_now()])


# ── Groups ───────────────────────────────────────────────────────────────────

def load_groups(db: DatabaseConnector) -> List[StoredGroup]:
    """In the order they were added."""
    return [_stored_group(row) for row in
            db.execute(_SELECT_GROUPS + "ORDER BY sort_order, created_at, group_key").fetchall()]


def load_group(db: DatabaseConnector, group_key: str) -> Optional[StoredGroup]:
    row = db.execute(_SELECT_GROUPS + "WHERE group_key = ?", [group_key]).fetchone()
    return None if row is None else _stored_group(row)


def insert_group(db: DatabaseConnector, group: RatioGroup) -> None:
    """Appended after the last group. The primary key also stops two requests at the same moment."""
    now = utc_now()
    position = db.execute("SELECT COALESCE(MAX(sort_order) + 1, 0) FROM ratio_groups").fetchone()[0]
    marks = ", ".join("?" * (len(_GROUP_COLUMNS) + 3))
    try:
        db.execute(f"INSERT INTO ratio_groups ({', '.join(_GROUP_COLUMNS)}, sort_order, created_at, updated_at) "
                   f"VALUES ({marks})", [*_group_values(group), position, now, now])
    except duckdb.ConstraintException as exc:
        raise RatioConflictError("ratio_group_exists") from exc


def replace_group(db: DatabaseConnector, group: RatioGroup) -> None:
    """Every setting. Its place in the list and its creation time stay."""
    settings = _GROUP_COLUMNS[1:]
    db.execute(f"UPDATE ratio_groups SET {', '.join(f'{name} = ?' for name in settings)}, updated_at = ? "
               "WHERE group_key = ?", [*_group_values(group)[1:], utc_now(), group.group_key])


def delete_group(db: DatabaseConnector, group_key: str) -> None:
    db.execute("DELETE FROM ratio_groups WHERE group_key = ?", [group_key])


# ── Names the settings refer to ──────────────────────────────────────────────

def load_asset_names(db: DatabaseConnector) -> Dict[str, str]:
    """canonical_id -> display name, of every registered asset."""
    return dict(db.execute("SELECT canonical_id, display_name FROM asset_registry").fetchall())


def load_classes(db: DatabaseConnector) -> List[TaxonomyClass]:
    """Every taxonomy class, each parent before its children, trimmed and deduplicated by name."""
    rows = db.execute(
        """
        SELECT tc.name, tc.name_cn, parent.name
        FROM taxonomy_classes tc
        LEFT JOIN taxonomy_classes parent ON tc.parent_id = parent.id
        ORDER BY COALESCE(parent.sort_order, tc.sort_order), COALESCE(parent.name, tc.name), tc.level,
                 tc.sort_order, tc.name
        """).fetchall()
    seen: Dict[str, Tuple[int, bool, TaxonomyClass]] = {}
    ordered: List[TaxonomyClass] = []
    for raw_name, raw_cn, raw_parent in rows:
        name = (raw_name or "").strip()
        if not name:
            continue
        is_exact = raw_name == name
        name_cn = (raw_cn or "").strip() or None
        parent = (raw_parent or "").strip() or None
        item = TaxonomyClass(name, name_cn, parent)
        if name not in seen:
            seen[name] = (len(ordered), is_exact, item)
            ordered.append(item)
            continue
        idx, prev_exact, prev = seen[name]
        if is_exact and not prev_exact:
            merged = TaxonomyClass(name, item.name_cn or prev.name_cn, item.parent_name)
            seen[name] = (idx, True, merged)
            ordered[idx] = merged
        elif is_exact == prev_exact and prev.name_cn is None and item.name_cn is not None:
            merged = TaxonomyClass(name, item.name_cn, prev.parent_name)
            seen[name] = (idx, prev_exact, merged)
            ordered[idx] = merged
    return ordered


# ── Rows ─────────────────────────────────────────────────────────────────────

def _json(names: Tuple[str, ...]) -> str:
    return json.dumps(list(names), ensure_ascii=False)


def _names(raw: Optional[str]) -> Tuple[str, ...]:
    return tuple(json.loads(raw)) if raw else ()


def _group_values(group: RatioGroup) -> List[Any]:
    """In the order of ``_GROUP_COLUMNS``."""
    return [group.group_key, group.name, group.name_cn, _json(group.match_asset_ids), _json(group.match_classes),
            group.target_pct, group.buy_below_pct, group.sell_above_pct, group.exception_low_pct,
            group.exception_high_pct, group.rounding_step, group.funding_source_note, group.notes]


def _stored_group(row: Tuple[Any, ...]) -> StoredGroup:
    values = dict(zip(_GROUP_COLUMNS, row))
    group = RatioGroup(match_asset_ids=_names(values.pop("match_asset_ids_json")),
                       match_classes=_names(values.pop("match_classes_json")), **values)
    return StoredGroup(group, *row[len(_GROUP_COLUMNS):])
