"""Integrity check ``held_asset_split_signature`` (BACKLOG B51): a split nothing records.

No split or reverse split is recorded anywhere (no corporate-action event, no adjustment of stored
closes or quantities). If a held fund or stock split, the stored closes would jump by the split ratio
from one day to the next, and every page that compares a close with an older one would show it as a
move: Top Movers (windows up to 12 months), 30-day outcomes and attribution. None has split while held.
This check makes one visible instead of silent:

- Assets: the per-asset newest non-shadow row (AGENTS.md Rule 3) with ``quantity > 0`` in a split-prone
  family (``JUDGED_PREFIXES``: US stocks and ETFs, RSU, CN funds, which can split shares too).
- Closes: matched by code exactly as the price refresh matches them (``dsa_sync._MD_MATCH``), dated within
  ``WINDOW_DAYS`` before today (the longest window a page compares across).
- Signature: two consecutive closes at most ``MAX_GAP_DAYS`` apart whose ratio is ≥ ``MIN_JUMP`` (or
  ≤ 1/``MIN_JUMP``) and within ``RATIO_TOLERANCE`` of a whole number k or 1/k (2 ≤ k ≤ ``MAX_RATIO``).
  A real day's move of ×2 or more that also lands on a whole number is rare enough to name. A CN fund's
  share split usually resets its NAV to about 1.000 instead, so for ``CN_FUND_`` a fall of ≥ ``MIN_JUMP``
  that lands within ``NAV_RESET_BAND`` of 1.0 counts too.
- Not caught: a split across a gap of more than ``MAX_GAP_DAYS`` between stored closes (CN fund and RSU
  quotes can lag weeks), and ratios under ``MIN_JUMP`` such as 3:2.

Advisory: nothing is wrong in the stored rows themselves, and a sync cannot fix it. The details name the
asset, the date and the ratio, and say until when the pages compare across it.

``CheckResult`` is imported inside the function: ``data_integrity_gate`` imports this module to
register the check, so a module-level import would be circular.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import List, Optional

logger = logging.getLogger(__name__)

NAME = "held_asset_split_signature"
JUDGED_PREFIXES = ("US_STK_", "RSU_", "CN_FUND_")
WINDOW_DAYS = 366
MAX_GAP_DAYS = 10
MIN_JUMP = 1.8
MAX_RATIO = 50
RATIO_TOLERANCE = 0.04
NAV_RESET_BAND = (0.95, 1.05)
_MAX_ROWS_IN_DETAILS = 5


def split_ratio(previous: float, close: float) -> Optional[str]:
    """``"k:1"`` (split) or ``"1:k"`` (reverse split) when ``close / previous`` looks like one, else None."""
    if previous <= 0 or close <= 0:
        return None
    ratio = close / previous
    if 1 / MIN_JUMP < ratio < MIN_JUMP:
        return None
    k = previous / close if ratio < 1 else ratio
    whole = round(k)
    if whole < 2 or whole > MAX_RATIO or abs(k - whole) > RATIO_TOLERANCE * whole:
        return None
    return f"{whole}:1" if ratio < 1 else f"1:{whole}"


def check_held_asset_split_signature(connector, today: Optional[date] = None):
    """No held asset's closes jump by a split-like whole-number ratio (see module doc)."""
    from src.sync.dsa_sync import _MD_MATCH
    from src.validation.data_integrity_gate import CheckResult

    today = today or date.today()
    start = today - timedelta(days=WINDOW_DAYS)
    threshold = f"0 day-to-day close jumps of a whole-number ratio ≥ {MIN_JUMP} within {WINDOW_DAYS} days"
    families = " OR ".join(f"h.asset_id LIKE '{p}%'" for p in JUDGED_PREFIXES)
    query = f"""
        WITH latest AS (
            SELECT asset_id, MAX(snapshot_date) AS d
            FROM holdings WHERE COALESCE(is_shadow, FALSE) = FALSE GROUP BY asset_id
        ),
        held AS (
            SELECT DISTINCT h.asset_id
            FROM holdings h JOIN latest l ON l.asset_id = h.asset_id AND l.d = h.snapshot_date
            WHERE COALESCE(h.is_shadow, FALSE) = FALSE AND COALESCE(h.quantity, 0) > 0 AND ({families})
        ),
        closes AS (
            SELECT h.asset_id, md.code, md.date, CAST(md.close AS DOUBLE) AS px,
                   LAG(md.date) OVER (PARTITION BY h.asset_id, md.code ORDER BY md.date) AS prev_date,
                   LAG(CAST(md.close AS DOUBLE)) OVER (PARTITION BY h.asset_id, md.code ORDER BY md.date) AS prev_px
            FROM held h JOIN market_daily md ON {_MD_MATCH.format(h="h")}
            WHERE md.close > 0 AND md.date >= ? AND md.date <= ?
        )
        SELECT asset_id, date, px, prev_date, prev_px FROM closes
        WHERE prev_px IS NOT NULL AND date - prev_date <= {MAX_GAP_DAYS}
          AND (px >= prev_px * {MIN_JUMP} OR px * {MIN_JUMP} <= prev_px)
        ORDER BY asset_id, date
    """
    try:
        rows = connector.execute(query, [start, today]).fetchall()
        judged = connector.execute(
            f"""WITH latest AS (
                    SELECT asset_id, MAX(snapshot_date) AS d
                    FROM holdings WHERE COALESCE(is_shadow, FALSE) = FALSE GROUP BY asset_id)
                SELECT COUNT(DISTINCT h.asset_id)
                FROM holdings h JOIN latest l ON l.asset_id = h.asset_id AND l.d = h.snapshot_date
                WHERE COALESCE(h.is_shadow, FALSE) = FALSE AND COALESCE(h.quantity, 0) > 0 AND ({families})"""
        ).fetchone()[0]
    except Exception as exc:  # a partial/test schema without holdings or market_daily
        logger.debug("%s: not readable (%s)", NAME, type(exc).__name__)
        return CheckResult(name=NAME, passed=True, actual_value="skipped", threshold=threshold, skipped=True,
                           details="holdings or market_daily is not readable — check skipped.")

    found: List[str] = []
    for asset_id, day, px, prev_day, prev_px in rows:
        ratio = split_ratio(prev_px, px)
        if ratio is None and asset_id.startswith("CN_FUND_") and px * MIN_JUMP <= prev_px \
                and NAV_RESET_BAND[0] <= px <= NAV_RESET_BAND[1]:
            ratio = "NAV-reset share"
        if ratio:
            until = day + timedelta(days=WINDOW_DAYS)
            found.append(f"{asset_id}: close {prev_px:g} on {prev_day} → {px:g} on {day} looks like a {ratio} "
                         f"split. It shows as a move in Top Movers until {until}, in the 30-day outcome of "
                         f"trades in the 30 days before it, and in attribution for {day:%Y-%m}")
    if not judged:
        return CheckResult(name=NAME, passed=True, actual_value="skipped", threshold=threshold, skipped=True,
                           details="No held asset in a split-prone family — check skipped.")
    if not found:
        return CheckResult(name=NAME, passed=True, actual_value=0, threshold=threshold,
                           details=f"No split-like close jump among {judged} held assets in {WINDOW_DAYS} days.")
    shown = "; ".join(found[:_MAX_ROWS_IN_DETAILS])
    return CheckResult(
        name=NAME, passed=False, actual_value=len(found), threshold=threshold,
        details=(f"{len(found)} split-like close jump(s) (first {_MAX_ROWS_IN_DETAILS}): {shown}. No split is "
                 "recorded anywhere; confirm it on the broker statement (BACKLOG B51)."),
    )
