"""Portfolio tier: allocation, performance, holdings table and the per-asset payload."""

from __future__ import annotations

from typing import Any

from src.services.ai_advisor._context_builder import facade


class PortfolioContextMixin:
    """Mixin: reads ``_db``, ``_language``, ``_ctx`` and ``_money`` of ``ContextBuilder``."""

    def build_portfolio_context(
        self,
        detail: str = "summary",
        include_non_rebalanceable: bool = True,
    ) -> str:
        """Build portfolio allocation context block.

        detail: 'summary' | 'detailed' | 'full'
        """
        f = facade()
        lines: list[str] = []

        try:
            m = self._money
            allocation = f.build_context_allocation(self._db, **m.ctx_kw)
            top_level_rows = allocation['top']
            lines.append(f._label("portfolio_header", self._language))
            if top_level_rows:
                for row in top_level_rows:
                    class_name = str(row.get("asset_class", "")).split(" (")[0]
                    lines.append(m.allocation_line(class_name, row))
            else:
                lines.append(f._label("no_holdings_data", self._language))

            if allocation['excluded']:
                prefix = 'Excluded from allocation' if self._language == 'en' else '配置分析排除'
                lines.append(f"- {prefix}: {m.excluded(allocation['excluded'])}")

            if top_level_rows:
                drift_rows = sorted(
                    [row for row in top_level_rows
                     if row.get('target_pct') is not None and row.get('current_pct', 0.0) is not None],
                    key=lambda row: abs(float(row.get("drift_pct") or 0.0)),
                    reverse=True,
                )[:3]
                if drift_rows:
                    active_exemptions: list[dict[str, Any]] = []
                    try:
                        from src.services.watchers._common import table_exists as _tbl_exists  # noqa: PLC0415
                        from src.services.watchers.exemptions import (  # noqa: PLC0415
                            list_deviation_exemptions as _list_ex,
                            match_deviation_exemption as _match_ex,
                        )
                        if _tbl_exists(self._db, "deviation_exemptions"):
                            active_exemptions = _list_ex(self._db)["exemptions"]
                    except Exception:
                        active_exemptions = []
                    lines.append(f._label("largest_drift_header", self._language))
                    for row in drift_rows:
                        class_name = str(row.get("asset_class", "")).split(" (")[0]
                        current_pct = float(row.get("current_pct") or 0.0)
                        target_pct = float(row.get("target_pct") or 0.0)
                        signed_drift = float(row.get("drift_pct") or 0.0)
                        drift_pct = abs(signed_drift)
                        line = f._label("drift_line", self._language).format(
                            class_name=class_name,
                            current_pct=current_pct,
                            target_pct=target_pct,
                            drift_pct=drift_pct,
                        )
                        if active_exemptions and _match_ex(active_exemptions, class_name, signed_drift):
                            line += f._label("drift_exempt_tag", self._language)
                        lines.append(line)

        except Exception as e:
            f.logger.warning("build_portfolio_context allocation query failed: %s", e)
            lines.append(f._label("portfolio_unavailable", self._language))

        try:
            performance_section = self._build_performance_context(include_non_rebalanceable)
            if performance_section:
                lines.append("\n" + performance_section)
        except Exception as e:
            f.logger.warning("build_portfolio_context performance query failed: %s", e)

        # Per-asset table for detailed/full
        if detail in ("detailed", "full"):
            try:
                asset_rows = f.fetch_wealthos_active_holdings(
                    self._db,
                    include_non_rebalanceable=include_non_rebalanceable,
                )
                asset_rows = [row for row in asset_rows
                              if abs(float(row.get('market_value') or 0)) >= 1
                              and row.get('total_quantity') != 0]
                asset_rows = f.active_holdings_in_r(self._db, asset_rows, self._ctx)  # R view; CNY: as is
                if asset_rows:
                    lines.append(f._label("holdings_detail_header", self._language))
                    total_value, total_reason = m.holdings_total(asset_rows)
                    lines.append(f._label("holdings_table_header", self._language).format(R=m.code))
                    lines.append("|------|-----------|--------------|----------|----------|-------|")
                    for row in asset_rows:
                        asset_id = str(row.get("asset_id") or "")
                        label = f._format_trade_label(asset_id, str(row.get("name") or ""))
                        lines.append(m.holding_row(label, row, total_value, total_reason))
            except Exception as e:
                f.logger.warning("build_portfolio_context per-asset query failed: %s", e)

        # Loss reviews due (loss-review-loop A7): one line, counts only, only when either
        # count is above zero. Same numbers as the loss_review alerts and the scoreboard.
        try:
            from src.services.loss_review_rules import loss_review_counts
            due = loss_review_counts(self._db)
            if due["overdue"] > 0 or due["due_for_recheck"] > 0:
                lines.append(f._label("loss_reviews_line", self._language).format(
                    overdue=due["overdue"], recheck=due["due_for_recheck"]))
        except Exception as e:
            f.logger.warning("build_portfolio_context loss-review counts failed: %s", e)

        return "\n".join(lines)

    def build_asset_context(self, asset_code: str) -> dict:
        """Build per-asset context payload for single-asset analysis."""
        f = facade()
        context = {
            "asset_code": asset_code,
            "asset_name": None,
            "position": None,
            "allocation": None,
            "recent_trades": [],
            "related_memos": [],
            "philosophy_excerpt": "",
        }

        try:
            symbol = f.extract_symbol(asset_code)
            escaped_symbol = f._escape_like(symbol) if symbol else f._escape_like(asset_code)
            asset_pattern = f"%\\_{escaped_symbol}" if symbol else f._escape_like(asset_code)
            resolved_db = f.resolve_db_path(getattr(self._db, "db_path", "data/unified.duckdb"))
            f.logger.debug("build_asset_context db=%s asset=%s symbol=%s", resolved_db, asset_code, symbol)

            # Latest held position for exact id or same symbol family.
            row = self._db.execute(
                f"""
                WITH {f._LATEST_PER_ASSET_CTE}
                SELECT h.asset_id, h.asset_name, h.quantity, h.cost_price_unit,
                       h.market_value, h.market_price_unit, h.currency{f.native_column(self._ctx)}
                FROM holdings h
                JOIN latest_per_asset lpa
                  ON h.asset_id = lpa.asset_id
                 AND h.snapshot_date = lpa.latest_date
                WHERE h.is_shadow = FALSE
                  AND (h.asset_id = ? OR h.asset_id ILIKE ? ESCAPE '\\')
                LIMIT 1
                """,
                (asset_code, asset_pattern),
            ).fetchone()

            position_value = None  # an RValue: the position in R (native first); the CNY view as stored
            if row:
                context["asset_name"] = row[1]
                context["position"], position_value = f.asset_position(self._ctx, row)  # row 32 (T10.4)

            # Portfolio total uses non-shadow latest-per-asset values.
            total_row = self._db.execute(
                f"""
                WITH {f._LATEST_PER_ASSET_CTE}
                SELECT SUM(h.market_value){f.total_sums_sql(self._ctx)}
                FROM holdings h
                JOIN latest_per_asset lpa
                  ON h.asset_id = lpa.asset_id
                 AND h.snapshot_date = lpa.latest_date
                WHERE h.is_shadow = FALSE
                """
            ).fetchone()
            context["allocation"] = f.asset_allocation(self._ctx, position_value, total_row)

            # Recent trades are optional.
            try:
                trade_rows = self._db.execute(
                    """
                    SELECT log_date, action, price, quantity, amount, currency
                    FROM trade_logs
                    WHERE asset_id = ? OR asset_id ILIKE ? ESCAPE '\\'
                    ORDER BY log_date DESC
                    LIMIT 5
                    """,
                    (asset_code, asset_pattern),
                ).fetchall()
                context["recent_trades"] = [
                    {
                        "date": str(log_date),
                        "action": action,
                        "price": float(price or 0),
                        "quantity": float(quantity or 0),
                        "amount": float(amount or 0),
                        "currency": currency,
                    }
                    for log_date, action, price, quantity, amount, currency in trade_rows
                ]
            except Exception as e:
                f.logger.debug("build_asset_context trade_logs unavailable: %s", e)

            # Related strategy memos by symbol mention.
            try:
                memo_rows = self._db.execute(
                    """
                    SELECT memo_date, title, content
                    FROM strategy_memos
                    WHERE title ILIKE ? ESCAPE '\\' OR content ILIKE ? ESCAPE '\\'
                    ORDER BY memo_date DESC
                    LIMIT 3
                    """,
                    (f"%{escaped_symbol}%", f"%{escaped_symbol}%"),
                ).fetchall()
                context["related_memos"] = [
                    {
                        "date": str(memo_date),
                        "title": title,
                        "content": str(content or "")[:500],
                    }
                    for memo_date, title, content in memo_rows
                ]
            except Exception as e:
                f.logger.debug("build_asset_context strategy_memos unavailable: %s", e)


        except Exception as e:
            f.logger.warning("build_asset_context failed for %s: %s", asset_code, e)

        return context

    def _build_performance_context(self, include_non_rebalanceable: bool) -> str:
        """Build performance and risk metrics using shared report calculators."""
        f = facade()
        try:
            m = self._money
            perf_summary = (f.build_portfolio_summary_semantics(
                self._db, include_non_rebalanceable=include_non_rebalanceable) if self._ctx is None else
                f.summary_semantics_in_r(self._db, include_non_rebalanceable, self._ctx))
            account_returns = f.build_investment_returns(self._db, **m.ctx_kw)
        except Exception:
            f.logger.exception("performance context failed")
            return "Performance context unavailable (system error)."

        try:
            risk_total = f.build_investment_risk(self._db, account_result=account_returns, **m.ctx_kw)
        except Exception:
            f.logger.exception("performance context risk metrics failed")
            risk_total = None

        lines = [f._label("performance_header", self._language)]
        lines.extend(m.performance_lines(perf_summary))
        lines.append(f.format_account_returns(account_returns, **({"currency": m.code} if self._ctx else {})))
        lines.append(f.format_account_risk(risk_total or {}))
        lines.append(f.build_currency_block(self._db, self._language, perf_summary.get("net_worth"), **m.ctx_kw))
        return "\n".join(lines)
