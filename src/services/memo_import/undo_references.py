"""Links between live rules that an undo could leave pointing at nothing.

Two cases, both reported as ``restores_missing_reference``:

- restoring an old row brings back a link (say ``cash_earmarks.obligation_id``) whose target is gone by now;
- deleting a ratio group the batch created, while an obligation still names it in ``group_key``.

A forced undo clears such a link. An exemption that loses its earmark is also switched off: with the link gone it
would silence drift alerts without the condition it was granted under.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Mapping, Sequence, Set, Tuple

CONFLICT_KIND = "restores_missing_reference"

#: entity type -> (column, entity type it points at, table, key column)
_LINKS: Dict[str, Tuple[Tuple[str, str, str, str], ...]] = {
    "obligation": (
        ("group_key", "ratio_group", "ratio_groups", "group_key"),
        ("parent_obligation_id", "obligation", "obligations", "id"),
    ),
    "cash_earmark": (("obligation_id", "obligation", "obligations", "id"),),
    "asset_thesis": (("source_memo_id", "strategy_memo", "strategy_memos", "id"),),
    "deviation_exemption": (
        ("earmark_id", "cash_earmark", "cash_earmarks", "id"),
        ("obligation_id", "obligation", "obligations", "id"),
    ),
}


def created_keys(applied_items: Sequence[Mapping[str, Any]]) -> Set[Tuple[str, str]]:
    """``(entity type, key)`` of every row this batch created, all of which the undo deletes."""
    keys: Set[Tuple[str, str]] = set()
    for item in applied_items:
        ref = item.get("applied_entity_ref") or {}
        if ref.get("action") == "create":
            keys.update((item["entity_type"], str(value)) for value in (ref.get("primary_key") or {}).values())
    return keys


def missing_links(db: Any, entity_type: str, snapshot: Mapping[str, Any],
                  deleting: Set[Tuple[str, str]]) -> Dict[str, str]:
    """``{column: "<entity>:<key>"}`` for links in ``snapshot`` whose target will not exist after the undo."""
    missing: Dict[str, str] = {}
    for column, target_type, table, key_column in _LINKS.get(entity_type, ()):
        value = snapshot.get(column)
        if value is None:
            continue
        found = db.execute(f"SELECT 1 FROM {table} WHERE {key_column} = ?", [value]).fetchone()
        if found is None or (target_type, str(value)) in deleting:
            missing[column] = f"{target_type}:{value}"
    return missing


def without_links(entity_type: str, snapshot: Mapping[str, Any], columns: Mapping[str, str]) -> Dict[str, Any]:
    """``snapshot`` with the given links cleared."""
    out = {**snapshot, **{column: None for column in columns}}
    if entity_type == "deviation_exemption" and "earmark_id" in columns:
        out["is_active"] = False
    return out


def obligations_naming_group(db: Any, group_key: str, applied_items: Sequence[Mapping[str, Any]],
                             deleting: Set[Tuple[str, str]]) -> List[str]:
    """Obligations that would still name ``group_key`` after the undo, as ``obligation:<id>``."""
    restored_away = {
        str((item.get("applied_entity_ref") or {}).get("primary_key", {}).get("id"))
        for item in applied_items
        if item["entity_type"] == "obligation"
        and (item.get("applied_entity_ref") or {}).get("action") == "update"
        and (item.get("existing_snapshot") or {}).get("group_key") != group_key
    }
    rows = db.execute("SELECT id FROM obligations WHERE group_key = ? ORDER BY id ASC", [group_key]).fetchall()
    ids = [str(int(r[0])) for r in rows]
    return [f"obligation:{i}" for i in ids if ("obligation", i) not in deleting and i not in restored_away]


def clear_group_links(db: Any, group_key: str, now: datetime) -> None:
    db.execute("UPDATE obligations SET group_key = NULL, updated_at = ? WHERE group_key = ?", [now, group_key])
