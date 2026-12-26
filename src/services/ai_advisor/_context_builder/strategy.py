"""Strategy tier: standing and recent strategy memos."""

from __future__ import annotations

import os
from datetime import timedelta

from src.services.ai_advisor._context_builder import facade


class StrategyContextMixin:
    """Mixin: reads ``_db``, ``_language``, ``_ctx`` and ``_money`` of ``ContextBuilder``."""

    def build_strategy_context(self, timeframe: str = "30d") -> str:
        """Build strategy memo context block.

        timeframe: '30d' | '60d' | '90d' (ignored when reading from filesystem)
        All memo content is included in full — no truncation.

        Priority:
          1. If _aia["strategy_path"] is set and contains .md files, read them
             from the filesystem (sorted by filename descending) and return.
          2. Otherwise fall back to the strategy_memos DB table.
        """
        f = facade()
        # --- Filesystem path (primary when configured) ---
        strategy_path = getattr(self, "_aia", {}).get("strategy_path")
        if strategy_path:
            import glob as _glob  # noqa: PLC0415

            md_files = sorted(
                _glob.glob(os.path.join(strategy_path, "*.md")), reverse=True
            )
            if md_files:
                sections: list[str] = [f._label("strategy_header", self._language)]
                for fpath in md_files:
                    fname = os.path.basename(fpath)
                    try:
                        with open(fpath, encoding="utf-8") as fh:
                            body = fh.read().strip()
                    except Exception as e:
                        f.logger.debug("Could not read strategy file %s: %s", fpath, e)
                        continue
                    if body:
                        sections.append(f"\n### {fname}\n\n{body}")
                if len(sections) > 1:
                    return "\n".join(sections)
                return "No strategy memos found."

        # --- DB fallback ---
        days_map = {"30d": 30, "60d": 60, "90d": 90}
        days = days_map.get(timeframe, 30)
        cutoff = str(f.date.today() - timedelta(days=days))

        try:
            # Memos inside the window, plus the most recent standing memos regardless of age:
            # a strategy memo stays in force until superseded, so a quiet month must not hide
            # the current plan (a newest memo older than 90 days left every window empty).
            memo_rows = self._db.execute(
                """
                SELECT memo_date, title, strategic_bias, key_directives, content
                FROM strategy_memos
                WHERE CAST(memo_date AS VARCHAR) >= ?
                   OR id IN (SELECT id FROM strategy_memos ORDER BY memo_date DESC, id DESC LIMIT ?)
                ORDER BY memo_date DESC
                """,
                [cutoff, f._STANDING_MEMOS],
            ).fetchall()
        except Exception as e:
            f.logger.debug("strategy_memos query unavailable: %s", e)
            memo_rows = []

        if memo_rows:
            sections_db: list[str] = [f._label("strategy_header", self._language)]
            for memo_date, title, strategic_bias, key_directives, content in memo_rows:
                heading = f"{memo_date} · {title or 'Untitled Memo'}"
                if strategic_bias:
                    heading += f" [{strategic_bias}]"
                # The full memo text is authoritative (docstring: include in full,
                # no truncation). key_directives is only an extracted bullet subset
                # that is empty for memos whose body doesn't use 1./-/* bullets
                # (GitHub #25) — so render `content`, and only fall back to the
                # directives when content is somehow empty. Never emit a bare "[]".
                body = (content or "").strip()
                if not body:
                    directives = f._coerce_directives(key_directives)
                    body = (
                        "\n".join(f"- {d}" for d in directives)
                        if directives else f._label("no_body", self._language)
                    )
                sections_db.append(f"\n### {heading}\n\n{body}")
            return "\n".join(sections_db)

        return "No strategy memos found."
