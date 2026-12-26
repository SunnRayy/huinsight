"""Read-only MCP huinsight:// resource descriptors and reader delegating to src.mcp.tools."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from src.mcp.tools import execute_read_tool

RESOURCE_DEFINITIONS: Tuple[Dict[str, Any], ...] = (
    {
        "uri": "huinsight://portfolio/overview",
        "name": "Portfolio Overview",
        "description": "Authoritative portfolio summary KPIs, allocation breakdown, and active holdings.",
        "mimeType": "application/json",
    },
    {
        "uri": "huinsight://monthly-check/latest",
        "name": "Latest Monthly Check Snapshot",
        "description": "5-section Monthly-Check Cockpit snapshot (readiness, freshness, ratios, D1, watchers, decisions).",
        "mimeType": "application/json",
    },
    {
        "uri": "huinsight://valuation/panel",
        "name": "Authoritative Valuation Panel (D1 & Anchors)",
        "description": "CSI 300/500/A500 & HSI D1 percentiles, veto gates, DCA multipliers, and configured anchors.",
        "mimeType": "application/json",
    },
    {
        "uri": "huinsight://ratio/status",
        "name": "Ratio Management & Denominator Status",
        "description": "Investable denominator after emergency fund and all ratio group bands/actions.",
        "mimeType": "application/json",
    },
    {
        "uri": "huinsight://watchers/summary",
        "name": "Active Watch Desk Summary",
        "description": "Active obligations, cash earmarks reconciliation, theses, exemptions, and open reviews.",
        "mimeType": "application/json",
    },
    {
        "uri": "huinsight://freshness/status",
        "name": "Data Freshness & Month-End Coverage",
        "description": "Per-source freshness statuses, month-end coverage status, and live price freshness.",
        "mimeType": "application/json",
    },
)

_RESOURCE_ROUTES: Dict[str, Tuple[str, Dict[str, Any]]] = {
    "huinsight://portfolio/overview": ("get_portfolio_overview", {}),
    "huinsight://monthly-check/latest": ("get_monthly_check_snapshot", {}),
    "huinsight://valuation/panel": ("get_valuation_panel", {"include_snapshots": False}),
    "huinsight://ratio/status": ("get_ratio_management_status", {}),
    "huinsight://watchers/summary": ("get_watch_desk", {"status": "active"}),
    "huinsight://freshness/status": ("get_data_freshness", {}),
}


class ResourceNotFoundError(KeyError):
    """Raised when resources/read requests an unknown URI (maps to JSON-RPC -32002)."""

    def __init__(self, uri: str) -> None:
        super().__init__(uri)
        self.uri = uri


def list_resources() -> List[Dict[str, Any]]:
    return [dict(item) for item in RESOURCE_DEFINITIONS]


def read_resource(
    db: Any,
    uri: str,
    *,
    settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    route = _RESOURCE_ROUTES.get(uri)
    if route is None:
        raise ResourceNotFoundError(uri)
    tool_name, args = route
    text = execute_read_tool(db, tool_name, args, settings=settings)
    return {
        "contents": [
            {
                "uri": uri,
                "mimeType": "application/json",
                "text": text,
            }
        ]
    }
