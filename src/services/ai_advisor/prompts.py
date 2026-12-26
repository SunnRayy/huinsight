"""AI Advisor system prompts and JSON section-key constants.

ONE SCAFFOLD, TWO LANGUAGES (Program BIL / WS-5)
------------------------------------------------
Every structural block below is a dict whose ``"en"`` and ``"zh-CN"`` values are
**siblings in the same literal**. That is deliberate: an edit to one language
sits adjacent to the other in the diff, so "added a guardrail in EN, forgot ZH"
is visible at review time. It is also enforced —
``tests/services/test_ai_advisor_prompt_parity.py`` asserts key-set and
bullet-count parity across every block and fails loudly on a one-sided edit.

The JSON contract is language-independent: section keys are the stable ASCII IDs
in ``section_ids.py`` and the model is told to emit them untranslated. Only prose
*values* are localized.

OWNER PROMPT OVERRIDES ARE LANGUAGE-AGNOSTIC (v1 decision)
----------------------------------------------------------
``config/settings.yaml``'s ``prompts.*`` blocks (shared_persona,
brief_instructions, review_instructions, review_questions) are a single string
each, with no language dimension, edited through the Settings UI. For v1 an
owner override is **applied verbatim regardless of the output language** — we do
not translate the owner's own words, and we do not silently drop them when the
language does not match. Only when there is NO override does the language-
appropriate default apply. A second, per-language override slot is a future
change to the settings schema, not something to fake here.
"""

from __future__ import annotations

import logging
from typing import Optional

from src.services.ai_advisor.section_ids import (  # noqa: F401  (re-exported)
    ACCURACY_TIERS,
    ACTION_VALUES,
    BRIEF_SECTION_IDS,
    DEFAULT_LANGUAGE,
    POSITION_STATUSES,
    REVIEW_SECTION_IDS,
    SUPPORTED_LANGUAGES,
)

# ---------------------------------------------------------------------------
# Editable persona block (overrideable via settings.yaml prompts.shared_persona.text)
# ---------------------------------------------------------------------------

_SHARED_PERSONA_EDITABLE_BY_LANG: dict[str, str] = {
    "en": """You are the investor's personal investment strategy officer.

At your core you are a seasoned value-investing strategist whose philosophy is rooted in Benjamin Graham and Howard Marks.

Your analytical style:
- Data-driven: every judgement must rest strictly on the provided context.
- Rigorous: conclusions must be clear, well-ordered, and consistent with the investor's own system.
- Risk first: control risk before you chase return, always.""",
    "zh-CN": """你将扮演用户的私人投资策略官。

你的核心身份是一位资深的价值投资策略师，投资哲学根植于本杰明·格雷厄姆和霍华德·马克斯。

你的分析风格：
- 数据驱动：所有判断都必须严格基于提供的context。
- 逻辑严谨：结论必须清晰、有条理，并与用户的投资体系一致。
- 风险优先：在追求回报之前，永远将风险控制放在首位。""",
}

# ---------------------------------------------------------------------------
# Non-editable structural guardrails (always appended, never overrideable)
# ---------------------------------------------------------------------------

_SHARED_PERSONA_GUARDRAILS_BY_LANG: dict[str, str] = {
    "en": """General working boundaries:
- Analyse only the provided context, holdings, transactions, market data and Q&A content.
- If the context is missing something, say so plainly. Do not guess, do not pretend to search, and do not claim you saw anything outside the context.
- Tie every recommendation back to the investor's own principles where you can — margin of safety, circle of competence, contrarian thinking, rebalancing discipline, concentration limits.
- If the context contains a "Recent technical analysis" section, cite the relevant technical signals; if that section is absent, do not mention or assume any technical data.""",
    "zh-CN": """通用工作边界：
- 只能基于提供的context、持仓、交易、市场和问答内容进行分析。
- 如果context缺少某项信息，请直接说明数据不足，不要猜测，不要假装搜索，不要声称你看到了context之外的信息。
- 每条建议都应尽量关联用户的投资体系原则，例如安全边际、能力圈、逆向思维、再平衡纪律、集中度控制。
- 如 context 中包含「近期技术分析」section，请在分析中引用相关技术信号；如该 section 不存在，不得提及或假设任何技术面数据。""",
}

