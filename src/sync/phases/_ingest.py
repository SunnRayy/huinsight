from __future__ import annotations

import json
import logging
import math
import re
from datetime import date, datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

import pandas as pd

from src.database.connector import DatabaseConnector
from src.sync.phases._common import (
    HOLDINGS_INSERT_COLUMNS,
    TRANSACTIONS_INSERT_COLUMNS,
    _to_date, _to_decimal, _to_text, _db_param, _default_account, _default_currency, _infer_asset_type, _coerce_json_value,
)

if TYPE_CHECKING:
    from src.services.money.fx import RunRates

logger = logging.getLogger(__name__)

# Sources whose sheet is the COMPLETE maintained transaction log → it is safe to
# delete ALL existing rows for the source and re-insert (self-cleaning on corrections).
# Date-range sources (Schwab_CSV, Broker_IBKR) must NOT be added here — they are
# incremental downloads that do not carry full history, so full-replace would lose data.
_FULL_REPLACE_SOURCES = frozenset({"RSU_Excel"})


def _normalize_holdings_df(
    holdings_df: pd.DataFrame,
    source_system: str,
) -> pd.DataFrame:
    if not isinstance(holdings_df, pd.DataFrame) or holdings_df.empty:
        return pd.DataFrame(columns=HOLDINGS_INSERT_COLUMNS)

    df = holdings_df.copy()

    if source_system == "Schwab_CSV":
        if "asset_id" in df.columns:
            df["asset_id"] = (
                df["asset_id"].astype(str).str.replace("US_ETF_", "US_STK_", regex=False)
            )
        if "cost_basis" in df.columns and "cost_price_unit" not in df.columns:
            df = df.rename(columns={"cost_basis": "cost_price_unit"})
    if source_system == "Gold_Excel" and "cost_price" in df.columns:
        df = df.rename(columns={"cost_price": "cost_price_unit"})
    if source_system == "Insurance_Excel":
        if "asset_name" not in df.columns and "product_name" in df.columns:
            df["asset_name"] = df["product_name"]
        if "asset_type" not in df.columns and "product_type" in df.columns:
            df["asset_type"] = df["product_type"]
        if "quantity" not in df.columns:
            df["quantity"] = 0.0
        if "unit" not in df.columns:
            df["unit"] = "policy"

    for col in ("gain_dollar", "gain_percent"):
        if col in df.columns:
            df = df.drop(columns=[col])

    if "asset_name" not in df.columns:
        df["asset_name"] = df.get("asset_id")
    if "asset_type" not in df.columns:
        df["asset_type"] = None
    if "quantity" not in df.columns:
        df["quantity"] = None
    if "unit" not in df.columns:
        df["unit"] = None
    if "cost_price_unit" not in df.columns:
        df["cost_price_unit"] = None
    if "market_price_unit" not in df.columns:
        df["market_price_unit"] = None
    if "market_value" not in df.columns:
        df["market_value"] = None
    if "snapshot_date" not in df.columns:
        logger.warning(
            "snapshot_date missing from %s holdings DataFrame — "
            "falling back to date.today(). "
            "After Phase 1-3 this should not happen for main sources.",
            source_system,
        )
        df["snapshot_date"] = date.today()

    df["source_system"] = source_system
    df["currency"] = _default_currency(source_system)
    if "account" not in df.columns:
        df["account"] = _default_account(source_system)

    rows = []
    for _, row in df.iterrows():
        asset_id = _to_text(row.get("asset_id"))
        if not asset_id:
            continue
        _raw_snap = row.get("snapshot_date")
        snapshot_date = _to_date(_raw_snap)
        if snapshot_date is None:
            logger.warning(
                "Per-row snapshot_date fallback: source=%s asset_id=%s raw_value=%r — using date.today()",
                source_system, row.get("asset_id"), _raw_snap,
            )
            snapshot_date = date.today()
        asset_name = _to_text(row.get("asset_name")) or asset_id
        asset_type = _to_text(row.get("asset_type")) or _infer_asset_type(asset_id, source_system)
        account = _to_text(row.get("account")) or _default_account(source_system)
        currency = _to_text(row.get("currency")) or _default_currency(source_system)
        unit = _to_text(row.get("unit"))
        if unit is None:
            if source_system == "Insurance_Excel":
                unit = "policy"
            elif source_system in {"Schwab_CSV", "CN_Fund_Excel", "RSU_Excel"}:
                unit = "share"

        market_value = _to_decimal(row.get("market_value"), 2)
        native = _to_decimal(row.get("market_value_native"), 2)
        if native is None and currency.upper() == "CNY":
            native = market_value  # a CNY row's native amount is its value (A3 row 4)

        rows.append(
            {
                "snapshot_date": snapshot_date,
                "asset_id": asset_id,
                "asset_name": asset_name,
                "asset_type": asset_type,
                "quantity": _to_decimal(row.get("quantity"), 8),
                "unit": unit,
                "cost_price_unit": _to_decimal(row.get("cost_price_unit"), 8),
                "market_price_unit": _to_decimal(row.get("market_price_unit"), 8),
                "market_value": market_value,
                "currency": currency,
                "account": account,
                "source_system": source_system,
                "market_value_native": native,
                "price_updated_at": _to_date(row.get("price_updated_at")),
            }
        )

    # A reader that dates its own price (RSU, BACKLOG P9) keeps that date; other frames are unchanged.
    columns = HOLDINGS_INSERT_COLUMNS + (["price_updated_at"] if "price_updated_at" in df.columns else [])
    return pd.DataFrame(rows, columns=columns)


