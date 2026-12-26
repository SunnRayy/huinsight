"""Asset analysis pipeline, search, trigger, and history endpoints."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query

from src.services.money.reporting import ReportingCurrencyError

from .helpers import _facade
from .schemas import AnalysisHistoryItem, AnalyzableAssetSearchResult, AnalyzeRequest

router = APIRouter()


@router.post("/analyze")
async def run_analysis(body: AnalyzeRequest, currency: Optional[str] = Query(default=None)):
    """Run asset analysis pipeline: fetch market data -> technical analysis -> LLM -> persist."""
    f = _facade()
    if (not_configured := f._llm_not_configured_response()) is not None:
        return not_configured
    from starlette.concurrency import run_in_threadpool
    from src.analysis.pipeline import AssetAnalysisPipeline
    from src.market_data.fetchers.base import (
        DataFetchError,
        InsufficientDataError,
        NoDataError,
        UnsupportedCodeError,
    )

    if f._analyze_semaphore is None:
        f._analyze_semaphore = asyncio.Semaphore(2)
    async with f._analyze_semaphore:
        try:
            # NOTE: wait_for(timeout=30s) enforces a client-side deadline only.
            # The worker thread may continue running after 504 is returned and may
            # persist the result to asset_analyses. This is an accepted V1 trade-off
            # (personal tool, 1 user). The history endpoint will show the result if
            # the background work completes. Do NOT interpret 504 as "analysis cancelled".
            result = await asyncio.wait_for(
                run_in_threadpool(
                    AssetAnalysisPipeline().analyze,
                    body.asset_code,
                    "user",
                    f._get_db_path(),
                    60,
                    currency,
                ),
                timeout=30.0,
            )
        except ReportingCurrencyError:
            raise
        except (UnsupportedCodeError, NoDataError, InsufficientDataError) as e:
            raise HTTPException(status_code=422, detail=str(e))
        except DataFetchError as e:
            raise HTTPException(status_code=503, detail=f"Market data provider unavailable: {e}")
        except asyncio.TimeoutError:
            raise HTTPException(status_code=504, detail="Analysis timed out after 30s")
        except Exception as e:
            f.logger.exception("analyze failed for %s", body.asset_code)
            raise HTTPException(status_code=500, detail=str(e))

    if result.id is None:
        raise HTTPException(status_code=500, detail="Analysis completed but failed to persist")

    return dataclasses.asdict(result)


@router.get("/analyze/search", response_model=List[AnalyzableAssetSearchResult])
async def search_analyzable_assets(q: str = Query(..., min_length=2, max_length=100)):
    """Search asset registry for analyzable assets."""
    f = _facade()
    # Escape LIKE wildcards
    q_escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{q_escaped}%"

    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            # Latest-per-asset holdings CTE
            rows = conn.execute("""
                WITH latest_holdings AS (
                    SELECT h.asset_id, h.market_value
                    FROM holdings h
                    INNER JOIN (
                        SELECT asset_id, MAX(snapshot_date) AS max_date
                        FROM holdings
                        WHERE is_shadow = FALSE
                        GROUP BY asset_id
                    ) lh ON h.asset_id = lh.asset_id AND h.snapshot_date = lh.max_date
                    WHERE h.is_shadow = FALSE
                ),
                portfolio_total AS (
                    SELECT NULLIF(SUM(market_value), 0) AS total_mv FROM latest_holdings
                )
                SELECT
                    r.canonical_id AS code,
                    r.display_name AS name,
                    (lh.asset_id IS NOT NULL) AS in_portfolio,
                    CASE WHEN pt.total_mv IS NOT NULL THEN lh.market_value / pt.total_mv ELSE NULL END AS position_pct
                FROM asset_registry r
                CROSS JOIN portfolio_total pt
                LEFT JOIN latest_holdings lh ON r.canonical_id = lh.asset_id
                WHERE r.canonical_id ILIKE ? ESCAPE '\\' OR r.display_name ILIKE ? ESCAPE '\\'
                ORDER BY in_portfolio DESC, r.canonical_id
                LIMIT 20
            """, [pattern, pattern]).fetchall()
        finally:
            conn.close()

        results = [
            AnalyzableAssetSearchResult(
                code=row[0], name=row[1],
                in_portfolio=bool(row[2]),
                position_pct=float(row[3]) if row[3] is not None else None,
            )
            for row in rows
        ]

        # Fallback: if no registry match, synthesize result for arbitrary ticker
        if not results:
            results = [AnalyzableAssetSearchResult(code=q.upper(), name=None, in_portfolio=False, position_pct=None)]

        return results
    except Exception as e:
        f.logger.exception("analyze/search failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/analyze/should-trigger")
async def analyze_should_trigger(asset_code: str = Query(...)):
    """Check whether a fresh analysis should be triggered for the given asset."""
    f = _facade()
    from src.analysis.trigger import should_trigger_analysis
    try:
        from starlette.concurrency import run_in_threadpool
        triggered, reason = await run_in_threadpool(
            should_trigger_analysis, asset_code, f._get_db_path()
        )
    except Exception as e:
        f.logger.exception("should_trigger_analysis failed for %s", asset_code)
        raise HTTPException(status_code=500, detail=str(e))

    last_analyzed_at = None
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            row = conn.execute(
                "SELECT created_at FROM asset_analyses "
                "WHERE UPPER(TRIM(asset_code))=UPPER(TRIM(?)) "
                "ORDER BY created_at DESC LIMIT 1",
                [asset_code],
            ).fetchone()
            if row:
                last_analyzed_at = str(row[0])
        finally:
            conn.close()
    except Exception:
        pass

    return {"should_trigger": triggered, "reason": reason, "last_analyzed_at": last_analyzed_at}


@router.get("/analyze/history", response_model=List[AnalysisHistoryItem])
async def get_analysis_history(
    asset_code: Optional[str] = Query(default=None),
    limit: int = Query(10, ge=1, le=100),
):
    """Return analysis history, optionally filtered by asset_code."""
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            if asset_code:
                rows = conn.execute("""
                    SELECT id, asset_code, asset_name,
                           COALESCE(JSON_EXTRACT_STRING(llm_analysis, '$.operation_signal'), JSON_EXTRACT_STRING(llm_analysis, '$.timing_signal')) AS timing_signal,
                           TRY_CAST(JSON_EXTRACT_STRING(llm_analysis, '$.confidence') AS DOUBLE) AS confidence,
                           CAST(created_at AS VARCHAR) AS created_at,
                           model_used, data_source, portfolio_context
                    FROM asset_analyses
                    WHERE asset_code = ?
                    ORDER BY created_at DESC
                    LIMIT ?
                """, [asset_code, limit]).fetchall()
            else:
                rows = conn.execute("""
                    SELECT id, asset_code, asset_name,
                           COALESCE(JSON_EXTRACT_STRING(llm_analysis, '$.operation_signal'), JSON_EXTRACT_STRING(llm_analysis, '$.timing_signal')) AS timing_signal,
                           TRY_CAST(JSON_EXTRACT_STRING(llm_analysis, '$.confidence') AS DOUBLE) AS confidence,
                           CAST(created_at AS VARCHAR) AS created_at,
                           model_used, data_source, portfolio_context
                    FROM asset_analyses
                    ORDER BY created_at DESC
                    LIMIT ?
                """, [limit]).fetchall()
        finally:
            conn.close()

        return [
            AnalysisHistoryItem(
                id=row[0], asset_code=row[1], asset_name=row[2],
                timing_signal=row[3], confidence=row[4],
                created_at=row[5], model_used=row[6], data_source=row[7],
                **f.written_fields(f._json_or_none(row[8])),
            )
            for row in rows
        ]
    except Exception as e:
        f.logger.exception("analyze/history failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/analyze/{analysis_id}")
async def get_analysis_by_id(analysis_id: int):
    """Return a specific analysis by ID."""
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            rows = conn.execute("""
                SELECT id, asset_code, asset_name, technical_signals, llm_analysis,
                       llm_analysis_markdown, portfolio_context, model_used,
                       data_source, triggered_by, CAST(created_at AS VARCHAR)
                FROM asset_analyses WHERE id = ?
            """, [analysis_id]).fetchall()
        finally:
            conn.close()

        if not rows:
            raise HTTPException(status_code=404, detail=f"Analysis {analysis_id} not found")

        row = rows[0]
        return {
            "id": row[0], "asset_code": row[1], "asset_name": row[2],
            "technical_signals": json.loads(row[3]) if row[3] else None,
            "llm_analysis": json.loads(row[4]) if row[4] else None,
            "llm_analysis_markdown": row[5],
            "portfolio_context": json.loads(row[6]) if row[6] else None,
            "model_used": row[7], "data_source": row[8],
            "triggered_by": row[9], "created_at": row[10],
            **f.written_fields(f._json_or_none(row[6])),
        }
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("analyze/%d failed", analysis_id)
        raise HTTPException(status_code=500, detail=str(e))
