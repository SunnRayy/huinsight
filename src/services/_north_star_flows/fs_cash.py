"""Financial-Summary cash/deposit month-over-month deltas as flow candidates (WS-1)."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Optional

from src.services._north_star_flows import facade

# ── WS-1 — Financial-Summary cash-flow deltas (plan 2026-07-20) ────────────
# FS cash/deposit accounts are monthly balance snapshots in `holdings`
# (source_system='Financial_Summary_Excel'), not transactions. This section
# turns their month-over-month deltas into flow candidates so the owner can
# tag them the same way as any other flow. See fs_cash_flow_candidates()
# docstring below for the full delta-computation contract.
FS_CASH_SOURCE = "Financial_Summary_Excel"
FS_CASH_FLOW_MIN_CNY = 1000.0  # materiality threshold — suppresses rounding noise
FS_CASH_NK_PREFIX = "fscash:"
# keep in sync with attribution.HISTORY_FLOOR_MONTH; defined here (not imported)
# to avoid a circular import — attribution imports helpers from this module.
FS_CASH_FLOW_FLOOR_MONTH = "2026-01"


def _is_fs_cash_asset(asset_id: Optional[str]) -> bool:
    """Scope predicate: liquid cash/deposits + Wealth_CMB only.

    Excludes Property_* (flat valuation, no real cash flow) and
    Pension_Personal (contributions+returns entangled, can't be split into a
    clean flow) — both out of scope per the plan's owner-approved decision.
    """
    aid = asset_id or ""
    return aid.startswith("CASH_") or aid == "Wealth_CMB"


def _compose_fs_cash_key(asset_id: str, year_month: str) -> str:
    """Stable natural key for an FS-cash monthly delta: `fscash:{asset}|{YYYY-MM}`.

    Derived purely from asset + month (never a transient id), so it survives
    every re-sync by construction — same invariant as the `nk:` keys above.
    """
    f = facade()
    return f"{f.FS_CASH_NK_PREFIX}{asset_id}|{year_month}"


def _parse_fs_cash_key(key: Any) -> Optional[dict]:
    """Inverse of _compose_fs_cash_key. Returns None if `key` is not a
    well-formed fscash: key (caller treats that the same as an unresolvable row)."""
    f = facade()
    if not isinstance(key, str) or not key.startswith(f.FS_CASH_NK_PREFIX):
        return None
    body = key[len(f.FS_CASH_NK_PREFIX):]
    asset_id, sep, month = body.rpartition("|")
    if not sep or not asset_id or not month:
        return None
    return {"asset_id": asset_id, "month": month}


def _fs_cash_month_str(snapshot_date_val: Any) -> str:
    """YYYY-MM for a holdings.snapshot_date value (date object or ISO string)."""
    if hasattr(snapshot_date_val, "strftime"):
        return snapshot_date_val.strftime("%Y-%m")
    return str(snapshot_date_val)[:7]


def fs_cash_flow_candidates(
    db, floor_month: str = FS_CASH_FLOW_FLOOR_MONTH, *, include_replaced: bool = False, all_covered: bool = False,
) -> dict[tuple[str, str], dict]:
    """FS cash/deposit account month-over-month balance deltas as flow candidates.

    Keyed the same shape as _candidate_universe's transactions candidates
    (source_table, source_row_key) -> {amount_cny, flow_date, transaction_type,
    asset_id} so it merges directly into the shared candidate universe.

    CRITICAL: per-asset, per-month LATEST snapshot — NEVER a global
    MAX(snapshot_date) (CLAUDE.md Data Accuracy Rule #3; a different asset or
    a different month must never borrow another's latest date). is_shadow is
    intentionally NOT filtered: FS monthly history is is_shadow=TRUE by
    design (superseded snapshot != invalid — see the
    holdings-historical-valuation memory) and filtering it would erase the
    very history this function needs to compute deltas from.

    delta[m] = mv[m] - mv[most recent PRIOR existing month for that asset];
    the first-ever month for an asset has no prior baseline, so
    delta = mv[first] (implicit-zero baseline — "this account first appeared
    with this balance"). Only deltas with abs(amount) >= FS_CASH_FLOW_MIN_CNY
    survive (materiality threshold).

    floor_month bounds which months are EMITTED as candidates (attribution
    and Net Flows are bounded to attribution.HISTORY_FLOOR_MONTH, so
    pre-floor candidates are noise the owner would have to hand-tag for no
    reporting benefit). The FULL history is still walked to compute deltas —
    only the emit step is skipped for pre-floor months — so the first
    in-window month's delta is still computed against the prior real month's
    balance, not an implicit zero.

    An asset with dated flows (``manual_asset_flows``) emits no candidate from the month of its
    opening on: there the flows say what moved. Its earlier months stay candidates, so their
    tags keep their amounts (light-web-ledger.md §2.2 item 7). ``include_replaced`` returns those
    months too, for the before/after comparison: under the same threshold and floor, because the
    report never counted a smaller or older delta either. ``all_covered`` returns every covered
    month, whatever its net amount and however old: an ``internal_transfer`` tag there is in force
    for the month's dated flows, so its row must resolve (B76). Never use it for a sum.
    """
    f = facade()
    feed = f.FlowFeed(db)
    rows = db.execute(
        """
        SELECT asset_id, snapshot_date, market_value
        FROM holdings
        WHERE source_system = ?
        ORDER BY asset_id, snapshot_date
        """,
        [f.FS_CASH_SOURCE],
    ).fetchall()

    # Group by (asset_id, year-month), keeping only the latest snapshot_date
    # row within each group — per-asset, per-month latest, never a global MAX.
    latest_by_asset_month: dict[str, dict[str, tuple]] = defaultdict(dict)
    for asset_id, snapshot_date_val, market_value in rows:
        if not f._is_fs_cash_asset(asset_id):
            continue
        month = f._fs_cash_month_str(snapshot_date_val)
        existing = latest_by_asset_month[asset_id].get(month)
        if existing is None or snapshot_date_val > existing[0]:
            latest_by_asset_month[asset_id][month] = (snapshot_date_val, market_value)

    candidates: dict[tuple[str, str], dict] = {}
    for asset_id, months in latest_by_asset_month.items():
        prev_value: Optional[float] = None
        prev_month: Optional[str] = None  # the delta's baseline month (its native delta in R, G5.3)
        for month in sorted(months.keys()):
            snapshot_date_val, market_value = months[month]
            mv = float(market_value) if market_value is not None else 0.0
            delta = mv if prev_value is None else mv - prev_value
            prev_value, baseline, prev_month = mv, prev_month, month  # real last balance, unfiltered
            covered = feed.replaces(asset_id, month)
            if not (covered and all_covered):
                if month < floor_month:
                    continue  # pre-floor: delta computed (prev_value advanced above) but not emitted
                if abs(delta) < f.FS_CASH_FLOW_MIN_CNY or (covered and not include_replaced):
                    continue
            key = f._compose_fs_cash_key(asset_id, month)
            candidates[("fs_cash_delta", key)] = {
                "amount_cny": round(delta, 2),
                "flow_date": snapshot_date_val,
                "transaction_type": "cash_delta",
                "asset_id": asset_id,
                "prev_month": baseline,
            }
    return candidates
