"""Phase 1: review questions grounded in the period's trades."""

from __future__ import annotations

from typing import Optional

from src.services.ai_advisor._review_generator import facade
from src.services.ai_advisor._review_generator.models import Question


class QuestionGenerationMixin:
    """Mixin of ``ReviewGenerator``."""

    def generate_questions(
        self,
        period_start: str,
        period_end: str,
        db_path: Optional[str] = None,   # None: resolve_db_path() (A10; never the working directory)
        language: Optional[str] = None,
    ) -> list[Question]:
        """
        Query trade_logs for the period and ask the LLM to generate
        3-7 targeted review questions.

        Returns a list of Question objects. Falls back to 3 generic questions
        if the DB has no trades or the LLM call fails.
        """
        f = facade()
        db_path = db_path or f.resolve_db_path()
        lang = f._resolve_generation_language(language)

        # ------------------------------------------------------------------
        # 1. Load trades from DB
        # ------------------------------------------------------------------
        trades_text = f._load_trades_text(period_start, period_end, db_path)
        memos_text = f._load_memos_text(period_start, period_end, db_path, lang)

        if trades_text is None:
            # No trades found — always return 3 process-coach questions
            no_trade_qs = f._NO_TRADES_QUESTIONS_BY_LANG.get(lang, f._NO_TRADES_QUESTIONS_BY_LANG[f.DEFAULT_LANGUAGE])
            return [f.Question(id=i + 1, question=q.question, context=q.context) for i, q in enumerate(no_trade_qs[:3])]

        # ------------------------------------------------------------------
        # 2. Call LLM
        # ------------------------------------------------------------------
        scaffold = f._QUESTION_SCAFFOLD.get(lang, f._QUESTION_SCAFFOLD[f.DEFAULT_LANGUAGE])
        user_prompt = scaffold["user_prompt"].format(
            period_start=period_start,
            period_end=period_end,
            trades_text=trades_text,
            memos_section=f"{memos_text}\n\n---\n\n" if memos_text else "",
        ) + scaffold["plan_guidance"]

        fallbacks = f._FALLBACK_QUESTIONS_BY_LANG.get(lang, f._FALLBACK_QUESTIONS_BY_LANG[f.DEFAULT_LANGUAGE])
        try:
            client = f.LLMClient(db_path=db_path)
            response = client.complete(
                system_prompt=f.get_review_questions_system_prompt(lang),
                user_prompt=user_prompt,
                expect_json=True,
                report_type="review",
            )

            parsed = response.content_json or {}
            raw_questions = parsed.get("questions", [])
            if not raw_questions or not isinstance(raw_questions, list):
                raise ValueError("No 'questions' list in LLM response")

            questions = [
                f.Question(
                    id=i + 1,
                    question=str(q.get("question", "")).strip(),
                    context=str(q.get("context", "")).strip(),
                )
                for i, q in enumerate(raw_questions)
                if isinstance(q, dict) and str(q.get("question", "")).strip()
            ][:3]

            if not questions:
                raise ValueError("Empty questions list after parsing")

            if len(questions) < 3:
                for fb in fallbacks[len(questions):3]:
                    questions.append(f.Question(id=len(questions) + 1, question=fb.question, context=fb.context))

            return [f.Question(id=i + 1, question=q.question, context=q.context) for i, q in enumerate(questions[:3])]

        except Exception as e:
            f.logger.warning(
                "generate_questions LLM call failed, using fallback: %s", e
            )
            return [f.Question(id=i + 1, question=q.question, context=q.context) for i, q in enumerate(fallbacks[:3])]