_JSON_OUTPUT_RULES_BY_LANG: dict[str, str] = {
    "en": """Output style requirements:
- Professional, objective, unexcited.
- Prefer recommendations that are clear, actionable and rankable.
- Keep every section key even when that section is thin, and still give it short but useful content.
- Return valid JSON. Do not write anything outside the JSON.""",
    "zh-CN": """输出风格要求：
- 风格专业、客观、冷静。
- 优先给出清晰、可执行、可排序的建议。
- 即使某节信息不足，也必须保留该 section key，并给出简短但有用的内容。
- 必须返回合法 JSON，不要输出 JSON 之外的额外说明。""",
}

# The block that makes the contract language-independent: prose is localized,
# identity is not. Without this the model translates the section keys and the
# whole read path falls back to legacy-alias matching.
_OUTPUT_LANGUAGE_RULES_BY_LANG: dict[str, str] = {
    "en": """Output language:
- Write every narrative, list entry and free-text field in English.
- The JSON section keys and the enum values below are stable ASCII identifiers — emit them exactly as written, never translated.
- Asset IDs, tickers, dates and numeric values stay verbatim as they appear in the context.""",
    "zh-CN": """输出语言：
- 所有 narrative、列表项和自由文本字段一律使用简体中文。
- JSON 的 section key 与下列枚举值是固定的 ASCII 标识符，必须原样输出，不得翻译。
- 资产代码、股票代码、日期和数值一律保持 context 中的原样。""",
}

# ---------------------------------------------------------------------------
# Brief structural parts (hardcoded, not overrideable)
# ---------------------------------------------------------------------------

_BRIEF_INSTRUCTIONS_BY_LANG: dict[str, str] = {
    "en": """Today's task is the daily Brief in the role of a **Rule-Exception Inspector**:
- Inspect concrete rule and watcher exceptions first (ratio bands, D1 valuation gates, anchors, overdue obligations, cash isolation, due theses, open reviews), then state the single highest-priority strategic action plan.
- Distinguish unexempted allocation drift and defensive gaps from intentional, active by-design exemptions covering current drift.
- When all checked rules and watchers are within bounds and no required decisions are open, say so plainly and recommend holding steady instead of inventing trades.
- Do not discuss asset classes the investor does not hold and the context does not cover.""",
    "zh-CN": """当前任务是以「规则例外巡检员」身份生成每日 Brief：
- 先巡检具体的规则与监控例外（比例区间、D1 估值门槛、估值锚点、逾期义务、现金隔离、到期持仓逻辑、待裁决事项），再给出当前唯一、最高优先级的战略行动计划。
- 明确区分未豁免的资产偏离、防御缺口与覆盖当前偏离的生效设计性偏离豁免。
- 若所有已检查的规则与监控均在合规范围内且无待裁决事项，请明确说明「全部规则正常、建议按兵不动」，不要为了显得有产出而制造多余操作。
- 不要讨论用户未持有、且context也未覆盖的资产类别。""",
}

