"""Loss-review loop: scan runs and the review read model (docs/api-specs/loss-review-loop.md).

- ``run_scan``        — runs ``scan_value_traps`` and records one ``value_trap_scans`` row
  (A2), keeping the newest ``SCAN_RETENTION`` rows (AGENTS.md Rule 25). Used by sync P9
  (trigger ``sync``) and POST /reviews/value-trap/scan (trigger ``manual``).
- ``latest_scan``     — GET /reviews/value-trap/scans/latest.
- ``list_review_rows`` / ``get_review_row`` — GET /reviews/value-trap[/{id}] rows with the
  ruling, re-check and since-ruling fields (A5). Read-only.

Since ruling: the ruling time is ``last_reviewed_at`` (set when the ruling is saved). Trades
are the asset's transactions dated on or after that day, using position_lots' buy/sell type
sets and its ACAT-pair exclusion; no cost basis is computed here. The current return uses
value_trap's own formula and freshness gate, so it is null when the price is stale.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Optional

from src.services import value_trap as _vt
from src.services.money.reporting import ReportingContext, ensure_context
from src.services.loss_review_rules import (
    RESOLVED_STATUSES,
    STATUS_OPEN,
    STATUS_RULED,
    as_date,
    days_open,
    effective_next_review_date,
    held_asset_ids,
    is_recheck_due,
    latest_review_ids,
)
from src.services.position_lots import _BUY_TYPES, _SELL_TYPES, _paired_transfer_in_ids
from src.services.verification_config import VerificationConfig, load_verification_config

logger = logging.getLogger(__name__)

SCAN_RETENTION = 200
TRIGGER_SYNC = "sync"
TRIGGER_MANUAL = "manual"
_QTY_TOL = 1e-6

_SCAN_COLUMNS = (
    "id", "started_at", "finished_at", "trigger", "evaluated", "opened",
    "refreshed", "resolved", "deferred_stale", "error",
)

REVIEW_COLUMNS = (
    "id", "asset_id", "asset_name", "status", "trigger_threshold_pct",
    "unrealized_return_pct", "memo_id", "opened_at", "refreshed_at",
    "thesis_restated", "falsification_check", "would_buy_today", "ruling",
    "adversarial_ack", "next_review_date", "last_reviewed_at", "last_ruling",
    "next_trigger_threshold_pct", "resolved_at", "resolved_return_pct",
)

STATUS_FILTERS = ("open", "ruled", "resolved", "due", "all")


# ── Scan runs (A1/A2) ───────────────────────────────────────────────────────


def _record_scan(db: Any, trigger: str, started_at: datetime, summary: dict,
                 error: Optional[str]) -> int:
    row = db.execute(
        """
        INSERT INTO value_trap_scans
            (started_at, finished_at, trigger, evaluated, opened, refreshed, resolved,
             deferred_stale, error)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        RETURNING id
        """,
        [
            started_at, datetime.now(), trigger,
            int(summary.get("evaluated", 0)), int(summary.get("opened", 0)),
            int(summary.get("refreshed", 0)), int(summary.get("resolved", 0)),
            int(summary.get("deferred_unreliable", 0)), error,
        ],
    ).fetchone()
    # Retention (Rule 25): keep the newest SCAN_RETENTION runs.
    db.execute(
        """
        DELETE FROM value_trap_scans
        WHERE id NOT IN (
            SELECT id FROM value_trap_scans ORDER BY started_at DESC, id DESC LIMIT ?
        )
        """,
        [SCAN_RETENTION],
    )
    return int(row[0])


def run_scan(db: Any, trigger: str, cfg: Optional[VerificationConfig] = None) -> dict:
    """Run the loss-review scan and record it. Returns the scan summary plus ``scan_id``.

    A scan that raises part-way is recorded with its partial counts and the exception type in
    ``error`` (the message stays in the log: it can carry file paths, Rule 12), then re-raised.
    """
    started_at = datetime.now()
    summary: dict = {}
    try:
        _vt.scan_value_traps(db, cfg, summary=summary)
    except Exception as exc:
        try:
            _record_scan(db, trigger, started_at, summary, type(exc).__name__)
        except Exception:  # noqa: BLE001 — the scan's own error is the one to surface
            logger.exception("loss-review scan: recording the failed run also failed")
        raise
    summary["scan_id"] = _record_scan(db, trigger, started_at, summary, None)
    return summary


def latest_scan(db: Any) -> Optional[dict]:
    row = db.execute(
        f"SELECT {', '.join(_SCAN_COLUMNS)} FROM value_trap_scans "
        "ORDER BY started_at DESC, id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return None
    out = dict(zip(_SCAN_COLUMNS, row))
    for key in ("started_at", "finished_at"):
        if out[key] is not None:
            out[key] = out[key].isoformat() if hasattr(out[key], "isoformat") else str(out[key])
    return out


# ── Since ruling (A5) ───────────────────────────────────────────────────────


def trades_since(db: Any, asset_id: str, ruled_on: date) -> tuple[int, float]:
    """(trade count, net quantity) of the asset's buys and sells dated on/after ``ruled_on``."""
    paired = _paired_transfer_in_ids(db, asset_id)
    rows = db.execute(
        """
        SELECT id,
               CASE WHEN source_system = 'CN_Fund_Excel'
                         AND LOWER(transaction_type) = 'transfer_out'
                    THEN 'sell' ELSE LOWER(transaction_type) END,
               quantity
        FROM transactions
        WHERE asset_id = ? AND transaction_date >= ?
        """,
        [asset_id, ruled_on],
    ).fetchall()
    count, net = 0, 0.0
    for tx_id, tx_type, qty_raw in rows:
        qty = abs(float(qty_raw or 0.0))
        if qty <= _QTY_TOL:
            continue
        if tx_type in _BUY_TYPES and not (tx_type == "transfer_in" and tx_id in paired):
            count, net = count + 1, net + qty
        elif tx_type in _SELL_TYPES:
            count, net = count + 1, net - qty
    return count, net


