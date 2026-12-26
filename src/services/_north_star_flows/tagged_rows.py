"""``cash_flow_tags`` rows resolved to their live source rows, per source table."""

from __future__ import annotations

from datetime import date
from typing import Optional

from src.services._north_star_flows import facade


def _classified_transaction_rows(
    db, classification: Optional[str] = None, since: Optional[date] = None,
) -> list[dict]:
    """cash_flow_tags rows (source_table='transactions'), each resolved in
    Python to its live transaction (natural-key aware — a SQL JOIN on
    CAST(tx.id AS VARCHAR) = source_row_key silently drops every nk:-keyed
    and orphaned row, which is exactly the class of bug V81 fixes).

    Returns one dict per tag row:
      {tag_id, source_row_key, classification, tagged_by, flow_date, note,
       rule_id, resolved}
    where 'resolved' is the _resolve_transactions_row() dict, or None for an
    orphan. Callers decide how to treat orphans (list_classified_flows shows
    them with orphaned=True; contribution sums skip them, same as today).
    """
    f = facade()
    params: list = []
    where = "WHERE cft.source_table = 'transactions'"
    if classification is not None:
        where += " AND cft.classification = ?"
        params.append(classification)
    if since is not None:
        where += " AND cft.flow_date >= ? AND cft.flow_date IS NOT NULL"
        params.append(since.isoformat())

    rows = db.execute(
        f"""
        SELECT cft.id, cft.source_row_key, cft.classification, cft.tagged_by,
               cft.flow_date, cft.note, cft.rule_id
        FROM cash_flow_tags cft
        {where}
        ORDER BY cft.flow_date DESC NULLS LAST, cft.id DESC
        """,
        params,
    ).fetchall()

    out = []
    for tag_id, source_row_key, cls, tagged_by, flow_date, note, rule_id in rows:
        out.append({
            "tag_id": tag_id,
            "source_row_key": str(source_row_key),
            "classification": cls,
            "tagged_by": tagged_by,
            "flow_date": flow_date,
            "note": note,
            "rule_id": rule_id,
            "resolved": f._resolve_transactions_row(db, str(source_row_key)),
        })
    return out


def _resolve_manual_flow_row(db, source_row_key: str) -> Optional[dict]:
    """Resolve a cash_flow_tags.source_row_key (source_table='manual_asset_flows') to its live row."""
    from src.services.light_ledger.manual_flows_pnl import table_exists

    if not table_exists(db, "manual_asset_flows"):
        return None
    try:
        flow_id = int(str(source_row_key).strip())
    except (TypeError, ValueError):
        return None
    row = db.execute(
        """
        SELECT f.id, f.asset_id, f.flow_date, f.direction, f.amount, f.currency, r.display_name
        FROM manual_asset_flows f
        LEFT JOIN asset_registry r ON r.canonical_id = f.asset_id
        WHERE f.id = ?
        """,
        [flow_id],
    ).fetchone()
    if row is None:
        return None
    fid, asset_id, flow_date, direction, amount, currency, asset_name = row
    return {
        "id": fid,
        "asset_id": asset_id,
        "asset_name": asset_name,
        "flow_date": flow_date,
        "direction": direction,
        "amount": float(amount),
        "currency": str(currency),
    }


def _classified_manual_flow_rows(
    db, classification: Optional[str] = None, since: Optional[date] = None,
) -> list[dict]:
    """cash_flow_tags rows (source_table='manual_asset_flows'), resolved to live dated flows."""
    f = facade()
    params: list = []
    where = "WHERE cft.source_table = 'manual_asset_flows'"
    if classification is not None:
        where += " AND cft.classification = ?"
        params.append(classification)
    if since is not None:
        where += " AND cft.flow_date >= ? AND cft.flow_date IS NOT NULL"
        params.append(since.isoformat())

    rows = db.execute(
        f"""
        SELECT cft.id, cft.source_row_key, cft.classification, cft.tagged_by,
               cft.flow_date, cft.note, cft.rule_id
        FROM cash_flow_tags cft
        {where}
        ORDER BY cft.flow_date DESC NULLS LAST, cft.id DESC
        """,
        params,
    ).fetchall()

    out = []
    for tag_id, source_row_key, cls, tagged_by, flow_date, note, rule_id in rows:
        skey = str(source_row_key)
        out.append({
            "tag_id": tag_id,
            "source_row_key": skey,
            "classification": cls,
            "tagged_by": tagged_by,
            "flow_date": flow_date,
            "note": note,
            "rule_id": rule_id,
            "resolved": f._resolve_manual_flow_row(db, skey),
        })
    return out


def _classified_fs_cash_rows(
    db, classification: Optional[str] = None, since: Optional[date] = None,
    *, include_replaced_internal: bool = False,
) -> list[dict]:
    """cash_flow_tags rows (source_table='fs_cash_delta'), each paired with its
    live candidate info from fs_cash_flow_candidates() for display — mirrors
    _classified_transaction_rows for the FS-cash path (WS-1).

    Returns one dict per tag row:
      {tag_id, source_row_key, classification, tagged_by, flow_date, note,
       rule_id, info}
    where 'info' is the fs_cash_flow_candidates() entry for this key (real
    current delta/asset/flow_date), or None if the key is no longer a live
    candidate (e.g. the delta dropped below FS_CASH_FLOW_MIN_CNY after a data
    correction — treated as orphaned, same semantics as an unresolvable
    transactions tag). A tag of a month that dated flows now cover is not returned
    by default (so contribution sums never double-count replaced months); passing
    ``include_replaced_internal=True`` includes covered-month ``internal_transfer``
    tags so they remain visible and removable in Cash Flow Classification (B74).
    Such a tag is in force whatever the month's balance did, so its 'info' is never
    None (B76): a month without a stored balance has ``amount_cny`` None.
    """
    f = facade()
    params: list = []
    feed = f.FlowFeed(db)
    where = "WHERE cft.source_table = 'fs_cash_delta'"
    if classification is not None:
        where += " AND cft.classification = ?"
        params.append(classification)
    if since is not None:
        where += " AND cft.flow_date >= ? AND cft.flow_date IS NOT NULL"
        params.append(since.isoformat())

    rows = db.execute(
        f"""
        SELECT cft.id, cft.source_row_key, cft.classification, cft.tagged_by,
               cft.flow_date, cft.note, cft.rule_id
        FROM cash_flow_tags cft
        {where}
        ORDER BY cft.flow_date DESC NULLS LAST, cft.id DESC
        """,
        params,
    ).fetchall()

    candidates = f.fs_cash_flow_candidates(db, all_covered=include_replaced_internal)
    out = []
    for tag_id, source_row_key, cls, tagged_by, flow_date, note, rule_id in rows:
        skey = str(source_row_key)
        parsed = f._parse_fs_cash_key(skey)
        info = candidates.get(("fs_cash_delta", skey))
        if parsed is not None and feed.replaces(parsed["asset_id"], parsed["month"]):
            if not (include_replaced_internal and cls == "internal_transfer"):
                continue
            if info is None:
                info = {"amount_cny": None, "flow_date": flow_date or f"{parsed['month']}-01",
                        "transaction_type": "cash_delta", "asset_id": parsed["asset_id"], "prev_month": None}
        out.append({
            "tag_id": tag_id,
            "source_row_key": skey,
            "classification": cls,
            "tagged_by": tagged_by,
            "flow_date": flow_date,
            "note": note,
            "rule_id": rule_id,
            "info": info,
        })
    return out