def _aggregate_gold_holdings(holdings_df: pd.DataFrame) -> tuple[pd.DataFrame, Dict[str, Any]]:
    if holdings_df.empty or "asset_id" not in holdings_df.columns:
        return holdings_df, {}

    df = holdings_df.copy()
    mask = df["asset_id"].astype(str).str.startswith("GOLD_PAPER_")
    if not mask.any():
        return df, {}

    paper_df = df[mask].copy()
    other_df = df[~mask].copy()

    total_quantity = 0.0
    total_market_value = 0.0
    cost_numerator = 0.0
    cost_has_data = False
    breakdown: Dict[str, Any] = {}

    for _, row in paper_df.iterrows():
        quantity = _to_decimal(row.get("quantity"), 8) or 0.0
        market_value = _to_decimal(row.get("market_value"), 2) or 0.0
        cost_price = _to_decimal(row.get("cost_price_unit"), 8)
        account = _to_text(row.get("account")) or "Unknown"
        asset_id = _to_text(row.get("asset_id")) or "GOLD_PAPER_UNKNOWN"

        breakdown[account] = {
            "asset_id": asset_id,
            "quantity": quantity,
            "market_value": market_value,
        }
        total_quantity += quantity
        total_market_value += market_value
        if cost_price is not None:
            cost_numerator += quantity * cost_price
            cost_has_data = True

    combined_cost = round(cost_numerator / total_quantity, 8) if cost_has_data and total_quantity else None
    combined_market_price = round(total_market_value / total_quantity, 8) if total_quantity else None
    accounts = sorted(breakdown.keys())
    unit = _to_text(paper_df.iloc[0].get("unit")) if len(paper_df) else None
    snapshot_date = _to_date(paper_df.iloc[0].get("snapshot_date")) if len(paper_df) else None

    combined_row = {
        "snapshot_date": snapshot_date or date.today(),
        "asset_id": "ALTS_Paper_Gold",
        "asset_name": "Paper Gold",
        "asset_type": "Alternative",
        "quantity": round(total_quantity, 8),
        "unit": unit,
        "cost_price_unit": combined_cost,
        "market_price_unit": combined_market_price,
        "market_value": round(total_market_value, 2),
        "currency": "CNY",
        "account": "+".join(accounts) if accounts else "Gold",
        "source_system": "Gold_Excel",
    }

    combined_df = pd.concat(
        [other_df, pd.DataFrame([combined_row])],
        ignore_index=True,
        sort=False,
    )
    return combined_df, breakdown


