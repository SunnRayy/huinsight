"""Candidate universe and the ``cash_flow_tags`` key sets and upsert."""

from __future__ import annotations

from typing import Any, Optional

from src.services._north_star_flows import facade


def _candidate_universe(db, fx_rate: float) -> dict[tuple[str, str], dict]:
    """Every candidate flow row keyed by (source_table, source_row_key).

    Scope: transactions, plus FS-cash monthly deltas (WS-1). income_expense_monthly
    rows are Excel monthly summaries, not actual transactions, and are excluded
    from the classifier.
    """
    f = facade()
    candidates: dict[tuple[str, str], dict] = {}

    tx_rows = db.execute(
        """
        SELECT id, transaction_date, asset_id, transaction_type, amount_net, currency
        FROM transactions
        WHERE is_provisional = FALSE
          AND LOWER(transaction_type) IN ('transfer_in', 'transfer_out', 'buy', 'sell', 'vest')
        """
    ).fetchall()
    for tx_id, tx_date, asset_id, tx_type, amount_net, currency in tx_rows:
        tx_type_l = (tx_type or "").lower()
        if tx_type_l in ("transfer_in", "transfer_out", "vest") or f._is_liquidity_asset(asset_id):
            candidates[("transactions", str(tx_id))] = {
                "amount_cny": f._amount_to_cny(amount_net, currency, fx_rate),
                "flow_date": tx_date,
                "transaction_type": tx_type_l,
                "asset_id": asset_id,
                "amount_net": amount_net, "currency": currency,  # the row in R (G5.3)
            }

    candidates.update(f.fs_cash_flow_candidates(db))
    return candidates


def _existing_tag_keys(db) -> set[tuple[str, str]]:
    """Existing cash_flow_tags rows, normalized to transactions.id space so
    they can be compared directly against _candidate_universe's keys
    (which are always built from live transactions.id).

    A tag's source_row_key may be a legacy numeric id or a V81 `nk:` stable
    key — either way it's resolved via _resolve_transactions_row. A tag that
    can't be resolved to a live transaction (a genuine orphan) contributes no
    key here, which is correct: it can never match a live candidate.

    WS-1: source_table='fs_cash_delta' rows fall into the `else` branch below
    and are added as a literal (source_table, source_row_key) pair — no
    normalization needed, because fscash: keys are already stable natural
    keys derived from (asset_id, month), same as income_expense_monthly's
    record_key. This is what makes list_unclassified_flows /
    flow_contamination_status pick up untagged FS-cash deltas automatically
    once fs_cash_flow_candidates() feeds _candidate_universe.
    """
    f = facade()
    rows = db.execute("SELECT source_table, source_row_key FROM cash_flow_tags").fetchall()
    keys: set[tuple[str, str]] = set()
    for source_table, source_row_key in rows:
        skey = str(source_row_key)
        if source_table == "transactions":
            if f.is_natural_key(skey):
                # Identical rows share one nk: key (2026-12-05: two equal conversions of one fund on
                # one day); the tag covers every one of them, not just the first LIMIT 1 finds.
                keys.update(("transactions", str(i)) for i in f._natural_key_ids(db, skey))
                continue
            resolved = f._resolve_transactions_row(db, skey)
            if resolved is not None:
                keys.add(("transactions", str(resolved["id"])))
            continue
        keys.add((source_table, skey))
    return keys


def _manual_key_set(db) -> set[tuple[str, str]]:
    """Manually-tagged keys, normalized to the same nk: space the classifier
    uses so 'already manually tagged, never overwrite' skip logic still
    works after V81 (a manual tag might be a pre-V81 legacy id or a stable
    nk: key). A legacy-id manual tag that can no longer resolve to a live
    transaction is kept under its original (non-matching) key — it simply
    won't collide with anything the classifier computes for a live row,
    which is correct: that transaction, in its original form, is gone.
    """
    f = facade()
    rows = db.execute(
        "SELECT source_table, source_row_key FROM cash_flow_tags WHERE tagged_by = 'manual'"
    ).fetchall()
    keys: set[tuple[str, str]] = set()
    for source_table, source_row_key in rows:
        skey = str(source_row_key)
        if source_table == "transactions" and not f.is_natural_key(skey):
            resolved = f._resolve_transactions_row(db, skey)
            if resolved is not None:
                skey = f.compose_natural_key(
                    resolved["source_system"], resolved["transaction_date"], resolved["asset_id"],
                    resolved["transaction_type"], resolved["amount_gross"],
                )
        keys.add((source_table, skey))
    return keys


def _upsert_tag(
    db, source_table: str, source_row_key: str, classification: str, tagged_by: str,
    amount_cny: Optional[float], flow_date: Any, note: Optional[str],
    rule_id: Optional[str] = None,
) -> None:
    db.execute(
        """
        INSERT INTO cash_flow_tags
            (source_table, source_row_key, classification, tagged_by, amount_cny, flow_date, note, rule_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (source_table, source_row_key) DO UPDATE SET
            classification = excluded.classification,
            tagged_by = excluded.tagged_by,
            amount_cny = excluded.amount_cny,
            flow_date = excluded.flow_date,
            note = excluded.note,
            rule_id = excluded.rule_id
        """,
        [source_table, str(source_row_key), classification, tagged_by, amount_cny, flow_date, note, rule_id],
    )
