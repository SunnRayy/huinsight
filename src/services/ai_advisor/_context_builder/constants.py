"""Shared SQL fragment, limits and token estimates of the context blocks."""

from __future__ import annotations

# Most recent strategy memos always sent as the standing plan, whatever their age.
_STANDING_MEMOS = 3

# Never use global MAX(snapshot_date) — always per-asset.
_LATEST_PER_ASSET_CTE = """
    latest_per_asset AS (
        SELECT asset_id, MAX(snapshot_date) AS latest_date
        FROM holdings
        WHERE is_shadow = FALSE
        GROUP BY asset_id
    )
"""

# Fixed token estimates per (tier, detail) for estimate_tokens()
_TOKEN_ESTIMATES = {
    "identity":     {"summary": 400,  "detailed": 900,  "full": 1500},
    "portfolio":    {"summary": 300,  "detailed": 600,  "full": 1000},
    "market":       {"summary": 200,  "detailed": 500,  "full": 700},
    "strategy":     {"30d": 800, "60d": 1500, "90d": 2500},
    "technical":    {"summary": 150,  "detailed": 300,  "full": 500},
    "transactions": {
        "14d": {"summary": 200, "detailed": 300, "full": 450},
        "30d": {"summary": 300, "detailed": 450, "full": 650},
        "6m": {"summary": 600, "detailed": 900, "full": 1400},
        "1y": {"summary": 900, "detailed": 1300, "full": 1900},
        "all": {"summary": 1100, "detailed": 1500, "full": 2200},
    },
}

_AI_INSIGHT_LIMITS = {
    "summary": {"rows": 3, "body_chars": 120},
    "detailed": {"rows": 8, "body_chars": 240},
    "full": {"rows": 20, "body_chars": None},
}

_SUMMARY_PROFILE_CHAR_LIMIT = 500
_SUMMARY_PROFILE_OVERFLOW_GRACE = 80