def _normalize_transactions_df(
    tx_df: pd.DataFrame,
    source_system: str,
) -> pd.DataFrame:
    if not isinstance(tx_df, pd.DataFrame) or tx_df.empty:
        return pd.DataFrame(columns=TRANSACTIONS_INSERT_COLUMNS)

    df = tx_df.copy()
    rename_map: Dict[str, str] = {}
    if source_system == "Schwab_CSV":
        if "asset_id" in df.columns:
            df["asset_id"] = (
                df["asset_id"].astype(str).str.replace("US_ETF_", "US_STK_", regex=False)
            )
        rename_map = {
            "price": "price_unit",
            "amount": "amount_gross",
            "fees": "commission_fee",
            "description": "memo",
        }
    elif source_system == "CN_Fund_Excel":
        rename_map = {
            "price": "price_unit",
            "amount": "amount_gross",
            "fees": "commission_fee",
        }
    elif source_system == "Gold_Excel":
        # Rename GOLD_PAPER_* → ALTS_Paper_Gold BEFORE _replace_transactions so the
        # DELETE can find existing rows (post-sync cleanup already renamed them on prior
        # syncs). Without this, DELETE finds 0 rows and each sync accumulates duplicates.
        if "asset_id" in df.columns:
            df["asset_id"] = df["asset_id"].astype(str).str.replace(
                r"^GOLD_PAPER_.*$", "ALTS_Paper_Gold", regex=True
            )
        rename_map = {
            "price": "price_unit",
            "amount": "amount_gross",
            "fees": "commission_fee",
        }
    elif source_system == "Insurance_Excel":
        rename_map = {
            "payment_date": "transaction_date",
            "amount": "amount_gross",
        }
    elif source_system == "RSU_Excel":
        rename_map = {
            "price_usd": "price_unit",
            "amount_usd": "amount_gross",
            "fees_usd": "commission_fee",
        }
    df = df.rename(columns=rename_map)

    if "asset_name" not in df.columns:
        if source_system == "Insurance_Excel" and "policy_name" in df.columns:
            df["asset_name"] = df["policy_name"]
        else:
            df["asset_name"] = df.get("asset_id")
    if "transaction_date" not in df.columns:
        df["transaction_date"] = None
    if "transaction_type" not in df.columns:
        df["transaction_type"] = "other"
    if "quantity" not in df.columns:
        df["quantity"] = 0.0
    if "price_unit" not in df.columns:
        df["price_unit"] = None
    if "amount_gross" not in df.columns:
        df["amount_gross"] = None
    if "commission_fee" not in df.columns:
        df["commission_fee"] = 0.0
    if "memo" not in df.columns:
        df["memo"] = None
    if "account" not in df.columns:
        df["account"] = _default_account(source_system)

    df["source_system"] = source_system
    df["currency"] = _default_currency(source_system)

    rows = []
    for _, row in df.iterrows():
        asset_id = _to_text(row.get("asset_id"))
        if not asset_id:
            continue
        transaction_date = _to_date(row.get("transaction_date"))
        if transaction_date is None:
            continue
        transaction_type = _to_text(row.get("transaction_type")) or "other"
        commission_fee = _to_decimal(row.get("commission_fee"), 4) or 0.0
        amount_gross = _to_decimal(row.get("amount_gross"), 2)
        amount_for_net = amount_gross or 0.0
        amount_net = round(amount_for_net - commission_fee, 2)
        if transaction_type.lower() in ("sell", "sell_to_cover") and amount_for_net < 0:
            # A fee always reduces sale proceeds. RSU records sells as negative gross,
            # where gross − fee would add the fee to the proceeds (2026-10-19 audit).
            amount_net = round(amount_for_net + commission_fee, 2)
        currency = _to_text(row.get("currency")) or _default_currency(source_system)
        account = _to_text(row.get("account")) or _default_account(source_system)
        asset_name = _to_text(row.get("asset_name")) or asset_id

        rows.append(
            {
                "transaction_date": transaction_date,
                "asset_id": asset_id,
                "asset_name": asset_name,
                "transaction_type": transaction_type,
                "quantity": _to_decimal(row.get("quantity"), 8),
                "price_unit": _to_decimal(row.get("price_unit"), 8),
                "amount_gross": amount_gross,
                "amount_net": amount_net,
                **{key: _to_text(row.get(key)) for key in (
                    "raw_business_type", "confirmation_status", "counterparty", "source_event_key")},
                "bank_receipt": _to_decimal(row.get("bank_receipt"), 2),
                "tax_withheld_shares": _to_decimal(row.get("tax_withheld_shares"), 8),
                "commission_fee": commission_fee,
                "currency": currency,
                "account": account,
                "memo": _to_text(row.get("memo")),
                "source_system": source_system,
            }
        )

    out_df = pd.DataFrame(rows, columns=TRANSACTIONS_INSERT_COLUMNS)
    if out_df.empty:
        return out_df

    if source_system == "RSU_Excel":
        dedup_cols = [
            "transaction_date",
            "asset_id",
            "transaction_type",
            "quantity",
            "memo",
            "source_system",
        ]
    elif source_system == "Gold_Excel":
        # Separate orders can have the same date, bank, and cash amount while
        # buying different quantities at different prices.
        dedup_cols = [
            "transaction_date",
            "asset_id",
            "transaction_type",
            "amount_gross",
            "account",
            "quantity",
            "price_unit",
            "source_system",
        ]
    elif source_system == "CN_Fund_Excel":
        # A workbook without order IDs must retain every observed economic
        # difference; identical rows still need source-side identity review.
        dedup_cols = [
            "transaction_date", "asset_id", "transaction_type", "quantity",
            "price_unit", "amount_gross", "commission_fee", "account",
            "memo", "source_system", "confirmation_status", "counterparty",
        ]
    elif source_system == "Schwab_CSV":
        # Schwab transfer descriptions in memo distinguish equal-amount events.
        dedup_cols = [
            "transaction_date",
            "asset_id",
            "transaction_type",
            "amount_gross",
            "memo",
            "source_system",
        ]
    else:
        dedup_cols = [
            "transaction_date",
            "asset_id",
            "transaction_type",
            "amount_gross",
            "source_system",
        ]
    dedup_cols += ["source_event_key", "raw_business_type"]
    return out_df.drop_duplicates(subset=dedup_cols, keep="last")


