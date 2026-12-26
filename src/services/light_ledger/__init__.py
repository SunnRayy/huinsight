"""Light web ledger (docs/api-specs/light-web-ledger.md): dated flows of bank assets, the web-managed Gold and
RSU ledger, and the Excel archive. Pure services: nothing here imports the web layer, so routes, the sync and a
later MCP server call the same functions.
"""
from __future__ import annotations
