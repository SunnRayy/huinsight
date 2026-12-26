"""Trade verification mutations: verify, process checks, and reopen verification."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException

from .helpers import _facade
from .schemas import ProcessChecksRequest, ReopenVerificationRequest, VerifyTradeRequest

router = APIRouter()


@router.post("/trades/{trade_id}/verify")
async def verify_trade(trade_id: int, body: VerifyTradeRequest):
    """Capture a verification narrative + optional verdict for a pending trade.

    Idempotent on pending_window: second call updates the narrative.
    Uses optimistic concurrency via expected_updated_at.
    Scoring is best-effort: never fails the endpoint on scorer error.
    """
    f = _facade()
    verification_result = body.verification_result.strip() if body.verification_result else ""
    if not verification_result:
        raise HTTPException(status_code=400, detail="verification_result_blank")

    if body.verdict is not None and body.verdict not in f._VALID_VERDICTS:
        raise HTTPException(
            status_code=400,
            detail=f"invalid verdict '{body.verdict}'; must be one of {sorted(f._VALID_VERDICTS)}",
        )

    verification_date_str = body.verification_date or date.today().isoformat()
    try:
        date.fromisoformat(verification_date_str)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid verification_date: {verification_date_str!r}")

    try:
        conn = f.duckdb.connect(f._get_db_path())
        try:
            # 1. Fetch current row
            existing = f._fetch_trade_row(conn, trade_id)
            if existing is None:
                raise HTTPException(status_code=404, detail="trade not found")

            # 2. Optimistic concurrency check
            current_updated_at = existing.get("updated_at")
            if body.expected_updated_at is not None:
                if current_updated_at != body.expected_updated_at:
                    raise HTTPException(
                        status_code=412,
                        detail={
                            "detail": "stale_updated_at",
                            "current_updated_at": current_updated_at,
                        },
                    )

            # 3. Status & verdict guard — already-judged rows must be reopened first
            current_status = existing.get("verification_status") or "pending"
            if current_status not in f.VERIFIABLE_STATUSES:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "detail": "cannot verify",
                        "current_status": current_status,
                        "hint": "use /reopen-verification first",
                    },
                )
            if existing.get("verdict") is not None:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "detail": "already_verified",
                        "current_status": current_status,
                        "hint": "use /reopen-verification first",
                    },
                )

            # 4. Fully atomic UPDATE — verdict merged in to eliminate the non-atomic step 5
            # When the user explicitly provides a verdict, treat it as final → 'verified'.
            # Without an explicit verdict: keep 'unmatched' as 'unmatched' (Compass-overlay
            # protection: old unmatched trades must never enter pending_window overlay), while
            # pending/pending_window trades stay 'pending_window' awaiting scorer.
            # F1.2 (flag-gated): once process_verification is enabled, /verify must never
            # write an emotive verdict — process correctness is captured separately via
            # authorized/params_ok/data_verified below. The legacy verdict column (and the
            # 'verified' status jump it triggers) is only honored while the flag is off.
            process_flag_on = f.load_verification_config().process_verification.enabled
            apply_legacy_verdict = body.verdict is not None and not process_flag_on
            if apply_legacy_verdict:
                new_status = "verified"
            elif current_status == "unmatched":
                new_status = "unmatched"
            else:
                new_status = "pending_window"
            set_clauses = [
                "verification_result = ?",
                "verification_date = ?",
                f"verification_status = '{new_status}'",
                "updated_at = CURRENT_TIMESTAMP",
            ]
            update_params: list = [verification_result, verification_date_str]
            if apply_legacy_verdict:
                set_clauses.append("verdict = ?")
                update_params.append(body.verdict)
            update_params.extend([trade_id, current_updated_at])
            result = conn.execute(
                f"UPDATE trade_logs SET {', '.join(set_clauses)}"
                " WHERE id = ? AND COALESCE(verification_status, 'pending') IN ('pending', 'pending_window', 'unmatched')"
                " AND verdict IS NULL"
                " AND updated_at = ? RETURNING id",
                update_params,
            ).fetchone()

            if result is None:
                # Race: someone changed status or updated_at between SELECT and UPDATE
                raise HTTPException(
                    status_code=409,
                    detail={
                        "detail": "cannot verify",
                        "current_status": "unknown",
                        "hint": "concurrent update — please retry",
                    },
                )

            # 5. Best-effort scoring
            try:
                f.score_single_trade(conn, trade_id)
            except Exception as exc:
                f.logger.warning(
                    "score_single_trade after /verify failed for trade_id=%s: %s", trade_id, exc
                )

            # 5b. F1.2 process checks — independent of the flag (data entry is allowed
            # before the flag flips, PRD Rollout step 2) and best-effort like scoring.
            if any(v is not None for v in (body.authorized, body.params_ok, body.data_verified, body.notes)):
                try:
                    f.set_process_checks(
                        conn, trade_id,
                        authorized=body.authorized,
                        params_ok=body.params_ok,
                        data_verified=body.data_verified,
                        notes=body.notes,
                    )
                except Exception as exc:
                    f.logger.warning(
                        "set_process_checks after /verify failed for trade_id=%s: %s", trade_id, exc
                    )

            f.mark_dirty()

            # 6. Re-fetch updated row
            updated = f._fetch_trade_row(conn, trade_id)
        finally:
            conn.close()
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("trades/%d/verify failed", trade_id)
        raise HTTPException(status_code=500, detail=str(e))

    # F1.2 contract honesty: with the flag on, a legacy `verdict` in the body is
    # deliberately not written (emotive verdicts are retired). Say so in the
    # response instead of silently dropping it — pre-flag clients keep sending it.
    if body.verdict is not None and not apply_legacy_verdict:
        f.logger.warning(
            "trades/%d/verify: legacy verdict %r ignored (process_verification flag on)",
            trade_id, body.verdict,
        )
        if isinstance(updated, dict):
            updated["verdict_ignored"] = True

    return updated


@router.put("/trades/{trade_id}/process-checks")
async def update_process_checks(trade_id: int, body: ProcessChecksRequest):
    """Set F1.2 process checks (authorized/params_ok/data_verified/notes) for a trade.

    Independent of verification_status and the process_verification feature flag —
    data entry must be possible before the flag flips (PRD Rollout step 2: owner
    reviews the backfill CSV, then flips the flag; process checks need to already
    exist by then). Partial update: fields omitted (None) are left unchanged.
    An all-None body is rejected: set_process_checks always stamps
    process_checked_at, and a no-op call must not make the trade look reviewed.
    """
    f = _facade()
    if all(v is None for v in (body.authorized, body.params_ok, body.data_verified, body.notes)):
        raise HTTPException(
            status_code=422,
            detail="at least one of authorized/params_ok/data_verified/notes must be provided",
        )
    try:
        conn = f.duckdb.connect(f._get_db_path())
        try:
            existing = f._fetch_trade_row(conn, trade_id)
            if existing is None:
                raise HTTPException(status_code=404, detail="trade not found")

            f.set_process_checks(
                conn, trade_id,
                authorized=body.authorized,
                params_ok=body.params_ok,
                data_verified=body.data_verified,
                notes=body.notes,
            )
            f.mark_dirty()

            row = conn.execute(
                """
                SELECT id, rule_bucket, memo_id, process_authorized, process_params_ok,
                       process_data_verified, process_checked_at, process_notes, updated_at
                FROM trade_logs WHERE id = ?
                """,
                [trade_id],
            ).fetchone()
        finally:
            conn.close()
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("trades/%d/process-checks failed", trade_id)
        raise HTTPException(status_code=500, detail=str(e))

    cols = [
        "id", "rule_bucket", "memo_id", "process_authorized", "process_params_ok",
        "process_data_verified", "process_checked_at", "process_notes", "updated_at",
    ]
    return f._serialize_trade_row(row, cols)


@router.post("/trades/{trade_id}/reopen-verification")
async def reopen_verification(trade_id: int, body: ReopenVerificationRequest):
    """Revert a verified/blocked/pending_window trade back to an open verification state.

    Restores ``pending_window`` when linked to a broker transaction, or ``unmatched``
    when unlinked (keeping unlinked trades out of Compass provisional overlay and
    eligible for manual/auto matching). Clears verdict, outcome_pct, and
    verification_block_reason.
    """
    f = _facade()
    try:
        conn = f.duckdb.connect(f._get_db_path())
        try:
            # 1. Fetch current row
            existing = f._fetch_trade_row(conn, trade_id)
            if existing is None:
                raise HTTPException(status_code=404, detail="trade not found")

            # 2. Optimistic concurrency check
            current_updated_at = existing.get("updated_at")
            if body.expected_updated_at is not None:
                if current_updated_at != body.expected_updated_at:
                    raise HTTPException(
                        status_code=412,
                        detail={
                            "detail": "stale_updated_at",
                            "current_updated_at": current_updated_at,
                        },
                    )

            # 3. Atomic UPDATE — AND updated_at = ? prevents silent overwrites on concurrent requests.
            # Unlinked trades reopen to 'unmatched' so they never leak into Compass pending_window overlay.
            reopen_status_sql = (
                "CASE WHEN linked_transaction_id IS NULL THEN 'unmatched' ELSE 'pending_window' END"
                if f._table_has_column(conn, "trade_logs", "linked_transaction_id")
                else "'pending_window'"
            )
            result = conn.execute(
                f"""
                UPDATE trade_logs
                SET verification_status = {reopen_status_sql},
                    verdict = NULL,
                    outcome_pct = NULL,
                    verification_block_reason = NULL,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                  AND verification_status IN ('verified', 'verification_blocked', 'pending_window', 'pending')
                  AND updated_at = ?
                RETURNING id
                """,
                [trade_id, current_updated_at],
            ).fetchone()

            if result is None:
                # Race or already-pending — idempotent: return current row
                f.logger.debug("reopen-verification: trade_id=%s rowcount=0 — returning current row", trade_id)
            else:
                f.mark_dirty()

            # 4. Re-fetch updated row
            updated = f._fetch_trade_row(conn, trade_id)
        finally:
            conn.close()
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("trades/%d/reopen-verification failed", trade_id)
        raise HTTPException(status_code=500, detail=str(e))

    return updated