# see docs/architecture/data-sources.md Change Log (V2026.11.20: run rate, native values)
def _converted_values(connector: DatabaseConnector, holdings_df: pd.DataFrame,
                      rates: Optional["RunRates"]) -> list:
    """Per row ``(market_value, market_value_native, fx_rate, fx_date)`` (native-values.md A3 row 5).

    CNY rows: native = value (a row given only ``market_value`` keeps it as native), rate 1.
    USD/HKD rows with a native amount: converted with the run rates (resolved once here when
    the caller passed none). A foreign row with ``market_value`` but no native (an old caller)
    keeps its ``market_value`` with native/rate/date unknown, and is logged.
    """
    from src.services.money import fx, run_rates

    out, old_callers = [], {}
    for _, row in holdings_df.iterrows():
        currency = (_to_text(row.get("currency")) or "CNY").upper()
        native = _to_decimal(row.get("market_value_native"), 2)
        value = _to_decimal(row.get("market_value"), 2)
        if currency == "CNY":
            native = value if native is None else native
            out.append((native, native, 1.0, None))
        elif native is None:
            if value is not None:
                key = _to_text(row.get("source_system")) or "?"
                old_callers[key] = old_callers.get(key, 0) + 1
            out.append((value, None, None, None))
        else:
            rates = run_rates.ensure_run_rates(connector, rates)
            converted, rate, rate_date = fx.convert_row(native, currency, rates)
            out.append((converted, native, rate, rate_date))
    for source, count in sorted(old_callers.items()):
        logger.warning(
            "_upsert_holdings: %d %s foreign row(s) arrived with market_value but no native "
            "amount; stored as given with native/rate/date unknown", count, source)
    return out


def _upsert_holdings(connector: DatabaseConnector, holdings_df: pd.DataFrame,
                     *, rates: Optional["RunRates"] = None) -> int:
    """Insert or update reader rows; ``rates`` = the sync's run rates (None outside a sync)."""
    if holdings_df.empty:
        return 0

    values = _converted_values(connector, holdings_df, rates)
    rows = [
        (
            _db_param(row["snapshot_date"]),
            _db_param(row["asset_id"]),
            _db_param(row["asset_name"]),
            _db_param(row["asset_type"]),
            _db_param(row["quantity"]),
            _db_param(row["unit"]),
            _db_param(row["cost_price_unit"]),
            _db_param(row["market_price_unit"]),
            _db_param(value),
            _db_param(row["currency"]),
            _db_param(row["account"]),
            _db_param(row["source_system"]),
            "file",  # price_source: file-based reader is always 'file' at insert time
            _db_param(native),
            rate,
            rate_date,
            _db_param(row.get("price_updated_at")),
        )
        for (_, row), (value, native, rate, rate_date) in zip(holdings_df.iterrows(), values)
    ]
    connector.executemany(
        """
        INSERT INTO holdings (
            snapshot_date, asset_id, asset_name, asset_type,
            quantity, unit, cost_price_unit, market_price_unit,
            market_value, currency, account, source_system, price_source,
            market_value_native, fx_rate, fx_date, price_updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (snapshot_date, asset_id, source_system) DO UPDATE SET
            asset_name = EXCLUDED.asset_name,
            asset_type = EXCLUDED.asset_type,
            quantity = EXCLUDED.quantity,
            unit = EXCLUDED.unit,
            cost_price_unit = CASE
                WHEN EXCLUDED.source_system = 'Financial_Summary_Excel'
                    AND EXCLUDED.cost_price_unit IS NULL
                    AND EXCLUDED.quantity > 0
                    AND EXCLUDED.quantity = holdings.quantity
                THEN holdings.cost_price_unit
                ELSE EXCLUDED.cost_price_unit
            END,
            market_price_unit = EXCLUDED.market_price_unit,
            market_value = EXCLUDED.market_value,
            market_value_native = EXCLUDED.market_value_native,
            fx_rate = EXCLUDED.fx_rate,
            fx_date = EXCLUDED.fx_date,
            currency = EXCLUDED.currency,
            account = EXCLUDED.account,
            price_source = 'file',
            -- The reader's own price date (RSU) replaces a P3 date; NULL keeps today's behaviour.
            price_updated_at = COALESCE(EXCLUDED.price_updated_at, holdings.price_updated_at),
            -- Shadow state is re-derived every sync by P4 shadow phases and P5 authority phase.
            -- Re-ingesting a current-snapshot reader row must return it to active; otherwise a
            -- row shadowed by a prior same-day consolidation run stays shadowed, the asset
            -- disappears on the next sync, and the idempotency invariant breaks.
            -- Invariant: ingest produces active current-snapshot rows; all shadowing is derived downstream.
            is_shadow = FALSE
        """,
        rows,
    )
    return len(rows)


