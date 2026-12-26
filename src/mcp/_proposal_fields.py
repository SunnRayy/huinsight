"""Which fields each draft item really submitted, kept in ``run_meta_json._item_submitted_keys``.

A stored payload is the draft merged over the live row of that day. Without this record a draft reviewed a week
later cannot tell its own changes from old copies of live values, and applying it would undo manual edits made
in between. No schema change: keys starting with ``_`` in ``run_meta_json`` are private and never reach the API.
Writes only ``strategy_proposal_batches``.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Mapping, Sequence

SUBMITTED_KEYS_FIELD = "_item_submitted_keys"


def _has_run_meta(db: Any) -> bool:
    """False on a database from before migration V237."""
    return any(str(r[1]) == "run_meta_json"
               for r in db.execute("PRAGMA table_info('strategy_proposal_batches')").fetchall())


def _load_blob(db: Any, batch_id: int) -> Dict[str, Any]:
    """Decoded ``run_meta_json``; ``{}`` when it is empty or not a JSON object."""
    row = db.execute("SELECT run_meta_json FROM strategy_proposal_batches WHERE id = ?", [batch_id]).fetchone()
    try:
        blob = json.loads(row[0]) if row and row[0] else {}
    except (TypeError, ValueError):
        return {}
    return blob if isinstance(blob, dict) else {}


def read_submitted_keys(db: Any, batch_id: int) -> Dict[int, List[str]]:
    """``{item id: field names}``. An item without an entry is a draft from before this record existed."""
    stored = _load_blob(db, batch_id).get(SUBMITTED_KEYS_FIELD) if _has_run_meta(db) else None
    if not isinstance(stored, Mapping):
        return {}
    return {int(k): [str(name) for name in v] for k, v in stored.items() if str(k).isdigit() and isinstance(v, list)}


def write_submitted_keys(db: Any, batch_id: int, keys_by_item: Mapping[int, Iterable[str]]) -> None:
    """Add or replace the entries of the given items; other run metadata stays as it is."""
    if not _has_run_meta(db):
        return
    # Without AI run metadata: the same marker as memo_import._common.encode_run_meta_storage.
    blob = _load_blob(db, batch_id) or {"_no_run_meta": True}
    entries = dict(blob.get(SUBMITTED_KEYS_FIELD) or {})
    entries.update({str(int(item_id)): sorted(set(keys)) for item_id, keys in keys_by_item.items()})
    blob[SUBMITTED_KEYS_FIELD] = entries
    db.execute("UPDATE strategy_proposal_batches SET run_meta_json = ? WHERE id = ?",
               [json.dumps(blob, ensure_ascii=False), batch_id])


def record_staged_items(db: Any, batch_id: int, raw_items: Sequence[Any], stored: Sequence[Mapping[str, Any]]) -> None:
    """Right after staging: ``raw_items`` as submitted (before the live overlay), ``stored`` as inserted."""
    write_submitted_keys(db, batch_id, {
        item["id"]: [str(key) for key in raw_items[item["item_index"]]["payload"]]
        for item in stored
        if isinstance(raw_items[item["item_index"]], Mapping)
        and isinstance(raw_items[item["item_index"]].get("payload"), Mapping)
    })
