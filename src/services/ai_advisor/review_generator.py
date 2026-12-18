"""ReviewGenerator: two-phase guided review (questions → answers → summary)."""

from __future__ import annotations

from src.database.connector import connect_readonly_with_retry, connect_read_connection
import copy
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from src.database.connector import DatabaseConnector

import duckdb

from src.database.connector import resolve_db_path

from datetime import date as date_type

from src.services.ai_advisor.context_builder import (
    ContextBuilder,
    build_cross_check_context,
    format_review_memos,
    format_review_trades,
    render_context,
    review_trade_ids,
    use_currency,
    use_language,
)
from src.services.ai_advisor.context_money import Money, context_on, written_fields, written_keys, written_keys_for_db
from src.services.ai_advisor.insight_manager import bridge_ai_insights_to_decision_hub
from src.services.ai_advisor.insight_reinforcement import (
    format_insight_library,
    insight_items,
    reinforce,
    resolve_assets,
    split_insight_items,
    title_and_body,
)
from src.services.ai_advisor.language_resolver import resolve_language_code
from src.services.ai_advisor.review_mistakes import normalize_review_mistakes
from src.services.ai_advisor.prompts import (
    get_review_questions_system_prompt,
    get_review_system_prompt,
    REVIEW_SECTION_IDS,
    section_placeholder,
    CROSS_CHECK_AUDIT_PROMPT,
    MEMO_UPDATE_PROPOSAL_PROMPT,
)
from src.services.ai_advisor.section_ids import (
    DEFAULT_LANGUAGE,
    normalize_section_keys,
    section_label,
)
from src.services.llm_client import LLMClient, LLMAllModelsFailedError

REVIEW_SECTION_KEYS = REVIEW_SECTION_IDS  # backwards-compatible alias

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class Question:
    id: int
    question: str
    context: str  # trade background


@dataclass
class ReviewResult:
    id: Optional[int]
    report_type: str  # always "review"
    content_json: dict
    content_markdown: str
    model_used: str
    created_at: str
    period_start: Optional[str]
    period_end: Optional[str]
    usage: dict
    prompt_text: Optional[str] = None
    raw_response_text: Optional[str] = None
    context_config: Optional[dict] = None   # as stored, with the T11 written keys


# ---------------------------------------------------------------------------
# Fallback questions used when LLM is unavailable or parse fails
# ---------------------------------------------------------------------------

# User-visible review scaffolding. EN and zh-CN are sibling values in one
# literal (Program BIL / WS-5) so a one-sided edit shows up in the diff;
# `tests/services/test_ai_advisor_prompt_parity.py` asserts the key sets match.
_FALLBACK_QUESTIONS_BY_LANG: dict[str, list[Question]] = {
    "en": [
        Question(id=1, question="What mainly drove this period's trades?", context="General review question"),
        Question(id=2, question="Which trade best matched your strategy's expectation, and why?", context="General review question"),
        Question(id=3, question="Looking back at this period, what would you decide differently?", context="General review question"),
    ],
    "zh-CN": [
        Question(id=1, question="本期交易的主要驱动力是什么？", context="通用复盘问题"),
        Question(id=2, question="哪笔交易最符合你的策略预期？为什么？", context="通用复盘问题"),
        Question(id=3, question="回看本期，有什么你会做不同的决定？", context="通用复盘问题"),
    ],
}

#: Backwards-compatible alias (zh-CN), kept for any external importer.
_FALLBACK_QUESTIONS = _FALLBACK_QUESTIONS_BY_LANG["zh-CN"]

_QUESTION_SCAFFOLD: dict[str, dict[str, str]] = {
    "en": {
        "no_trades_question": "There were no trades this period. Review how your holdings moved and what you concluded about the market.",
        "no_trades_context": "No trades",
        "user_prompt": (
            "{memos_section}"
            "Trade records for {period_start} to {period_end}:\n\n"
            "{trades_text}\n\n"
            "From these trade records, generate 3-7 pointed review questions."
        ),
        "plan_guidance": (
            "\n\nEach trade shows its source, linked memo (memo=#id) and recorded reason, and the "
            "strategy memos in force are listed above. A trade that carries out a memo directive or "
            "a recorded reason is planned execution: do not ask why it was made. Ask instead whether "
            "execution matched the plan (timing, size, price conditions), about trades with no plan "
            "or reason behind them, and about memo directives that were not carried out."
        ),
    },
    "zh-CN": {
        "no_trades_question": "本期无交易记录，请回顾你的持仓变化和市场判断。",
        "no_trades_context": "无交易",
        "user_prompt": (
            "{memos_section}"
            "以下是{period_start}至{period_end}期间的交易记录：\n\n"
            "{trades_text}\n\n"
            "请根据以上交易记录，生成3-7个有针对性的复盘问题。"
        ),
        "plan_guidance": (
            "\n\n每笔交易都标注了来源、关联备忘（memo=#编号）和记录的原因，上方列出了期间生效的策略备忘。"
            "执行备忘指令或有记录原因的交易属于按计划执行：不要问为什么做这笔交易。"
            "应该问：执行是否符合计划（时机、仓位、价格条件），哪些交易没有计划或原因支撑，"
            "以及哪些备忘指令没有被执行。"
        ),
    },
}