def _norm_tx_signature(
    asset_id: Any,
    tx_date: Any,
    tx_type: Any,
    quantity: Any,
    price_unit: Any,
    amount_gross: Any,
    amount_net: Any,
    currency: Any,
    account: Any,
    memo: Any,
) -> Tuple[Any, ...]:
    """Normalize the identifying fields of a transaction for link preservation."""
    def _num(v: Any) -> Optional[float]:
        if v is None:
            return None
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        if math.isnan(f) or math.isinf(f):
            return None
        r = round(f, 6)
        return 0.0 if r == 0.0 else r

    def _txt(v: Any) -> Optional[str]:
        if v is None:
            return None
        s = str(v).strip()
        return s or None

    if isinstance(tx_date, datetime):
        d_str = tx_date.date().isoformat()
    elif isinstance(tx_date, date):
        d_str = tx_date.isoformat()
    else:
        d_str = str(tx_date)[:10] if tx_date is not None else ""

    cur = _txt(currency)
    return (
        _txt(asset_id) or "",
        d_str,
        (_txt(tx_type) or "").lower(),
        _num(quantity),
        _num(price_unit),
        _num(amount_gross),
        _num(amount_net),
        cur.upper() if cur else None,
        _txt(account),
        _txt(memo),
    )


def _replace_transactions(connector: DatabaseConnector, tx_df: pd.DataFrame) -> int:
    if tx_df.empty:
        return 0

    trade_log_cols = {
        str(col[1]).lower()
        for col in connector.execute("PRAGMA table_info('trade_logs')").fetchall()
    }
    has_verification_status = "verification_status" in trade_log_cols
    has_verdict = "verdict" in trade_log_cols

    # Snapshot of trade_logs rows whose linked transaction is about to be deleted,
    # keyed by trade_id: (prev_status, has_verdict_val, source_system, tx_signature).
    saved_links: Dict[int, Tuple[Optional[str], bool, str, Tuple[Any, ...]]] = {}

    def _find_matched_transaction_ids(query: str, rows: list[tuple]) -> set[int]:
        matched_ids: set[int] = set()
        for params in rows:
            results = connector.execute(query, params).fetchall()
            matched_ids.update(int(row[0]) for row in results if row and row[0] is not None)
        return matched_ids

    def _snapshot_trade_log_links(tx_ids: set[int]) -> None:
        if not tx_ids:
            return
        placeholders = ", ".join("?" for _ in tx_ids)
        params = [int(tx_id) for tx_id in sorted(tx_ids)]
        status_expr = "tl.verification_status" if has_verification_status else "NULL"
        verdict_expr = "tl.verdict" if has_verdict else "NULL"
        linked_rows = connector.execute(
            f"""
            SELECT tl.id, {status_expr}, {verdict_expr},
                   tx.source_system, tx.asset_id, tx.transaction_date, tx.transaction_type,
                   tx.quantity, tx.price_unit, tx.amount_gross, tx.amount_net,
                   tx.currency, tx.account, tx.memo
            FROM trade_logs tl
            JOIN transactions tx ON tx.id = tl.linked_transaction_id
            WHERE tl.linked_transaction_id IN ({placeholders})
            """,
            params,
        ).fetchall()
        for row in linked_rows:
            trade_id = int(row[0])
            if trade_id in saved_links:
                continue
            prev_status = str(row[1]).strip() if row[1] is not None else None
            row_has_verdict = row[2] is not None and str(row[2]).strip() != ""
            src_sys = str(row[3] or "")
            sig = _norm_tx_signature(*row[4:14])
            saved_links[trade_id] = (prev_status, row_has_verdict, src_sys, sig)

    def _reset_trade_log_links(tx_ids: set[int]) -> None:
        if not tx_ids:
            return
        _snapshot_trade_log_links(tx_ids)
        placeholders = ", ".join("?" for _ in tx_ids)
        params = [int(tx_id) for tx_id in sorted(tx_ids)]
        if has_verification_status:
            connector.execute(
                f"""
                UPDATE trade_logs
                SET linked_transaction_id = NULL,
                    verification_status = 'pending'
                WHERE linked_transaction_id IN ({placeholders})
                """,
                params,
            )
        else:
            connector.execute(
                f"""
                UPDATE trade_logs
                SET linked_transaction_id = NULL
                WHERE linked_transaction_id IN ({placeholders})
                """,
                params,
            )

    full_replace_rows = tx_df[tx_df["source_system"].isin(_FULL_REPLACE_SOURCES)]
    other_rows = tx_df[~tx_df["source_system"].isin(_FULL_REPLACE_SOURCES)]

    # The CN sheet has no order ID. A changed amount, type, or memo may be a
    # distinct order, so ordinary import must not infer that it corrects a row.
    # Historical corrections require a separate reviewed source reconciliation.
    # The only inferred match is a key-less legacy row identical in every recorded
    # field. Orders identical in all of those (same day, fund, amount and shares)
    # also share a source key and need an order reference in memo to stay apart.
    cn_rows = other_rows[other_rows["source_system"] == "CN_Fund_Excel"]
    other_rows = other_rows[other_rows["source_system"] != "CN_Fund_Excel"]
    # Keys and their provenance columns exist only when the pre-read hook has
    # extended the 基金交易记录 sheet. A batch without them cannot be matched to
    # a keyed ledger (missing provenance proves nothing), so keep the ledger as it
    # is and import on the next run that has them.
    if (not cn_rows.empty
            and ("source_event_key" not in cn_rows or cn_rows["source_event_key"].isna().all())
            and connector.execute(
                "SELECT 1 FROM transactions WHERE source_system = 'CN_Fund_Excel' "
                "AND source_event_key IS NOT NULL LIMIT 1").fetchone()):
        logger.error(
            "CN Fund transactions NOT imported: %d rows arrived without source keys "
            "(the pre-read hook did not extend the sheet); ledger left unchanged", len(cn_rows))
        cn_rows = cn_rows.iloc[0:0]
    new_cn_rows = []
    cn_identities = []          # the workbook as read, for the corrections list (D1)
    for _, row in cn_rows.iterrows():
        identity = (
            _db_param(row["transaction_date"]),
            _db_param(row["asset_id"]),
            _db_param(row["transaction_type"]),
            _db_param(row["quantity"]),
            _db_param(row["price_unit"]),
            _db_param(row["amount_gross"]),
            _db_param(row["amount_net"]),
            _db_param(row["commission_fee"]),
            _db_param(row["currency"]),
            _db_param(row["account"]),
            _db_param(row["memo"]),
            _db_param(row.get("source_event_key")),
            _db_param(row.get("raw_business_type")),
            _db_param(row.get("confirmation_status")),
            _db_param(row.get("counterparty")),
        )
        cn_identities.append(identity)
        existing = connector.execute(
            """SELECT id FROM transactions
               WHERE source_system = 'CN_Fund_Excel'
                 AND transaction_date IS NOT DISTINCT FROM ?
                 AND asset_id IS NOT DISTINCT FROM ?
                 AND transaction_type IS NOT DISTINCT FROM ?
                 AND quantity IS NOT DISTINCT FROM ?
                 AND price_unit IS NOT DISTINCT FROM ?
                 AND amount_gross IS NOT DISTINCT FROM ?
                 AND amount_net IS NOT DISTINCT FROM ?
                 AND commission_fee IS NOT DISTINCT FROM ?
                 AND currency IS NOT DISTINCT FROM ?
                 AND account IS NOT DISTINCT FROM ?
                 AND memo IS NOT DISTINCT FROM ?
                 AND source_event_key IS NOT DISTINCT FROM ?
                 AND raw_business_type IS NOT DISTINCT FROM ?
                 AND confirmation_status IS NOT DISTINCT FROM ?
                 AND counterparty IS NOT DISTINCT FROM ?""",
            identity,
        ).fetchone()
        if existing is not None:
            continue
        # A row imported before the reader emitted event keys is the same order
        # when every other field matches. Give it the key instead of inserting a
        # second copy (2026-10-19: the first keyed import duplicated the whole
        # ledger and doubled CN realized P&L). One legacy row per incoming row,
        # so equal-amount independent orders still pair one-to-one.
        if identity[11] is not None:
            legacy = connector.execute(
                """SELECT id FROM transactions
                   WHERE source_system = 'CN_Fund_Excel'
                     AND source_event_key IS NULL
                     AND transaction_date IS NOT DISTINCT FROM ?
                     AND asset_id IS NOT DISTINCT FROM ?
                     AND transaction_type IS NOT DISTINCT FROM ?
                     AND quantity IS NOT DISTINCT FROM ?
                     AND price_unit IS NOT DISTINCT FROM ?
                     AND amount_gross IS NOT DISTINCT FROM ?
                     AND amount_net IS NOT DISTINCT FROM ?
                     AND commission_fee IS NOT DISTINCT FROM ?
                     AND currency IS NOT DISTINCT FROM ?
                     AND account IS NOT DISTINCT FROM ?
                     AND memo IS NOT DISTINCT FROM ?
                     AND raw_business_type IS NOT DISTINCT FROM ?
                     AND confirmation_status IS NOT DISTINCT FROM ?
                     AND counterparty IS NOT DISTINCT FROM ?
                   ORDER BY id LIMIT 1""",
                identity[:11] + identity[12:],  # every field except the key
            ).fetchone()
            if legacy is not None:
                connector.execute(
                    "UPDATE transactions SET source_event_key = ? WHERE id = ?",
                    [identity[11], int(legacy[0])],
                )
                continue
        new_cn_rows.append(row)

    # Self-heal (WS-B3, 2026-08-01): IBKR trades imported before the reader hook
    # emitted the ingest-contract column names landed with amount_gross IS NULL
    # (the hook said 'amount'/'price'/'fees', _normalize_transactions_df had no
    # Broker_IBKR rename branch, so the money columns were dropped silently).
    # The incremental delete below keys on COALESCE(amount_gross, 0), so a stale
    # NULL row cannot be superseded by the corrected non-zero row → a duplicate
    # would be inserted, double-counting FIFO cost basis. Purge the stale rows
    # first. Scoped to buy/sell: ACATS transfer rows are legitimately 0.0 and DO
    # heal in place (NULL and 0.0 both COALESCE to 0). A post-fix trade can never
    # be NULL here — the hook always computes a numeric amount — so this cannot
    # match a good row. Idempotent (a no-op once no such rows remain).
    if "Broker_IBKR" in set(other_rows["source_system"].unique()):
        stale_ids = _find_matched_transaction_ids(
            """
            SELECT id FROM transactions
            WHERE source_system = 'Broker_IBKR'
              AND transaction_type IN ('buy', 'sell')
              AND amount_gross IS NULL
            """,
            [()],
        )
        if stale_ids:
            _reset_trade_log_links(stale_ids)
            placeholders = ", ".join("?" for _ in stale_ids)
            connector.execute(
                f"DELETE FROM transactions WHERE id IN ({placeholders})",
                [int(i) for i in sorted(stale_ids)],
            )

    if not other_rows.empty:
        delete_rows = [
            (
                _db_param(row["transaction_date"]),
                _db_param(row["asset_id"]),
                _db_param(row["transaction_type"]),
                _db_param(row["amount_gross"]),
                _db_param(row["source_system"]),
            )
            for _, row in other_rows.iterrows()
        ]
        _reset_trade_log_links(
            _find_matched_transaction_ids(
                """
                SELECT id
                FROM transactions
                WHERE transaction_date = ?
                  AND asset_id = ?
                  AND transaction_type = ?
                  AND COALESCE(amount_gross, 0) = COALESCE(?, 0)
                  AND source_system = ?
                """,
                delete_rows,
            )
        )
        connector.executemany(
            """
            DELETE FROM transactions
            WHERE transaction_date = ?
              AND asset_id = ?
              AND transaction_type = ?
              AND COALESCE(amount_gross, 0) = COALESCE(?, 0)
              AND source_system = ?
            """,
            delete_rows,
        )

    # Full-replace sources: the sheet is the complete maintained log, so delete ALL
    # existing rows for the source and re-insert.  This is self-cleaning: any orphan
    # left by a prior value-correction (e.g. sell +5.85 → sell -5.85) is purged here
    # because the DELETE matches by source_system, not by the corrected field values.
    for source in full_replace_rows["source_system"].unique():
        existing_ids = _find_matched_transaction_ids(
            "SELECT id FROM transactions WHERE source_system = ?",
            [(source,)],
        )
        _reset_trade_log_links(existing_ids)
        connector.execute(
            "DELETE FROM transactions WHERE source_system = ?",
            (source,),
        )

    insert_rows = [
        tuple(_db_param(row.get(col)) for col in TRANSACTIONS_INSERT_COLUMNS)
        for row in [*new_cn_rows, *(row for _, row in other_rows.iterrows()),
                    *(row for _, row in full_replace_rows.iterrows())]
    ]
    max_tx_id_before = 0
    if insert_rows and saved_links:
        max_row = connector.execute("SELECT COALESCE(MAX(id), 0) FROM transactions").fetchone()
        max_tx_id_before = int(max_row[0] or 0) if max_row else 0
    if insert_rows:
        columns = ', '.join(TRANSACTIONS_INSERT_COLUMNS)
        placeholders = ', '.join('?' for _ in TRANSACTIONS_INSERT_COLUMNS)
        connector.executemany(
            f"INSERT INTO transactions ({columns}) VALUES ({placeholders})", insert_rows,
        )
    if insert_rows and saved_links:
        affected_sources = sorted({entry[2] for entry in saved_links.values()})
        src_ph = ", ".join("?" for _ in affected_sources)
        inserted_txs = connector.execute(
            f"""
            SELECT id, source_system, asset_id, transaction_date, transaction_type,
                   quantity, price_unit, amount_gross, amount_net, currency, account, memo
            FROM transactions
            WHERE id > ? AND source_system IN ({src_ph})
            ORDER BY id ASC
            """,
            [max_tx_id_before, *affected_sources],
        ).fetchall()
        new_by_sig: Dict[Tuple[str, Tuple[Any, ...]], List[int]] = {}
        for row in inserted_txs:
            key = (str(row[1] or ""), _norm_tx_signature(*row[2:12]))
            new_by_sig.setdefault(key, []).append(int(row[0]))
        claimed_tx_ids: set[int] = set()
        for trade_id, (prev_status, row_has_verdict, src_sys, sig) in saved_links.items():
            candidates = [
                nid for nid in new_by_sig.get((src_sys, sig), [])
                if nid not in claimed_tx_ids
            ]
            if len(candidates) != 1:
                continue
            new_tx_id = candidates[0]
            claimed_tx_ids.add(new_tx_id)
            restored_status = "verified" if row_has_verdict else prev_status
            if has_verification_status and restored_status is not None:
                connector.execute(
                    "UPDATE trade_logs SET linked_transaction_id = ?, verification_status = ? WHERE id = ?",
                    [new_tx_id, restored_status, trade_id],
                )
            else:
                connector.execute(
                    "UPDATE trade_logs SET linked_transaction_id = ? WHERE id = ?",
                    [new_tx_id, trade_id],
                )
    if cn_identities:
        # Rows the workbook corrected stay until the owner archives them (D1); listed, never removed here.
        from src.sync.phases.cn_ledger_corrections import record_superseded
        try:
            record_superseded(connector, cn_identities)
        except Exception:  # noqa: BLE001 — the list is advisory; the import itself succeeded
            logger.warning("CN ledger corrections list not updated", exc_info=True)
    return len(insert_rows)


