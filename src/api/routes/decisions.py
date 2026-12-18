"""Decision feeds still read by the Dashboard and the AI Advisor Brief.

Program RVW WS-8 (2026-11-16) removed the Decision Hub-only routes: /stats, /scorecard,
/funnel, /leaderboard and /quarterly-outcome-report. Their replacements are
GET /advisor/decisions and GET /advisor/reviews/scoreboard
(docs/api-specs/advisor-decisions-reviews.md; removals listed in docs/api-specs/ai-advisors.md).
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query
from src.api.dependencies import get_db
from src.config import load_config
from src.database.connector import DatabaseConnector
from src.services.decision_definitions import decision_scope_for
from src.services.decision_intelligence import (
    get_decision_intelligence,
    resolve_trade_linkage,
)
from src.services.alert_generator import generate_alerts

router = APIRouter(prefix="/decisions", tags=["Decisions"])


def _display_source(source: str | None, raw_source: str | None = None) -> str:
    text = (source or "").strip()
    if text and text not in {"unknown", "other"}:
        return text
    raw = (raw_source or "").strip()
    return raw or "system"


def _trade_currency_sql(db) -> str:
    """The trade's own currency, else the asset registry's base currency, else NULL (T8: never
    assumed CNY). A database predating ``trade_logs.currency`` has only the registry's."""
    registry = "(SELECT ar.base_currency FROM asset_registry ar WHERE ar.canonical_id = tl.asset_id)"
    has_own = db.execute("SELECT COUNT(*) FROM information_schema.columns "
                         "WHERE table_name = 'trade_logs' AND column_name = 'currency'").fetchone()[0]
    return f"COALESCE(NULLIF(TRIM(tl.currency), ''), {registry})" if has_own else registry


@router.get("/timeline")
async def get_decisions_timeline(
    limit: int = 50,
    type: str = Query(default="all"),
    db: DatabaseConnector = Depends(get_db)
):
    """Get merged timeline of insights, trades, and drift alerts."""
    
    items = []
    # Trades are decisions only (Program RVW D3, decision_definitions): a memo
    # link, a reason the owner typed, or the owner's own verdict.
    decision_scope = decision_scope_for(db, "tl")
    
    # 1. Fetch Insights
    if type in ["all", "insight"]:
        insights = db.execute("""
            SELECT 
                id, insight_date, title, content, category,
                adopted, ai_model, tags, observation_source
            FROM insights
            WHERE COALESCE(category, '') != 'lesson'
            ORDER BY insight_date DESC
            LIMIT ?
        """, (limit,)).fetchall()
        
        for r in insights:
            status = "pending"
            if r[5] == 1:
                status = "adopted"
            elif r[5] == 0:
                status = "rejected"
            
            items.append({
                "id": f"insight_{r[0]}",
                "type": "insight",
                "date": str(r[1]),
                "title": r[2] or "Untitled Insight",
                "content": r[3],
                "source": _display_source(r[6], r[8]),
                "status": status,
                "subtype": r[4] or "insight",
                "display_source": _display_source(r[6], r[8]),
                "display_status": status,
                "match_status": None,
                "origin_ref": f"insights:{r[0]}",
                "metadata": {
                    "category": r[4],
                    "tags": json.loads(r[7]) if r[7] else []
                }
            })

    # 2. Fetch Drift Alerts
    if type in ["all", "drift"]:
        drifts = db.execute("""
            SELECT 
                id, created_at, asset_class, deviation_pct, 
                tolerance_pct, status
            FROM deviation_actions
            ORDER BY created_at DESC
            LIMIT ?
        """, (limit,)).fetchall()
        
        for r in drifts:
            items.append({
                "id": f"drift_{r[0]}",
                "type": "drift",
                "date": str(r[1]),
                "title": f"{r[2]} deviation {r[3]}%",
                "content": f"Deviation: {r[3]}% (Tolerance: {r[4]}%)",
                "source": "system",
                "status": r[5],
                "metadata": {
                    "asset_class": r[2],
                    "deviation_pct": r[3]
                }
            })

    # 3. Fetch Trades
    if type in ["all", "trade"]:
        trades = db.execute(f"""
            SELECT 
                tl.id, tl.log_date, tl.asset_id, tl.action, 
                tl.quantity, tl.price, tl.amount,
                tl.suggestion_source, tl.decision_reason, tl.ai_suggestion,
                tl.verification_status,
                {_trade_currency_sql(db)} AS currency
            FROM trade_logs tl
            WHERE {decision_scope}
            ORDER BY tl.log_date DESC
            LIMIT ?
        """, (limit,)).fetchall()
        
        # `decision_reason` and the linkage's `reason_excerpt` below are
        # reader-supplied text, rendered verbatim in every locale. A CN-fund
        # entry therefore shows `Reason: 季度分红发放` on an English screen while
        # an IBKR trade beside it reads `IBKR trade IEFA` — both correct, each in
        # the language its source wrote. This gets reported as a missed i18n
        # conversion roughly once a review; it is not one. The value is a 交易原因
        # column from the fund platform's own transaction sheet, and translating
        # it would be rewriting someone else's record. See the
        # source-language-passthrough section of docs/i18n-glossary.md.
        for r in trades:
            linkage = resolve_trade_linkage(
                db,
                r[2],
                r[1],
                suggestion_source=r[7],
                decision_reason=r[8],
                ai_suggestion=r[9],
            )
            items.append({
                "id": f"trade_{r[0]}",
                "type": "trade",
                "date": str(r[1]),
                "title": f"Order Executed: {r[3]} {r[2]}",
                "content": f"{r[3]} {float(r[4]) if r[4] else 0} units @ {float(r[5]) if r[5] else 0}"
                           + (f" {r[11]}" if r[11] else ""),  # the currency, omitted when unknown (T8)
                "source": linkage["effective_source"],
                "status": "executed",
                "subtype": "trade",
                "display_source": linkage["display_source"],
                "display_status": "executed",
                "match_status": linkage["match_status"],
                "verification_status": r[10] or "pending",
                "origin_ref": f"trade_logs:{r[0]}",
                "metadata": {
                    "asset_id": r[2],
                    "action": r[3],
                    "amount": float(r[6]) if r[6] else 0,
                    "currency": r[11] or None,  # the trade's own, else the registry's, else unknown (T8)
                    "linked_title": linkage["linked_title"],
                    "linked_ref": linkage["linked_ref"],
                    "effective_source": linkage["effective_source"],
                    "reason_excerpt": linkage["reason_excerpt"],
                }
            })
            
    # Sort by date DESC and slice
    items.sort(key=lambda x: x["date"], reverse=True)
    return {
        "items": items[:limit],
        "summary": {
            "total": len(items),
            "adopted": sum(1 for i in items if i["status"] == "adopted"),
            "pending": sum(1 for i in items if i["status"] == "pending")
        }
    }

@router.get("/intelligence")
async def get_decisions_intelligence(db: DatabaseConnector = Depends(get_db)):
    """Structured intelligence view for lessons, source mix, and raw excerpts."""
    return get_decision_intelligence(db, load_config())


@router.get("/alerts")
async def get_decision_alerts(db: DatabaseConnector = Depends(get_db)):
    """Strategy-aware action alerts for the Action Inbox."""
    alerts = generate_alerts(db)
    return {
        "alerts": alerts,
        "counts": {
            "high": sum(1 for a in alerts if a["priority"] == "high"),
            "medium": sum(1 for a in alerts if a["priority"] == "medium"),
            "low": sum(1 for a in alerts if a["priority"] == "low"),
        }
    }
