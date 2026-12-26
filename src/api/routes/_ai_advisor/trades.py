"""Asset search and manual trade recording CRUD endpoints."""

from __future__ import annotations

import math
from datetime import date as _date
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from .helpers import _facade
from .schemas import CreateTradeRequest

router = APIRouter()


@router.get("/assets/search")
async def search_assets(q: str = Query(default="")):
    """Search asset registry by id or display name. Min 2 chars."""
    f = _facade()
    if len(q) < 2:
        return {"assets": []}
    # Escape wildcards
    q_escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            # Prefer latest holding currency, then latest transaction currency, over
            # asset_registry.base_currency (which defaults to 'CNY' even for USD assets).
            cur_legs: list[str] = []
            if (
                f._table_has_column(conn, "holdings", "asset_id")
                and f._table_has_column(conn, "holdings", "currency")
                and f._table_has_column(conn, "holdings", "snapshot_date")
            ):
                shadow_ord = (
                    "COALESCE(_h.is_shadow, FALSE) ASC, "
                    if f._table_has_column(conn, "holdings", "is_shadow")
                    else ""
                )
                cur_legs.append(
                    f"(SELECT NULLIF(TRIM(_h.currency), '') FROM holdings _h "
                    f"WHERE _h.asset_id = ar.canonical_id AND NULLIF(TRIM(_h.currency), '') IS NOT NULL "
                    f"ORDER BY {shadow_ord}_h.snapshot_date DESC LIMIT 1)"
                )
            if (
                f._table_has_column(conn, "transactions", "asset_id")
                and f._table_has_column(conn, "transactions", "currency")
                and f._table_has_column(conn, "transactions", "transaction_date")
            ):
                id_ord = ", _tx.id DESC" if f._table_has_column(conn, "transactions", "id") else ""
                cur_legs.append(
                    f"(SELECT NULLIF(TRIM(_tx.currency), '') FROM transactions _tx "
                    f"WHERE _tx.asset_id = ar.canonical_id AND NULLIF(TRIM(_tx.currency), '') IS NOT NULL "
                    f"ORDER BY _tx.transaction_date DESC{id_ord} LIMIT 1)"
                )
            cur_legs.append("NULLIF(TRIM(ar.base_currency), '')")
            cur_expr = cur_legs[0] if len(cur_legs) == 1 else f"COALESCE({', '.join(cur_legs)})"
            rows = conn.execute(
                f"""
                SELECT ar.canonical_id, ar.display_name, ar.asset_class, UPPER({cur_expr})
                FROM asset_registry ar
                WHERE ar.canonical_id ILIKE '%' || ? || '%' ESCAPE '\\'
                   OR ar.display_name ILIKE '%' || ? || '%' ESCAPE '\\'
                LIMIT 20
                """,
                [q_escaped, q_escaped],
            ).fetchall()
        finally:
            conn.close()
        return {
            "assets": [
                {
                    "asset_id": r[0],
                    "display_name": r[1],
                    "asset_class": r[2],
                    "base_currency": r[3],
                }
                for r in rows
            ]
        }
    except Exception as e:
        f.logger.exception("assets/search failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/trades", status_code=201)
