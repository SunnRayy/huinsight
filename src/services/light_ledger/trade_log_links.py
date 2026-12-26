"""The decision log's link to a ledger row that a web entry moves or removes (light-web-ledger.md §3.3 item 2).

DuckDB 1.4.3 refuses to change an indexed column of a ``transactions`` row, or to remove the row, while
``trade_logs.linked_transaction_id`` points at it, and it judges by what is committed. So links are cut in one
transaction and the row changes in the next one (V200 pattern).

A log the sync filled in (``suggestion_source`` empty or ``imported``) and the owner never touched goes with its
trade. Everything the owner wrote stays, without a link: a judged decision stays ``verified``, any other waits for
a match.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Iterable, List, Sequence

from src.services.decision_definitions import owner_verdict_sql

#: Columns only the owner fills. One of them, or the owner's own verdict, makes a sync-made log the owner's.
_OWNER_COLUMNS = ("user_notes", "process_notes", "process_checked_at", "memo_id", "linked_memo_id", "decision_grade")
_IMPORTED = "(suggestion_source IS NULL OR suggestion_source = 'imported')"


@dataclass(frozen=True)
class LinkedLog:
    log_id: int
    tx_id: int
    imported: bool              # written by the sync's backfill, so its figures follow the ledger row
    owner_content: bool


def _in(values: Sequence) -> str:
    return ", ".join("?" for _ in values)


def linked_logs(db, tx_ids: Iterable[int]) -> List[LinkedLog]:
    ids = sorted(set(tx_ids))
    if not ids:
        return []
    touched = " OR ".join([*(f"NULLIF(TRIM(CAST({c} AS VARCHAR)), '') IS NOT NULL" for c in _OWNER_COLUMNS),
                           owner_verdict_sql("trade_logs")])
    rows = db.execute(
        f"""SELECT id, linked_transaction_id, {_IMPORTED},
                   {touched} OR EXISTS (SELECT 1 FROM insight_trade_links l
                                        WHERE l.trade_id = trade_logs.id AND l.link_type = 'manual')
            FROM trade_logs WHERE linked_transaction_id IN ({_in(ids)}) ORDER BY id""", ids).fetchall()
    return [LinkedLog(int(r[0]), int(r[1]), bool(r[2]), bool(r[3])) for r in rows]


def holds_links(db, tx_ids: Iterable[int]) -> bool:
    ids = sorted(set(tx_ids))
    return bool(ids) and db.execute(
        f"SELECT EXISTS (SELECT 1 FROM trade_logs WHERE linked_transaction_id IN ({_in(ids)})) OR "
        f"EXISTS (SELECT 1 FROM holdings WHERE derived_from_transaction_id IN ({_in(ids)}))",
        ids + ids).fetchone()[0]


def unlink(db, tx_ids: Iterable[int]) -> None:
    """Tx 1: nothing points at these ledger rows any more."""
    ids = sorted(set(tx_ids))
    db.execute(f"UPDATE trade_logs SET linked_transaction_id = NULL WHERE linked_transaction_id IN ({_in(ids)})", ids)
    db.execute("UPDATE holdings SET derived_from_transaction_id = NULL "
               f"WHERE derived_from_transaction_id IN ({_in(ids)})", ids)


def relink(db, logs: Iterable[LinkedLog]) -> None:
    for log in logs:
        db.execute("UPDATE trade_logs SET linked_transaction_id = ? WHERE id = ?", [log.tx_id, log.log_id])


def follow_row(db, log: LinkedLog, day: date) -> None:
    """A sync-made log repeats its ledger row; the owner's own log keeps what the owner wrote."""
    if not log.imported:
        return
    db.execute(
        """UPDATE trade_logs SET
               action = CASE LOWER(t.transaction_type) WHEN 'buy' THEN 'Buy' ELSE 'Sell' END,
               price = t.price_unit, quantity = t.quantity, amount = t.amount_gross,
               updated_at = CURRENT_TIMESTAMP
           FROM transactions t WHERE t.id = ? AND trade_logs.id = ?""", [log.tx_id, log.log_id])
    # log_date is indexed: set it only when it moves.
    db.execute("UPDATE trade_logs SET log_date = ? WHERE id = ? AND log_date <> ?", [day, log.log_id, day])


def after_removal(db, logs: Iterable[LinkedLog]) -> None:
    """The trade is gone. Its sync-made log goes too, so the next sync cannot leave a second one; the owner's
    stays: ``verified`` when it has a verdict, because ``pending`` with one is in neither review queue and Compass
    would count the trade as still on its way (the sync's linker rules the same), else ``pending``, for a match."""
    for log in logs:
        if log.imported and not log.owner_content:
            for table in ("insight_trade_links", "ai_report_trades", "verdict_audit"):
                db.execute(f"DELETE FROM {table} WHERE trade_id = ?", [log.log_id])
            db.execute("DELETE FROM trade_logs WHERE id = ?", [log.log_id])
        else:
            db.execute(
                """UPDATE trade_logs
                   SET verification_status = CASE WHEN verdict IS NOT NULL THEN 'verified' ELSE 'pending' END,
                       updated_at = CURRENT_TIMESTAMP
                   WHERE id = ?""", [log.log_id])