def _ensure_financial_summary_tables(connector: DatabaseConnector) -> None:
    connector.execute("CREATE SEQUENCE IF NOT EXISTS seq_balance_sheet_monthly_id START 1")
    connector.execute("CREATE SEQUENCE IF NOT EXISTS seq_income_expense_monthly_id START 1")
    connector.execute(
        """
        CREATE TABLE IF NOT EXISTS balance_sheet_monthly (
            id INTEGER PRIMARY KEY DEFAULT nextval('seq_balance_sheet_monthly_id'),
            record_key VARCHAR(120) NOT NULL,
            snapshot_date DATE,
            payload JSON NOT NULL,
            source_system VARCHAR(50) NOT NULL DEFAULT 'Financial_Summary_Excel',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(record_key, source_system)
        )
        """
    )
    connector.execute(
        """
        CREATE TABLE IF NOT EXISTS income_expense_monthly (
            id INTEGER PRIMARY KEY DEFAULT nextval('seq_income_expense_monthly_id'),
            record_key VARCHAR(120) NOT NULL,
            transaction_date DATE,
            payload JSON NOT NULL,
            source_system VARCHAR(50) NOT NULL DEFAULT 'Financial_Summary_Excel',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(record_key, source_system)
        )
        """
    )


def _extract_date_from_record(record: Dict[str, Any], record_key: str) -> Optional[date]:
    candidate_columns = [
        "snapshot_date",
        "transaction_date",
        "Date",
        "date",
        "Month",
        "month",
        "日期",
        "月份",
    ]
    for col in candidate_columns:
        parsed = _to_date(record.get(col))
        if parsed:
            return parsed

    match = re.search(r"(\d{8})", record_key)
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%Y%m%d").date()
    except ValueError:
        return None


