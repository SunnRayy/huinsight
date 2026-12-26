from fastapi import APIRouter, Depends, Query
from src.api.dependencies import get_db, reporting_context
from src.api.routes._errors import api_error_response
from src.database.connector import DatabaseConnector
from src.services.money.reporting import ReportingContext, ensure_context, with_envelope
from src.services.money.holdings_value import RTotal, r_sums_sql, round2, share_pct, value_in_r, with_reason
from src.services.allocation_targets import load_active_profile_targets
from src.services.compass_allocation import build_compass_allocation
from datetime import datetime
import json
import logging

logger = logging.getLogger(__name__)

# CHANGE 1: Explicit prefix
router = APIRouter(prefix="/compass", tags=["Compass"])

def _extract_last_sync_metadata(db: DatabaseConnector) -> tuple[str, str]:
    """Resolve last sync date/source from sync_audit_reports with safe fallbacks."""
    last_sync_date = None
    last_sync_source = "Unknown"

    try:
        latest_run = db.execute(
            """
            SELECT created_at, by_source_after
            FROM sync_audit_reports
            WHERE report_type = 'sync'
            ORDER BY created_at DESC
            LIMIT 1
            """
        ).fetchone()
    except Exception:
        latest_run = None

    if latest_run:
        created_at = latest_run[0]
        if hasattr(created_at, "strftime"):
            last_sync_date = created_at.strftime("%Y-%m-%d")
        else:
            last_sync_date = str(created_at)[:10]

        raw_by_source_after = latest_run[1]
        by_source_after = {}
        if isinstance(raw_by_source_after, dict):
            by_source_after = raw_by_source_after
        elif isinstance(raw_by_source_after, str):
            try:
                parsed = json.loads(raw_by_source_after)
                if isinstance(parsed, dict):
                    by_source_after = parsed
            except json.JSONDecodeError:
                by_source_after = {}

        source_names = sorted([str(k) for k in by_source_after.keys() if k])
        if source_names:
            last_sync_source = ", ".join(source_names)

    if not last_sync_date:
        fallback_date_row = db.execute(
            """
            SELECT MAX(snapshot_date)
            FROM holdings
            WHERE is_shadow = FALSE
            """
        ).fetchone()
        fallback_date = fallback_date_row[0] if fallback_date_row else None
        if fallback_date and hasattr(fallback_date, "strftime"):
            last_sync_date = fallback_date.strftime("%Y-%m-%d")
        elif fallback_date:
            last_sync_date = str(fallback_date)
        else:
            last_sync_date = datetime.now().strftime("%Y-%m-%d")

    if last_sync_source == "Unknown":
        source_rows = db.execute(
            """
            SELECT DISTINCT source_system
            FROM holdings
            WHERE is_shadow = FALSE AND source_system IS NOT NULL
            ORDER BY source_system
            """
        ).fetchall()
        fallback_sources = [row[0] for row in source_rows if row[0]]
        if fallback_sources:
            last_sync_source = ", ".join(fallback_sources)

    return last_sync_date, last_sync_source