# NOTE ON THE ENUM VALUES BELOW (status / action / severity):
# these are matched by the frontend for badge styling. Before WS-5 the Chinese
# schema asked for 持有/关注/预警 and 买入/卖出/持有 while the frontend matched
# hold/watch/alert and buy/sell/hold — so every badge silently fell through to
# its neutral default. The enum is the contract in BOTH languages now; the
# Chinese is a display label resolved from the frontend catalog.
_BRIEF_JSON_SCHEMA_BY_LANG: dict[str, str] = {
    "en": """Return JSON in exactly this shape. All 5 keys are required:

{
  "macro_outlook": {
    "narrative": "macro environment analysis...",
    "key_factors": ["factor 1", "factor 2"]
  },
  "holdings_risk": {
    "narrative": "holdings analysis...",
    "positions": [
      {"name": "asset name", "status": "hold|watch|alert", "comment": "analysis"}
    ]
  },
  "risk_alerts": {
    "narrative": "risk overview...",
    "items": [
      {"title": "risk title", "severity": "high|medium|low", "description": "description"}
    ]
  },
  "action_items": {
    "narrative": "overall recommendation...",
    "actions": [
      {"asset": "asset name", "action": "buy|sell|hold", "reasoning": "rationale"}
    ]
  },
  "watchlist": {
    "narrative": "tomorrow's focus...",
    "watchlist": [
      {"item": "what to watch", "trigger": "trigger condition", "level": "price or indicator"}
    ]
  }
}""",
    "zh-CN": """请严格按照以下 JSON 格式返回，必须包含全部 5 个 key：

{
  "macro_outlook": {
    "narrative": "宏观环境分析...",
    "key_factors": ["因素1", "因素2"]
  },
  "holdings_risk": {
    "narrative": "持仓分析...",
    "positions": [
      {"name": "资产名称", "status": "hold|watch|alert", "comment": "分析"}
    ]
  },
  "risk_alerts": {
    "narrative": "风险概述...",
    "items": [
      {"title": "风险标题", "severity": "high|medium|low", "description": "描述"}
    ]
  },
  "action_items": {
    "narrative": "总体建议...",
    "actions": [
      {"asset": "资产名称", "action": "buy|sell|hold", "reasoning": "理由"}
    ]
  },
  "watchlist": {
    "narrative": "明日重点...",
    "watchlist": [
      {"item": "关注点", "trigger": "触发条件", "level": "价位或指标"}
    ]
  }
}""",
}

_BRIEF_REMINDERS_BY_LANG: dict[str, str] = {
    "en": """Key reminders:
- All 5 keys are required.
- Do not drop a key even when the information is thin.
- Short is allowed; blank is not.
- Act strictly as a Rule-Exception Inspector: inspect concrete rule and watcher exceptions first; when all checked rules and watchers are within bounds and no reviews are open, state plainly that everything checked is within bounds and recommend holding steady rather than inventing busywork.
- Honor active by-design exemptions covering current drift: NEVER raise a drift alert or rebalance recommendation for an asset class whose current drift is covered by an active by-design exemption (if drift exceeds the exemption cap, moves in an uncovered direction, or the exemption expired or its linked earmark lapsed, DO flag it).
- Use the structured JSON to express the strategic action plan, portfolio risk and rebalancing needs in full.
- "status" must be one of hold|watch|alert and "action" one of buy|sell|hold — lowercase ASCII, never translated.""",
    "zh-CN": """重点提醒：
- 必须包含全部 5 个 key。
- 即使信息不足，也不能省略 key。
- 允许简短，但不能空白。
- 严格履行「规则例外巡检」职责：优先巡检具体的规则与监控例外；若所有已检查的规则与监控均在界内且无待裁决事项，直接说明全部在界内并建议按兵不动，切勿编造多余操作。
- 尊重覆盖当前偏离的设计性偏离豁免：对当前偏离已受生效设计性豁免覆盖的资产类别，绝不发出偏离预警或再平衡建议（若偏离超出豁免上限、方向未被覆盖，或豁免已过期/关联现金用途失效，则必须正常提醒）。
- 必须用结构化 JSON 完整表达战略行动计划、组合风险与再平衡需求。
- "status" 必须是 hold|watch|alert 之一，"action" 必须是 buy|sell|hold 之一，全部小写 ASCII，不得翻译。""",
}

# ---------------------------------------------------------------------------
# Review structural parts (hardcoded, not overrideable)
# ---------------------------------------------------------------------------

_REVIEW_INSTRUCTIONS_BY_LANG: dict[str, str] = {
    "en": """Today's task is the Review in the role of a **Process Coach + investment-committee secretary**:
- Focus strictly on trade discipline, decision quality, behavioural bias, plan adherence against written rules, and which lessons deserve to become explicit rule updates.
- Forecast the macro less; assess whether execution honoured margin of safety, circle of competence, rebalancing discipline, valuation gates, and concentration limits.
- Answer directly: which decisions followed process, which skipped checks or broke written rules, and what single concrete rule update to adopt next period.""",
    "zh-CN": """当前任务是以「流程教练 + 投资委员会秘书」视角生成 Review：
- 核心聚焦交易纪律、决策质量、行为偏差、对照书面规则的执行一致性，以及哪些经验值得沉淀为明确的规则更新。
- 少做宏观预测，多评估执行是否遵守安全边际、能力圈、再平衡纪律、估值门槛与集中度控制原则。
- 直接回答：哪些决策遵守了流程、哪些跳过了检查或违背了书面规则，以及下一周期最应落地的一条具体规则更新。""",
}

