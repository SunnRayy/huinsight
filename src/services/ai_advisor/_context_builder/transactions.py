"""Transactions tier: recent trades, and the review period's trades and memos."""

from __future__ import annotations

from src.services.ai_advisor._context_builder import facade


class TransactionsContextMixin:
    """Mixin: reads ``_db``, ``_language``, ``_ctx`` and ``_money`` of ``ContextBuilder``."""

    def build_transactions_context(self, timeframe: str = "14d", detail: str = "summary") -> str:
        """Build recent trades context block.

        timeframe: '14d' | '30d' | '6m' | '1y' | 'all'
        detail: 'summary' | 'detailed' | 'full'
        """
        f = facade()
        lines: list[str] = [f._label("transactions_header", self._language)]
        try:
            from src.services.transaction_source_selector import build_source_filter_clauses

            source_sql, source_params = build_source_filter_clauses(self._db)
            timeframe_sql, _ = f._transaction_timeframe_sql(timeframe)
            tx_timeframe = timeframe_sql.replace('tl.log_date', 'transaction_date')
            columns = "log_date, asset_id, display_name, currency, action, quantity, price, decision_grade"
            if detail != 'summary':
                columns = columns.replace('price, decision_grade', 'price, amount, decision_grade')
            if detail == 'full':
                columns += ', decision_reason, ai_suggestion, suggestion_source, verification_result'
            sql = f"""
                WITH reader_trades AS (
                    SELECT * FROM transactions
                    {tx_timeframe or 'WHERE TRUE'}
                      AND transaction_date <= CURRENT_DATE
                      AND is_provisional = FALSE
                      AND LOWER(transaction_type) IN (
                          'buy', 'sell', 'vest', 'dividend', 'dividend_reinvest',
                          'transfer', 'transfer_in', 'transfer_out')
                      AND ({source_sql})
                ), journal AS (
                    SELECT tl.*, ar.display_name AS registry_name,
                           ar.base_currency AS registry_currency
                    FROM trade_logs tl
                    LEFT JOIN asset_registry ar ON tl.asset_id = ar.canonical_id
                    WHERE tl.log_date <= CURRENT_DATE
                ), combined AS (
                    SELECT t.transaction_date AS log_date, t.asset_id,
                           COALESCE(NULLIF(TRIM(t.asset_name), ''), j.asset_name, ar.display_name) AS display_name,
                           COALESCE(NULLIF(TRIM(t.currency), ''), CASE
                               WHEN t.source_system IN ('Broker_IBKR', 'Schwab_CSV', 'Schwab') THEN 'USD'
                               ELSE NULL END) AS currency,
                           t.transaction_type AS action, t.quantity, t.price_unit AS price,
                           t.amount_net AS amount, j.decision_grade, j.decision_reason,
                           j.ai_suggestion, j.suggestion_source, j.verification_result,
                           t.id AS sort_id
                    FROM reader_trades t
                    LEFT JOIN asset_registry ar ON t.asset_id = ar.canonical_id
                    LEFT JOIN LATERAL (
                        SELECT * FROM journal j
                        WHERE j.linked_transaction_id = t.id
                           OR (j.asset_id = t.asset_id
                               AND j.log_date = t.transaction_date
                               AND LOWER(j.action) = LOWER(t.transaction_type))
                        ORDER BY (j.linked_transaction_id = t.id) DESC NULLS LAST, j.id DESC
                        LIMIT 1
                    ) j ON TRUE
                    UNION ALL
                    SELECT tl.log_date, tl.asset_id,
                           COALESCE(NULLIF(TRIM(tl.asset_name), ''), tl.registry_name),
                           COALESCE(NULLIF(TRIM(tl.currency), ''), tl.registry_currency),
                           tl.action, tl.quantity, tl.price, tl.amount, tl.decision_grade,
                           tl.decision_reason, tl.ai_suggestion, tl.suggestion_source,
                           tl.verification_result, tl.id
                    FROM journal tl
                    {timeframe_sql or 'WHERE TRUE'}
                      AND NOT EXISTS (
                        SELECT 1 FROM reader_trades t
                        WHERE tl.linked_transaction_id = t.id
                           OR (tl.asset_id = t.asset_id
                               AND tl.log_date = t.transaction_date
                               AND LOWER(tl.action) = LOWER(t.transaction_type))
                    )
                )
                SELECT {columns} FROM combined ORDER BY log_date DESC, sort_id DESC
            """
            params = source_params
            rows = self._db.execute(sql, params).fetchall()
            if not rows:
                return "No recent trades."

            if detail == "summary":
                lines.append(f._label("tx_table_header_summary", self._language))
                lines.append("|------|------|------|------|------|------|")
                for date, asset_id, display_name, currency, action, qty, price, grade in rows:
                    label = f._format_trade_label(asset_id, display_name)
                    currency = f._infer_trade_currency(asset_id, currency)
                    price_text = f._format_currency_value(currency, price) if price else "—"
                    lines.append(
                        f"| {date} | {label} | {action} | {f._format_quantity(qty)} | {price_text} | {grade or ''} |"
                    )
            elif detail == "detailed":
                lines.append(f._label("tx_table_header_detailed", self._language))
                lines.append("|------|------|------|------|------|------|------|")
                for date, asset_id, display_name, currency, action, qty, price, amount, grade in rows:
                    label = f._format_trade_label(asset_id, display_name)
                    currency = f._infer_trade_currency(asset_id, currency)
                    price_text = f._format_currency_value(currency, price) if price else "—"
                    amount_value = f._format_currency_value(currency, amount)
                    lines.append(
                        f"| {date} | {label} | {action} | {f._format_quantity(qty)} | {price_text} | {amount_value} | {grade or ''} |"
                    )
            else:
                lines.append(f._label("tx_table_header_full", self._language))
                lines.append("|------|------|------|------|------|------|------|------|------|------|")
                for date, asset_id, display_name, currency, action, qty, price, amount, grade, reason, ai_suggestion, suggestion_source, verification_result in rows:
                    label = f._format_trade_label(asset_id, display_name)
                    currency = f._infer_trade_currency(asset_id, currency)
                    price_text = f._format_currency_value(currency, price) if price else "—"
                    amount_value = f._format_currency_value(currency, amount)
                    lines.append(
                        f"| {date} | {label} | {action} | {f._format_quantity(qty)} | {price_text} | {amount_value} | {grade or ''} | {reason or ''} | {ai_suggestion or suggestion_source or ''} | {verification_result or ''} |"
                    )
        except Exception:
            f.logger.warning("build_transactions_context failed", exc_info=True)
            return "Recent transactions unavailable (system error)."

        return "\n".join(lines)

    def build_review_trade_summary(self, period_start: str, period_end: str) -> str | None:
        """Build the trade summary block for review prompts using the shared DB connection."""
        f = facade()
        return f.format_review_trades(self._db, period_start, period_end)

    def build_review_memo_context(self, period_start: str, period_end: str) -> str | None:
        """Strategy memos in force during a review period (see format_review_memos)."""
        f = facade()
        return f.format_review_memos(self._db, period_start, period_end, self._language)
