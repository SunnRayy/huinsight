"""Guarded takeover helpers for manual trade-to-transaction matching (P20-1, Option B).

When manually matching an unmatched decision to a broker transaction that is already
claimed by an auto-backfilled ``suggestion_source = 'imported'`` placeholder row,
takeover is permitted ONLY when that single existing row is strictly unjudged,
contains no human notes/edits/custom rationale, and has zero child-table references
(``insight_trade_links``, ``verdict_audit``, ``ai_report_trades``).

Any violation fails closed so the caller returns ``409 transaction_already_linked``
with zero database mutations.
"""
from __future__ import annotations

from typing import Any, List, Optional, Tuple

from src.services.decision_definitions import _columns

# Text columns on trade_logs that must be NULL or whitespace-only on an untouched
# sync-imported placeholder row.
_BLANK_TEXT_COLS = (
    "verdict",
    "verdict_archived",
    "verification_result",
    "verification_block_reason",
    "decision_grade",
    "user_notes",
    "ai_suggestion",
    "memo_id",
    "process_notes",
)

# Non-text (date / numeric / boolean / timestamp / integer FK) columns that must be NULL.
_NULL_NON_TEXT_COLS = (
    "verification_date",
    "outcome_pct",
    "pnl_pct",
    "pnl_amount",
    "linked_memo_id",
    "process_authorized",
    "process_params_ok",
    "process_data_verified",
    "process_checked_at",
)

# Child tables storing trade_logs.id in ``trade_id``. Any reference blocks takeover.
_CHILD_REF_TABLES = (
    "insight_trade_links",
    "verdict_audit",
    "ai_report_trades",
)


def imported_placeholder_guard_sql(
    db: Any,
    alias: str = "trade_logs",
    tx_alias: Optional[str] = None,
) -> str:
    """Return a SQL boolean predicate matching ONLY a clean, unjudged imported placeholder.

    Fail-closed: returns ``FALSE`` if required provenance columns are absent.
    When ``tx_alias`` is provided (e.g. inside a query already scanning ``transactions tx``),
    transaction-relative checks compare directly against ``tx_alias``; otherwise they use
    a correlated ``EXISTS`` over ``transactions`` so the predicate works inside both
    ``SELECT`` and ``DELETE FROM trade_logs WHERE ...``.
    """
    trade_cols = _columns(db, "trade_logs")
    if "suggestion_source" not in trade_cols or "linked_transaction_id" not in trade_cols:
        return "FALSE"

    p = f"{alias}."
    clauses: List[str] = [
        f"LOWER(TRIM(COALESCE({p}suggestion_source, ''))) = 'imported'",
    ]

    if "verification_status" in trade_cols:
        clauses.append(
            f"COALESCE(LOWER(TRIM({p}verification_status)), 'pending') <> 'verification_blocked'"
        )

    for col in _BLANK_TEXT_COLS:
        if col in trade_cols:
            clauses.append(f"NULLIF(TRIM(CAST({p}{col} AS VARCHAR)), '') IS NULL")

    for col in _NULL_NON_TEXT_COLS:
        if col in trade_cols:
            clauses.append(f"{p}{col} IS NULL")

    if "vote_breakdown" in trade_cols:
        clauses.append(f"NULLIF(TRIM(CAST({p}vote_breakdown AS VARCHAR)), '') IS NULL")

    # Transaction-relative defaults: sync backfill copies transactions.memo -> decision_reason
    # and transactions.currency -> currency. Any non-blank value differing from the linked
    # transaction indicates an owner edit and blocks takeover.
    tx_cols = _columns(db, "transactions")
    tp = f"{tx_alias}." if tx_alias else "_tm_tx."
    tx_checks: List[str] = []

    if "decision_reason" in trade_cols:
        if "memo" in tx_cols:
            tx_checks.append(
                f"(NULLIF(TRIM({p}decision_reason), '') IS NULL "
                f"OR TRIM({p}decision_reason) = TRIM(COALESCE({tp}memo, '')))"
            )
        else:
            clauses.append(f"NULLIF(TRIM({p}decision_reason), '') IS NULL")

    if "currency" in trade_cols:
        if "currency" in tx_cols:
            tx_checks.append(
                f"(NULLIF(TRIM({p}currency), '') IS NULL "
                f"OR UPPER(TRIM({p}currency)) = UPPER(TRIM(COALESCE({tp}currency, ''))))"
            )
        else:
            clauses.append(f"NULLIF(TRIM({p}currency), '') IS NULL")

    if tx_checks:
        if tx_alias:
            clauses.extend(tx_checks)
        else:
            clauses.append(
                "EXISTS (SELECT 1 FROM transactions _tm_tx "
                f"WHERE _tm_tx.id = {p}linked_transaction_id AND {' AND '.join(tx_checks)})"
            )

    for table in _CHILD_REF_TABLES:
        if "trade_id" in _columns(db, table):
            clauses.append(
                f"NOT EXISTS (SELECT 1 FROM {table} _tm_ref WHERE _tm_ref.trade_id = {p}id)"
            )

    return "(" + " AND ".join(clauses) + ")"