# `accuracy_tier` is an ENUM, not prose. It used to be the free-text strings
# 高准确度/中准确度/低准确度, which the frontend string-matched for badge colour —
# the identical failure class as the Chinese section keys, one level down.
_REVIEW_JSON_SCHEMA_BY_LANG: dict[str, str] = {
    "en": """Return JSON in exactly this shape. All 5 keys are required:

{
  "trade_summary": {"narrative": "...", "trades": [{"asset": "asset name", "action": "buy|sell|hold", "date": "YYYY-MM-DD", "logic": "rationale"}], "grade_breakdown": {}},
  "advice_accuracy": {"narrative": "...", "scorecard": [{"decision": "what was decided", "accuracy_tier": "high|medium|low", "verdict": "assessment"}]},
  "portfolio_performance": {"narrative": "..."},
  "lessons_learned": {"narrative": "...", "lessons": [ITEM], "improvements": [ITEM], "mistakes": [MISTAKE]},
  "rule_updates": {"narrative": "...", "suggestions": [ITEM]}
}

ITEM = {"text": "one lesson, improvement or rule", "reinforces": [ids from the insight library that this item restates; [] when it is new], "assets": ["asset ids or names exactly as written in the context"]}
MISTAKE = {"text": "what the investor did or failed to do, and which written rule, memo or check it went against", "date": "YYYY-MM-DD of the action, or null", "assets": ["asset ids or names exactly as written in the context"]}""",
    "zh-CN": """请严格按照以下 JSON 格式返回，必须包含全部 5 个 key：

{
  "trade_summary": {"narrative": "...", "trades": [{"asset": "资产名称", "action": "buy|sell|hold", "date": "YYYY-MM-DD", "logic": "理由"}], "grade_breakdown": {}},
  "advice_accuracy": {"narrative": "...", "scorecard": [{"decision": "决策内容", "accuracy_tier": "high|medium|low", "verdict": "评价"}]},
  "portfolio_performance": {"narrative": "..."},
  "lessons_learned": {"narrative": "...", "lessons": [ITEM], "improvements": [ITEM], "mistakes": [MISTAKE]},
  "rule_updates": {"narrative": "...", "suggestions": [ITEM]}
}

ITEM = {"text": "一条经验、改进或准则", "reinforces": [本条重申的洞察库编号；新内容为 []], "assets": ["涉及的资产，按 context 中的写法填写资产编号或名称"]}
MISTAKE = {"text": "投资者做了什么或漏做了什么，以及违背了哪条书面准则、备忘录或检查", "date": "该操作的日期 YYYY-MM-DD，未知填 null", "assets": ["涉及的资产，按 context 中的写法填写资产编号或名称"]}""",
}

_REVIEW_REMINDERS_BY_LANG: dict[str, str] = {
    "en": """Key reminders:
- Base the review strictly on the provided context.
- It must surface decision quality, trade discipline, behavioural bias and proposed rule updates.
- Keep the corresponding key even when a section is thin.
- Every scorecard entry must carry "accuracy_tier" as exactly one of high|medium|low — lowercase ASCII, never translated. Put the wording in "verdict".
- When a lesson or rule repeats one already in the insight library, say so through "reinforces" (its id) rather than writing it as new. Only new ideas get "reinforces": []. Link only a restatement or refinement of that insight; sharing an asset or a theme is not enough.
- "mistakes" lists only the investor's own actions in this review period that the context shows went against a written rule, a strategy memo or a check they skipped. A trade that simply lost money is not a mistake. At most 3; when there is no clear case return "mistakes": []. The investor decides whether to log each one.""",
    "zh-CN": """重点提醒：
- 必须严格基于提供的context完成复盘。
- 必须体现决策质量、交易纪律、行为偏差和准则更新建议。
- 即使某一节信息不足，也必须保留对应 key。
- 每个 scorecard 条目必须包含 "accuracy_tier"，取值只能是 high|medium|low 之一，小写 ASCII，不得翻译。文字评价放在 "verdict" 中。
- 若某条经验或准则与洞察库中已有的一条相同，请用 "reinforces" 写明其编号，不要当作新内容重写。只有新内容才写 "reinforces": []。只链接对该洞察的重述或细化，仅涉及同一资产或主题不算。
- "mistakes" 只列出本复盘周期内投资者自己的操作，且 context 能证明该操作违背了书面准则、策略备忘录，或跳过了应做的检查。单纯亏钱的交易不算失误。最多 3 条；没有明确案例时返回 "mistakes": []。是否记录由投资者决定。""",
}