def _since_ruling(db: Any, item: dict, held: bool, return_now: Optional[float]) -> dict:
    ruled_on = as_date(item["last_reviewed_at"])
    count, net = trades_since(db, item["asset_id"], ruled_on) if ruled_on else (None, 0.0)
    if not held:
        change = "closed"
    elif count is None:
        change = None
    elif net < -_QTY_TOL:
        change = "reduced"
    elif net > _QTY_TOL:
        change = "increased"
    else:
        change = "unchanged"
    at_ruling = item["unrealized_return_pct"]
    return {
        "return_at_ruling_pct": float(at_ruling) if at_ruling is not None else None,
        "return_now_pct": return_now if held else None,
        "position_change": change,
        "trades_since": count,
    }


def current_returns(db: Any, asset_ids: set[str], cfg: VerificationConfig,
                     today: date, *, ctx: Optional[ReportingContext] = None) -> dict[str, Optional[float]]:
    """Current unrealized return per asset, None when the price is stale (scan's own rules).

    USD rows use the stored "today" rate (``ctx.usd_cny_today()``, A5 row 8; None → CNY context).
    """
    if not asset_ids:
        return {}
    rows = [row for row in _vt._latest_holdings_rows(db) if row[0] in asset_ids]
    fx = ensure_context(db, ctx).usd_cny_today() if rows else None  # unused when there are no rows
    out: dict[str, Optional[float]] = {}
    for row in rows:
        _price_date, _fc, fresh = _vt.price_freshness(row, cfg, today)
        out[row[0]] = _vt._unrealized_return_pct(row, fx) if fresh else None
    return out


# ── Rows (A5) ───────────────────────────────────────────────────────────────


def _iso(value: Any) -> Optional[str]:
    return None if value is None else str(value)


def _num(value: Any) -> Optional[float]:
    return None if value is None else float(value)


