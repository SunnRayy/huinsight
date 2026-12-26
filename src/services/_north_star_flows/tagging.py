"""Manual tagging of flows: single, bulk and untag."""

from __future__ import annotations

from typing import Any, Optional

from src.services._north_star_flows import facade
from src.services.money.reporting import ReportingContext


def tag_flow_manual(
    db, source_table: str, source_row_key: str, classification: str, note: Optional[str] = None,
    *, ctx: Optional[ReportingContext] = None,
) -> dict:
    """Manual tag upsert (PUT /north-star/flows/tag). Always tagged_by='manual'.

    Resolves amount_cny/flow_date from the source row. Raises ValueError for
    an invalid classification/source_table, LookupError for an unresolvable
    source row (route maps these to 422/404).

    V81: the frontend contract is unchanged — it may pass either a raw
    transactions.id (first-time tag, from the unclassified list) or an
    already-`nk:` key (re-tagging a row surfaced by the classified list).
    Either way this resolves to the live transaction and stores under that
    transaction's *current* natural key, so the tag survives the next sync's
    delete+reinsert regardless of which form the caller sent.
    """
    f = facade()
    if classification not in f._VALID_CLASSIFICATIONS:
        raise ValueError(f"classification must be one of {f._VALID_CLASSIFICATIONS}, got {classification!r}")
    flows_r = f.FlowAmounts(db, ctx)  # the response amount in R; the stored amount stays CNY (G5.3)

    if source_table == "transactions":
        nk, resolved = f._resolve_and_compose_key(db, source_row_key)
        flow_date = resolved["transaction_date"]
        fx_rate = f.ensure_context(db, ctx).usd_cny_today()
        amount_cny = f._amount_to_cny(resolved["amount_net"], resolved["currency"], fx_rate)
        amount = flows_r.transaction(amount_cny, resolved["amount_net"], resolved["currency"])
        stored_key = nk
        # Defensive: if the caller's key differs from the current natural key
        # (legacy id being tagged for the first time, or a stale nk from
        # before a value correction), drop any row still sitting under the
        # old key so we don't leave a duplicate/orphaned twin behind.
        if stored_key != str(source_row_key):
            db.execute(
                "DELETE FROM cash_flow_tags WHERE source_table = ? AND source_row_key = ?",
                [source_table, str(source_row_key)],
            )
    elif source_table == "income_expense_monthly":
        row = db.execute(
            "SELECT transaction_date, payload FROM income_expense_monthly WHERE record_key = ?",
            [source_row_key],
        ).fetchone()
        if row is None:
            raise LookupError(f"income_expense_monthly row {source_row_key} not found")
        flow_date, payload = row
        amount_cny = f._income_expense_net(payload)
        amount = flows_r.ledger_net(payload, flow_date, amount_cny)
        stored_key = str(source_row_key)
    elif source_table == "fs_cash_delta":
        # WS-1: parse the key first so a malformed key fails fast with a
        # clear error rather than silently missing the candidate-map lookup.
        parsed = f._parse_fs_cash_key(str(source_row_key))
        if parsed is None:
            raise LookupError(f"fs_cash_delta key {source_row_key!r} is not a well-formed fscash: key")
        # B74/B76: covered months can still be tagged internal_transfer, whatever their net amount.
        candidates = f.fs_cash_flow_candidates(db, all_covered=(classification == "internal_transfer"))
        info = candidates.get(("fs_cash_delta", str(source_row_key)))
        if info is None:
            raise LookupError(
                f"fs_cash_delta row {source_row_key!r} not found "
                "(no material delta for this asset/month — may have dropped below threshold)"
            )
        flow_date = info["flow_date"]
        amount_cny = info["amount_cny"]
        amount = flows_r.fs_cash(info)
        stored_key = str(source_row_key)
    elif source_table == "manual_asset_flows":
        # B74: dated flows default to external contributions; only internal_transfer tagging is valid
        # (other tags would double-count or disagree with FlowFeed).
        if classification != "internal_transfer":
            raise ValueError(
                f"manual_asset_flows only supports classification='internal_transfer', got {classification!r}"
            )
        resolved = f._resolve_manual_flow_row(db, str(source_row_key))
        if resolved is None:
            raise LookupError(f"manual_asset_flows row {source_row_key!r} not found")
        if resolved["direction"] == "opening":
            raise ValueError("Opening balance rows in manual_asset_flows cannot be tagged.")
        flow_date = resolved["flow_date"]
        amount_cny = 0.0
        amount = 0.0
        stored_key = str(resolved["id"])
    else:
        raise ValueError(
            "source_table must be 'transactions', 'income_expense_monthly', 'fs_cash_delta', "
            f"or 'manual_asset_flows', got {source_table!r}"
        )

    # internal_transfer is always ¥0 contribution by definition (PRD F3.1 acceptance).
    stored_amount = 0.0 if classification == "internal_transfer" else amount_cny
    f._upsert_tag(db, source_table, stored_key, classification, "manual", stored_amount, flow_date, note)

    return {
        "source_table": source_table,
        "source_row_key": stored_key,
        "classification": classification,
        "tagged_by": "manual",
        **flows_r.fields(0.0 if classification == "internal_transfer" else amount),
        "flow_date": str(flow_date) if flow_date is not None else None,
        "note": note,
    }