def is_takeover_eligible_placeholder(
    db: Any,
    placeholder_id: int,
    transaction_id: int,
) -> bool:
    """Return True iff ``placeholder_id`` linked to ``transaction_id`` passes all guards."""
    guard = imported_placeholder_guard_sql(db, alias="tl", tx_alias="tx")
    row = db.execute(
        f"""
        SELECT 1
        FROM trade_logs tl
        JOIN transactions tx ON tx.id = tl.linked_transaction_id
        WHERE tl.id = ?
          AND tl.linked_transaction_id = ?
          AND {guard}
        LIMIT 1
        """,
        [placeholder_id, transaction_id],
    ).fetchone()
    return row is not None


def delete_takeover_placeholder(
    db: Any,
    placeholder_id: int,
    transaction_id: int,
) -> Optional[int]:
    """Atomically delete ``placeholder_id`` ONLY if it still satisfies all takeover guards.

    Must be invoked inside an active database transaction so a subsequent failure
    rolls back the deletion. Returns the deleted row id, or ``None`` if the guard
    no longer matched (e.g. concurrent edit).
    """
    guard = imported_placeholder_guard_sql(db, alias="trade_logs", tx_alias=None)
    deleted = db.execute(
        f"""
        DELETE FROM trade_logs
        WHERE id = ?
          AND linked_transaction_id = ?
          AND {guard}
        RETURNING id
        """,
        [placeholder_id, transaction_id],
    ).fetchone()
    return int(deleted[0]) if deleted is not None else None


def resolve_takeover_target(
    db: Any,
    trade_id: int,
    transaction_id: int,
) -> Tuple[Optional[int], Optional[int]]:
    """Inspect any other trade_logs rows linked to ``transaction_id``.

    Returns ``(takeover_id, conflict_trade_id)``:
    - ``(None, None)`` when ``transaction_id`` is unclaimed by any other trade.
    - ``(placeholder_id, None)`` when claimed by exactly one clean imported placeholder.
    - ``(None, blocking_id)`` when claimed by a non-takeover row (or multiple rows).
    """
    others = db.execute(
        "SELECT id FROM trade_logs WHERE linked_transaction_id = ? AND id <> ? ORDER BY id",
        [transaction_id, trade_id],
    ).fetchall()
    if not others:
        return None, None
    first_id = int(others[0][0])
    if len(others) > 1 or not is_takeover_eligible_placeholder(db, first_id, transaction_id):
        return None, first_id
    return first_id, None


def _safe_rollback(db: Any) -> None:
    try:
        db.execute("ROLLBACK")
    except Exception:
        pass


def execute_atomic_match(
    db: Any,
    *,
    takeover_id: Optional[int],
    transaction_id: int,
    set_clauses: List[str],
    where_clauses: List[str],
    params: List[Any],
) -> Tuple[bool, Optional[int], Optional[int]]:
    """Atomically delete ``takeover_id`` (if set) and apply the match UPDATE in one transaction.

    Returns ``(updated, replaced_trade_id, conflict_trade_id)``. Any error or failed
    guard rolls back the entire transaction so no placeholder is ever deleted without
    linking the target decision.
    """
    replaced_trade_id: Optional[int] = None
    db.execute("BEGIN TRANSACTION")
    try:
        if takeover_id is not None:
            replaced_trade_id = delete_takeover_placeholder(db, takeover_id, transaction_id)
            if replaced_trade_id is None:
                _safe_rollback(db)
                return False, None, takeover_id
        updated = db.execute(
            f"UPDATE trade_logs SET {', '.join(set_clauses)} WHERE {' AND '.join(where_clauses)} RETURNING id",
            params,
        ).fetchone()
        if updated is None:
            _safe_rollback(db)
            return False, None, None
        db.execute("COMMIT")
        return True, replaced_trade_id, None
    except Exception:
        _safe_rollback(db)
        raise
