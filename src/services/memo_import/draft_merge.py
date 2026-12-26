"""Merge a stored draft with today's live row, so that applying it never undoes a manual edit.

Fields the draft submitted keep the draft's value; every other field takes the live value of this moment.
A draft from before submitted fields were recorded cannot be split like that. When it would update a live row it
stays unselected with a warning until the owner ticks that one item, which confirms the differences shown.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

from src.mcp._proposal_entities import EvaluatedProposalItem
from src.mcp._proposal_overlay import clean_earmark_mode_fields, lookup_live_fields, merge_live_fields
from src.services.memo_import._common import values_equal

#: Item warning, and the apply error when such an item is sent anyway.
UNRECORDED_FIELDS = "draft_fields_unrecorded"

_KEY_FIELDS: Dict[str, Sequence[str]] = {
    "ratio_group": ("group_key",),
    "valuation_anchor": ("ticker", "metric"),
    "asset_thesis": ("asset_id",),
}
_EMPTY = (None, "", [])


def _same(a: Any, b: Any) -> bool:
    return (a in _EMPTY and b in _EMPTY) or values_equal(a, b)


def merged_payload(db: Any, item: Mapping[str, Any], target_id: Optional[int]) -> Dict[str, Any]:
    """Payload to validate and diff now. Unchanged for a new row and for a draft without recorded fields."""
    payload = dict(item["payload"])
    keys = item.get("submitted_keys")
    if keys is None:
        return payload
    live = lookup_live_fields(db, item["entity_type"], payload, target_id)
    if live is None:
        return payload
    own = {*keys, *_KEY_FIELDS.get(item["entity_type"], ())}
    return merge_live_fields(item["entity_type"], live, {k: v for k, v in payload.items() if k in own})[0]


def flag_unrecorded(item: Dict[str, Any], ev: EvaluatedProposalItem) -> None:
    """Take an old draft that would overwrite live fields out of the selection."""
    item["fields_unrecorded"] = item.get("submitted_keys") is None and ev.diff_action == "update"
    if item["fields_unrecorded"]:
        item["selected"] = False


def effective_selected(item: Mapping[str, Any], ev: EvaluatedProposalItem) -> bool:
    """The tick the owner sees. ``review_token`` covers it, so detail and apply must both use this."""
    return bool(item["selected"]) and ev.diff_action in ("create", "update") and not ev.validation_errors


def confirm_shown_differences(item: Dict[str, Any], ev: EvaluatedProposalItem) -> None:
    """The owner ticked an old draft: from now on exactly the differences on screen are its submitted fields."""
    before = ev.existing_snapshot or {}
    changed = {k for k, v in ev.normalized_payload.items() if not _same(v, before.get(k))}
    item["submitted_keys"] = sorted(changed | set(_KEY_FIELDS.get(item["entity_type"], ())))


def _edited_keys(
    new: Mapping[str, Any],
    *,
    shown: Mapping[str, Any],
    stored: Mapping[str, Any],
    edited_fields: Optional[Sequence[str]],
) -> Set[str]:
    if edited_fields is not None:
        return {k for k in edited_fields if k in new}
    # A client that only sends the whole payload: a value that differs from today's but equals the stored copy
    # is most likely a page opened before the live row changed, so it does not count as an edit.
    return {
        k for k, v in new.items()
        if not _same(v, shown.get(k)) and not (k in stored and _same(v, stored[k]))
    }


def edit_payload(
    db: Any,
    item: Dict[str, Any],
    *,
    shown: Mapping[str, Any],
    new_payload: Mapping[str, Any],
    edited_fields: Optional[Sequence[str]],
    target_id: Optional[int],
) -> None:
    """Inline edit from the review page: update ``payload`` and ``submitted_keys`` of ``item`` in place."""
    cleaned = dict(new_payload)
    if item["entity_type"] == "cash_earmark":
        mode = shown.get("allocation_mode")
        cleaned = clean_earmark_mode_fields(cleaned, prev_mode=mode if isinstance(mode, str) else None)
    keys: Optional[List[str]] = item.get("submitted_keys")
    if keys is None:
        item["payload"] = cleaned
        return
    edited = _edited_keys(cleaned, shown=shown, stored=item["payload"], edited_fields=edited_fields)
    edited |= {k for k, v in cleaned.items() if v is None and new_payload.get(k) is not None}  # cleared by the mode
    creates = lookup_live_fields(db, item["entity_type"], cleaned, target_id) is None
    item["payload"] = cleaned if creates else {**shown, **{k: cleaned[k] for k in edited}}
    item["submitted_keys"] = sorted({*keys, *edited})