async def create_trade(request: CreateTradeRequest):
    """Record a manual trade into trade_logs. Never touches transactions table."""
    f = _facade()

    # Validate action
    if request.action not in ("Buy", "Sell"):
        raise HTTPException(status_code=422, detail="action must be 'Buy' or 'Sell'")

    # Validate date
    try:
        _date.fromisoformat(request.log_date)
    except ValueError:
        raise HTTPException(status_code=422, detail="log_date must be YYYY-MM-DD")

    # Reject non-finite numeric inputs
    for field_name, val in [("price", request.price), ("quantity", request.quantity), ("amount", request.amount)]:
        if val is not None and not math.isfinite(val):
            raise HTTPException(status_code=422, detail=f"{field_name} must be a finite number")

    # Validate amount OR (price AND quantity)
    has_amount = request.amount is not None and request.amount > 0
    has_price_qty = (
        request.price is not None and request.price > 0
        and request.quantity is not None and request.quantity > 0
    )
    if not has_amount and not has_price_qty:
        raise HTTPException(
            status_code=422,
            detail="Must provide amount > 0, or both price > 0 and quantity > 0",
        )
    # Validate all monetary values are positive
    for field_name, val in [("price", request.price), ("quantity", request.quantity), ("amount", request.amount)]:
        if val is not None and val <= 0:
            raise HTTPException(status_code=422, detail=f"{field_name} must be positive")

    linked_memo_id: Optional[int] = None

    req_cur = (request.currency or "").strip().upper() or None
    fallback_cur: Optional[str] = None
    has_asset_holdings = False

    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            asset_row = conn.execute(
                "SELECT display_name, base_currency FROM asset_registry WHERE canonical_id = ?",
                [request.asset_id],
            ).fetchone()
            # Holdings-before-registry provenance (B4): asset_registry.base_currency defaults
            # to 'CNY' even for USD assets, so check holdings/transactions before registry.
            if asset_row is not None and not req_cur:
                fallback_queries = []
                if f._table_has_column(conn, "holdings", "currency"):
                    has_hold_row = conn.execute(
                        "SELECT 1 FROM holdings WHERE asset_id = ? LIMIT 1",
                        [request.asset_id],
                    ).fetchone()
                    has_asset_holdings = has_hold_row is not None
                    shadow_ord = "COALESCE(is_shadow, FALSE) ASC, " if f._table_has_column(conn, "holdings", "is_shadow") else ""
                    fallback_queries.append(
                        f"SELECT NULLIF(TRIM(currency), '') FROM holdings "
                        f"WHERE asset_id = ? AND NULLIF(TRIM(currency), '') IS NOT NULL "
                        f"ORDER BY {shadow_ord}snapshot_date DESC LIMIT 1"
                    )
                if f._table_has_column(conn, "transactions", "currency"):
                    fallback_queries.append(
                        "SELECT NULLIF(TRIM(currency), '') FROM transactions "
                        "WHERE asset_id = ? AND NULLIF(TRIM(currency), '') IS NOT NULL "
                        "ORDER BY transaction_date DESC, id DESC LIMIT 1"
                    )
                for sql in fallback_queries:
                    try:
                        cur_row = conn.execute(sql, [request.asset_id]).fetchone()
                        if cur_row and cur_row[0]:
                            fallback_cur = str(cur_row[0]).strip().upper()
                            break
                    except Exception as exc:
                        f.logger.debug("trades POST: fallback currency lookup failed for %s: %s", request.asset_id, exc)
            if request.memo_id is not None:
                try:
                    memo_row = conn.execute(
                        "SELECT id FROM strategy_memos WHERE id = ?",
                        [request.memo_id],
                    ).fetchone()
                except Exception:
                    memo_row = None
                if memo_row is not None:
                    linked_memo_id = int(memo_row[0])
        finally:
            conn.close()
    except Exception as e:
        f.logger.exception("trades POST: asset lookup failed")
        raise HTTPException(status_code=500, detail=str(e))

    if asset_row is None:
        asset_name = request.asset_name or request.asset_id
        currency = req_cur or "USD"
    else:
        asset_name = request.asset_name or asset_row[0]
        reg_cur = (str(asset_row[1]).strip().upper() if asset_row[1] is not None else "") or None
        currency = req_cur or fallback_cur or (None if has_asset_holdings else reg_cur)

    # Compute amount if not provided
    amount = request.amount if has_amount else (request.price * request.quantity)
    has_linked_memo_id = False
    has_verification_status = False

    try:
        conn = f.duckdb.connect(f._get_db_path())
        try:
            has_linked_memo_id = f._table_has_column(conn, "trade_logs", "linked_memo_id")
            has_verification_status = f._table_has_column(conn, "trade_logs", "verification_status")

            columns = [
                "log_date",
                "asset_id",
                "asset_name",
                "action",
                "price",
                "quantity",
                "amount",
                "currency",
                "decision_reason",
                "suggestion_source",
            ]
            values = [
                request.log_date,
                request.asset_id,
                asset_name,
                request.action,
                request.price,
                request.quantity,
                amount,
                currency,
                request.decision_reason,
                "manual",
            ]

            if has_linked_memo_id:
                columns.append("linked_memo_id")
                values.append(linked_memo_id)
            if has_verification_status:
                columns.append("verification_status")
                values.append("pending")

            placeholders = ", ".join("?" for _ in values)
            row = conn.execute(
                f"""
                INSERT INTO trade_logs ({", ".join(columns)})
                VALUES ({placeholders})
                RETURNING id
                """,
                values,
            ).fetchone()
            trade_id = row[0] if row else None
            if trade_id is not None:
                try:
                    f.score_single_trade(conn, trade_id)
                except Exception:
                    f.logger.exception("trades POST: score_single_trade failed for trade_id=%s", trade_id)
            f.mark_dirty()
        finally:
            conn.close()
    except Exception as e:
        f.logger.exception("trades POST: insert failed")
        raise HTTPException(status_code=500, detail=str(e))

    return {
        "id": trade_id,
        "log_date": request.log_date,
        "asset_id": request.asset_id,
        "asset_name": asset_name,
        "action": request.action,
        "price": request.price,
        "quantity": request.quantity,
        "amount": amount,
        "currency": currency,
        "decision_reason": request.decision_reason,
        "suggestion_source": "manual",
        "linked_memo_id": linked_memo_id if has_linked_memo_id else None,
        "verification_status": "pending" if has_verification_status else None,
    }