def _persist_financial_summary(
    connector: DatabaseConnector,
    fs_result: Dict[str, pd.DataFrame],
) -> tuple[int, int]:
    _ensure_financial_summary_tables(connector)
    bs_df = fs_result.get("balance_sheet")
    if not isinstance(bs_df, pd.DataFrame):
        bs_df = fs_result.get("holdings", pd.DataFrame())
    ie_df = fs_result.get("income_expense")
    if not isinstance(ie_df, pd.DataFrame):
        ie_df = fs_result.get("transactions", pd.DataFrame())

    bs_rows = []
    if isinstance(bs_df, pd.DataFrame) and not bs_df.empty:
        for idx, row in bs_df.iterrows():
            record = {k: _coerce_json_value(v) for k, v in row.to_dict().items()}
            record_key = _to_text(record.get("asset_id")) or f"BS_ROW_{idx + 1}"
            snapshot_date = _extract_date_from_record(record, record_key)
            bs_rows.append(
                (
                    record_key,
                    snapshot_date,
                    json.dumps(record, ensure_ascii=False, default=str),
                    "Financial_Summary_Excel",
                )
            )
    if bs_rows:
        connector.executemany(
            """
            INSERT INTO balance_sheet_monthly (
                record_key, snapshot_date, payload, source_system
            ) VALUES (?, ?, ?, ?)
            ON CONFLICT (record_key, source_system) DO UPDATE SET
                snapshot_date = EXCLUDED.snapshot_date,
                payload = EXCLUDED.payload
            """,
            bs_rows,
        )

    ie_rows = []
    if isinstance(ie_df, pd.DataFrame) and not ie_df.empty:
        for idx, row in ie_df.iterrows():
            record = {k: _coerce_json_value(v) for k, v in row.to_dict().items()}
            record_key = _to_text(record.get("asset_id")) or f"IE_ROW_{idx + 1}"
            transaction_date = _extract_date_from_record(record, record_key)
            ie_rows.append(
                (
                    record_key,
                    transaction_date,
                    json.dumps(record, ensure_ascii=False, default=str),
                    "Financial_Summary_Excel",
                )
            )
    if ie_rows:
        connector.executemany(
            """
            INSERT INTO income_expense_monthly (
                record_key, transaction_date, payload, source_system
            ) VALUES (?, ?, ?, ?)
            ON CONFLICT (record_key, source_system) DO UPDATE SET
                transaction_date = EXCLUDED.transaction_date,
                payload = EXCLUDED.payload
            """,
            ie_rows,
        )

    return len(bs_rows), len(ie_rows)