_REVIEW_SCAFFOLD: dict[str, dict[str, str]] = {
    "en": {
        "title": "Investment review {period_start} ~ {period_end}",
        "trades_section": "Trade records ({period_start} to {period_end}):\n{trades_text}",
        "no_trades_section": "No trades this period ({period_start} to {period_end}).",
        "qa_heading": "Investor review Q&A:",
        "closing": (
            "From the information above, produce a structured investment review report containing all 5 specified sections. "
            "Judge each trade against the strategy memos in force: credit trades that executed a memo directive "
            "or a recorded reason as plan adherence, and name deviations from the plan explicitly."
        ),
    },
    "zh-CN": {
        "title": "投资复盘 {period_start} ~ {period_end}",
        "trades_section": "交易记录（{period_start}至{period_end}）：\n{trades_text}",
        "no_trades_section": "本期（{period_start}至{period_end}）无交易记录。",
        "qa_heading": "投资者复盘问答：",
        "closing": (
            "请根据以上信息生成结构化的投资复盘报告，包含全部5个指定章节。"
            "请对照期间生效的策略备忘评估每笔交易：执行备忘指令或有记录原因的交易计为遵守计划，偏离计划之处要明确指出。"
        ),
    },
}


def _resolve_generation_language(language: Optional[str]) -> str:
    """Resolve the output language, never raising out of a generation call."""
    if language:
        return language
    try:
        return resolve_language_code()
    except Exception as e:  # pragma: no cover — resolver is already defensive
        logger.warning("Language resolution failed (%s); using %s", e, DEFAULT_LANGUAGE)
        return DEFAULT_LANGUAGE


# ---------------------------------------------------------------------------
# Generator
# ---------------------------------------------------------------------------