@router.get("/trades")
async def list_trades(limit: int = Query(default=50, ge=1, le=1000)):
    """List recent trade log entries."""
    f = _facade()
    try:
        conn = f.connect_read_connection(f._get_db_path())
        try:
            select_linked_memo = ", t.linked_memo_id" if f._table_has_column(conn, "trade_logs", "linked_memo_id") else ", NULL AS linked_memo_id"
            select_verification_status = ", t.verification_status" if f._table_has_column(conn, "trade_logs", "verification_status") else ", NULL AS verification_status"
            select_process_notes = ", t.process_notes" if f._table_has_column(conn, "trade_logs", "process_notes") else ", NULL AS process_notes"
            cur_sql = f.trade_currency_sql(conn, "t")
            rows = conn.execute(
                f"""
                SELECT t.id, t.log_date, t.asset_id, t.asset_name, t.action, t.price, t.quantity,
                       t.amount, {cur_sql} AS currency, t.decision_reason, t.suggestion_source{select_linked_memo}{select_verification_status}{select_process_notes}
                FROM trade_logs t
                ORDER BY t.log_date DESC, t.id DESC
                LIMIT ?
                """,
                [limit],
            ).fetchall()
        finally:
            conn.close()
        return {
            "trades": [
                {
                    "id": r[0],
                    "log_date": str(r[1]),
                    "asset_id": r[2],
                    "asset_name": r[3],
                    "action": r[4],
                    "price": float(r[5]) if r[5] is not None else None,
                    "quantity": float(r[6]) if r[6] is not None else None,
                    "amount": float(r[7]) if r[7] is not None else None,
                    "currency": r[8],
                    "decision_reason": r[9],
                    "suggestion_source": r[10],
                    "linked_memo_id": int(r[11]) if r[11] is not None else None,
                    "verification_status": r[12] or "pending",
                    "process_notes": r[13],
                }
                for r in rows
            ]
        }
    except Exception as e:
        f.logger.exception("trades GET failed")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/trades/{trade_id}", status_code=204)
async def delete_trade(trade_id: int):
    """Delete a trade. Only allowed for manual/human/user-sourced trades."""
    f = _facade()
    try:
        conn = f.duckdb.connect(f._get_db_path())
        try:
            # First check existence and source
            row = conn.execute(
                "SELECT id, suggestion_source FROM trade_logs WHERE id = ?",
                [trade_id],
            ).fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail=f"Trade {trade_id} not found")
            suggestion_source = (row[1] or "").strip().lower()
            if suggestion_source not in ("manual", "human", "user"):
                raise HTTPException(
                    status_code=403,
                    detail=f"Cannot delete trade with suggestion_source='{row[1]}'. Only manual/human/user trades may be deleted.",
                )
            # Atomic delete with guard — protects against TOCTOU
            deleted = conn.execute(
                """DELETE FROM trade_logs
                   WHERE id = ?
                   AND LOWER(TRIM(COALESCE(suggestion_source, ''))) IN ('manual', 'human', 'user')
                   RETURNING id""",
                [trade_id],
            ).fetchone()
            if deleted is None:
                # Race: another request changed suggestion_source between check and delete
                raise HTTPException(status_code=403, detail="Trade is no longer deletable")
            f.mark_dirty()
        finally:
            conn.close()
    except HTTPException:
        raise
    except Exception as e:
        f.logger.exception("trades DELETE: failed")
        raise HTTPException(status_code=500, detail=str(e))
    return None
