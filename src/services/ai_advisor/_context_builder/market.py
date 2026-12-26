"""Market blocks: sentiment, realtime indicators, valuation and technical signals."""

from __future__ import annotations

import json

from src.services.ai_advisor._context_builder import facade


class MarketContextMixin:
    """Mixin: reads ``_db``, ``_language``, ``_ctx`` and ``_money`` of ``ContextBuilder``."""

    def build_market_context(self, detail: str = "summary") -> str:
        """Build market sentiment context block."""
        f = facade()
        lines: list[str] = [f._label("market_header", self._language)]
        try:
            rows = self._db.execute("""
                SELECT section, indicator_key, indicator_name, display_value, zone, updated_at, raw_json
                FROM market_sentiment_cache
                QUALIFY ROW_NUMBER() OVER (PARTITION BY indicator_key ORDER BY updated_at DESC) = 1
                ORDER BY section, indicator_key
                LIMIT 40
            """).fetchall()
            current_section = None
            for section, key, name, value, zone, updated_at, raw in rows:
                if section != current_section:
                    current_section = section
                    lines.append(f"\n### {str(section)[:80]}")
                line = f"- {str(name)[:80]}: {str(value)[:80]} ({str(zone)[:60]})"
                if detail != 'summary':
                    line += f" [{str(key)[:80]}] · {updated_at}"
                if detail == 'full' and raw:
                    try:
                        payload = json.loads(raw) if isinstance(raw, str) else raw
                        history = f.short_market_history(payload)
                        if history:
                            line += ' · history: ' + history
                    except (TypeError, ValueError):
                        f.logger.debug('Market history unavailable for %s', key)
                lines.append(line)
            if not rows:
                lines.append("Market data unavailable")
            if len(rows) == 40:
                lines.append("Market context limited to 40 latest indicators.")
        except Exception as e:
            f.logger.debug("market_sentiment_cache not available: %s", e)
            lines.append("Market data not yet synced.")

        return "\n".join(lines)

    def build_realtime_context(self) -> str:
        """Fetch live market indicators. Slow (3-8s). Optional — caller decides."""
        f = facade()
        try:
            from src.financial_analysis.macro_analyzer import MacroAnalyzer
            results = MacroAnalyzer().fetch_all()
            if not results:
                return ""
            lines = [f._label("realtime_header", self._language)]
            for item in results:
                if isinstance(item, dict):
                    name = item.get("name", "")
                    value = item.get("value", "N/A")
                    signal = item.get("signal", "")
                    lines.append(f"- {name}: {value}" + (f" [{signal}]" if signal else ""))
            return "\n".join(lines)
        except Exception as e:
            f.logger.debug("build_realtime_context failed: %s", e)
            return ""

    def build_valuation_context(self) -> str:
        """Build valuation dashboard context block from valuation_snapshots."""
        f = facade()
        try:
            count = self._db.execute("SELECT COUNT(*) FROM valuation_snapshots").fetchone()
            if not count or count[0] == 0:
                return ""
        except Exception:
            return ""
        try:
            rows = self._db.execute(f"""
                WITH {f.LATEST_VALUATIONS_CTE}
                SELECT normalized_ticker, asset_class, valuation_signal,
                       pe_ttm, pe_forward, pe_ttm_pct, pe_fwd_pct,
                       sec_yield, signal_basis, snapshot_date
                FROM latest ORDER BY asset_class, normalized_ticker
            """).fetchall()
        except Exception as e:
            f.logger.debug("build_valuation_context query failed: %s", e)
            return ""
        if not rows:
            return ""
        from src.services.valuation.d1_overlay import format_valuation_context_row, load_d1_csi_map

        d1_map = load_d1_csi_map(self._db, ((r[0], r[1]) for r in rows))
        lines = [f._label("valuation_header", self._language)]
        lines.append(f._label("valuation_note", self._language))
        lines.append("")
        lines.append(f._label("valuation_table_header", self._language))
        lines.append("|------|------|---------|---------|------|---------|")
        for r in rows:
            ticker, cls, signal, pe_ttm, pe_fwd, ttm_pct, fwd_pct, sec_yld, basis, snap_date = r
            val, pct, sig, as_of = format_valuation_context_row(
                ticker, cls, signal, pe_ttm, pe_fwd, ttm_pct, fwd_pct, sec_yld, snap_date, d1_map
            )
            lines.append(f"| {ticker} | {cls} | {val} | {pct} | {sig} | {as_of} |")
        return "\n".join(lines)

    def build_technical_context(self, detail: str = "summary") -> str:
        """Build recent technical-analysis context for currently held assets."""
        f = facade()
        try:
            held_rows = self._db.execute(
                f"""
                WITH {f._LATEST_PER_ASSET_CTE}
                SELECT h.asset_id
                FROM holdings h
                JOIN latest_per_asset lpa
                  ON h.asset_id = lpa.asset_id
                 AND h.snapshot_date = lpa.latest_date
                WHERE h.is_shadow = FALSE
                  AND h.market_value > 0
                ORDER BY h.market_value DESC, h.asset_id
                """
            ).fetchall()
        except Exception as e:
            f.logger.warning("build_technical_context holdings query failed: %s", e)
            return ""

        held_codes: set[str] = set()
        for row in held_rows:
            asset_id = str((row[0] if row else "") or "").strip()
            if not asset_id:
                continue
            held_codes.add(asset_id.upper())
            symbol = str(f.extract_symbol(asset_id) or "").strip().upper()
            if symbol:
                held_codes.add(symbol)

        if not held_codes:
            return ""

        try:
            analysis_rows = self._db.execute(
                """
                SELECT asset_code, asset_name, technical_signals, created_at
                FROM (
                    SELECT asset_code, asset_name, technical_signals, created_at,
                           ROW_NUMBER() OVER (
                               PARTITION BY asset_code
                               ORDER BY created_at DESC, id DESC
                           ) AS rn
                    FROM asset_analyses
                    WHERE created_at >= NOW() - INTERVAL '24 hours'
                      AND analysis_type = 'full'
                      AND UPPER(TRIM(asset_code)) = ANY(?)
                ) sub
                WHERE rn = 1
                ORDER BY created_at DESC
                LIMIT 10
                """,
                [sorted(held_codes)],
            ).fetchall()
        except Exception as e:
            f.logger.warning("build_technical_context analyses query failed: %s", e)
            return ""

        lines: list[str] = []
        for asset_code, asset_name, technical_signals, created_at in analysis_rows:
            try:
                if isinstance(technical_signals, dict):
                    signals = technical_signals
                elif isinstance(technical_signals, str):
                    signals = json.loads(technical_signals)
                else:
                    raise TypeError(
                        f"Unsupported technical_signals type: {type(technical_signals)!r}"
                    )

                trend_status = signals.get("trend_status", "N/A")
                rsi_value = float(signals.get("rsi_value") or 0.0)
                rsi_status = signals.get("rsi_status", "N/A")
                macd_status = signals.get("macd_status", "N/A")
                volume_status = signals.get("volume_status", "N/A")
                signal_score = signals.get("signal_score", 0)
                support_levels = signals.get("support_levels") or []
                resistance_levels = signals.get("resistance_levels") or []

                summary_line = (
                    f"- {asset_code}({asset_name or asset_code}) "
                    f"{f._format_analysis_age(created_at, self._language)}: "
                    f"{trend_status} | RSI={rsi_value:.1f}({rsi_status}) | "
                    f"{f._label('technical_score', self._language).format(value=signal_score)}"
                )
                if detail == "summary":
                    lines.append(summary_line)
                    continue

                detailed_line = (
                    f"{summary_line} | MACD={macd_status} | "
                    f"{f._label('technical_volume', self._language).format(value=volume_status)}"
                )
                if detail == "detailed":
                    lines.append(detailed_line)
                    continue

                full_line = detailed_line
                if support_levels:
                    support_str = ", ".join(str(level) for level in support_levels)
                    full_line += f" | {f._label('technical_support', self._language).format(value=support_str)}"
                if resistance_levels:
                    resistance_str = ", ".join(str(level) for level in resistance_levels)
                    full_line += f" | {f._label('technical_resistance', self._language).format(value=resistance_str)}"
                lines.append(full_line)
            except Exception as e:
                f.logger.warning(
                    "build_technical_context could not process row for %s: %s",
                    asset_code,
                    e,
                )
                continue

        if not lines:
            return ""

        return f._label("technical_header", self._language) + "\n".join(lines)