def tag_flows_bulk(
    db, items: list[dict], classification: str, *, ctx: Optional[ReportingContext] = None,
) -> dict:
    """Bulk manual tag upsert. Each item is {source_table, source_row_key}.

    Validates classification against the enum first (422 on bad value).
    Resolves amount_cny / flow_date from the source row for each item (same
    logic as tag_flow_manual — V81 natural-key resolution + re-key-on-write).
    Skips items whose source row cannot be found and counts them in
    'not_found'. Returns {"tagged": n, "not_found": m}.
    """
    f = facade()
    if classification not in f._VALID_CLASSIFICATIONS:
        raise ValueError(f"classification must be one of {f._VALID_CLASSIFICATIONS}, got {classification!r}")
    if classification != "internal_transfer" and any(
        it.get("source_table") == "manual_asset_flows" for it in items
    ):
        raise ValueError(
            f"manual_asset_flows only supports classification='internal_transfer', got {classification!r}"
        )

    fx_rate = f.ensure_context(db, ctx).usd_cny_today()
    not_found = 0
    stored_amount_for_internal = classification == "internal_transfer"
    fs_cash_candidates: Optional[dict] = None  # lazy — only queried if an fs_cash_delta item shows up
    # Phase 1: resolve and validate EVERY item before any DB mutation so a rejected batch
    # (e.g. containing an opening flow) never leaves partial writes behind (B74).
    pending_writes: list[tuple[str, str, float, Any, Optional[str]]] = []

    for item in items:
        source_table = item.get("source_table", "")
        source_row_key = str(item.get("source_row_key", ""))
        stale_key: Optional[str] = None

        if source_table == "transactions":
            resolved = f._resolve_transactions_row(db, source_row_key)
            if resolved is None:
                not_found += 1
                continue
            flow_date = resolved["transaction_date"]
            amount_cny = 0.0 if stored_amount_for_internal else f._amount_to_cny(
                resolved["amount_net"], resolved["currency"], fx_rate,
            )
            stored_key = f.compose_natural_key(
                resolved["source_system"], resolved["transaction_date"], resolved["asset_id"],
                resolved["transaction_type"], resolved["amount_gross"],
            )
            if stored_key != source_row_key:
                stale_key = source_row_key
        elif source_table == "income_expense_monthly":
            row = db.execute(
                "SELECT transaction_date, payload FROM income_expense_monthly WHERE record_key = ?",
                [source_row_key],
            ).fetchone()
            if row is None:
                not_found += 1
                continue
            flow_date, payload = row
            amount_cny = 0.0 if stored_amount_for_internal else f._income_expense_net(payload)
            stored_key = source_row_key
        elif source_table == "fs_cash_delta":
            # WS-1 / B74: same lookup/skip contract as tag_flow_manual, batched.
            if fs_cash_candidates is None:
                fs_cash_candidates = f.fs_cash_flow_candidates(db, all_covered=stored_amount_for_internal)
            info = fs_cash_candidates.get(("fs_cash_delta", source_row_key))
            if info is None:
                not_found += 1
                continue
            flow_date = info["flow_date"]
            amount_cny = 0.0 if stored_amount_for_internal else info["amount_cny"]
            stored_key = source_row_key
        elif source_table == "manual_asset_flows":
            resolved = f._resolve_manual_flow_row(db, source_row_key)
            if resolved is None:
                not_found += 1
                continue
            if resolved["direction"] == "opening":
                raise ValueError("Opening balance rows in manual_asset_flows cannot be tagged.")
            flow_date = resolved["flow_date"]
            amount_cny = 0.0
            stored_key = str(resolved["id"])
        else:
            not_found += 1
            continue

        pending_writes.append((source_table, stored_key, amount_cny, flow_date, stale_key))

    # Phase 2: persist all validated writes.
    for source_table, stored_key, amount_cny, flow_date, stale_key in pending_writes:
        if stale_key is not None:
            db.execute(
                "DELETE FROM cash_flow_tags WHERE source_table = ? AND source_row_key = ?",
                [source_table, stale_key],
            )
        f._upsert_tag(db, source_table, stored_key, classification, "manual", amount_cny, flow_date, None)

    return {"tagged": len(pending_writes), "not_found": not_found}


def untag_flows(db, items: list[dict]) -> dict:
    """Delete cash_flow_tags rows for the given (source_table, source_row_key) pairs.

    Scoped delete on the overlay table only — never touches transactions or
    income_expense_monthly (same precedent as revert_flow_classification).
    Uses a before/after count because DuckDB's connector abstraction does not
    expose a reliable rowcount after DELETE. Returns {"deleted": n}.

    V81 backward compat: matches on whatever key is actually stored, which
    may not be the key the caller passed. list_classified_flows/
    list_unclassified_flows already echo back the row's true stored key
    (nk: for a resolved tag, the legacy id for an unresolved orphan or an
    untagged candidate) so the common path is an exact match. But a caller
    that still has an old transactions.id in hand (e.g. re-using an id from
    before the row was tagged and re-keyed to nk: in the same session) needs
    that id resolved to the row's current natural key too — so both the
    literal input key and its resolved natural key (when resolvable) are
    tried for source_table='transactions'.
    """
    f = facade()
    if not items:
        return {"deleted": 0}

    before = db.execute("SELECT COUNT(*) FROM cash_flow_tags").fetchone()[0]
    for item in items:
        source_table = item.get("source_table", "")
        source_row_key = str(item.get("source_row_key", ""))
        keys_to_try = {source_row_key}
        if source_table == "transactions":
            resolved = f._resolve_transactions_row(db, source_row_key)
            if resolved is not None:
                keys_to_try.add(f.compose_natural_key(
                    resolved["source_system"], resolved["transaction_date"], resolved["asset_id"],
                    resolved["transaction_type"], resolved["amount_gross"],
                ))
        for key in keys_to_try:
            db.execute(
                "DELETE FROM cash_flow_tags WHERE source_table = ? AND source_row_key = ?",
                [source_table, key],
            )
    after = db.execute("SELECT COUNT(*) FROM cash_flow_tags").fetchone()[0]
    return {"deleted": before - after}
