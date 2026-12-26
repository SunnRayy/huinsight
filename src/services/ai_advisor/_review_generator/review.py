"""Phase 2: the full review from the questions and answers."""

from __future__ import annotations

import json
from typing import Optional

from src.services.ai_advisor._review_generator import facade
from src.services.ai_advisor._review_generator.models import ReviewResult


class ReviewGenerationMixin:
    """Mixin of ``ReviewGenerator``."""

    def generate_review(
        self,
        questions_answers: list[dict],
        period_start: str,
        period_end: str,
        context_config: dict,
        db_path: Optional[str] = None,   # None: resolve_db_path() (A10; never the working directory)
        reviewed_context_text: Optional[str] = None,
        language: Optional[str] = None,
        currency: Optional[str] = None,
    ) -> ReviewResult:
        """
        Generate a structured 5-section review report from Q&A + portfolio context.

        questions_answers: list of {"question": str, "answer": str}
        language: narrative output language; None resolves it (see
            :mod:`src.services.ai_advisor.language_resolver`).
        currency: the reporting currency R of the amounts (``?currency=``; None → profile → CNY). The
            generation stores ``reporting_currency``, ``fx_rate``, ``fx_as_of`` beside ``language`` and
            writes the North Star block in R (text-outputs-currency.md T11).
        """
        f = facade()
        db_path = db_path or f.resolve_db_path()
        lang = f._resolve_generation_language(language)

        # ------------------------------------------------------------------
        # 1. Build or accept the final user prompt
        # ------------------------------------------------------------------
        if reviewed_context_text is not None:
            user_prompt = reviewed_context_text
            written = f.written_keys_for_db(db_path, currency)
        else:
            cb = f.ContextBuilder()
            try:
                f.use_language(cb, lang)
                f.use_currency(cb, currency)
                context_section = f.render_context(cb, f.review_context_config(context_config), language=lang)
                written = f.written_keys(cb._ctx)
                trades_text = cb.build_review_trade_summary(period_start, period_end)
                memos_text = cb.build_review_memo_context(period_start, period_end)
            finally:
                # Never hold the read-only connection across the LLM call or
                # the read-write save below.
                cb.close()
            user_prompt = f.build_review_prompt_text(
                context_section=context_section,
                period_start=period_start,
                period_end=period_end,
                questions_answers=questions_answers,
                trades_text=trades_text,
                language=lang,
                memos_text=memos_text,
                insights_text=f.load_insight_library_text(db_path, lang),
            )

        # The trades this review is about: the period's trade set, read before the
        # model is called (ai_report_trades, V211). With an owner-edited prompt the
        # set is still the one selected for the period; the edit may have cut some.
        trade_ids = f._load_review_trade_ids(period_start, period_end, db_path)

        # ------------------------------------------------------------------
        # 2. Call LLM
        # ------------------------------------------------------------------
        client = f.LLMClient(db_path=db_path)
        response = client.complete(
            system_prompt=f.get_review_system_prompt(lang),
            user_prompt=user_prompt,
            expect_json=True,
            report_type="review",
        )
        run_meta = f.extract_run_meta(
            response,
            context_config=f.review_context_config(context_config),
            reviewed_context_text=reviewed_context_text,
        )

        # ------------------------------------------------------------------
        # 3. Normalize section keys (legacy Chinese / Traditional → stable IDs),
        #    then validate sections
        # ------------------------------------------------------------------
        content_json: dict = f.normalize_section_keys(response.content_json or {})
        content_json = f._normalize_review_payload(content_json)
        # Lessons/suggestions arrive as {text, reinforces, assets}: store the text as
        # plain strings (the review page reads strings) and keep the links beside them.
        content_json = f.split_insight_items(content_json)
        # Mistakes the review names (suggestions for the mistakes log, never auto-logged).
        content_json = f.normalize_review_mistakes(content_json)
        for key in f.REVIEW_SECTION_IDS:
            if key not in content_json:
                f.logger.warning(
                    "Review response missing section '%s'; inserting placeholder", key
                )
                content_json[key] = f.section_placeholder(lang)

        # ------------------------------------------------------------------
        # 3b. F3.5 — prepend the North Star panel (PRD 2026-07-07, Batch B6).
        # Deterministic, non-LLM data attached ahead of the LLM-authored
        # sections so it renders first in both the JSON payload and the
        # markdown. Additive only: content_json gains one extra 'north_star'
        # key (REVIEW_SECTION_KEYS / _build_content_markdown's fixed-section
        # loop is untouched); failure here is non-fatal to review generation.
        # ------------------------------------------------------------------
        north_star_markdown = ""
        try:
            from src.services.north_star import north_star_panel

            ns_db = f.connect_readonly_with_retry(db_path)
            try:
                ns_ctx = f.context_on(ns_db, currency)  # the generation's R, on this connection
                north_star_section = north_star_panel(ns_db, ctx=ns_ctx)
                north_star_section.update(f.written_keys(ns_ctx))
            finally:
                ns_db.close()
            content_json["north_star"] = north_star_section
            north_star_markdown = f._render_north_star_markdown(north_star_section, f.Money(ns_ctx, lang))
        except Exception as e:
            f.logger.warning("North Star panel attachment failed (non-fatal): %s", e)

        # ------------------------------------------------------------------
        # 4. Generate markdown
        # ------------------------------------------------------------------
        content_markdown = f._build_content_markdown(content_json, lang)
        if north_star_markdown:
            content_markdown = f"{north_star_markdown}\n\n{content_markdown}"

        # ------------------------------------------------------------------
        # 5. Save to DB
        # ------------------------------------------------------------------
        now_str = f.datetime.now().isoformat()
        stored_context_config = {**context_config, "language": lang, **written}
        record_id = f._save_to_db(
            record={
                "report_type": "review",
                "title": f._REVIEW_SCAFFOLD.get(lang, f._REVIEW_SCAFFOLD[f.DEFAULT_LANGUAGE])[
                    "title"
                ].format(period_start=period_start, period_end=period_end),
                "context_config_json": json.dumps(stored_context_config, ensure_ascii=False),
                "content_json": json.dumps(content_json, ensure_ascii=False),
                "content_markdown": content_markdown,
                "model_used": response.model_used,
                "period_start": period_start,
                "period_end": period_end,
                "prompt_text": user_prompt,
                "raw_response_text": response.content,
                **f.run_meta_db_values(run_meta),
            },
            db_path=db_path,
            trade_ids=trade_ids,
        )

        result = f.ReviewResult(
            id=record_id,
            report_type="review",
            content_json=content_json,
            content_markdown=content_markdown,
            model_used=response.model_used,
            created_at=now_str,
            period_start=period_start,
            period_end=period_end,
            usage=response.usage,
            prompt_text=user_prompt,
            raw_response_text=response.content,
            context_config=stored_context_config,
            run_meta=run_meta,
        )

        # ------------------------------------------------------------------
        # 6. Extract insights (fire-and-forget)
        # ------------------------------------------------------------------
        try:
            self.extract_insights(content_json, record_id, db_path)
        except Exception as e:
            f.logger.warning("extract_insights failed (non-fatal): %s", e)

        return result