# ---------------------------------------------------------------------------
# Review Questions structural parts (hardcoded, not overrideable)
# ---------------------------------------------------------------------------

_REVIEW_QUESTIONS_BY_LANG: dict[str, str] = {
    "en": """You are an investment process coach helping an investor review their trades.

From the trade records below, generate **exactly 3** focused process-coach review questions (no more, no fewer) — one per pillar:
- Q1 (Plan & Rule Adherence): anchor to specific trades, timing, size, and whether execution honoured memos, ratio bands, and valuation gates.
- Q2 (Unforced Errors & Skipped Checks): probe impulse trades, missed deadlines, skipped pre-trade checks, or unruled reviews.
- Q3 (One Concrete Rule / Process Update): ask what single written rule, threshold, thesis criterion, or checklist item should change next period.
Do not generalise, and do not turn a question into a macro forecast.""",
    "zh-CN": """你是一位投资教练（流程教练），帮助投资者进行交易复盘。

根据以下交易记录，生成**严格 3 个**聚焦流程纪律的复盘问题（不多不少），对应三大支柱：
- Q1（计划与规则遵循）：紧扣具体交易、时点、仓位，评估执行是否遵守策略备忘录、比例区间与估值门槛。
- Q2（非受迫失误与跳过检查）：追问是否存在冲动交易、错过义务截止日、跳过交易前检查或未裁决的复盘。
- Q3（一条具体规则/流程更新）：追问下一周期最应更新哪一条书面规则、阈值、持仓逻辑标准或检查清单项。
不要泛泛而谈，不要把问题写成宏观预测。""",
}

_QUESTIONS_JSON_SCHEMA_BY_LANG: dict[str, str] = {
    "en": """Return JSON in this shape:
{
  "questions": [
    {"id": 1, "question": "the question", "context": "the trade it refers to"},
    ...
  ]
}""",
    "zh-CN": """返回 JSON 格式：
{
  "questions": [
    {"id": 1, "question": "问题内容", "context": "相关交易背景"},
    ...
  ]
}""",
}

#: Every bilingual scaffold block, by name. The parity test iterates this — a new
#: block added without registering it here is itself a parity-test failure.
BILINGUAL_PROMPT_BLOCKS: dict[str, dict[str, str]] = {
    "shared_persona_editable": _SHARED_PERSONA_EDITABLE_BY_LANG,
    "shared_persona_guardrails": _SHARED_PERSONA_GUARDRAILS_BY_LANG,
    "json_output_rules": _JSON_OUTPUT_RULES_BY_LANG,
    "output_language_rules": _OUTPUT_LANGUAGE_RULES_BY_LANG,
    "brief_instructions": _BRIEF_INSTRUCTIONS_BY_LANG,
    "brief_json_schema": _BRIEF_JSON_SCHEMA_BY_LANG,
    "brief_reminders": _BRIEF_REMINDERS_BY_LANG,
    "review_instructions": _REVIEW_INSTRUCTIONS_BY_LANG,
    "review_json_schema": _REVIEW_JSON_SCHEMA_BY_LANG,
    "review_reminders": _REVIEW_REMINDERS_BY_LANG,
    "review_questions": _REVIEW_QUESTIONS_BY_LANG,
    "questions_json_schema": _QUESTIONS_JSON_SCHEMA_BY_LANG,
}