def _build_rows(db: Any, raw: list[tuple], latest: set[int], cfg: VerificationConfig,
                now: datetime) -> list[dict]:
    today = now.date()
    vt = cfg.value_trap
    ruled_assets = {r[1] for r in raw if r[3] == STATUS_RULED and r[12] is not None}
    held = held_asset_ids(db) if ruled_assets else set()
    returns_now = current_returns(db, ruled_assets & held, cfg, today)
    rows = []
    for r in raw:
        item = dict(zip(REVIEW_COLUMNS, r))
        is_ruled = item["status"] == STATUS_RULED and item["ruling"] is not None
        days = days_open(item["opened_at"], now)
        next_date = (
            effective_next_review_date(item["next_review_date"], item["last_reviewed_at"],
                                       vt.recheck_days)
            if is_ruled else as_date(item["next_review_date"])
        )
        out = {
            **item,
            "trigger_threshold_pct": _num(item["trigger_threshold_pct"]),
            "unrealized_return_pct": _num(item["unrealized_return_pct"]),
            "next_trigger_threshold_pct": _num(item["next_trigger_threshold_pct"]),
            "resolved_return_pct": _num(item["resolved_return_pct"]),
            "opened_at": _iso(item["opened_at"]),
            "refreshed_at": _iso(item["refreshed_at"]),
            "last_reviewed_at": _iso(item["last_reviewed_at"]),
            "resolved_at": _iso(item["resolved_at"]),
            "next_review_date": next_date.isoformat() if next_date else None,
            "ruled_at": _iso(item["last_reviewed_at"]) if is_ruled else None,
            "days_open": days,
            "overdue": bool(item["status"] == STATUS_OPEN and days is not None
                            and days > vt.overdue_alert_days),
            "recheck_due": is_recheck_due(
                status=item["status"], ruling=item["ruling"],
                next_review_date=item["next_review_date"], ruled_at=item["last_reviewed_at"],
                is_latest=item["id"] in latest, held=item["asset_id"] in held, today=today,
                recheck_days=vt.recheck_days,
            ),
            "escalation_step_pp": float(vt.escalation_step_pp),
            "since_ruling": (
                _since_ruling(db, item, item["asset_id"] in held,
                              returns_now.get(item["asset_id"]))
                if is_ruled else None
            ),
        }
        rows.append(out)
    return rows


def _select_reviews(db: Any, where: str = "", params: Optional[list] = None) -> list[tuple]:
    return db.execute(
        f"SELECT {', '.join(REVIEW_COLUMNS)} FROM value_trap_reviews {where} "
        "ORDER BY opened_at DESC, id DESC",
        params or [],
    ).fetchall()


def list_review_rows(db: Any, status: str = "open", *, now: Optional[datetime] = None,
                     cfg: Optional[VerificationConfig] = None) -> list[dict]:
    """GET /reviews/value-trap. ``due`` = open and overdue, plus ruled with recheck_due."""
    cfg = cfg or load_verification_config()
    now = now or datetime.now()
    raw = _select_reviews(db)
    latest = latest_review_ids([(r[0], r[1], r[7]) for r in raw])
    if status == "open":
        raw = [r for r in raw if r[3] == STATUS_OPEN]
    elif status == "ruled":
        raw = [r for r in raw if r[3] == STATUS_RULED]
    elif status == "resolved":
        raw = [r for r in raw if r[3] in RESOLVED_STATUSES]
    elif status == "due":
        raw = [r for r in raw if r[3] in (STATUS_OPEN, STATUS_RULED)]
    rows = _build_rows(db, raw, latest, cfg, now)
    if status == "due":
        rows = [r for r in rows if r["overdue"] or r["recheck_due"]]
    return rows


def get_review_row(db: Any, review_id: int, *, now: Optional[datetime] = None,
                   cfg: Optional[VerificationConfig] = None) -> Optional[dict]:
    """GET /reviews/value-trap/{id}: one row, its three answers included. None if missing."""
    cfg = cfg or load_verification_config()
    raw = _select_reviews(db, "WHERE id = ?", [review_id])
    if not raw:
        return None
    asset_rows = db.execute(
        "SELECT id, asset_id, opened_at FROM value_trap_reviews WHERE asset_id = ?",
        [raw[0][1]],
    ).fetchall()
    return _build_rows(db, raw, latest_review_ids(asset_rows), cfg, now or datetime.now())[0]
