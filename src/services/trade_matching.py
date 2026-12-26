"""Manual trade-to-transaction matching and trade currency editing (P7).

Pure domain service — no FastAPI imports. All SQL queries follow Rule 26
(``LOWER(transaction_type)`` and ``ABS(amount_net)`` on ``transactions``).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from src.services._trade_matching_takeover import (
    execute_atomic_match,
    imported_placeholder_guard_sql,
    resolve_takeover_target,
)
from src.services.decision_definitions import _columns, trade_currency_sql

SUPPORTED_CURRENCIES = frozenset({
    "CNY", "USD", "HKD", "EUR", "GBP", "JPY", "SGD", "AUD", "CAD", "CHF",
})
_BUY_TOKENS = frozenset({"buy", "vest", "dca", "add"})
_SELL_TOKENS = frozenset({"sell", "trim", "redeem"})


class TradeMatchError(Exception):
    """Domain error mapped cleanly to HTTP status + Rule 12 error envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 422,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra or {}


class TradeNotFoundError(TradeMatchError):
    def __init__(self, trade_id: int) -> None:
        super().__init__("trade_not_found", f"Trade {trade_id} not found.", status_code=404)


class TransactionNotFoundError(TradeMatchError):
    def __init__(self, transaction_id: int) -> None:
        super().__init__("transaction_not_found", f"Transaction {transaction_id} not found.", status_code=404)


class TradeMatchValidationError(TradeMatchError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code, message, status_code=422)