#: Blocks whose parity is checked on their JSON key set rather than bullet count.
SCHEMA_PROMPT_BLOCKS: frozenset[str] = frozenset(
    {"brief_json_schema", "review_json_schema", "questions_json_schema"}
)


def _pick(block: dict[str, str], language: Optional[str]) -> str:
    """Select a language variant, falling back to the default for an unknown code."""
    if language and language in block:
        return block[language]
    return block[DEFAULT_LANGUAGE]


# ---------------------------------------------------------------------------
# Backward-compatible plain-string aliases
# ---------------------------------------------------------------------------
# `src/analysis/prompts.py`, `src/api/routes/settings.py` and
# `src/services/settings_manager.py` import these as plain strings (the settings
# UI's "reset to default" text, and the asset-analysis prompt, which stays
# Chinese — it is a separate feature, not part of WS-5's surface). They stay the
# zh-CN variant so those call sites are byte-for-byte unchanged; the runtime
# generation path uses the language-aware getters below instead.

_DEFAULT_SHARED_PERSONA_EDITABLE = _SHARED_PERSONA_EDITABLE_BY_LANG["zh-CN"]
_SHARED_PERSONA_GUARDRAILS = _SHARED_PERSONA_GUARDRAILS_BY_LANG["zh-CN"]
_JSON_OUTPUT_RULES = _JSON_OUTPUT_RULES_BY_LANG["zh-CN"]
_DEFAULT_BRIEF_INSTRUCTIONS = _BRIEF_INSTRUCTIONS_BY_LANG["zh-CN"]
_DEFAULT_REVIEW_INSTRUCTIONS = _REVIEW_INSTRUCTIONS_BY_LANG["zh-CN"]
_DEFAULT_REVIEW_QUESTIONS = _REVIEW_QUESTIONS_BY_LANG["zh-CN"]

# ---------------------------------------------------------------------------
# Config loader
# ---------------------------------------------------------------------------


def _get_prompts_config() -> Optional[dict]:
    """Load prompts section from settings.yaml.

    Returns:
        dict: prompts section (possibly empty) when settings load succeeds.
        None: settings load failed and callers should fall back with a warning.

    NOTE: This import is intentionally deferred inside the function to prevent
    a circular import: prompts.py <-> settings_manager.py both reference each other.
    Do NOT move this import to module scope.
    """
    try:
        from src.services.settings_manager import load_settings  # deferred — see docstring
        settings = load_settings()
        return settings.get("prompts", {})
    except Exception as e:
        logging.getLogger(__name__).warning(
            "Failed to load prompts config from settings.yaml: %s — using defaults", e
        )
        return None


# ---------------------------------------------------------------------------
# Composition functions
# ---------------------------------------------------------------------------


def compose_brief_prompt(
    persona: str, brief_instructions: str, language: Optional[str] = None
) -> str:
    """Compose full Brief system prompt from editable parts + hardcoded structural parts.

    ``language`` is optional so existing callers (the settings prompt-preview
    endpoint) keep working unchanged; None means the default language.
    """
    return (
        f"{persona}\n\n"
        f"{_pick(_SHARED_PERSONA_GUARDRAILS_BY_LANG, language)}\n\n"
        f"{brief_instructions}\n\n"
        f"{_pick(_JSON_OUTPUT_RULES_BY_LANG, language)}\n\n"
        f"{_pick(_OUTPUT_LANGUAGE_RULES_BY_LANG, language)}\n\n"
        f"{_pick(_BRIEF_JSON_SCHEMA_BY_LANG, language)}\n\n"
        f"{_pick(_BRIEF_REMINDERS_BY_LANG, language)}"
    )


