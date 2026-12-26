"""Archive, restore and delete endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException

from src.api.dependencies import get_db
from src.api.routes._reader_mappings import facade
from src.api.routes._reader_mappings.schemas import ArchiveResponse, DeleteResponse, MappingOut
from src.database.connector import DatabaseConnector

router = APIRouter()


# ---------------------------------------------------------------------------
# 4. Archive / Restore
# ---------------------------------------------------------------------------


@router.post("/{reader}/mappings/{mapping_id}/archive", response_model=ArchiveResponse)
async def archive_mapping(reader: str, mapping_id: int, db: DatabaseConnector = Depends(get_db)):
    f = facade()
    kinds = f._reader_kinds(reader)
    writable = None
    try:
        writable = f._open_writable(db)
        row = f._fetch_mapping_row(writable, reader, kinds, mapping_id)
        f._reject_if_ignored(row)
        row_kind = row[2]
        old_value_json = row[4]
        old_status = row[5]

        writable.execute(
            "UPDATE reader_mappings SET status = 'archived', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            [mapping_id],
        )
        f._write_audit(
            writable, mapping_id, "archive",
            json.dumps({"status": old_status}), json.dumps({"status": "archived"}),
        )

        if row_kind == "fs_column":
            asset_id = json.loads(old_value_json)["asset_id"]
            holdings_count, _tx_count = f._asset_row_counts(writable, asset_id)
            deactivate_hint = (
                {
                    "asset_id": asset_id,
                    "endpoint": f"/taxonomy/assets/{asset_id}",
                    "method": "DELETE",
                    "note": "Chain this call to also shadow the asset's holdings (account closure).",
                }
                if holdings_count > 0
                else None
            )
        elif row_kind == "ie_column":
            # An ie_column mapping produces no asset_id — it only decides how a
            # 月度收支 ledger column is summed. Archiving one makes the column
            # contribute to nothing (the pre-V82 behaviour for any column that
            # wasn't one of the six hardcoded literals), which is exactly what
            # archiving should mean here. Nothing to count, nothing to chain.
            holdings_count = 0
            deactivate_hint = None
        elif row_kind == "id_field_map":
            # A label:code mapping is a template SEGMENT, not one asset_id, so
            # there's no single deactivation target to chain into (unlike
            # fs_column). asset_has_holdings still reports the conservative
            # LIKE-pattern-affected count.
            code = json.loads(old_value_json).get("code", "")
            holdings_count, _tx_count = f._id_field_map_affected_count(writable, reader, code)
            deactivate_hint = None
        else:  # WS-C vocab kinds — archiving restores the exact legacy
            # unknown-value behavior for future syncs (ticker -> US_STK_*,
            # symbol -> slash-to-dash fallback, action/type -> 'other').
            # asset_has_holdings reports the exact-asset_id reference count
            # (known_etf/symbol_norm; always False for action_map/type_map —
            # see _vocab_affected_count). deactivate_hint is always null.
            holdings_count, _tx_count = f._vocab_affected_count(
                writable, row_kind, row[3], json.loads(old_value_json)
            )
            deactivate_hint = None

        f.mark_dirty()
        updated_row = f._fetch_mapping_row(writable, reader, kinds, mapping_id)
        return ArchiveResponse(
            mapping=f._row_to_out(updated_row),
            asset_has_holdings=holdings_count > 0,
            deactivate_hint=deactivate_hint,
        )
    except HTTPException:
        raise
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        f.logger.exception("archive_mapping failed")
        return f.api_error_response(e, context="reader_mappings_archive")
    finally:
        if writable and writable is not db:
            writable.close()


@router.post("/{reader}/mappings/{mapping_id}/restore", response_model=MappingOut)
async def restore_mapping(reader: str, mapping_id: int, db: DatabaseConnector = Depends(get_db)):
    f = facade()
    kinds = f._reader_kinds(reader)
    writable = None
    try:
        writable = f._open_writable(db)
        row = f._fetch_mapping_row(writable, reader, kinds, mapping_id)
        f._reject_if_ignored(row)
        expected_kind = row[2]
        old_status = row[5]
        map_key = row[3]

        # Defensive only: the table's UNIQUE(reader_key, mapping_kind, map_key)
        # constraint (regardless of status) means two rows can never actually
        # share a map_key today — create_mapping() reactivates the existing
        # archived row in place rather than inserting a second one (see
        # docs/api-specs/reader-mappings.md "Reactivation note"). Kept as a
        # cheap guard in case that invariant ever changes.
        conflict = writable.execute(
            "SELECT id FROM reader_mappings WHERE reader_key = ? AND mapping_kind = ? "
            "AND map_key = ? AND status = 'active' AND id != ?",
            [reader, expected_kind, map_key, mapping_id],
        ).fetchone()
        if conflict:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Cannot restore: another active mapping already uses map_key '{map_key}' "
                    "for this reader. Archive that one first."
                ),
            )

        writable.execute(
            "UPDATE reader_mappings SET status = 'active', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            [mapping_id],
        )
        f._write_audit(
            writable, mapping_id, "restore",
            json.dumps({"status": old_status}), json.dumps({"status": "active"}),
        )
        f.mark_dirty()
        updated_row = f._fetch_mapping_row(writable, reader, (expected_kind,), mapping_id)
        return f._row_to_out(updated_row)
    except HTTPException:
        raise
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        f.logger.exception("restore_mapping failed")
        return f.api_error_response(e, context="reader_mappings_restore")
    finally:
        if writable and writable is not db:
            writable.close()


# ---------------------------------------------------------------------------
# 5. DELETE
# ---------------------------------------------------------------------------


@router.delete("/{reader}/mappings/{mapping_id}", response_model=DeleteResponse)
async def delete_mapping(reader: str, mapping_id: int, db: DatabaseConnector = Depends(get_db)):
    f = facade()
    kinds = f._reader_kinds(reader)
    writable = None
    try:
        writable = f._open_writable(db)
        row = f._fetch_mapping_row(writable, reader, kinds, mapping_id)
        f._reject_if_ignored(row)
        row_kind = row[2]
        old_value_json = row[4]

        if row_kind == "fs_column":
            asset_id = json.loads(old_value_json)["asset_id"]
            holdings_count, tx_count = f._asset_row_counts(writable, asset_id)
            ref_kind, ref = "asset_id", asset_id
        elif row_kind == "ie_column":
            # No asset_id/holdings derive from an ie_column row (see the
            # archive branch) — nothing to reference-guard.
            holdings_count, tx_count = 0, 0
            ref_kind, ref = "map_key", row[3]
        elif row_kind == "id_field_map":
            code = json.loads(old_value_json).get("code", "")
            holdings_count, tx_count = f._id_field_map_affected_count(writable, reader, code)
            ref_kind, ref = "code", code
        else:  # WS-C vocab kinds — exact-asset_id reference guard for
            # known_etf/symbol_norm; vacuously (0, 0) for action_map/type_map
            # (raw labels aren't persisted — nothing to check; see
            # _vocab_affected_count's docstring).
            old_value = json.loads(old_value_json)
            holdings_count, tx_count = f._vocab_affected_count(writable, row_kind, row[3], old_value)
            ref_kind, ref = "map_key", row[3]

        if holdings_count > 0 or tx_count > 0:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Cannot delete: {ref_kind} '{ref}' has {holdings_count} holdings and "
                    f"{tx_count} transaction rows. Archive this mapping instead."
                ),
            )
        writable.execute("DELETE FROM reader_mappings WHERE id = ?", [mapping_id])
        f._write_audit(writable, mapping_id, "delete", old_value_json, None)
        f.mark_dirty()
        if row_kind == "fs_column":
            return DeleteResponse(deleted=mapping_id, asset_id=ref)
        return DeleteResponse(deleted=mapping_id, code=ref)
    except HTTPException:
        raise
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        f.logger.exception("delete_mapping failed")
        return f.api_error_response(e, context="reader_mappings_delete")
    finally:
        if writable and writable is not db:
            writable.close()
