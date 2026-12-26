"""MCP 2025-03-26 JSON Schema tool definitions and annotations (10 tools)."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

READ_ONLY_ANNOTATIONS: Dict[str, bool] = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

PROPOSE_ANNOTATIONS: Dict[str, bool] = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": False,
    "openWorldHint": False,
}

_CURRENCY_PROP: Dict[str, Any] = {
    "type": "string",
    "enum": ["CNY", "USD"],
    "description": "Reporting currency (CNY or USD). Defaults to profile preference or CNY.",
}

_AS_OF_PROP: Dict[str, Any] = {
    "type": "string",
    "description": "Optional evaluation date in YYYY-MM-DD format.",
}

_AS_OF_TODAY_PROP: Dict[str, Any] = {
    "type": "string",
    "description": (
        "Optional evaluation date in YYYY-MM-DD format. Defaults to today (app_today()); "
        "non-today historical dates are rejected (as_of_historical_not_supported) because holdings are current-state."
    ),
}

_PROPOSAL_PAYLOAD_DOC = (
    "Entity-specific settings payload. Partial updates on existing rows preserve omitted live fields "
    "(omitted = keep live value, explicit null = clear; switching cash_earmark.allocation_mode clears "
    "incompatible old-mode fields automatically). Required natural keys by entity_type: "
    "emergency_fund: mode (+ fixed_amount & fixed_currency for fixed_amount, or linked_asset_ids for linked_assets); "
    "ratio_group: group_key, name, target_pct, buy_below_pct, sell_above_pct, and non-empty match_asset_ids or match_classes; "
    "valuation_anchor: ticker, metric ('pb_ratio'), plus at least one of invalidation_threshold / recovery_threshold; "
    "obligation: title, category, due_date (YYYY-MM-DD); "
    "cash_earmark: name, purpose, category, allocation_mode (+ mode-specific amount/currency/asset_id/shares); "
    "asset_thesis: asset_id, thesis_summary, invalidation_criteria; "
    "deviation_exemption: asset_class, direction, reason_code, reason_note, plus at least one of max_exempt_drift_pp / expires_on."
)

TOOL_DEFINITIONS: Tuple[Dict[str, Any], ...] = (
    {
        "name": "get_portfolio_overview",
        "description": (
            "Return authoritative portfolio headline KPIs (net worth, cost basis, unrealized/realized/lifetime P&L), "
            "asset-class allocation (with optional pending-trade overlay), and top active holdings in CNY or USD."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "currency": _CURRENCY_PROP,
                "include_non_rebalanceable": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include non-rebalanceable classes such as Property and Insurance.",
                },
                "include_pending": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include provisional pending-trade overlay in allocation and pending_meta.",
                },
                "holdings_limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 500,
                    "default": 50,
                    "description": "Maximum number of holdings rows to return (1..500).",
                },
            },
            "additionalProperties": False,
        },
        "annotations": dict(READ_ONLY_ANNOTATIONS),
    },
    {
        "name": "get_monthly_check_snapshot",
        "description": (
            "Return the complete 5-section Monthly-Check Cockpit snapshot (readiness summary, data freshness & "
            "month-end coverage, ratio management, D1 valuation & anchors, watch desk, and required decisions queue)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "currency": _CURRENCY_PROP,
                "as_of": _AS_OF_TODAY_PROP,
            },
            "additionalProperties": False,
        },
        "annotations": dict(READ_ONLY_ANNOTATIONS),
    },
    {
        "name": "get_valuation_panel",
        "description": (
            "Return the authoritative D1 valuation panel (CSI 300/500/A500 & HSI multi-source percentiles, veto gates, "
            "DCA multipliers), configured valuation anchors, and optional latest valuation snapshots."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "end_date": {
                    "type": "string",
                    "description": "Optional historical recomputation end date (YYYY-MM-DD).",
                },
                "include_snapshots": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include latest canonical valuation_snapshots rows.",
                },
                "as_of": _AS_OF_PROP,
            },
            "additionalProperties": False,
        },
        "annotations": dict(READ_ONLY_ANNOTATIONS),
    },
    {
        "name": "get_ratio_management_status",
        "description": (
            "Return the emergency-fund investable denominator and every configured ratio group's current share, "
            "band status, buy/reduce action amount, and overlap warnings."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "currency": _CURRENCY_PROP,
            },
            "additionalProperties": False,
        },
        "annotations": dict(READ_ONLY_ANNOTATIONS),
    },
    {
        "name": "get_watch_desk",
        "description": (
            "Return obligations & deadlines, cash earmarks & liquid-cash reconciliation, asset holding theses, "
            "by-design deviation exemptions, valuation reviews, and deep-loss reviews."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "currency": _CURRENCY_PROP,
                "status": {
                    "type": "string",
                    "enum": ["active", "all"],
                    "default": "active",
                    "description": "Filter watch-desk records to active/open items or return all records.",
                },
                "as_of": _AS_OF_TODAY_PROP,
            },
            "additionalProperties": False,
        },
        "annotations": dict(READ_ONLY_ANNOTATIONS),
    },
    {
        "name": "get_headline_drilldown",
        "description": (
            "Return exact reconciliation drill-down for a headline financial metric: lifetime_gain, unrealized_pnl, "
            "or xirr."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "metric": {
                    "type": "string",
                    "enum": ["lifetime_gain", "unrealized_pnl", "xirr"],
                    "description": "Required headline metric to drill down.",
                },
                "period": {
                    "type": "string",
                    "enum": ["all_time", "last_36m", "last_12m"],
                    "default": "all_time",
                },
                "include_non_rebalanceable": {
                    "type": "boolean",
                    "default": False,
                },
                "surface": {
                    "type": "string",
                    "enum": ["returns", "dashboard", "wealthos"],
                    "default": "returns",
                    "description": "Surface scope for XIRR drill-down.",
                },
                "currency": _CURRENCY_PROP,
            },
            "required": ["metric"],
            "additionalProperties": False,
        },
        "annotations": dict(READ_ONLY_ANNOTATIONS),
    },
    {
        "name": "get_data_freshness",
        "description": (
            "Return per-source data freshness statuses, month-end intake coverage status, and live price freshness."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "as_of": _AS_OF_TODAY_PROP,
            },
            "additionalProperties": False,
        },
        "annotations": dict(READ_ONLY_ANNOTATIONS),
    },
    {
        "name": "get_scenario_pack",
        "description": (
            "Render a decision-oriented bilingual/dual-currency Markdown Scenario Context Pack directly from "
            "authoritative domain services."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "pack": {
                    "type": "string",
                    "enum": [
                        "monthly_check",
                        "quarterly_north_star",
                        "single_asset_decision",
                        "risk_verification",
                    ],
                },
                "asset_id": {
                    "type": "string",
                    "description": "Required iff pack is single_asset_decision.",
                },
                "language": {
                    "type": "string",
                    "enum": ["en", "zh-CN"],
                },
                "currency": _CURRENCY_PROP,
                "as_of": _AS_OF_TODAY_PROP,
            },
            "required": ["pack"],
            "additionalProperties": False,
        },
        "annotations": dict(READ_ONLY_ANNOTATIONS),
    },
    {
        "name": "propose_strategy_changes",
        "description": (
            "Stage validated draft strategy proposals in V236 pending_review tables for human confirmation. "
            "NEVER mutates live portfolio or strategy tables. " + _PROPOSAL_PAYLOAD_DOC
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_label": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 120,
                    "description": "Short label identifying the AI session or proposal source.",
                },
                "summary": {
                    "type": "string",
                    "maxLength": 500,
                    "description": "Optional summary of the proposed strategy batch.",
                },
                "source_memo_id": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "Optional strategy_memos.id associated with this batch.",
                },
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 50,
                    "items": {
                        "type": "object",
                        "properties": {
                            "entity_type": {
                                "type": "string",
                                "enum": [
                                    "emergency_fund",
                                    "ratio_group",
                                    "valuation_anchor",
                                    "obligation",
                                    "cash_earmark",
                                    "asset_thesis",
                                    "deviation_exemption",
                                ],
                            },
                            "payload": {
                                "type": "object",
                                "description": _PROPOSAL_PAYLOAD_DOC,
                            },
                            "target_id": {
                                "type": "integer",
                                "minimum": 1,
                                "description": "Optional existing id for obligation, cash_earmark, or deviation_exemption.",
                            },
                            "source_excerpt": {
                                "type": "string",
                                "maxLength": 500,
                            },
                        },
                        "required": ["entity_type", "payload"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["source_label", "items"],
            "additionalProperties": False,
        },
        "annotations": dict(PROPOSE_ANNOTATIONS),
    },
    {
        "name": "list_strategy_proposals",
        "description": (
            "List staged draft strategy proposal batches and their items from V236 staging tables (read-only)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["pending_review", "partially_applied", "applied", "discarded", "undone", "all"],
                    "default": "pending_review",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "default": 20,
                },
                "include_items": {
                    "type": "boolean",
                    "default": True,
                },
            },
            "additionalProperties": False,
        },
        "annotations": dict(READ_ONLY_ANNOTATIONS),
    },
)

ALL_TOOL_NAMES = frozenset(t["name"] for t in TOOL_DEFINITIONS)
STRICT_TOOL_ARG_KEYS: Dict[str, frozenset] = {
    t["name"]: frozenset((t["inputSchema"].get("properties") or {}).keys())
    for t in TOOL_DEFINITIONS
    if t.get("inputSchema", {}).get("additionalProperties") is False
}


def list_tool_definitions(*, allow_proposals: bool) -> List[Dict[str, Any]]:
    """Return MCP tool definitions, omitting propose_strategy_changes when read-only."""
    return [
        t for t in TOOL_DEFINITIONS
        if allow_proposals or t["name"] != "propose_strategy_changes"
    ]