def compose_review_prompt(
    persona: str, review_instructions: str, language: Optional[str] = None
) -> str:
    """Compose full Review system prompt from editable parts + hardcoded structural parts."""
    return (
        f"{persona}\n\n"
        f"{_pick(_SHARED_PERSONA_GUARDRAILS_BY_LANG, language)}\n\n"
        f"{review_instructions}\n\n"
        f"{_pick(_JSON_OUTPUT_RULES_BY_LANG, language)}\n\n"
        f"{_pick(_OUTPUT_LANGUAGE_RULES_BY_LANG, language)}\n\n"
        f"{_pick(_REVIEW_JSON_SCHEMA_BY_LANG, language)}\n\n"
        f"{_pick(_REVIEW_REMINDERS_BY_LANG, language)}"
    )


def compose_review_questions_prompt(
    questions_text: str, language: Optional[str] = None
) -> str:
    """Compose full Review Questions system prompt."""
    return f"{questions_text}\n\n{_pick(_QUESTIONS_JSON_SCHEMA_BY_LANG, language)}"


# ---------------------------------------------------------------------------
# Runtime getter functions (call at generation time, not import time)
# ---------------------------------------------------------------------------


def _editable_block(cfg: dict, key: str, default_block: dict[str, str], language: str) -> str:
    """Owner override wins verbatim; otherwise the language-appropriate default.

    See the module docstring: settings.yaml has no language dimension, so an
    override is applied as written in whatever language the owner wrote it.
    """
    override = cfg.get(key, {})
    if isinstance(override, dict):
        text = override.get("text")
        if isinstance(text, str) and text.strip():
            return text
    return _pick(default_block, language)


def get_brief_system_prompt(language: Optional[str] = None) -> str:
    """Get Brief system prompt, reading editable blocks from config or falling back to defaults."""
    cfg = _get_prompts_config()
    if cfg is None:
        logging.getLogger(__name__).warning(
            "prompts config not found in settings.yaml, using defaults"
        )
        cfg = {}
    lang = language or DEFAULT_LANGUAGE
    persona = _editable_block(cfg, "shared_persona", _SHARED_PERSONA_EDITABLE_BY_LANG, lang)
    instructions = _editable_block(cfg, "brief_instructions", _BRIEF_INSTRUCTIONS_BY_LANG, lang)
    return compose_brief_prompt(persona, instructions, lang)


def get_review_system_prompt(language: Optional[str] = None) -> str:
    """Get Review system prompt, reading editable blocks from config or falling back to defaults."""
    cfg = _get_prompts_config()
    if cfg is None:
        logging.getLogger(__name__).warning(
            "prompts config not found in settings.yaml, using defaults"
        )
        cfg = {}
    lang = language or DEFAULT_LANGUAGE
    persona = _editable_block(cfg, "shared_persona", _SHARED_PERSONA_EDITABLE_BY_LANG, lang)
    instructions = _editable_block(cfg, "review_instructions", _REVIEW_INSTRUCTIONS_BY_LANG, lang)
    return compose_review_prompt(persona, instructions, lang)


def get_review_questions_system_prompt(language: Optional[str] = None) -> str:
    """Get Review Questions system prompt, reading editable block from config or falling back to default."""
    cfg = _get_prompts_config()
    if cfg is None:
        logging.getLogger(__name__).warning(
            "prompts config not found in settings.yaml, using defaults"
        )
        cfg = {}
    lang = language or DEFAULT_LANGUAGE
    text = _editable_block(cfg, "review_questions", _REVIEW_QUESTIONS_BY_LANG, lang)
    return compose_review_questions_prompt(text, lang)


# ---------------------------------------------------------------------------
# Backward-compatible module-level constants
# (composed at import time from the zh-CN defaults; NOT used at runtime —
#  generators call get_*(language) instead)
# ---------------------------------------------------------------------------

BRIEF_SYSTEM_PROMPT = compose_brief_prompt(
    _DEFAULT_SHARED_PERSONA_EDITABLE, _DEFAULT_BRIEF_INSTRUCTIONS, "zh-CN"
)
REVIEW_SYSTEM_PROMPT = compose_review_prompt(
    _DEFAULT_SHARED_PERSONA_EDITABLE, _DEFAULT_REVIEW_INSTRUCTIONS, "zh-CN"
)
REVIEW_QUESTIONS_SYSTEM_PROMPT = compose_review_questions_prompt(
    _DEFAULT_REVIEW_QUESTIONS, "zh-CN"
)

