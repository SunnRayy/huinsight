"""Bilingual fallback questions and prompt scaffolding for the review."""

from __future__ import annotations

from typing import Optional

from src.services.ai_advisor._review_generator import facade
from src.services.ai_advisor._review_generator.models import Question

# User-visible review scaffolding. EN and zh-CN are sibling values in one
# literal (Program BIL / WS-5) so a one-sided edit shows up in the diff;
# `tests/services/test_ai_advisor_prompt_parity.py` asserts the key sets match.
_FALLBACK_QUESTIONS_BY_LANG: dict[str, list[Question]] = {
    "en": [
        Question(id=1, question="Did this period's trades follow your active strategy memos, ratio bands, and valuation gates?", context="Q1 — Plan & Rule Adherence"),
        Question(id=2, question="Were there any unforced errors, impulse trades, skipped pre-trade checks, or missed deadlines?", context="Q2 — Unforced Errors & Skipped Checks"),
        Question(id=3, question="What single written rule, threshold, thesis criterion, or checklist item should be updated next period?", context="Q3 — One Concrete Rule / Process Update"),
    ],
    "zh-CN": [
        Question(id=1, question="本期交易是否严格遵循了生效中的策略备忘录、比例区间与估值门槛？", context="Q1 — 计划与规则遵循"),
        Question(id=2, question="本期是否存在冲动交易、跳过交易前检查、逾期义务或未裁决的复盘失误？", context="Q2 — 非受迫失误与跳过检查"),
        Question(id=3, question="下一周期最应更新哪一条书面规则、阈值、持仓逻辑标准或检查清单项？", context="Q3 — 一条具体规则/流程更新"),
    ],
}

_NO_TRADES_QUESTIONS_BY_LANG: dict[str, list[Question]] = {
    "en": [
        Question(id=1, question="With zero trades this period, did holding steady follow your active memos, ratio bands, and valuation gates — or was any planned action deferred?", context="Q1 — Plan & Rule Adherence (No-Trade Period)"),
        Question(id=2, question="Were any obligation deadlines, thesis reviews, or required overvalued/loss rulings missed or left open during this quiet period?", context="Q2 — Unforced Errors & Skipped Checks (No-Trade Period)"),
        Question(id=3, question="What single written rule, reminder cadence, or threshold should be refined before the next period?", context="Q3 — One Concrete Rule / Process Update (No-Trade Period)"),
    ],
    "zh-CN": [
        Question(id=1, question="本期无交易记录：按兵不动是否符合生效中的策略备忘录、比例区间与估值门槛，或是否存在延后未执行的计划？", context="Q1 — 计划与规则遵循（无交易周期）"),
        Question(id=2, question="在这段静默期内，是否有义务截止日、持仓逻辑复核或高估/深度亏损裁决被遗漏或悬而未决？", context="Q2 — 非受迫失误与跳过检查（无交易周期）"),
        Question(id=3, question="在进入下一周期前，最应微调哪一条书面规则、提醒频率或阈值？", context="Q3 — 一条具体规则/流程更新（无交易周期）"),
    ],
}

#: Backwards-compatible alias (zh-CN), kept for any external importer.
_FALLBACK_QUESTIONS = _FALLBACK_QUESTIONS_BY_LANG["zh-CN"]

_QUESTION_SCAFFOLD: dict[str, dict[str, str]] = {
    "en": {
        "no_trades_question": _NO_TRADES_QUESTIONS_BY_LANG["en"][0].question,
        "no_trades_context": "No trades",
        "user_prompt": (
            "{memos_section}"
            "Trade records for {period_start} to {period_end}:\n\n"
            "{trades_text}\n\n"
            "From these trade records, generate EXACTLY 3 focused process-coach review questions — one per pillar:\n"
            "1. Q1 — Plan & Rule Adherence: Did trades follow active strategy memos, ratio bands, valuation gates, and recorded reasons?\n"
            "2. Q2 — Unforced Errors & Skipped Checks: Any impulse trades, missed obligation deadlines, skipped pre-trade checks, or unruled loss/overvalued reviews?\n"
            "3. Q3 — One Concrete Rule / Process Update: What single written rule, threshold, thesis criterion, or checklist item should be updated next period?"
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
        "no_trades_question": _NO_TRADES_QUESTIONS_BY_LANG["zh-CN"][0].question,
        "no_trades_context": "无交易",
        "user_prompt": (
            "{memos_section}"
            "以下是{period_start}至{period_end}期间的交易记录：\n\n"
            "{trades_text}\n\n"
            "请根据以上交易记录，严格生成 3 个聚焦流程纪律的复盘问题，分别对应三大支柱：\n"
            "1. Q1 — 计划与规则遵循：交易是否遵循了生效中的策略备忘录、比例区间、估值门槛与记录理由？\n"
            "2. Q2 — 非受迫失误与跳过检查：是否存在冲动交易、错过义务截止日、跳过交易前检查或未裁决的亏损/高估复盘？\n"
            "3. Q3 — 一条具体规则/流程更新：下一周期最应更新哪一条书面规则、阈值、持仓逻辑标准或检查清单项？"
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
    f = facade()
    if language:
        return language
    try:
        return f.resolve_language_code()
    except Exception as e:  # pragma: no cover — resolver is already defensive
        f.logger.warning("Language resolution failed (%s); using %s", e, f.DEFAULT_LANGUAGE)
        return f.DEFAULT_LANGUAGE