@router.get("/summary")
async def get_compass_summary(
    include_non_rebalanceable: bool = Query(default=False),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Get KPI metrics with dynamic drift calculation."""
    try:
        # 1. Fetch Targets from the active risk profile (canonical B59 loader)
        profile_targets = load_active_profile_targets(
            db, include_non_rebalanceable=include_non_rebalanceable
        )

        # 2. Fetch Current Value using taxonomy_classes hierarchy
        # holdings -> asset_registry -> taxonomy_classes (sub-class) -> taxonomy_classes (parent)
        rctx = ensure_context(db, ctx)  # values in R, native first (§A9 item 2)
        query_improved = f"""
            WITH latest_per_asset AS (
                SELECT asset_id, MAX(snapshot_date) as latest_date
                FROM holdings WHERE is_shadow = FALSE
                GROUP BY asset_id
            )
            SELECT
                h.asset_id,
                COALESCE(parent_tc.name, tc.name, r.asset_class, 'Unclassified') as effective_top_class,
                SUM(h.market_value) as val{r_sums_sql(rctx)}
            FROM holdings h
            JOIN latest_per_asset lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
            LEFT JOIN asset_registry r ON h.asset_id = r.canonical_id
            LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
            LEFT JOIN taxonomy_classes parent_tc ON tc.parent_id = parent_tc.id
            WHERE h.is_shadow = FALSE
            GROUP BY 1, 2
        """

        current_rows = db.execute(query_improved).fetchall()

        from src.services.rebalanceable_filter import fetch_non_rebalanceable_asset_ids
        excluded_ids = set()
        if not include_non_rebalanceable:
            excluded_ids = fetch_non_rebalanceable_asset_ids(db)

        total = RTotal()
        current_map = {}
        for row in current_rows:
            aid = row[0]
            cls = row[1]
            if not include_non_rebalanceable and aid in excluded_ids:
                continue

            part = value_in_r(rctx, row[2], row[3:])
            val = float(part.value if part.value else 0.0) if part.known else part
            current_map.setdefault(cls, RTotal()).add(val)
            total.add(val)
        total_net_worth = total.value

        # 3. Compare top-level actual shares against canonical active profile targets
        classes_in_drift = 0
        target_scale = profile_targets.rescale_factor()
        effective_targets = {
            cls: {"target": float(pct) * target_scale, "tolerance": 5.0}
            for cls, pct in profile_targets.top_targets_with_zero_parents().items()
        }

        weighted_drift_sum = 0.0

        all_classes = set(current_map.keys()) | set(effective_targets.keys())
        has_targets = profile_targets.has_targets

        for cls in all_classes:
            target_info = effective_targets.get(cls)
            if target_info is None or not has_targets:
                continue
            curr_val = current_map.get(cls, RTotal()).value
            curr_pct = share_pct(curr_val, total_net_worth)
            if curr_pct is None:  # a share of an unknown total (USD view, missing native)
                continue

            drift_pct = curr_pct - target_info['target']
            
            if abs(drift_pct) > target_info['tolerance']:
                classes_in_drift += 1
                
            if target_info['target'] > 0:
                 weighted_drift_sum += abs(drift_pct) * (target_info['target'] / 100.0)
            else:
                 weighted_drift_sum += abs(drift_pct) * 0.1 
        
        last_sync_date, last_sync_source = _extract_last_sync_metadata(db)

        known = total.known
        summary = {
            "total_net_worth": round2(total_net_worth),
            "drift_index": (round(weighted_drift_sum, 2) if has_targets else None) if known else None,
            "classes_in_drift": classes_in_drift if known else None,
            "total_classes": len(all_classes),
            "has_targets": has_targets,
            "last_sync_date": last_sync_date,
            "last_sync_source": last_sync_source
        }
        for name in ("total_net_worth", "drift_index", "classes_in_drift"):
            with_reason(summary, name, total)
        if known and not has_targets:
            summary["drift_index_reason"] = "no_targets"
        return with_envelope(summary, ctx)
    except Exception as e:
        logger.exception("get_compass_summary failed")
        return api_error_response(e, context="get_compass_summary")

@router.get("/allocation")
async def get_compass_allocation(
    include_non_rebalanceable: bool = Query(default=False),
    include_pending: bool = Query(default=False, description="Overlay provisional allocation from AI Advisor pending trades"),
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),  # array body: envelope in headers only
):
    """Get hierarchy allocation using Dynamic DB Joins.

    When include_pending=false (default) the response is a plain list of AllocationRow objects
    — byte-for-byte identical to prior behavior.

    When include_pending=true the response is an envelope:
      {"allocation": [...], "meta": {"pending_trade_count": N, "is_provisional": true}}
    Each AllocationRow gains three provisional fields: provisional_value, provisional_pct,
    provisional_delta. Stored data is unchanged (read-only overlay). Money fields are in the
    served reporting currency, which each row's ``currency`` reports.
    """
    try:
        return with_envelope(build_compass_allocation(
            db,
            include_non_rebalanceable=include_non_rebalanceable,
            include_pending=include_pending,
            ctx=ctx,
        ), ctx)
    except Exception as e:
        logger.exception("get_compass_allocation failed")
        return api_error_response(e, context="get_compass_allocation")

def format_signed_pct(val):
    return f"{'+' if val > 0 else ''}{val:.2f}%"

@router.get("/markdown")
async def get_compass_markdown(
    db: DatabaseConnector = Depends(get_db),
    ctx: ReportingContext = Depends(reporting_context(usd=True)),
):
    """Generate Markdown tables: percentages only, the Compass page's shares in the served currency (T13)."""
    allocation = await get_compass_allocation(include_non_rebalanceable=False, include_pending=False, db=db, ctx=ctx)
    
    top_md = "| Asset Class | Current % | Target % | Drift | Status |\n|-------------|-----------|----------|-------|--------|\n"
    sub_md = "| Sub-Class | Parent | Current % | Target % | Drift |\n|-----------|--------|-----------|----------|-------|\n"
    
    for r in allocation:
        status_icon = "✓ OK"
        if r['status'] == 'over':
            status_icon = "⚠️ Over"
        if r['status'] == 'under':
            status_icon = "⬇️ Under"

        # A class with no target has no drift, and printing "0.00% / +0.0%"
        # would assert a target of zero that nobody set. This table is pasted
        # into AI prompts, so a fabricated zero here becomes a premise.
        if not r.get('has_target', True):
            status_icon = "— no target"
            target_str = "—"
            drift_str = "—"
        else:
            target_str = f"{r['target_pct']:.2f}%"
            drift_str = format_signed_pct(r['drift_pct']) if r['drift_pct'] is not None else ""

        current_str = f"{r['current_pct']:.2f}%" if r['current_pct'] is not None else ""
        if r['current_pct'] is None:  # a share of an unknown value (USD view, a holding with no native amount)
            # The row's own reason (missing_native, missing_rate); none recorded is plain "unknown".
            reason = r.get('current_pct_reason')
            current_str = drift_str = f"unknown ({reason})" if reason else "unknown"
            status_icon = "— unknown"

        if r['is_top_level']:
            top_md += f"| {r['asset_class']} | {current_str} | {target_str} | {drift_str} | {status_icon} |\n"
        else:
            parent_short = r['parent_class'].split(' (')[0]
            sub_md += f"| {r['asset_class']} | {parent_short} | {current_str} | {target_str} | {drift_str} |\n"
            
    return with_envelope({
        "top_level_table": top_md.strip(),
        "sub_class_table": sub_md.strip(),
        "generated_at": datetime.now().isoformat()
    }, ctx)