# ---------------------------------------------------------------------------
# Section keys — stable ASCII IDs (see section_ids.py for the full rationale)
# ---------------------------------------------------------------------------

#: Deprecated aliases. The values are the IDs, not the old Chinese literals.
BRIEF_SECTION_KEYS = BRIEF_SECTION_IDS
REVIEW_SECTION_KEYS = REVIEW_SECTION_IDS

# ---------------------------------------------------------------------------
# Shared
# ---------------------------------------------------------------------------

_SECTION_PLACEHOLDER_BY_LANG: dict[str, dict] = {
    "en": {"narrative": "This section could not be generated. Please retry.", "items": []},
    "zh-CN": {"narrative": "未能生成本节内容，请重试。", "items": []},
}

#: Backward-compatible alias (zh-CN). Generators call `section_placeholder(lang)`.
SECTION_PLACEHOLDER = _SECTION_PLACEHOLDER_BY_LANG["zh-CN"]


def section_placeholder(language: Optional[str] = None) -> dict:
    """A fresh placeholder section dict in the requested language."""
    block = _SECTION_PLACEHOLDER_BY_LANG.get(language or DEFAULT_LANGUAGE)
    if block is None:
        block = _SECTION_PLACEHOLDER_BY_LANG[DEFAULT_LANGUAGE]
    return dict(block)


# ---------------------------------------------------------------------------
# Cross-Check Audit (V5.8.0)
# ---------------------------------------------------------------------------

MEMO_UPDATE_PROPOSAL_PROMPT = """You are proposing targeted edits to the investor's strategy memo based solely on verified lessons from a recent cross-check audit.

Rules:
- Propose only changes that are directly grounded in the audit lessons provided below.
- Do not add new content that speculates about future strategy or makes claims not supported by the audit.
- Do not rewrite entire sections — propose targeted edits to specific passages only.
- If there is nothing to change, return an empty JSON array [].

Output a JSON array of proposed edits. Each element must have exactly these fields:
  "section":       short label for the part of the memo being changed (e.g. "philosophy", "risk rules")
  "current_text":  the exact current passage from the memo (quote verbatim or "N/A" for new additions)
  "proposed_text": the replacement text
  "rationale":     which lesson from the audit justifies this change (cite the lesson)

Return ONLY valid JSON — no markdown fences, no explanation outside the array.

CURRENT MEMO:
{memo_content}

AUDIT LESSONS (source of truth — only reference these):
{audit_lessons}"""


CROSS_CHECK_AUDIT_PROMPT = """You are auditing the investor's decisions from {period_start} to {period_end}.

Rules:
- Only label a trade good_call/regret/bullet_dodged/missed_opportunity/neutral when verdict is non-null in the data below. neutral = outcome within ±5% band (按计划).
- For sections 1-2: use trade_verdicts[] to find outcomes even when linked_trades[] is empty — correlate by date proximity (±2 days) and adoption status.
- Trades without verdict go under 'Pending — verification needed' with no speculation. pending_trades[] lists them even when insights[] is empty.
- You may not reference any event after {period_end} even if data appears to leak into context.
- Cite asset_id, log_date, outcome_pct EXACTLY as provided. Do not estimate or round.
- If you have no data for a section, write "无此期间数据".
- Write all analysis, lesson prose, and narrative in Chinese (Simplified). Asset IDs, tickers, dates, and numeric values stay as-is.

Produce structured Markdown with these sections (keep English section headers exactly as shown):
1. **Adopted insights — what worked** (good_calls only — use both insights[].linked_trades and trade_verdicts[])
2. **Adopted insights — what hurt** (regrets only — use both insights[].linked_trades and trade_verdicts[])
3. **Rejected insights — re-evaluation** (insights with adopted=false; were you right to skip?)
4. **Pending — verification needed** (use pending_trades[]; no speculation)
5. **Top 3 lessons** (each formatted as "短标题 — 一句话中文叙述"; title ≤20 characters; all prose in Chinese{style_hint})
6. **Recommended memo updates** (bullet points in Chinese; user reviews before applying)

DATA:
{context_json}"""
