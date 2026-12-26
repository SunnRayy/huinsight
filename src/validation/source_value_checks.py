"""Integrity checks that compare a reader's stored values with the Financial Summary (BACKLOG B47).

``insurance_matches_financial_summary`` — advisory. The insurance workbook (``Insurance_Excel``) is
the source of the stored policy values; the Financial Summary's 长期保险 columns hold the owner's own
month-end figure for the same policies. Before 0.5.7 (B45) the stored insurance history held values no
Financial Summary month showed, and nothing compared the two.

``CheckResult`` is imported inside the function: ``data_integrity_gate`` imports this module to
register the check, so a module-level import would be circular.
"""
from __future__ import annotations

import json
import logging
import math
from datetime import date, timedelta
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

NAME = "insurance_matches_financial_summary"
SOURCE = "Insurance_Excel"
#: Financial Summary payload keys of the insurance columns start with this (one column per policy
#: group; the owner's and the demo workbook name the policy after the prefix).
FS_INSURANCE_PREFIX = "投资资产_长期保险"
#: A difference within max(¥1, 0.5%) is rounding: the Financial Summary is typed in whole yuan.
ABS_TOLERANCE = 1.0
REL_TOLERANCE = 0.005
_MAX_MONTHS_IN_DETAILS = 5


def _month_end(first: date) -> date:
    return (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def _fs_insurance(payload) -> Optional[float]:
    """Sum of the 长期保险 columns of one Financial Summary row; None when the row has none."""
    data = json.loads(payload) if isinstance(payload, str) else (payload or {})
    values = [v for k, v in data.items() if str(k).startswith(FS_INSURANCE_PREFIX)]
    numbers = []
    for v in values:
        try:
            number = float(v)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):  # a NaN would pass every comparison silently
            numbers.append(number)
    return sum(numbers) if numbers else None


def _stored_insurance(connector, month_end: date) -> Optional[Tuple[date, float]]:
    """The insurance source's own newest snapshot on or before ``month_end`` and its total.

    Per-source MAX (AGENTS.md Rule 3), with no ``is_shadow`` filter: an older snapshot is shadowed
    once a newer one arrives, and a month end in the past must read the snapshot of its own date.
    """
    row = connector.execute(
        "SELECT MAX(snapshot_date) FROM holdings WHERE source_system = ? AND snapshot_date <= ?",
        [SOURCE, month_end],
    ).fetchone()
    if not row or row[0] is None:
        return None
    snap = row[0]
    total = connector.execute(
        "SELECT COALESCE(SUM(market_value), 0) FROM holdings WHERE source_system = ? AND snapshot_date = ?",
        [SOURCE, snap],
    ).fetchone()[0]
    return snap, float(total)


def check_insurance_matches_financial_summary(connector):
    """Stored insurance equals the Financial Summary's 长期保险 total at every month end it covers.

    Months compared: each Financial Summary row (dated the first of its month, read as that month's
    end) with a 长期保险 column, from the month of the first ``Insurance_Excel`` snapshot on. Before
    it the history comes from the legacy baseline, which this check does not judge.

    Fails when a month differs by more than max(¥1, 0.5% of the Financial Summary figure). Advisory:
    either side can be the wrong one (a workbook not uploaded yet, a summary not updated), and a sync
    cannot repair it.
    """
    from src.validation.data_integrity_gate import CheckResult

    threshold = f"0 months off by more than max(¥{ABS_TOLERANCE:.0f}, {REL_TOLERANCE:.1%})"
    try:
        first = connector.execute(
            "SELECT MIN(snapshot_date) FROM holdings WHERE source_system = ?", [SOURCE]
        ).fetchone()[0]
        rows = connector.execute(
            "SELECT snapshot_date, payload FROM balance_sheet_monthly ORDER BY snapshot_date"
        ).fetchall()
    except Exception as exc:  # table absent on a partial/test schema
        logger.debug("%s: not readable (%s)", NAME, type(exc).__name__)
        return CheckResult(name=NAME, passed=True, actual_value="skipped", threshold=threshold, skipped=True,
                           details="holdings or balance_sheet_monthly is not readable — check skipped.")
    if first is None:
        return CheckResult(name=NAME, passed=True, actual_value="skipped", threshold=threshold, skipped=True,
                           details=f"No {SOURCE} rows — check skipped.")

    compared = 0
    off: List[Tuple[date, float, float, date]] = []
    for snapshot_date, payload in rows:
        if snapshot_date is None or snapshot_date < first.replace(day=1):
            continue
        fs = _fs_insurance(payload)
        if fs is None:
            continue
        end = _month_end(snapshot_date.replace(day=1))
        stored = _stored_insurance(connector, end)
        if stored is None:
            continue
        snap, total = stored
        compared += 1
        if abs(total - fs) > max(ABS_TOLERANCE, REL_TOLERANCE * abs(fs)):
            off.append((end, fs, total, snap))

    if compared == 0:
        return CheckResult(name=NAME, passed=True, actual_value="skipped", threshold=threshold, skipped=True,
                           details="No Financial Summary month with a 长期保险 column to compare — check skipped.")
    if not off:
        return CheckResult(name=NAME, passed=True, actual_value=0, threshold=threshold,
                           details=f"Stored insurance equals the Financial Summary at all {compared} month ends.")
    shown = "; ".join(
        f"{end:%Y-%m}: summary {fs:,.2f}, stored {total:,.2f} (snapshot {snap})"
        for end, fs, total, snap in off[-_MAX_MONTHS_IN_DETAILS:]
    )
    return CheckResult(
        name=NAME, passed=False, actual_value=len(off), threshold=threshold,
        details=(f"{len(off)} of {compared} month ends differ (newest {_MAX_MONTHS_IN_DETAILS} shown): {shown}. "
                 f"Upload the current insurance workbook, or correct the Financial Summary's 长期保险 column."),
    )