class TradeMatchConflictError(TradeMatchError):
    def __init__(self, code: str, message: str, extra: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(code, message, status_code=409, extra=extra)


class TradeStaleError(TradeMatchError):
    def __init__(self, current_updated_at: Optional[str]) -> None:
        super().__init__(
            "stale_updated_at",
            "Trade was modified concurrently; refresh and retry.",
            status_code=412,
            extra={"current_updated_at": current_updated_at},
        )


def _as_date(value: Any) -> date:
    if value is None:
        raise TradeMatchValidationError("invalid_date", "Record date is missing.")
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        raise TradeMatchValidationError("invalid_date", "Record date is invalid.") from exc


def _iso_timestamp(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat(timespec="microseconds")
    return str(value)


def _norm_str(value: Any) -> Optional[str]:
    text = str(value).strip() if value is not None else ""
    return text or None


def _norm_currency(value: Any) -> Optional[str]:
    text = _norm_str(value)
    return text.upper() if text else None


def _direction(value: Any) -> Optional[str]:
    text = str(value or "").strip().lower()
    if not text:
        return None
    if text in _BUY_TOKENS or "buy" in text or "买" in text or "申购" in text or "定投" in text:
        return "buy"
    if text in _SELL_TOKENS or "sell" in text or "卖" in text or "赎回" in text:
        return "sell"
    return None


def _to_float(value: Any) -> Optional[float]:
    return float(value) if value is not None else None


def _amount_proximity(trade_amount: Optional[float], tx_gross: Optional[float], tx_abs_net: Optional[float]) -> float:
    if trade_amount is None:
        return float("inf")
    cand = abs(tx_gross) if tx_gross is not None else tx_abs_net
    return abs(cand - abs(trade_amount)) if cand is not None else float("inf")


def get_match_candidates(db: Any, trade_id: int, window_days: int = 30) -> Dict[str, Any]:
    """List non-provisional broker transactions matching a trade's asset within ±window_days."""
    if not isinstance(window_days, int) or window_days < 1 or window_days > 90:
        raise TradeMatchValidationError("invalid_window_days", "window_days must be between 1 and 90.")

    cur_sql = trade_currency_sql(db, "t")
    trade_row = db.execute(
        f"SELECT t.id, t.asset_id, t.asset_name, t.log_date, t.action, t.amount, {cur_sql} "
        "FROM trade_logs t WHERE t.id = ?",
        [trade_id],
    ).fetchone()
    if trade_row is None:
        raise TradeNotFoundError(trade_id)

    t_id, asset_id, asset_name, log_date_raw, action, amount_raw, currency = trade_row
    log_d = _as_date(log_date_raw)
    trade_amount = _to_float(amount_raw)
    trade_dir = _direction(action)

    tx_cols = _columns(db, "transactions")
    provisional_filter = "AND COALESCE(tx.is_provisional, FALSE) = FALSE" if "is_provisional" in tx_cols else ""
    account_col = "tx.account" if "account" in tx_cols else "NULL"
    memo_col = "tx.memo" if "memo" in tx_cols else "NULL"
    currency_col = "tx.currency" if "currency" in tx_cols else "NULL"
    source_col = "tx.source_system" if "source_system" in tx_cols else "NULL"
    start_date, end_date = log_d - timedelta(days=window_days), log_d + timedelta(days=window_days)

    placeholder_guard = imported_placeholder_guard_sql(db, alias="tl", tx_alias="tx")
    rows = db.execute(
        f"""
        SELECT tx.id, tx.transaction_date, LOWER(COALESCE(tx.transaction_type, '')) AS tx_type_lower,
               tx.transaction_type, tx.quantity, tx.price_unit, tx.amount_gross,
               ABS(tx.amount_net) AS abs_amount_net, tx.amount_net, {currency_col} AS currency,
               {source_col} AS source_system, {account_col} AS account, {memo_col} AS memo,
               (SELECT MIN(tl.id) FROM trade_logs tl WHERE tl.linked_transaction_id = tx.id),
               (SELECT COUNT(*) FROM trade_logs tl WHERE tl.linked_transaction_id = tx.id AND tl.id <> ?),
               (SELECT COUNT(*) FROM trade_logs tl WHERE tl.linked_transaction_id = tx.id AND tl.id <> ? AND {placeholder_guard})
        FROM transactions tx
        WHERE tx.asset_id = ? AND CAST(tx.transaction_date AS DATE) BETWEEN ? AND ? {provisional_filter}
        """,
        [trade_id, trade_id, asset_id, start_date, end_date],
    ).fetchall()

    candidates: List[Dict[str, Any]] = []
    sort_entries: List[tuple] = []

    for row in rows:
        (
            tx_id, tx_date_raw, tx_type_lower, tx_type_raw,
            qty, price_unit, amount_gross, abs_amount_net, amount_net,
            tx_currency, source_system, account, memo, already_linked,
            other_linked_count, takeover_eligible_count,
        ) = row
        tx_d = _as_date(tx_date_raw)
        tx_dir = _direction(tx_type_lower)
        direction_matches = bool(trade_dir and tx_dir and trade_dir == tx_dir)
        day_diff = (tx_d - log_d).days
        gross_f = _to_float(amount_gross)
        abs_net_f = _to_float(abs_amount_net)
        net_f = _to_float(amount_net)
        proximity = _amount_proximity(trade_amount, gross_f, abs_net_f)
        can_takeover = int(other_linked_count or 0) == 1 and int(takeover_eligible_count or 0) == 1

        item: Dict[str, Any] = {
            "id": int(tx_id),
            "transaction_date": tx_d.isoformat(),
            "transaction_type": str(tx_type_raw or tx_type_lower or ""),
            "quantity": _to_float(qty),
            "price_unit": _to_float(price_unit),
            "amount_gross": gross_f,
            "amount_net": net_f,
            "currency": _norm_currency(tx_currency),
            "source_system": _norm_str(source_system),
            "account": _norm_str(account),
            "memo": _norm_str(memo),
            "direction_matches": direction_matches,
            "day_diff": day_diff,
            "already_linked_trade_id": int(already_linked) if already_linked is not None else None,
            "can_takeover_linked_trade": can_takeover,
        }
        sort_entries.append((
            0 if direction_matches else 1,
            abs(day_diff),
            proximity,
            int(tx_id),
            item,
        ))

    sort_entries.sort(key=lambda entry: entry[:4])
    candidates = [entry[4] for entry in sort_entries]

    return {
        "trade_id": int(t_id),
        "asset_id": str(asset_id),
        "asset_name": _norm_str(asset_name),
        "log_date": log_d.isoformat(),
        "action": str(action),
        "amount": trade_amount,
        "currency": _norm_currency(currency),
        "window_days": window_days,
        "candidates": candidates,
    }


def match_trade_to_transaction(
    db: Any,
    trade_id: int,
    transaction_id: int,
    expected_updated_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Manually link a trade_logs row to a non-provisional broker transaction."""
    trade_cols = _columns(db, "trade_logs")
    has_currency = "currency" in trade_cols
    has_status = "verification_status" in trade_cols
    has_updated_at = "updated_at" in trade_cols

    updated_col = "updated_at" if has_updated_at else "NULL"
    status_col = "verification_status" if has_status else "NULL"
    cur_col = "currency" if has_currency else "NULL"

    trade = db.execute(
        f"SELECT id, asset_id, {status_col}, {cur_col}, {updated_col}, linked_transaction_id "
        "FROM trade_logs WHERE id = ?",
        [trade_id],
    ).fetchone()
    if trade is None:
        raise TradeNotFoundError(trade_id)

    current_updated_at = _iso_timestamp(trade[4])
    if expected_updated_at is not None and current_updated_at != expected_updated_at:
        raise TradeStaleError(current_updated_at)

    existing_tx_id = int(trade[5]) if trade[5] is not None else None
    if existing_tx_id is not None and existing_tx_id != transaction_id:
        raise TradeMatchConflictError(
            "trade_already_linked",
            f"Trade {trade_id} is already linked to transaction {existing_tx_id}.",
            extra={"linked_transaction_id": existing_tx_id},
        )

    tx_cols = _columns(db, "transactions")
    prov_col = "COALESCE(is_provisional, FALSE)" if "is_provisional" in tx_cols else "FALSE"
    tx_cur_col = "currency" if "currency" in tx_cols else "NULL"

    tx = db.execute(
        f"SELECT id, asset_id, {prov_col}, {tx_cur_col} FROM transactions WHERE id = ?",
        [transaction_id],
    ).fetchone()
    if tx is None:
        raise TransactionNotFoundError(transaction_id)

    tx_asset_id, tx_provisional, tx_currency_raw = tx[1], bool(tx[2]), tx[3]
    if tx_provisional:
        raise TradeMatchValidationError("provisional_transaction", "Provisional transactions cannot be manually matched.")
    if str(tx_asset_id) != str(trade[1]):
        raise TradeMatchValidationError("asset_mismatch", "Transaction asset_id does not match the trade's asset_id.")

    takeover_id, conflict_id = resolve_takeover_target(db, trade_id, transaction_id)
    if conflict_id is not None:
        raise TradeMatchConflictError(
            "transaction_already_linked",
            f"Transaction {transaction_id} is already linked to trade {conflict_id}.",
            extra={"linked_trade_id": conflict_id},
        )

    tx_currency = _norm_currency(tx_currency_raw)
    set_clauses: List[str] = ["linked_transaction_id = ?"]
    params: List[Any] = [transaction_id]

    if has_currency and tx_currency:
        set_clauses.append("currency = COALESCE(NULLIF(TRIM(currency), ''), ?)")
        params.append(tx_currency)
    if has_status:
        verdict_branch = "WHEN verdict IS NOT NULL THEN 'verified' " if "verdict" in trade_cols else ""
        set_clauses.append(
            f"verification_status = CASE {verdict_branch}"
            "WHEN verification_status IN ('pending', 'unmatched') OR verification_status IS NULL THEN 'pending_window' "
            "ELSE verification_status END"
        )
    if has_updated_at:
        set_clauses.append("updated_at = CURRENT_TIMESTAMP")

    where_clauses = [
        "id = ?",
        "(linked_transaction_id IS NULL OR linked_transaction_id = ?)",
        "NOT EXISTS (SELECT 1 FROM trade_logs tl WHERE tl.linked_transaction_id = ? AND tl.id <> ?)",
    ]
    params.extend([trade_id, transaction_id, transaction_id, trade_id])
    if expected_updated_at is not None and has_updated_at:
        where_clauses.append("updated_at = ?")
        params.append(trade[4])

    updated_ok, replaced_trade_id, raced_conflict = execute_atomic_match(
        db,
        takeover_id=takeover_id,
        transaction_id=transaction_id,
        set_clauses=set_clauses,
        where_clauses=where_clauses,
        params=params,
    )
    if raced_conflict is not None:
        raise TradeMatchConflictError(
            "transaction_already_linked",
            f"Transaction {transaction_id} is already linked to trade {raced_conflict}.",
            extra={"linked_trade_id": raced_conflict},
        )
    if not updated_ok:
        raced = db.execute(
            "SELECT id FROM trade_logs WHERE linked_transaction_id = ? AND id <> ? LIMIT 1",
            [transaction_id, trade_id],
        ).fetchone()
        if raced is not None:
            raise TradeMatchConflictError(
                "transaction_already_linked",
                f"Transaction {transaction_id} is already linked to trade {raced[0]}.",
                extra={"linked_trade_id": int(raced[0])},
            )
        raise TradeStaleError(current_updated_at)

    refreshed = db.execute(
        f"SELECT id, asset_id, linked_transaction_id, {status_col}, {cur_col}, {updated_col} "
        "FROM trade_logs WHERE id = ?",
        [trade_id],
    ).fetchone()
    return {
        "id": int(refreshed[0]),
        "asset_id": str(refreshed[1]),
        "linked_transaction_id": int(refreshed[2]) if refreshed[2] is not None else None,
        "verification_status": _norm_str(refreshed[3]),
        "currency": _norm_currency(refreshed[4]),
        "updated_at": _iso_timestamp(refreshed[5]),
        "replaced_trade_id": replaced_trade_id,
    }


def update_trade_currency(db: Any, trade_id: int, currency: str) -> Dict[str, Any]:
    """Update trade_logs.currency with a validated ISO currency code from SUPPORTED_CURRENCIES."""
    normalized = (currency or "").strip().upper()
    if normalized not in SUPPORTED_CURRENCIES:
        raise TradeMatchValidationError(
            "invalid_currency",
            f"Currency must be one of: {', '.join(sorted(SUPPORTED_CURRENCIES))}.",
        )

    trade_cols = _columns(db, "trade_logs")
    has_updated_at = "updated_at" in trade_cols
    updated_col = "updated_at" if has_updated_at else "NULL"

    existing = db.execute("SELECT id FROM trade_logs WHERE id = ?", [trade_id]).fetchone()
    if existing is None:
        raise TradeNotFoundError(trade_id)

    set_sql = "currency = ?, updated_at = CURRENT_TIMESTAMP" if has_updated_at else "currency = ?"
    db.execute(f"UPDATE trade_logs SET {set_sql} WHERE id = ?", [normalized, trade_id])

    row = db.execute(
        f"SELECT id, currency, {updated_col} FROM trade_logs WHERE id = ?",
        [trade_id],
    ).fetchone()
    return {
        "id": int(row[0]),
        "currency": _norm_currency(row[1]),
        "updated_at": _iso_timestamp(row[2]),
    }
