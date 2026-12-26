"""Identity tier: investor profile, active risk profile and AI insights."""

from __future__ import annotations

from typing import Any, Optional

from src.services.ai_advisor._context_builder import facade


class IdentityContextMixin:
    """Mixin: reads ``_db``, ``_language``, ``_ctx`` and ``_money`` of ``ContextBuilder``."""

    def build_identity_context(self, detail: str = "summary") -> str:
        """Build investor profile + insights context block.

        detail: 'summary' | 'detailed' | 'full'
        """
        f = facade()
        sections: list[str] = []

        # --- Investor profile + active risk profile ---
        try:
            profile_block = self._build_investor_profile_section(detail=detail)
            if profile_block:
                sections.append(profile_block)
        except Exception as e:
            f.logger.warning("build_identity_context profile query failed: %s", e)

        # --- AI insight sediment ---
        try:
            ai_insights_sql = self._build_ai_insights_query(detail)
            ai_rows = self._db.execute(ai_insights_sql).fetchall()
            if ai_rows:
                sections.append(self._format_ai_insights_section(ai_rows, detail))
        except Exception as e:
            f.logger.warning("build_identity_context ai_insights query failed: %s", e)

        return "\n\n".join(sections)

    def _build_investor_profile_section(self, detail: str = "summary") -> str:
        """Build the investor-profile block from user_profile + active risk profile.

        detail controls depth:
          summary  — goal + risk_tolerance + profile label + class-level target allocations
          detailed — all 4 philosophy bullets + profile label + all sub-class allocations
          full     — same as detailed + portfolio structure narrative
        """
        f = facade()
        import json as _json

        lines: list[str] = [f._label("investor_profile_header", self._language)]
        philosophy: dict = {}

        # User display name + investment philosophy
        try:
            row = self._db.execute(
                "SELECT display_name, philosophy FROM user_profile LIMIT 1"
            ).fetchone()
            if row:
                if row[0]:
                    lines.append(f._label("investor_label", self._language).format(name=row[0]))
                if row[1]:
                    try:
                        philosophy = _json.loads(row[1])
                    except Exception:
                        f.logger.warning("_build_investor_profile_section: invalid philosophy JSON", exc_info=True)
        except Exception:
            f.logger.warning("_build_investor_profile_section: failed to load user_profile", exc_info=True)

        # Philosophy bullets — detail-gated
        goal = philosophy.get("goal", "")
        horizon = philosophy.get("horizon", "")
        risk_tolerance = philosophy.get("risk_tolerance", "")
        core_weakness = philosophy.get("core_weakness", "")
        portfolio_structure = philosophy.get("portfolio_structure", "")

        if detail == "summary":
            if goal:
                lines.append(f._label("goal_label", self._language).format(value=goal))
            if risk_tolerance:
                lines.append(f._label("risk_tolerance_label", self._language).format(value=risk_tolerance))
        else:  # detailed or full
            if goal:
                lines.append(f._label("goal_label", self._language).format(value=goal))
            if horizon:
                lines.append(f._label("horizon_label", self._language).format(value=horizon))
            if risk_tolerance:
                lines.append(f._label("risk_tolerance_label", self._language).format(value=risk_tolerance))
            if core_weakness:
                lines.append(f._label("core_weakness_label", self._language).format(value=core_weakness))

        # Active risk profile + allocations (canonical B59 loader; include_non_rebalanceable=True
        # so the full profile line sums to 100%).
        try:
            targets = f.load_active_profile_targets(self._db, include_non_rebalanceable=True)
            profile_label: Optional[str] = None
            try:
                if targets.profile_id is not None:
                    profile_row = self._db.execute(
                        "SELECT id, name, name_en, description "
                        "FROM risk_profiles WHERE id = ? LIMIT 1",
                        [targets.profile_id],
                    ).fetchone()
                else:
                    profile_row = self._db.execute(
                        "SELECT id, name, name_en, description "
                        "FROM risk_profiles WHERE is_active = TRUE ORDER BY id ASC LIMIT 1"
                    ).fetchone()
                if profile_row and profile_row[1]:
                    pname, pname_en = profile_row[1], profile_row[2]
                    profile_label = f"{pname} / {pname_en}" if pname_en else str(pname)
            except Exception:
                f.logger.warning("_build_investor_profile_section: failed to load risk_profile labels", exc_info=True)
                profile_label = targets.profile_name
            if not profile_label and targets.profile_name:
                profile_label = targets.profile_name
            if profile_label:
                lines.append(f._label("risk_profile_label", self._language).format(value=profile_label))

            if targets.has_targets:
                raw_map = targets.top_targets if detail == "summary" else targets.sub_targets
                formatted: list[tuple[str, float]] = []
                for cls_name, pct in raw_map.items():
                    if pct <= 0:
                        continue
                    cls_label = (
                        targets.name_cn.get(cls_name) or cls_name
                        if self._language == "zh-CN"
                        else targets.name_en.get(cls_name) or cls_name
                    )
                    formatted.append((cls_label, float(pct)))
                formatted.sort(key=lambda item: (-item[1], item[0]))
                if formatted:
                    alloc_sep = f._label("allocation_join_sep", self._language)
                    alloc_str = alloc_sep.join(f"{name} {pct:.0f}%" for name, pct in formatted)
                    lines.append(f._label("target_allocation_label", self._language).format(value=alloc_str))
        except Exception:
            f.logger.warning("_build_investor_profile_section: failed to load active risk profile", exc_info=True)

        # Full only: portfolio structure narrative
        if detail == "full" and portfolio_structure:
            lines.append(f._label("allocation_logic_label", self._language).format(value=portfolio_structure))

        if len(lines) == 1:
            return ""
        return "\n".join(lines)

    def _build_ai_insights_query(self, detail: str) -> str:
        f = facade()
        limit = f._AI_INSIGHT_LIMITS.get(detail, f._AI_INSIGHT_LIMITS["summary"])["rows"]
        return f"""
            SELECT title, body, status, updated_at
            FROM ai_insights
            WHERE status IN ('validated', 'principle')
            ORDER BY updated_at DESC, id DESC
            LIMIT {limit}
        """

    def _format_ai_insights_section(self, rows: list[tuple[Any, ...]], detail: str) -> str:
        f = facade()
        limits = f._AI_INSIGHT_LIMITS.get(detail, f._AI_INSIGHT_LIMITS["summary"])
        body_chars = limits["body_chars"]
        rows = rows[: limits["rows"]]
        lines = [f._label("ai_insights_header", self._language), ""]
        for title, body, status, updated_at in rows:
            body_text = str(body or "").strip()
            if body_chars is not None and len(body_text) > body_chars:
                body_text = body_text[:body_chars].rstrip() + "..."
            status_key = f"insight_status_{status}"
            status_text = f._label(status_key, self._language) if status_key in f._LABELS else str(status)
            lines.append(f"- [{status_text}] {title} ({f._insight_date(updated_at)}): {body_text}")
        return "\n".join(lines)
