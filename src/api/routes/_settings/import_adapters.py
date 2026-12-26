"""Import-adapter wizard endpoints under ``/settings/import-adapters``."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile

from src.api.routes._settings import facade
from src.api.routes._settings.schemas import (
    ImportAdapterApproveRequest,
    ImportAdapterConfigureRequest,
    ImportAdapterRunRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/import-adapters")
def get_import_adapters():
    f = facade()
    with f.DatabaseConnector(f._history_db_path()) as connector:
        return {"adapters": f.ImportAdapterService(connector).list_adapters()}


@router.post("/import-adapters/{key}/upload")
async def upload_import_adapter_file(
    key: str,
    import_type: str = Query(...),
    header_row: int = Query(0),
    file: UploadFile = File(...),
):
    f = facade()
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".csv", ".xls", ".xlsx"}:
        raise HTTPException(status_code=422, detail="Unsupported extension")

    # Persist to a stable directory (survives restarts, unlike OS tempdir)
    adapter_dir = Path("data/import_adapters")
    adapter_dir.mkdir(parents=True, exist_ok=True)
    safe_name = (
        f"{key}_{file.filename or 'upload'}{suffix}"
        if not (file.filename or "").endswith(suffix)
        else f"{key}_{file.filename}"
    )
    dest_path = adapter_dir / safe_name

    try:
        content = await file.read()
        if len(content) > f._UPLOAD_MAX_BYTES:
            raise HTTPException(status_code=413, detail="File exceeds 50 MB limit")
        dest_path.write_bytes(content)

        with f.DatabaseConnector(f._history_db_path()) as connector:
            result = f.ImportAdapterService(connector).create_import_run(
                adapter_key=key,
                import_type=import_type,
                filename=file.filename or safe_name,
                file_path=str(dest_path),
                header_row=header_row,
            )
        f.mark_dirty()
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Import adapter upload failed for %s", key)
        raise HTTPException(status_code=500, detail=f"Upload failed: {e}") from e


@router.post("/import-adapters/{key}/configure")
def configure_import_adapter(key: str, req: ImportAdapterConfigureRequest):
    f = facade()
    try:
        with f.DatabaseConnector(f._history_db_path()) as connector:
            f.ImportAdapterService(connector).configure_import_run(req.run_id, req.column_mapping, req.fx_rate)
        f.mark_dirty()
        return {"ok": True}
    except Exception as e:
        logger.exception("Import adapter configure failed for %s", key)
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/import-adapters/{key}/validate")
def validate_import_adapter(key: str, req: ImportAdapterRunRequest):
    f = facade()
    try:
        with f.DatabaseConnector(f._history_db_path()) as connector:
            return f.ImportAdapterService(connector).validate_import_run(req.run_id)
    except Exception as e:
        logger.exception("Import adapter validate failed for %s", key)
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/import-adapters/{key}/stage")
def stage_import_adapter(key: str, req: ImportAdapterRunRequest):
    f = facade()
    try:
        with f.DatabaseConnector(f._history_db_path()) as connector:
            staged_rows = f.ImportAdapterService(connector).stage_import_run(req.run_id)
        f.mark_dirty()
        return {"staged_rows": staged_rows}
    except Exception as e:
        logger.exception("Import adapter stage failed for %s", key)
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/import-adapters/{key}/staged-rows")
def get_import_adapter_staged_rows(key: str, run_id: int = Query(...), limit: int = Query(50)):
    f = facade()
    try:
        with f.DatabaseConnector(f._history_db_path()) as connector:
            rows = f.ImportAdapterService(connector).get_staged_rows(run_id, limit=limit)
        return {"rows": rows, "count": len(rows)}
    except Exception as e:
        logger.exception("Failed to get staged rows for %s run %s", key, run_id)
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/import-adapters/{key}/approve")
def approve_import_adapter(key: str, req: ImportAdapterApproveRequest):
    f = facade()
    try:
        with f.DatabaseConnector(f._history_db_path()) as connector:
            # Reject duplicate source_system from a different adapter
            existing = connector.execute(
                "SELECT adapter_key FROM import_adapter_approvals WHERE source_system = ? AND adapter_key != ?",
                (req.source_system, key),
            ).fetchone()
            if existing:
                raise HTTPException(
                    status_code=409,
                    detail=f"source_system '{req.source_system}' is already used by adapter '{existing[0]}'"
                )
            f.ImportAdapterService(connector).approve_adapter(
                adapter_key=key,
                source_system=req.source_system,
                asset_prefixes=req.asset_prefixes,
                authority_priority=req.authority_priority,
                approved_by=req.approved_by,
            )

            # ----------------------------------------------------------------
            # Optional: generate config-driven reader artifacts (A2)
            # ----------------------------------------------------------------
            reader_key: Optional[str] = None
            reader_warning: Optional[str] = None

            if req.generate_reader:
                try:
                    from src.import_adapters.reader_generator import (  # noqa: PLC0415
                        _sanitize_key,
                        generate_reader_artifacts,
                    )

                    # Derive reader_key from adapter key
                    reader_key = _sanitize_key(key)

                    # Fetch latest run for this adapter to get column_mapping / fx_rate / import_type / file_path
                    run_row = connector.execute(
                        """
                        SELECT import_type, file_path, filename, column_mapping
                        FROM import_adapter_runs
                        WHERE adapter_key = ?
                        ORDER BY id DESC
                        LIMIT 1
                        """,
                        (key,),
                    ).fetchone()

                    if run_row is None:
                        reader_warning = (
                            "generate_reader skipped: no import_adapter_runs found for "
                            f"adapter '{key}' — approve without a prior upload/configure run."
                        )
                    else:
                        run_import_type, run_file_path, run_filename, raw_mapping = run_row
                        import json as _json  # noqa: PLC0415
                        parsed_mapping = _json.loads(raw_mapping) if raw_mapping else {}
                        column_mapping = parsed_mapping.get("column_mapping", parsed_mapping)
                        fx_rate = parsed_mapping.get("fx_rate")

                        # Infer file format from filename extension
                        fname_lower = (run_filename or "").lower()
                        if fname_lower.endswith((".xlsx", ".xls")):
                            file_format = "excel"
                        else:
                            file_format = "csv"

                        display_name = req.display_name or req.source_system

                        generate_reader_artifacts(
                            reader_key=reader_key,
                            source_system=req.source_system,
                            display_name=display_name,
                            asset_prefixes=req.asset_prefixes,
                            authority_priority=req.authority_priority,
                            column_mapping=column_mapping,
                            fx_rate=fx_rate,
                            import_type=run_import_type,
                            upload_file_path=run_file_path,
                            file_format=file_format,
                        )

                        # ADR-018 Phase 3: record the generated reader key so
                        # DB-staging and authority-injection paths skip this adapter
                        # (mutual exclusion — prevents double-count).
                        connector.execute(
                            "UPDATE import_adapter_approvals "
                            "SET generated_reader_key = ? WHERE adapter_key = ?",
                            (reader_key, key),
                        )

                except Exception as gen_exc:
                    logger.warning(
                        "generate_reader_artifacts failed for adapter '%s' (approval already recorded): %s",
                        key,
                        gen_exc,
                        exc_info=True,
                    )
                    reader_warning = f"Reader artifact generation failed: {gen_exc}"
                    reader_key = None

        f.mark_dirty()
        response: dict = {
            "ok": True,
            "adapter_key": key,
            "source_system": req.source_system,
            "authority_priority": req.authority_priority,
        }
        if reader_key is not None:
            response["generated_reader_key"] = reader_key
        if reader_warning is not None:
            response["reader_warning"] = reader_warning
        return response
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Import adapter approve failed for %s", key)
        raise HTTPException(status_code=400, detail=str(e)) from e
