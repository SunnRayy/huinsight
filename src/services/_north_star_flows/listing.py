"""Unclassified and classified flow lists for the tagging UI."""

from __future__ import annotations

from typing import Optional

from src.services._north_star_flows import facade
from src.services.money.reporting import ReportingContext


def list_unclassified_flows(db, *, ctx: Optional[ReportingContext] = None) -> list[dict]:
    """Candidate flow rows with no cash_flow_tags entry yet (for the tagging UI)."""
    f = facade()
    fx_rate = f.ensure_context(db, ctx).usd_cny_today()
    candidates = f._candidate_universe(db, fx_rate)
    tagged_keys = f._existing_tag_keys(db)
    flows_r = f.FlowAmounts(db, ctx)
    out = []
    for (source_table, source_row_key), info in candidates.items():
        if (source_table, source_row_key) in tagged_keys:
            continue
        out.append({
            "source_table": source_table,
            "source_row_key": source_row_key,
            **flows_r.fields(flows_r.row(source_table, info)),
            "flow_date": str(info["flow_date"]) if info["flow_date"] is not None else None,
            "transaction_type": info.get("transaction_type"),
            "asset_id": info.get("asset_id"),
        })
    out.sort(key=lambda r: r["flow_date"] or "", reverse=True)
    return out


def list_classified_flows(
    db, classification: Optional[str] = None, *, ctx: Optional[ReportingContext] = None,
) -> list[dict]:
    """Returns already-tagged cash_flow_tags rows, newest flow_date first.

    Scoped to transactions + fs_cash_delta rows (WS-1; income_expense_monthly
    rows are excluded from the classifier). Optionally filtered by
    classification. Resolves the REAL source amount and transaction_type from
    the live source row, NOT the tag's stored amount_cny (which is 0 for
    internal_transfer by design).

    This is DISPLAY-only: the stored tag amount_cny in cash_flow_tags is
    unchanged (internal_transfer still stores 0 for contribution math).

    V81 orphan visibility: a tag whose transaction can no longer be resolved
    (re-imported with a different identity, or genuinely deleted) is still
    returned — never silently dropped — with "orphaned": true and
    amount_cny/asset_id/transaction_type all null. flow_date, classification,
    tagged_by, note, rule_id are preserved from the tag itself (those never
    depended on the live transaction row). fs_cash_delta tags follow the same
    orphan contract: a key no longer present in fs_cash_flow_candidates()
    (e.g. its delta dropped below FS_CASH_FLOW_MIN_CNY after a data
    correction) is returned with orphaned=True and a null amount.

    The exception (B76): the internal_transfer tag of a month that dated flows
    cover is never an orphan. It keeps the month's flows out of the contributions
    even when they net to nothing, so it is returned with its asset and the real
    delta (0 included), or amount null + amount_reason 'missing_value' when no
    balance is stored for the month.
    """
    f = facade()
    if classification is not None and classification not in f._VALID_CLASSIFICATIONS:
        raise ValueError(f"classification must be one of {f._VALID_CLASSIFICATIONS}, got {classification!r}")

    fx_rate = f.ensure_context(db, ctx).usd_cny_today()
    tag_rows = f._classified_transaction_rows(db, classification=classification)
    flows_r = f.FlowAmounts(db, ctx)

    out = []
    for row in tag_rows:
        resolved = row["resolved"]
        if resolved is not None:
            real_amount = flows_r.transaction(f._amount_to_cny(resolved["amount_net"], resolved["currency"], fx_rate),
                                              resolved["amount_net"], resolved["currency"])
            asset_id = resolved["asset_id"]
            real_tx_type = (resolved["transaction_type"] or "").lower() if resolved["transaction_type"] else None
            orphaned = False
        else:
            real_amount = None
            asset_id = None
            real_tx_type = None
            orphaned = True

        out.append({
            "source_table": "transactions",
            "source_row_key": row["source_row_key"],
            "classification": row["classification"],
            "tagged_by": row["tagged_by"],
            "amount": real_amount,
            "flow_date": str(row["flow_date"]) if row["flow_date"] is not None else None,
            "asset_id": asset_id,
            "transaction_type": real_tx_type,
            "note": row["note"],
            "rule_id": row["rule_id"],
            "orphaned": orphaned,
        })

    # WS-1 / B74: FS-cash tagged rows, resolved against the live candidate map
    # (always the REAL current delta — same "display resolves from source,
    # not the possibly-zeroed stored tag amount" contract as the transactions
    # path above). Covered-month internal_transfer tags stay visible and removable.
    fs_tag_rows = f._classified_fs_cash_rows(
        db, classification=classification, include_replaced_internal=True,
    )
    for row in fs_tag_rows:
        info = row["info"]
        if info is not None:
            out.append({
                "source_table": "fs_cash_delta",
                "source_row_key": row["source_row_key"],
                "classification": row["classification"],
                "tagged_by": row["tagged_by"],
                **flows_r.fields(flows_r.fs_cash(info)),
                "flow_date": str(info["flow_date"]) if info["flow_date"] is not None else None,
                "asset_id": info["asset_id"],
                "transaction_type": info["transaction_type"],
                "note": row["note"],
                "rule_id": row["rule_id"],
                "orphaned": False,
            })
        else:
            out.append({
                "source_table": "fs_cash_delta",
                "source_row_key": row["source_row_key"],
                "classification": row["classification"],
                "tagged_by": row["tagged_by"],
                "amount": None,
                "flow_date": str(row["flow_date"]) if row["flow_date"] is not None else None,
                "asset_id": None,
                "transaction_type": None,
                "note": row["note"],
                "rule_id": row["rule_id"],
                "orphaned": True,
            })

    # B74: per-flow internal_transfer tags on dated bank flows (manual_asset_flows).
    manual_tag_rows = f._classified_manual_flow_rows(db, classification=classification)
    for row in manual_tag_rows:
        resolved = row["resolved"]
        if resolved is not None:
            signed_amt = -resolved["amount"] if resolved["direction"] == "out" else resolved["amount"]
            flow_day = (
                resolved["flow_date"]
                if isinstance(resolved["flow_date"], f.date)
                else f.date.fromisoformat(str(resolved["flow_date"]))
            )
            out.append({
                "source_table": "manual_asset_flows",
                "source_row_key": row["source_row_key"],
                "classification": row["classification"],
                "tagged_by": row["tagged_by"],
                **flows_r.fields(flows_r.dated(signed_amt, resolved["currency"], flow_day)),
                "flow_date": str(resolved["flow_date"]) if resolved["flow_date"] is not None else None,
                "asset_id": resolved["asset_id"],
                "asset_name": resolved["asset_name"],
                "transaction_type": f"manual_flow_{resolved['direction']}",
                "note": row["note"],
                "rule_id": row["rule_id"],
                "orphaned": False,
            })
        else:
            out.append({
                "source_table": "manual_asset_flows",
                "source_row_key": row["source_row_key"],
                "classification": row["classification"],
                "tagged_by": row["tagged_by"],
                "amount": None,
                "flow_date": str(row["flow_date"]) if row["flow_date"] is not None else None,
                "asset_id": None,
                "asset_name": None,
                "transaction_type": None,
                "note": row["note"],
                "rule_id": row["rule_id"],
                "orphaned": True,
            })

    out.sort(key=lambda r: r["flow_date"] or "", reverse=True)
    return out
