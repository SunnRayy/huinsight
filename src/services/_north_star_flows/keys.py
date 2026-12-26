"""Liquidity assets, valid classifications and the stable ``nk:`` key of a transactions row."""

from __future__ import annotations

from typing import Any, Optional

from src.services._north_star_flows import facade

_LIQUIDITY_ASSET_PATTERNS = ("SGOV",)
_VALID_CLASSIFICATIONS = ("external_contribution", "internal_transfer", "income_reinvested")
_AMOUNT_TOLERANCE_CNY = 1.0
_AMOUNT_TOLERANCE_PCT = 0.02


def _is_liquidity_asset(asset_id: Optional[str]) -> bool:
    f = facade()
    aid = (asset_id or "").upper()
    return any(p in aid for p in f._LIQUIDITY_ASSET_PATTERNS)


# ── V81 — stable natural key for cash_flow_tags.source_row_key ─────────────
# _replace_transactions (src/sync/phases/_ingest.py) deletes and reinserts
# transactions rows on every sync — ids regenerate — so a tag keyed on
# transactions.id orphans on every re-import. The natural key below is
# EXACTLY the identity _ingest.py's incremental delete-match uses
# (transaction_date, asset_id, transaction_type, amount_gross, source_system),
# so a tag keyed this way survives re-import by construction: the row that
# gets deleted-and-reinserted keeps the same 5-tuple identity, hence the same
# natural key. Single choke point — every read/write path in this module
# that touches cash_flow_tags.source_row_key for source_table='transactions'
# goes through compose_natural_key / parse_natural_key / is_natural_key /
# _resolve_transactions_row so the format only needs to be right in one place.
_NK_PREFIX = "nk:"


def is_natural_key(key: Any) -> bool:
    f = facade()
    return isinstance(key, str) and key.startswith(f._NK_PREFIX)


def compose_natural_key(
    source_system: Any, transaction_date: Any, asset_id: Any, transaction_type: Any, amount_gross: Any,
) -> str:
    """Build the stable `nk:` key for a transactions row.

    transaction_date may be a date object (typical, straight from a DuckDB
    fetch) or an ISO string (already parsed). amount_gross is formatted to
    2dp (transactions.amount_gross is DECIMAL(20,2)) with None treated as 0,
    matching the COALESCE(amount_gross, 0) semantics of the delete-match
    predicate in _ingest.py.
    """
    f = facade()
    date_str = transaction_date.isoformat() if hasattr(transaction_date, "isoformat") else str(transaction_date)
    amt = float(amount_gross) if amount_gross is not None else 0.0
    if amt == 0.0:
        amt = 0.0  # normalize -0.0 -> 0.0 so a sign-flipped zero never composes a different key
    return f"{f._NK_PREFIX}{source_system}|{date_str}|{asset_id}|{transaction_type}|{amt:.2f}"


def parse_natural_key(key: str) -> Optional[dict]:
    """Inverse of compose_natural_key. Returns None if `key` is not a
    well-formed nk: key (caller treats that the same as an unresolvable row)."""
    f = facade()
    if not f.is_natural_key(key):
        return None
    body = key[len(f._NK_PREFIX):]
    parts = body.split("|")
    if len(parts) != 5:
        return None
    source_system, date_str, asset_id, transaction_type, amount_str = parts
    try:
        amount_gross = float(amount_str)
    except ValueError:
        return None
    return {
        "source_system": source_system,
        "transaction_date": date_str,
        "asset_id": asset_id,
        "transaction_type": transaction_type,
        "amount_gross": amount_gross,
    }


def _resolve_transactions_row(db, source_row_key: str) -> Optional[dict]:
    """Resolve a cash_flow_tags.source_row_key (source_table='transactions')
    back to its live transactions row.

    Supports both the legacy numeric-id key (pre-V81 tags, or any tag not
    yet touched since) and the stable `nk:` key. Returns None when the row
    cannot be resolved — a permanently orphaned tag (its transaction was
    deleted/changed and no live row matches), or a malformed key. This is
    the single resolution choke point every read/write path uses; a row this
    function can't resolve is, by construction, an orphan.
    """
    f = facade()
    skey = str(source_row_key)
    if f.is_natural_key(skey):
        parsed = f.parse_natural_key(skey)
        if parsed is None:
            return None
        row = db.execute(
            """
            SELECT id, transaction_date, asset_id, transaction_type, amount_net,
                   amount_gross, currency, source_system
            FROM transactions
            WHERE source_system = ?
              AND transaction_date = CAST(? AS DATE)
              AND asset_id = ?
              AND transaction_type = ?
              AND ABS(COALESCE(amount_gross, 0) - ?) < 0.005
            LIMIT 1
            """,
            [parsed["source_system"], parsed["transaction_date"], parsed["asset_id"],
             parsed["transaction_type"], parsed["amount_gross"]],
        ).fetchone()
    else:
        try:
            tx_id = int(skey)
        except (TypeError, ValueError):
            return None
        row = db.execute(
            """
            SELECT id, transaction_date, asset_id, transaction_type, amount_net,
                   amount_gross, currency, source_system
            FROM transactions WHERE id = ?
            """,
            [tx_id],
        ).fetchone()

    if row is None:
        return None
    tx_id, tx_date, asset_id, tx_type, amount_net, amount_gross, currency, source_system = row
    return {
        "id": tx_id,
        "transaction_date": tx_date,
        "asset_id": asset_id,
        "transaction_type": tx_type,
        "amount_net": amount_net,
        "amount_gross": amount_gross,
        "currency": currency,
        "source_system": source_system,
    }


def _resolve_and_compose_key(db, source_row_key: str) -> tuple[str, dict]:
    """Resolve source_row_key (legacy id or nk:) to its live transactions row
    and the natural key that row composes to *right now* (always the
    up-to-date nk, even if the input was a legacy id or a stale nk from
    before a value correction). Raises LookupError if unresolvable."""
    f = facade()
    resolved = f._resolve_transactions_row(db, source_row_key)
    if resolved is None:
        raise LookupError(f"transactions row {source_row_key} not found")
    nk = f.compose_natural_key(
        resolved["source_system"], resolved["transaction_date"], resolved["asset_id"],
        resolved["transaction_type"], resolved["amount_gross"],
    )
    return nk, resolved


def _natural_key_ids(db, skey: str) -> list[int]:
    """Every live transactions.id matching an nk: key (same predicate as _resolve_transactions_row)."""
    f = facade()
    parsed = f.parse_natural_key(skey)
    if parsed is None:
        return []
    return [r[0] for r in db.execute(
        """
        SELECT id FROM transactions
        WHERE source_system = ? AND transaction_date = CAST(? AS DATE) AND asset_id = ?
          AND transaction_type = ? AND ABS(COALESCE(amount_gross, 0) - ?) < 0.005
        """,
        [parsed["source_system"], parsed["transaction_date"], parsed["asset_id"],
         parsed["transaction_type"], parsed["amount_gross"]],
    ).fetchall()]
