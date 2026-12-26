"""Headline figure drill-down domain services (P2).

Composes the canonical P&L, Returns, and Asset XIRR engines with zero FastAPI
or UI dependencies so API routes and Phase 3A MCP tools share one source.
"""
from __future__ import annotations

from src.services.drilldown.lifetime_gain import build_lifetime_gain_drilldown
from src.services.drilldown.unrealized_pnl import build_unrealized_pnl_drilldown
from src.services.drilldown.xirr import build_xirr_drilldown

__all__ = [
    "build_lifetime_gain_drilldown",
    "build_unrealized_pnl_drilldown",
    "build_xirr_drilldown",
]
