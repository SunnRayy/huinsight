"""MCP read-tool adapters wrapping Phase 1–2 domain services directly (zero recalculation)."""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any, Dict, Mapping, Optional

from src.financial_analysis.flow_coverage import coverage_status
from src.mcp import load_mcp_config
from src.mcp._schemas import ALL_TOOL_NAMES, list_tool_definitions
from src.mcp._serialize import (
    parse_bool,
    parse_bounded_int,
    parse_enum,
    parse_iso_day,
    safe_json_dumps,
)
from src.mcp.proposals import create_proposal_batch, list_proposal_batches
from src.services import loss_review_loop
from src.services.compass_allocation import build_compass_allocation
from src.services.drilldown import (
    build_lifetime_gain_drilldown,
    build_unrealized_pnl_drilldown,
    build_xirr_drilldown,
)
from src.services.drilldown._common import validate_period, validate_surface
from src.services.light_ledger.clock import app_today
from src.services.loss_review_rules import loss_review_counts
from src.services.money.reporting import (
    ENVELOPE_PAIR,
    ReportingContext,
    build_context,
    resolve_choice,
    with_envelope,
)
from src.services.monthly_check import get_monthly_check_snapshot
from src.services.portfolio_semantics import fetch_wealthos_active_holdings
from src.services.portfolio_semantics_in_r import active_holdings_in_r, summary_semantics_in_r
from src.services.price_freshness import compute_price_freshness
from src.services.ratio_management import get_ratio_management_status
from src.services.scenario_packs import generate_scenario_pack
from src.services.source_freshness import get_sources_freshness
from src.services.valuation import anchors as anchors_svc
from src.services.valuation import d1_service
from src.services.valuation.latest_snapshots import get_latest_valuation_snapshots
from src.services.watchers import earmarks, exemptions, obligations, theses, valuation_reviews

_ENVELOPE_KEYS = frozenset({"reporting_currency", "fx_rate", "fx_as_of", "currency_meta"})
_DRILLDOWN_METRICS = frozenset({"lifetime_gain", "unrealized_pnl", "xirr"})
_WATCH_DESK_STATUSES = frozenset({"active", "all"})


def _build_ctx(db: Any, raw_currency: Any, today: date) -> ReportingContext:
    choice = resolve_choice(db, raw_currency)
    ctx = build_context(db, choice, usd_ready=True, today=today)
    ctx.today_rate(ENVELOPE_PAIR)
    return ctx