class ReviewGenerator:
    """Two-phase investment review: generate questions, then produce final review."""

    # ------------------------------------------------------------------
    # Phase 1: Generate questions grounded in actual trades
    # ------------------------------------------------------------------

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
        db_path = db_path or resolve_db_path()
        lang = _resolve_generation_language(language)

        # ------------------------------------------------------------------
        # 1. Load trades from DB
        # ------------------------------------------------------------------
        trades_text = _load_trades_text(period_start, period_end, db_path)
        memos_text = _load_memos_text(period_start, period_end, db_path, lang)

        if trades_text is None:
            # No trades found
            no_trades = _QUESTION_SCAFFOLD.get(lang, _QUESTION_SCAFFOLD[DEFAULT_LANGUAGE])
            return [
                Question(
                    id=1,
                    question=no_trades["no_trades_question"],
                    context=no_trades["no_trades_context"],
                )
            ]

        # ------------------------------------------------------------------
        # 2. Call LLM
        # ------------------------------------------------------------------
        scaffold = _QUESTION_SCAFFOLD.get(lang, _QUESTION_SCAFFOLD[DEFAULT_LANGUAGE])
        user_prompt = scaffold["user_prompt"].format(
            period_start=period_start,
            period_end=period_end,
            trades_text=trades_text,
            memos_section=f"{memos_text}\n\n---\n\n" if memos_text else "",
        ) + scaffold["plan_guidance"]

        try:
            client = LLMClient()
            response = client.complete(
                system_prompt=get_review_questions_system_prompt(lang),
                user_prompt=user_prompt,
                expect_json=True,
                report_type="review",
            )

            parsed = response.content_json or {}
            raw_questions = parsed.get("questions", [])
            if not raw_questions or not isinstance(raw_questions, list):
                raise ValueError("No 'questions' list in LLM response")

            questions = [
                Question(
                    id=int(q.get("id", i + 1)),
                    question=str(q.get("question", "")),
                    context=str(q.get("context", "")),
                )
                for i, q in enumerate(raw_questions)
                if isinstance(q, dict)
            ]

            if not questions:
                raise ValueError("Empty questions list after parsing")

            return questions

        except Exception as e:
            logger.warning(
                "generate_questions LLM call failed, using fallback: %s", e
            )
            return list(
                _FALLBACK_QUESTIONS_BY_LANG.get(lang, _FALLBACK_QUESTIONS_BY_LANG[DEFAULT_LANGUAGE])
            )

    # ------------------------------------------------------------------
    # Phase 2: Generate full review given Q&A
    # ------------------------------------------------------------------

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
        db_path = db_path or resolve_db_path()
        lang = _resolve_generation_language(language)

        # ------------------------------------------------------------------
        # 1. Build or accept the final user prompt
        # ------------------------------------------------------------------
        if reviewed_context_text is not None:
            user_prompt = reviewed_context_text
            written = written_keys_for_db(db_path, currency)
        else:
            cb = ContextBuilder()
            try:
                use_language(cb, lang)
                use_currency(cb, currency)
                context_section = render_context(cb, review_context_config(context_config), language=lang)
                written = written_keys(cb._ctx)
                trades_text = cb.build_review_trade_summary(period_start, period_end)
                memos_text = cb.build_review_memo_context(period_start, period_end)
            finally:
                # Never hold the read-only connection across the LLM call or
                # the read-write save below.
                cb.close()
            user_prompt = build_review_prompt_text(
                context_section=context_section,
                period_start=period_start,
                period_end=period_end,
                questions_answers=questions_answers,
                trades_text=trades_text,
                language=lang,
                memos_text=memos_text,
                insights_text=load_insight_library_text(db_path, lang),
            )

        # The trades this review is about: the period's trade set, read before the
        # model is called (ai_report_trades, V211). With an owner-edited prompt the
        # set is still the one selected for the period; the edit may have cut some.
        trade_ids = _load_review_trade_ids(period_start, period_end, db_path)

        # ------------------------------------------------------------------
        # 2. Call LLM
        # ------------------------------------------------------------------
        client = LLMClient()
        response = client.complete(
            system_prompt=get_review_system_prompt(lang),
            user_prompt=user_prompt,
            expect_json=True,
            report_type="review",
        )

        # ------------------------------------------------------------------
        # 3. Normalize section keys (legacy Chinese / Traditional → stable IDs),
        #    then validate sections
        # ------------------------------------------------------------------
        content_json: dict = normalize_section_keys(response.content_json or {})
        content_json = _normalize_review_payload(content_json)
        # Lessons/suggestions arrive as {text, reinforces, assets}: store the text as
        # plain strings (the review page reads strings) and keep the links beside them.
        content_json = split_insight_items(content_json)
        # Mistakes the review names (suggestions for the mistakes log, never auto-logged).
        content_json = normalize_review_mistakes(content_json)
        for key in REVIEW_SECTION_IDS:
            if key not in content_json:
                logger.warning(
                    "Review response missing section '%s'; inserting placeholder", key
                )
                content_json[key] = section_placeholder(lang)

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

            ns_db = connect_readonly_with_retry(db_path)
            try:
                ns_ctx = context_on(ns_db, currency)  # the generation's R, on this connection
                north_star_section = north_star_panel(ns_db, ctx=ns_ctx)
                north_star_section.update(written_keys(ns_ctx))
            finally:
                ns_db.close()
            content_json["north_star"] = north_star_section
            north_star_markdown = _render_north_star_markdown(north_star_section, Money(ns_ctx, lang))
        except Exception as e:
            logger.warning("North Star panel attachment failed (non-fatal): %s", e)

        # ------------------------------------------------------------------
        # 4. Generate markdown
        # ------------------------------------------------------------------
        content_markdown = _build_content_markdown(content_json, lang)
        if north_star_markdown:
            content_markdown = f"{north_star_markdown}\n\n{content_markdown}"

        # ------------------------------------------------------------------
        # 5. Save to DB
        # ------------------------------------------------------------------
        now_str = datetime.now().isoformat()
        stored_context_config = {**context_config, "language": lang, **written}
        record_id = _save_to_db(
            record={
                "report_type": "review",
                "title": _REVIEW_SCAFFOLD.get(lang, _REVIEW_SCAFFOLD[DEFAULT_LANGUAGE])[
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
            },
            db_path=db_path,
            trade_ids=trade_ids,
        )

        result = ReviewResult(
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
        )

        # ------------------------------------------------------------------
        # 6. Extract insights (fire-and-forget)
        # ------------------------------------------------------------------
        try:
            self.extract_insights(content_json, record_id, db_path)
        except Exception as e:
            logger.warning("extract_insights failed (non-fatal): %s", e)

        return result

    # ------------------------------------------------------------------
    # Insight extraction
    # ------------------------------------------------------------------

    def extract_insights(
        self,
        review_content: dict,
        report_id: Optional[int],
        db_path: Optional[str] = None,   # None: resolve_db_path() (A10; never the working directory)
    ) -> None:
        """
        Persist the review's lessons, improvements and rule suggestions to ai_insights.

        Each item either reinforces existing insights (ids the model named from the
        insight library, or an existing row with the same title from another review)
        or becomes a new raw insight. One reinforcing review = one validated case per
        insight, counted once per review (spec: docs/api-specs/insight-reinforcement.md).
        """
        # Normalize first: this method is called with content_json that may come
        # straight off a stored row, which for anything written before Program
        # BIL is keyed in Chinese. Without this the extraction silently finds
        # nothing and no insight is ever created — a quiet, total no-op.
        db_path = db_path or resolve_db_path()
        review_content = normalize_section_keys(review_content)
        items = insight_items(review_content)
        if not items:
            return

        try:
            conn = duckdb.connect(db_path)
            try:
                for item in items:
                    category = item["category"]
                    text = str(item["text"]).strip()
                    title, body = title_and_body(text)
                    assets = resolve_assets(conn, item.get("assets") or [])

                    # Idempotent guard: this report already created this item.
                    if report_id is not None and conn.execute(
                        """SELECT 1 FROM ai_insights
                           WHERE title = ? AND category = ? AND source_report_id = ?""",
                        [title, category, report_id],
                    ).fetchone():
                        continue

                    targets = [
                        i for i in item.get("reinforces") or []
                        if conn.execute(
                            "SELECT 1 FROM ai_insights WHERE id = ? AND status <> 'deprecated'", [i]
                        ).fetchone()
                    ]
                    if not targets:
                        same_title = conn.execute(
                            """SELECT id FROM ai_insights
                               WHERE title = ? AND category = ? AND status != 'deprecated'
                               ORDER BY id LIMIT 1""",
                            [title, category],
                        ).fetchone()
                        if same_title:
                            targets = [same_title[0]]

                    if targets:
                        if report_id is None:
                            # No provenance: a case cannot be counted once-per-review
                            # (the old 173x inflation path). Nothing to create either.
                            continue
                        for insight_id in targets:
                            reinforce(conn, insight_id, report_id, text, assets)
                        continue

                    conn.execute(
                        """INSERT INTO ai_insights
                               (source_report_id, category, title, body, status, confidence,
                                entity_refs, created_at, updated_at)
                           VALUES (?, ?, ?, ?, 'raw', 0.3, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)""",
                        [report_id, category, title, body, ",".join(assets) or None],
                    )

                # Auto-bridge qualifying ai_insights rows into the Decision Hub.
                # Failures are non-fatal and must never break review generation.
                try:
                    _n = bridge_ai_insights_to_decision_hub(conn)
                    if _n:
                        logger.info("extract_insights: bridged %d insight(s) to Decision Hub", _n)
                except Exception as _bridge_err:
                    logger.warning(
                        "bridge_ai_insights_to_decision_hub failed (non-fatal): %s", _bridge_err
                    )
            finally:
                conn.close()
        except Exception as e:
            # Table may not exist yet (migration not run)
            logger.warning("Could not save insights to ai_insights: %s", e)


    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Module-level helpers (mirrors brief_generator pattern)
# ---------------------------------------------------------------------------

def _normalize_review_payload(d: dict) -> dict:
    """Normalize LLM schema drift in the review payload (idempotent, pass-through for unknowns).

    Handles deepseek-style nested grade_breakdown::

        "grade_breakdown": {
            "total_trades": 12,
            "grades": {"N/A": 12},
            "notes": "..."
        }

    Runs AFTER `normalize_section_keys`, so it keys off the stable section ID.

    After normalization the ``trade_summary`` section has:
        - grade_breakdown → flat count map lifted from inner ``grades``
        - total_trades   → int sibling key
        - notes          → str sibling key

    Flat count maps (gemini shape) pass through unchanged.
    Any shape that does not match either pattern passes through unchanged.
    """
    import copy as _copy

    section = d.get("trade_summary")
    if not isinstance(section, dict):
        return d

    gb = section.get("grade_breakdown")
    if not isinstance(gb, dict) or len(gb) == 0:
        return d

    # If all values are numbers or digit strings → already a flat count map → pass through
    gb_vals = list(gb.values())
    if all(
        isinstance(v, (int, float))
        or (isinstance(v, str) and str(v).strip().isdigit())
        for v in gb_vals
    ):
        return d

    # Nested shape check: expects a 'grades' key whose values are a count map
    inner_grades = gb.get("grades")
    if not isinstance(inner_grades, dict) or len(inner_grades) == 0:
        return d  # unknown shape — pass through

    inner_vals = list(inner_grades.values())
    if not all(
        isinstance(v, (int, float))
        or (isinstance(v, str) and str(v).strip().isdigit())
        for v in inner_vals
    ):
        return d  # inner grades not a count map — pass through

    # Perform the normalization (deep copy to avoid mutating callers)
    d = _copy.deepcopy(d)
    section = d["trade_summary"]

    total_trades = gb.get("total_trades")
    notes = gb.get("notes")

    # Lift inner grades → flat grade_breakdown
    section["grade_breakdown"] = dict(inner_grades)

    # Promote total_trades and notes to siblings on trade_summary
    if total_trades is not None:
        try:
            section["total_trades"] = int(total_trades)
        except (ValueError, TypeError):
            section["total_trades"] = total_trades

    if notes is not None:
        section["notes"] = str(notes)

    return d


def _render_north_star_markdown(panel: dict, money: Optional[Money] = None) -> str:
    """Deterministic markdown for the F3.5 North Star block (PRD 2026-07-07,
    Batch B6) — contributions, time-in-market, unforced errors, glide path.
    Rendered ahead of the LLM-authored review sections (F3.5: "before the
    valuation dashboard content"). Amounts are in the generation's currency (``money``: the symbol of R;
    None = CNY, the original text)."""
    money = money or Money(None, "en")
    lines: list[str] = ["## North Star (contributions, time-in-market, glide path)"]

    contrib = panel.get("contributions", {})
    why = contrib.get("unavailable_reason")
    lines.append(
        f"- Contributions — YTD: {money.amount(contrib.get('ytd_sum'), why if contrib.get('ytd_sum') is None else None)}, "
        f"trailing 12m: {money.amount(contrib.get('trailing_12m_sum'), why if contrib.get('trailing_12m_sum') is None else None)} "
        f"({contrib.get('unclassified_count', 0)} unclassified flow(s))"
    )

    tim = panel.get("time_in_market", {})
    if tim.get("insufficient_data"):
        lines.append("- Time in market: insufficient data")
    else:
        band_floor = tim.get("band_floor_pct")
        floor_text = (
            f"{band_floor:.1f}% weight floor" if band_floor is not None else "band floor"
        )
        lines.append(
            f"- Time in market: {tim.get('in_market_months', 0)}/{tim.get('total_months', 0)} months "
            f"(ratio {tim.get('ratio', 0):.2f}) vs {floor_text}"
        )

    # Deleted mistakes-log entries never count (V210 soft delete). list_unforced_errors already
    # excludes them; the filter keeps the count right for any panel built another way.
    errors = [e for e in panel.get("unforced_errors", []) if not e.get("deleted_at")]
    lines.append(f"- Unforced errors logged: {len(errors)}")

    gp = panel.get("glide_path", {})
    if gp.get("insufficient_data"):
        lines.append("- Glide path: insufficient data (assumptions are labeled, never forecasts)")
    else:
        assumptions = gp.get('assumptions') or {}
        reachable = gp.get('reachable')
        # None = an input is unknown in the goal's currency (5d-5): say so, never "not reachable".
        reach_text = ('unknown (an input is unknown)' if reachable is None
                      else 'reachable' if reachable else 'not reachable within 60y')
        current_nw = assumptions.get('current_nw')
        nw_text = money.fmt(current_nw) if current_nw is not None else "unknown"
        lines.append(
            f"- Glide path: {reach_text} — "
            f"years to target: {gp.get('years_to_target')} "
            f"(assumptions: current_nw={nw_text}, "
            f"trailing_twr={assumptions.get('trailing_twr_pct')}%)"
        )

    return "\n".join(lines)


# Markdown scaffolding words for the review artifact — sibling values, one literal.
_REVIEW_MARKDOWN_LABELS: dict[str, dict[str, str]] = {
    "en": {"lessons": "lesson", "improvements": "improvement", "mistakes": "mistake"},
    "zh-CN": {"lessons": "经验", "improvements": "改进", "mistakes": "失误"},
}


def _build_content_markdown(content_json: dict, language: str = DEFAULT_LANGUAGE) -> str:
    """Convert structured 5-section review content_json to a markdown string.

    Headings are the resolved display LABEL for each stable section ID.
    """
    md_labels = _REVIEW_MARKDOWN_LABELS.get(language) or _REVIEW_MARKDOWN_LABELS[DEFAULT_LANGUAGE]
    lines: list[str] = []

    for key in REVIEW_SECTION_IDS:
        section = content_json.get(key, {})
        narrative = (
            section.get("narrative", "") if isinstance(section, dict) else str(section)
        )
        lines.append(f"## {section_label(key, language)}")
        lines.append(narrative)

        if not isinstance(section, dict):
            lines.append("")
            continue

        # trade_summary — trades list
        trades = section.get("trades", [])
        if trades:
            for trade in trades:
                if isinstance(trade, dict):
                    asset_name = trade.get("asset", trade.get("asset_id", ""))
                    action = trade.get("action", "")
                    logic = trade.get("logic", trade.get("reasoning", ""))
                    lines.append(
                        f"- {trade.get('date', '')} {asset_name} {action}".rstrip()
                    )
                    if logic:
                        lines.append(f"  - {logic}")
                else:
                    lines.append(f"- {trade}")

        # advice_accuracy — scorecard
        scorecard = section.get("scorecard", [])
        if scorecard:
            for item in scorecard:
                if isinstance(item, dict):
                    target = item.get("target", item.get("asset", item.get("name", "")))
                    status = item.get("status", item.get("result", item.get("score", "")))
                    comment = item.get("comment", item.get("note", ""))
                    lines.append(
                        f"- {target}: {status}".rstrip(": ")
                    )
                    if comment:
                        lines.append(f"  - {comment}")
                else:
                    lines.append(f"- {item}")

        # lessons_learned — lessons & improvements
        for sub_key in ("lessons", "improvements"):
            sub_list = section.get(sub_key, [])
            if sub_list:
                label = md_labels[sub_key]
                for item in sub_list:
                    lines.append(f"- [{label}] {item}")
        for item in section.get("mistakes") or []:
            text = item.get("text") if isinstance(item, dict) else item
            when = item.get("date") if isinstance(item, dict) else None
            if text:
                lines.append(f"- [{md_labels['mistakes']}] {when + ' ' if when else ''}{text}")

        # rule_updates — suggestions
        suggestions = section.get("suggestions", [])
        if suggestions:
            for item in suggestions:
                lines.append(f"- {item}")

        lines.append("")

    return "\n".join(lines).strip()


def build_review_prompt_text(
    context_section: str,
    period_start: str,
    period_end: str,
    questions_answers: list[dict],
    trades_text: Optional[str],
    language: Optional[str] = None,
    memos_text: Optional[str] = None,
    insights_text: Optional[str] = None,
) -> str:
    """Build the final review prompt draft from the reviewed context inputs.

    ``insights_text`` is the active insight library (``load_insight_library_text``):
    the model names the ids its lessons reinforce instead of re-inventing them.

    ``memos_text`` is the strategy memos in force during the period
    (``format_review_memos``); it precedes the trades so the review reads each
    trade against the plan it executed.

    ``language`` is optional so the context-render endpoint keeps working
    unchanged; None means the default language.
    """
    scaffold = _REVIEW_SCAFFOLD.get(language or DEFAULT_LANGUAGE, _REVIEW_SCAFFOLD[DEFAULT_LANGUAGE])

    qa_lines: list[str] = []
    for qa in questions_answers:
        q = qa.get("question", "")
        a = qa.get("answer", "")
        qa_lines.append(f"Q: {q}\nA: {a}")
    qa_block = "\n\n".join(qa_lines)

    trades_section = (
        scaffold["trades_section"].format(
            period_start=period_start, period_end=period_end, trades_text=trades_text
        )
        if trades_text
        else scaffold["no_trades_section"].format(
            period_start=period_start, period_end=period_end
        )
    )

    memos_block = f"---\n\n{memos_text}\n\n" if memos_text else ""
    insights_block = f"---\n\n{insights_text}\n\n" if insights_text else ""
    return (
        f"{context_section}\n\n"
        f"{memos_block}"
        f"{insights_block}"
        f"---\n\n{trades_section}\n\n"
        f"---\n\n{scaffold['qa_heading']}\n\n{qa_block}\n\n"
        f"{scaffold['closing']}"
    )


def load_insight_library_text(db_path: str, language: Optional[str] = None) -> str:
    """The insight library block for the review prompt; '' when unavailable."""
    try:
        conn = connect_read_connection(db_path)
        try:
            return format_insight_library(conn, language)
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Could not load the insight library (%s): %s", db_path, e)
        return ""


def review_context_config(context_config: dict) -> dict:
    """Context config for a Review: the strategy tier is replaced by the
    period-scoped memo block (``format_review_memos``), which is always sent.
    The tier's window counts back from today, not from the review period, and
    would send the same memos twice."""
    cfg = copy.deepcopy(context_config or {})
    tiers = cfg.setdefault("tiers", {})
    strategy = dict(tiers.get("strategy") or {})
    strategy["enabled"] = False
    tiers["strategy"] = strategy
    return cfg


def _load_trades_text(
    period_start: str,
    period_end: str,
    db_path: str,
) -> Optional[str]:
    """Trade lines for question generation, with source, linked memo and reason."""
    try:
        conn = connect_read_connection(db_path)
        try:
            return format_review_trades(conn, period_start, period_end)
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Could not load trade_logs (%s): %s", db_path, e)
        return None


def _load_memos_text(
    period_start: str,
    period_end: str,
    db_path: str,
    language: Optional[str] = None,
) -> Optional[str]:
    """Strategy memos in force during the period, for question generation."""
    try:
        conn = connect_read_connection(db_path)
        try:
            return format_review_memos(conn, period_start, period_end, language)
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Could not load strategy_memos (%s): %s", db_path, e)
        return None


def _load_review_trade_ids(period_start: str, period_end: str, db_path: str) -> list[int]:
    """trade_logs ids of the review's trade set ([] when they cannot be read).

    An unreadable set leaves the review unlinked rather than failing it: the review
    text is still useful, and a missing link shows as "no review" on the Decisions log.
    """
    try:
        conn = connect_read_connection(db_path)
        try:
            return review_trade_ids(conn, period_start, period_end)
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Could not read the review's trade ids (%s): %s", db_path, e)
        return []


def _save_to_db(
    record: dict, db_path: str, trade_ids: Optional[list[int]] = None
) -> Optional[int]:
    """Insert a record into ai_reports, and the trades it discussed into ai_report_trades
    (V211) in the same transaction. Returns the inserted id or None on failure."""
    try:
        conn = duckdb.connect(db_path)
        try:
            conn.execute("BEGIN TRANSACTION")
            try:
                row = conn.execute(
                    """
                    INSERT INTO ai_reports (
                        report_type, title, context_config_json,
                        content_json, content_markdown, model_used,
                        period_start, period_end, prompt_text, raw_response_text
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    RETURNING id
                    """,
                    [
                        record["report_type"],
                        record["title"],
                        record["context_config_json"],
                        record["content_json"],
                        record["content_markdown"],
                        record["model_used"],
                        record["period_start"],
                        record["period_end"],
                        record.get("prompt_text"),
                        record.get("raw_response_text"),
                    ],
                ).fetchone()
                report_id = row[0] if row else None
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            # The trade links are recorded after the review itself is safely saved: a
            # review costs an LLM call and must never be lost because its links could
            # not be written. A failure here leaves the review unlinked and is logged.
            if report_id is not None and trade_ids:
                try:
                    conn.executemany(
                        "INSERT INTO ai_report_trades (report_id, trade_id) VALUES (?, ?) "
                        "ON CONFLICT DO NOTHING",
                        [[report_id, int(t)] for t in sorted(set(trade_ids))],
                    )
                except Exception as link_exc:
                    logger.warning(
                        "Review %s saved, but its trade links could not be recorded: %s",
                        report_id, link_exc,
                    )
            return report_id
        finally:
            conn.close()
    except Exception as e:
        logger.error("Failed to save review to ai_reports: %s", e)
        return None


def _save_cross_check_to_db(
    db: "DatabaseConnector",
    period_start: str,
    period_end: str,
    context_summary: dict,
    audit_markdown: str,
    model_used: str,
    prompt_text: str,
) -> Optional[int]:
    """Insert a cross_check_audit record into ai_reports via DatabaseConnector.

    Mirrors the brief_generator._save_to_db pattern but accepts a connector directly.
    """
    import json as _json
    try:
        db.execute(
            """
            INSERT INTO ai_reports (
                report_type, title, context_config_json,
                content_json, content_markdown, model_used,
                period_start, period_end, prompt_text, raw_response_text
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                "cross_check_audit",
                f"Cross-Check Audit {period_start} to {period_end}",
                _json.dumps(context_summary, ensure_ascii=False, default=str),
                _json.dumps({"audit_markdown": audit_markdown}, ensure_ascii=False),
                audit_markdown,
                model_used,
                period_start,
                period_end,
                prompt_text,
                audit_markdown,
            ],
        )
        row = db.execute(
            "SELECT id FROM ai_reports ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        return row[0] if row else None
    except Exception as e:
        logger.error("Failed to save cross_check_audit to ai_reports: %s", e)
        return None


def _extract_lessons_to_insights(
    db: "DatabaseConnector",
    audit_markdown: str,
    period_end: str,
    model_used: str,
    report_id: Optional[int],
) -> int:
    """Parse 'Top 3 lessons' section from audit markdown and upsert into insights(category='lesson').

    Returns the number of rows inserted.
    """
    import re as _re

    # Match "## 5. Top 3 lessons" with or without bold, then grab until next ## section
    section_match = _re.search(
        r"##\s*\d*\.?\s*\*{0,2}Top 3 lessons\*{0,2}[^\n]*\n(.*?)(?=\n##\s|\Z)",
        audit_markdown,
        _re.DOTALL | _re.IGNORECASE,
    )
    if not section_match:
        return 0

    section_text = section_match.group(1)
    # Accept bullet lines ("- text", "* text") and numbered lines ("1. text", "1.  **Title:** rest")
    bullets = _re.findall(r"^[\-\*]\s+(.+)$", section_text, _re.MULTILINE)
    if not bullets:
        bullets = _re.findall(r"^\d+\.\s+(.+)$", section_text, _re.MULTILINE)
    if not bullets:
        return 0

    inserted = 0
    for lesson_text in bullets:
        lesson_text = lesson_text.strip()
        if not lesson_text:
            continue
        # Extract short title from "短标题 — 详细叙述" format (matches historical entry style)
        if " — " in lesson_text:
            title = lesson_text.split(" — ")[0].strip()[:60]
        else:
            title = lesson_text[:60]
        try:
            existing = db.execute(
                "SELECT id FROM insights WHERE title = ? AND category = 'lesson' AND insight_date = ?",
                [title, period_end],
            ).fetchone()
            if existing:
                continue
            db.execute(
                """INSERT INTO insights
                       (insight_date, insight_type, category, title, content,
                        observation_source, ai_model, verified, confidence_score)
                   VALUES (?, 'lesson', 'lesson', ?, ?, 'cross_check_audit', ?, TRUE, 0.9)""",
                [period_end, title, lesson_text, model_used],
            )
            inserted += 1
        except Exception as e:
            logger.warning("Failed to insert lesson into insights: %s", e)

    if inserted:
        logger.info("Inserted %d lesson(s) into insights from cross-check audit (period_end=%s)", inserted, period_end)
    return inserted


def generate_cross_check_audit(
    db: "DatabaseConnector",
    period_start: "date_type",
    period_end: "date_type",
    model: Optional[str] = None,
    currency: Optional[str] = None,
) -> dict:
    """Generate a cross-check LLM audit for the given period.

    ``currency`` names the reporting currency stored beside the audit (T11); the prompt holds no amounts.

    Calls build_cross_check_context(), renders CROSS_CHECK_AUDIT_PROMPT,
    calls LLMClient (primary → fallback), persists to ai_reports, and returns
    {audit_markdown, summary, model_used, generated_at, report_id}.

    Raises HTTPException(422) if context caps are exceeded.
    Raises HTTPException(502) if all LLM models fail.
    """
    from fastapi import HTTPException
    import json as _json

    # 1. Build context
    written = written_keys(context_on(db, currency))
    context = build_cross_check_context(db, period_start, period_end)
    if "error" in context:
        err = context.get("error", "unknown")
        if err == "period_too_large":
            detail = f"Period exceeds caps: {context.get('current_days')} days > {context.get('max_days')} max — narrow the date range"
        elif err == "too_many_insights":
            detail = f"Too many insights in period: {context.get('current')} > {context.get('max_insights')} max — narrow the date range"
        elif err == "too_many_trades":
            detail = f"Too many linked trades in period: {context.get('current')} > {context.get('max_trades')} max — narrow the date range"
        else:
            detail = f"Context cap exceeded ({err}) — narrow the date range"
        raise HTTPException(status_code=422, detail=detail)

    period_start_str = str(period_start)
    period_end_str = str(period_end)

    # 2. Serialize context and render prompt, injecting past lesson style examples
    context_json_str = _json.dumps(context, ensure_ascii=False, default=str)
    try:
        style_rows = db.execute(
            """SELECT title FROM insights
               WHERE category = 'lesson'
               AND (observation_source IS NULL OR observation_source <> 'cross_check_audit')
               ORDER BY insight_date DESC, id DESC
               LIMIT 3"""
        ).fetchall()
    except Exception:
        style_rows = []
    if style_rows:
        examples = "、".join(f"「{r[0][:25]}」" for r in style_rows)
        style_hint = f"\n   参照风格示例: {examples}"
    else:
        style_hint = ""
    prompt = CROSS_CHECK_AUDIT_PROMPT.format(
        period_start=period_start_str,
        period_end=period_end_str,
        context_json=context_json_str,
        style_hint=style_hint,
    )

    # 3. Call LLM
    try:
        client = LLMClient()
        response = client.complete(
            system_prompt="You are a precise investment decision auditor.",
            user_prompt=prompt,
            expect_json=False,
            report_type="cross_check_audit",
        )
    except LLMAllModelsFailedError as exc:
        raise HTTPException(
            status_code=502,
            detail={"detail": "llm_unavailable", "error": str(exc)},
        )
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail={"detail": "llm_unavailable", "error": str(exc)},
        )

    audit_markdown = response.content
    model_used = response.model_used
    now_str = datetime.now(timezone.utc).isoformat()  # tz-aware: the browser shows local time

    # 4. Persist to ai_reports
    context_summary = context.get("summary", {})
    report_id = _save_cross_check_to_db(
        db=db,
        period_start=period_start_str,
        period_end=period_end_str,
        context_summary={**context_summary, **written},
        audit_markdown=audit_markdown,
        model_used=model_used,
        prompt_text=prompt,
    )

    # Auto-populate Growth Timeline from this audit's lessons
    lessons_added = _extract_lessons_to_insights(
        db=db,
        audit_markdown=audit_markdown,
        period_end=period_end_str,
        model_used=model_used,
        report_id=report_id,
    )

    return {
        "audit_markdown": audit_markdown,
        "summary": context_summary,
        "model_used": model_used,
        "generated_at": now_str,
        "report_id": report_id,
        "lessons_added": lessons_added,
        **written_fields(written),
    }


def propose_memo_updates(
    db: "DatabaseConnector",
    memo_id: int,
    audit_report_id: Optional[int] = None,
    currency: Optional[str] = None,
) -> dict:
    """Generate LLM-proposed edits to a strategy memo grounded in the latest cross-check audit.

    Returns a dict with:
      proposals: list of {section, current_text, proposed_text, rationale}
      report_id: id of the persisted ai_reports row
      model_used: LLM model that generated the proposals
      memo_id: the memo that was targeted
    Returns {"error": "..."} on recoverable failures (memo not found, no audit available).
    Raises HTTPException(502) if all LLM models fail.
    """
    import json as _json

    written = written_keys(context_on(db, currency))  # stored beside the proposal (T11); the prompt has no amounts

    # 1. Load the target memo
    memo_row = db.execute(
        "SELECT id, title, content FROM strategy_memos WHERE id = ? LIMIT 1",
        [memo_id],
    ).fetchone()
    if not memo_row:
        return {"error": f"memo {memo_id} not found"}

    memo_content = memo_row[2] or ""
    if not memo_content.strip():
        return {"error": f"memo {memo_id} has no content to propose updates for"}

    # 2. Load the audit (specified id, or most recent cross_check_audit)
    if audit_report_id is not None:
        audit_row = db.execute(
            "SELECT id, content_markdown FROM ai_reports WHERE id = ? AND report_type = 'cross_check_audit' LIMIT 1",
            [audit_report_id],
        ).fetchone()
    else:
        audit_row = db.execute(
            """SELECT id, content_markdown FROM ai_reports
               WHERE report_type = 'cross_check_audit'
               ORDER BY created_at DESC LIMIT 1"""
        ).fetchone()

    if not audit_row:
        return {"error": "no cross_check_audit found — run a cross-check audit first"}

    audit_lessons = audit_row[1] or ""

    # 3. Render prompt and call LLM
    prompt = MEMO_UPDATE_PROPOSAL_PROMPT.format(
        memo_content=memo_content,
        audit_lessons=audit_lessons,
    )

    try:
        client = LLMClient()
        response = client.complete(
            system_prompt="You are a precise strategy memo editor.",
            user_prompt=prompt,
            expect_json=True,
            report_type="memo_update_proposal",
        )
    except LLMAllModelsFailedError as exc:
        from fastapi import HTTPException
        raise HTTPException(
            status_code=502,
            detail={"detail": "llm_unavailable", "error": str(exc)},
        )

    model_used = response.model_used
    now_str = datetime.now(timezone.utc).isoformat()  # tz-aware: the browser shows local time

    # 4. Parse proposals (LLM returns a JSON array). Prefer content_json: with
    # expect_json=True the client has already stripped ```json fences and repaired
    # the JSON, which a bare json.loads on the raw content would reject.
    proposals: list[dict] = []
    try:
        parsed = response.content_json
        raw = parsed if isinstance(parsed, (list, dict)) else response.content
        if isinstance(raw, list):
            proposals = raw
        elif isinstance(raw, str):
            proposals = _json.loads(raw)
        elif isinstance(raw, dict) and "proposals" in raw:
            proposals = raw["proposals"]
    except Exception as parse_err:
        logger.warning("propose_memo_updates: failed to parse LLM response: %s", parse_err)
        proposals = []

    # 5. Persist to ai_reports (does NOT write strategy_memos)
    report_id: Optional[int] = None
    try:
        db.execute(
            """INSERT INTO ai_reports (
                report_type, title, context_config_json, content_json,
                content_markdown, model_used
            ) VALUES (?, ?, ?, ?, ?, ?)""",
            [
                "memo_update_proposal",
                f"Memo Update Proposal — {memo_row[1] or f'Memo {memo_id}'}",
                _json.dumps({"memo_id": memo_id, "audit_report_id": audit_row[0], **written}, ensure_ascii=False),
                _json.dumps({"proposals": proposals}, ensure_ascii=False),
                _json.dumps(proposals, ensure_ascii=False, indent=2),
                model_used,
            ],
        )
        row = db.execute("SELECT id FROM ai_reports ORDER BY created_at DESC LIMIT 1").fetchone()
        report_id = row[0] if row else None
    except Exception as e:
        logger.error("propose_memo_updates: failed to persist to ai_reports: %s", e)

    return {
        "proposals": proposals,
        "report_id": report_id,
        "model_used": model_used,
        "memo_id": memo_id,
        "generated_at": now_str,
    }