def _strip_envelope(payload: Mapping[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in payload.items() if k not in _ENVELOPE_KEYS}


def tool_get_portfolio_overview(db: Any, arguments: Mapping[str, Any]) -> Dict[str, Any]:
    on = app_today()
    include_nr = parse_bool(
        arguments.get("include_non_rebalanceable"),
        default=False,
        code="invalid_include_non_rebalanceable",
    )
    include_pending = parse_bool(
        arguments.get("include_pending"),
        default=False,
        code="invalid_include_pending",
    )
    holdings_limit = parse_bounded_int(
        arguments.get("holdings_limit"),
        default=50,
        low=1,
        high=500,
        code="invalid_holdings_limit",
    )
    ctx = _build_ctx(db, arguments.get("currency"), on)
    summary = summary_semantics_in_r(db, include_nr, ctx)

    raw_alloc = build_compass_allocation(
        db,
        include_non_rebalanceable=include_nr,
        include_pending=include_pending,
        ctx=ctx,
    )
    if include_pending and isinstance(raw_alloc, dict):
        allocation = list(raw_alloc.get("allocation") or [])
        meta = dict(raw_alloc.get("meta") or {})
        pending_meta: Optional[Dict[str, Any]] = {
            "pending_count": int(meta.get("pending_trade_count", 0)),
            **meta,
        }
    else:
        allocation = list(raw_alloc) if isinstance(raw_alloc, list) else []
        pending_meta = None

    raw_holdings = fetch_wealthos_active_holdings(db, include_non_rebalanceable=include_nr, ctx=ctx)
    # Preserve fetch_wealthos_active_holdings' descending CNY order — never re-sort on nullable USD values.
    holdings_all = active_holdings_in_r(db, raw_holdings, ctx)
    total_count = len(holdings_all)
    return with_envelope(
        {
            "as_of": on.isoformat(),
            "summary": summary,
            "allocation": allocation,
            "pending_meta": pending_meta,
            "holdings_total_count": total_count,
            "holdings_truncated": total_count > holdings_limit,
            "holdings": holdings_all[:holdings_limit],
        },
        ctx,
    )


def _require_today_as_of(raw_as_of: Any) -> date:
    """Validate optional as_of on current-holdings tools; reject non-today historical dates."""
    today = app_today()
    parsed = parse_iso_day(raw_as_of, code="invalid_as_of")
    if parsed is not None and parsed != today:
        raise ValueError("as_of_historical_not_supported")
    return today


def tool_get_monthly_check_snapshot(
    db: Any,
    arguments: Mapping[str, Any],
    *,
    settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    on = _require_today_as_of(arguments.get("as_of"))
    ctx = _build_ctx(db, arguments.get("currency"), on)
    cfg = settings if settings is not None else load_mcp_config()
    return get_monthly_check_snapshot(db, ctx=ctx, today=on, settings=cfg)


def tool_get_valuation_panel(db: Any, arguments: Mapping[str, Any]) -> Dict[str, Any]:
    on = parse_iso_day(arguments.get("as_of"), code="invalid_as_of") or app_today()
    include_snapshots = parse_bool(
        arguments.get("include_snapshots"),
        default=False,
        code="invalid_include_snapshots",
    )
    end_date = arguments.get("end_date")
    d1 = d1_service.get_d1_panel(db, end_date=end_date, today=on)
    anchors = anchors_svc.get_anchors(db, today=on)["anchors"]
    out: Dict[str, Any] = {"as_of": on.isoformat(), "d1": d1, "anchors": anchors}
    if include_snapshots:
        out["snapshots"] = get_latest_valuation_snapshots(db, today=on)
    return out


def tool_get_ratio_management_status(db: Any, arguments: Mapping[str, Any]) -> Dict[str, Any]:
    ctx = _build_ctx(db, arguments.get("currency"), app_today())
    return get_ratio_management_status(db, ctx=ctx)


def tool_get_watch_desk(db: Any, arguments: Mapping[str, Any]) -> Dict[str, Any]:
    on = _require_today_as_of(arguments.get("as_of"))
    status = parse_enum(arguments.get("status"), _WATCH_DESK_STATUSES, default="active", code="invalid_status")
    now = datetime.combine(on, time(12, 0))
    ctx = _build_ctx(db, arguments.get("currency"), on)

    ob = obligations.list_obligations(db, status=status, today=on)
    em = _strip_envelope(earmarks.list_cash_earmarks(db, status=status, ctx=ctx, today=on))
    th = theses.list_asset_theses(db, status=status, today=on)
    ex = exemptions.list_deviation_exemptions(db, active_only=(status == "active"), today=on)
    vr = valuation_reviews.list_valuation_reviews(db, today=on)
    if status == "active":
        vr = {
            **vr,
            "reviews": [
                r for r in vr["reviews"]
                if r.get("needs_decision") or r.get("status") in ("open", "pending_scan", "ruled")
            ],
        }
    lr_rows = loss_review_loop.list_review_rows(db, status="all", now=now)
    if status == "active":
        lr_rows = [r for r in lr_rows if r.get("status") == "open" or r.get("recheck_due")]
    lr = {"counts": loss_review_counts(db, today=on, now=now), "reviews": lr_rows}

    return with_envelope(
        {
            "as_of": on.isoformat(),
            "obligations": ob,
            "earmarks": em,
            "theses": th,
            "exemptions": ex,
            "valuation_reviews": vr,
            "loss_reviews": lr,
        },
        ctx,
    )


def tool_get_headline_drilldown(db: Any, arguments: Mapping[str, Any]) -> Dict[str, Any]:
    metric = parse_enum(arguments.get("metric"), _DRILLDOWN_METRICS, default=None, code="invalid_metric")
    raw_period = arguments.get("period")
    if raw_period is not None and not isinstance(raw_period, str):
        raise ValueError("invalid_period")
    norm_period = validate_period(raw_period if raw_period is not None else "all_time")
    include_nr = parse_bool(
        arguments.get("include_non_rebalanceable"),
        default=False,
        code="invalid_include_non_rebalanceable",
    )
    ctx = _build_ctx(db, arguments.get("currency"), app_today())
    if metric == "lifetime_gain":
        payload = build_lifetime_gain_drilldown(
            db, period=norm_period, include_non_rebalanceable=include_nr, ctx=ctx
        )
    elif metric == "unrealized_pnl":
        payload = build_unrealized_pnl_drilldown(
            db, period=norm_period, include_non_rebalanceable=include_nr, ctx=ctx
        )
    else:
        raw_surface = arguments.get("surface")
        if raw_surface is not None and not isinstance(raw_surface, str):
            raise ValueError("invalid_surface")
        norm_surface = validate_surface(raw_surface if raw_surface is not None else "returns")
        payload = build_xirr_drilldown(
            db, period=norm_period, include_non_rebalanceable=include_nr, surface=norm_surface, ctx=ctx
        )
    return with_envelope(payload, ctx)


def tool_get_data_freshness(
    db: Any,
    arguments: Mapping[str, Any],
    *,
    settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    on = _require_today_as_of(arguments.get("as_of"))
    cfg = settings if settings is not None else load_mcp_config()
    now = datetime.combine(on, time(12, 0))
    return {
        "as_of": on.isoformat(),
        "sources": get_sources_freshness(db, cfg, today=on),
        "coverage": coverage_status(db, today=on),
        "price_freshness": compute_price_freshness(db, now=now),
    }


def tool_get_scenario_pack(
    db: Any,
    arguments: Mapping[str, Any],
    *,
    settings: Optional[Dict[str, Any]] = None,
) -> str:
    on = _require_today_as_of(arguments.get("as_of"))
    ctx = _build_ctx(db, arguments.get("currency"), on)
    cfg = settings if settings is not None else load_mcp_config()
    raw_pack = arguments.get("pack")
    pack_id = raw_pack if isinstance(raw_pack, str) else ""
    result = generate_scenario_pack(
        db,
        pack=pack_id,
        asset_id=arguments.get("asset_id") if isinstance(arguments.get("asset_id"), str) else None,
        language=arguments.get("language") if isinstance(arguments.get("language"), str) else None,
        ctx=ctx,
        today=on,
        settings=cfg,
    )
    return result.markdown


def tool_list_strategy_proposals(db: Any, arguments: Mapping[str, Any]) -> Dict[str, Any]:
    status = arguments.get("status") if arguments.get("status") is not None else "pending_review"
    limit = arguments.get("limit") if arguments.get("limit") is not None else 20
    include_items = arguments.get("include_items") if arguments.get("include_items") is not None else True
    return list_proposal_batches(db, status=status, limit=limit, include_items=include_items)


def tool_propose_strategy_changes(db: Any, arguments: Mapping[str, Any]) -> Dict[str, Any]:
    return create_proposal_batch(
        db,
        source_type="mcp_agent",
        source_label=arguments.get("source_label"),
        items=arguments.get("items"),
        summary=arguments.get("summary"),
        source_memo_id=arguments.get("source_memo_id"),
        strict_validation=True,
    )


def execute_read_tool(
    db: Any,
    name: str,
    arguments: Mapping[str, Any],
    *,
    settings: Optional[Dict[str, Any]] = None,
) -> str:
    """Run one read-only tool and return the text content payload (JSON or Markdown)."""
    if name == "get_portfolio_overview":
        return safe_json_dumps(tool_get_portfolio_overview(db, arguments))
    if name == "get_monthly_check_snapshot":
        return safe_json_dumps(tool_get_monthly_check_snapshot(db, arguments, settings=settings))
    if name == "get_valuation_panel":
        return safe_json_dumps(tool_get_valuation_panel(db, arguments))
    if name == "get_ratio_management_status":
        return safe_json_dumps(tool_get_ratio_management_status(db, arguments))
    if name == "get_watch_desk":
        return safe_json_dumps(tool_get_watch_desk(db, arguments))
    if name == "get_headline_drilldown":
        return safe_json_dumps(tool_get_headline_drilldown(db, arguments))
    if name == "get_data_freshness":
        return safe_json_dumps(tool_get_data_freshness(db, arguments, settings=settings))
    if name == "get_scenario_pack":
        return tool_get_scenario_pack(db, arguments, settings=settings)
    if name == "list_strategy_proposals":
        return safe_json_dumps(tool_list_strategy_proposals(db, arguments))
    raise KeyError(name)


__all__ = [
    "ALL_TOOL_NAMES",
    "execute_read_tool",
    "list_tool_definitions",
    "safe_json_dumps",
    "tool_propose_strategy_changes",
]
