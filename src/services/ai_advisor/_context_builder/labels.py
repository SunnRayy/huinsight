"""Bilingual labels and language fallback for the rendered context blocks."""

from __future__ import annotations

from typing import Any, Optional

from src.services.ai_advisor._context_builder import facade
from src.services.ai_advisor.fx_context import CURRENCY_LABELS

# ---------------------------------------------------------------------------
# Language handling for rendered context block headers/labels (Round 5 #6)
# ---------------------------------------------------------------------------
# Every block header and fixed label emitted into the LLM context text used to
# be a literal Chinese string with no language handling at all — so an
# English-UI "Preview Context" still showed `## 投资者画像` etc. This mirrors
# prompts.py's bilingual scaffold (a dict per label, "zh-CN"/"en" siblings in
# the same literal so an edit to one sits next to the other in the diff), but
# stays local to this module: it is a pure text-scaffolding concern, not the
# narrative output language contract prompts.py owns.
#
# Data VALUES (asset names, holdings, memo bodies, numbers) are NEVER
# translated here — only the fixed scaffolding around them.
#
# `_DEFAULT_CONTEXT_LANGUAGE` is deliberately "zh-CN", not
# `section_ids.DEFAULT_LANGUAGE` ("en"): this module predates language
# support, every existing caller and stored `context_config_json` assumed
# Chinese output, so `language=None` (or an unrecognised code) must keep
# producing byte-identical text — nothing already generated or under test
# silently changes.
_DEFAULT_CONTEXT_LANGUAGE = "zh-CN"

_LABELS: dict[str, dict[str, str]] = {
    "minutes_ago": {"zh-CN": "{n}分钟前", "en": "{n} minutes ago"},
    "hours_ago": {"zh-CN": "{n}小时前", "en": "{n} hours ago"},

    "investor_profile_header": {"zh-CN": "## 投资者画像", "en": "## Investor Profile"},
    "investor_label": {"zh-CN": "- 投资者：{name}", "en": "- Investor: {name}"},
    "goal_label": {"zh-CN": "- 目标：{value}", "en": "- Goal: {value}"},
    "risk_tolerance_label": {"zh-CN": "- 风险承受：{value}", "en": "- Risk Tolerance: {value}"},
    "horizon_label": {"zh-CN": "- 期限：{value}", "en": "- Horizon: {value}"},
    "core_weakness_label": {"zh-CN": "- 核心弱点：{value}", "en": "- Core Weakness: {value}"},
    "risk_profile_label": {"zh-CN": "- 风险画像：{value}", "en": "- Risk Profile: {value}"},
    "allocation_join_sep": {"zh-CN": "，", "en": ", "},
    "target_allocation_label": {"zh-CN": "- 目标配置：{value}", "en": "- Target Allocation: {value}"},
    "allocation_logic_label": {"zh-CN": "- 配置逻辑：{value}", "en": "- Allocation Logic: {value}"},

    "ai_insights_header": {"zh-CN": "## AI洞察沉淀", "en": "## AI Insights"},
    "insight_status_validated": {"zh-CN": "已验证", "en": "Validated"},
    "insight_status_principle": {"zh-CN": "原则", "en": "Principle"},

    "portfolio_header": {"zh-CN": "## 当前资产配置", "en": "## Current Asset Allocation"},
    "no_holdings_data": {"zh-CN": "- 暂无持仓数据", "en": "- No holdings data available"},
    "portfolio_unavailable": {
        "zh-CN": "## 当前资产配置\n\n- 数据暂不可用",
        "en": "## Current Asset Allocation\n\n- Data temporarily unavailable",
    },
    "largest_drift_header": {"zh-CN": "\n### 偏离最大的配置", "en": "\n### Largest Allocation Drift"},
    "drift_line": {
        "zh-CN": "- {class_name}: 当前{current_pct:.1f}% vs 目标{target_pct:.1f}% (偏离{drift_pct:.1f}%)",
        "en": "- {class_name}: current {current_pct:.1f}% vs target {target_pct:.1f}% (drift {drift_pct:.1f}%)",
    },
    "drift_exempt_tag": {
        "zh-CN": " [设计性偏离豁免]",
        "en": " [by-design exemption]",
    },
    "holdings_detail_header": {"zh-CN": "\n### 持仓明细", "en": "\n### Holdings Detail"},
    "holdings_table_header": {
        "zh-CN": "| 资产 | 市值({R}) | 累计盈亏 | 浮动盈亏率(÷剩余成本) | 累计收益率(÷累计投入) | 权重% |",
        "en": "| Asset | Market Value ({R}) | Lifetime P&L | Unrealized % (on cost) | Lifetime % (on invested) | Weight % |",
    },

    "loss_reviews_line": {
        "zh-CN": "\n- 亏损复盘：{overdue} 项逾期未裁决，{recheck} 项裁决已到复核日",
        "en": "\n- Loss reviews: {overdue} open review(s) overdue, {recheck} ruling(s) due for re-check",
    },

    "performance_header": {"zh-CN": "## 绩效与风险指标", "en": "## Performance & Risk Metrics"},

    "market_header": {"zh-CN": "## 市场情绪", "en": "## Market Sentiment"},
    "strategy_header": {"zh-CN": "## 策略备忘", "en": "## Strategy Memos"},
    "review_memos_header": {
        "zh-CN": "## 复盘期间生效的策略备忘（交易依据）",
        "en": "## Strategy memos in force during the review period (the plan the trades executed)",
    },
    "review_memo_in_force_at_start": {"zh-CN": "期初生效", "en": "in force at period start"},
    "review_memo_issued_in_period": {"zh-CN": "期内发布", "en": "issued in period"},
    "review_memo_linked_by_trade": {"zh-CN": "交易关联", "en": "linked by a trade"},
    "no_body": {"zh-CN": "(无正文)", "en": "(no content)"},

    "transactions_header": {"zh-CN": "## 近期交易", "en": "## Recent Transactions"},
    "tx_table_header_summary": {
        "zh-CN": "| 日期 | 资产 | 操作 | 数量 | 价格 | 评级 |",
        "en": "| Date | Asset | Action | Quantity | Price | Grade |",
    },
    "tx_table_header_detailed": {
        "zh-CN": "| 日期 | 资产 | 操作 | 数量 | 价格 | 金额 | 评级 |",
        "en": "| Date | Asset | Action | Quantity | Price | Amount | Grade |",
    },
    "tx_table_header_full": {
        "zh-CN": "| 日期 | 资产 | 操作 | 数量 | 价格 | 金额 | 评级 | 原因 | AI建议 | 验证 |",
        "en": "| Date | Asset | Action | Quantity | Price | Amount | Grade | Reason | AI Suggestion | Verification |",
    },

    "realtime_header": {"zh-CN": "## 实时市场指标", "en": "## Real-Time Market Indicators"},

    "valuation_header": {"zh-CN": "## 估值仪表盘\n", "en": "## Valuation Dashboard\n"},
    "valuation_note": {
        "zh-CN": "> ⚠️ 数据说明：以下估值数据来自系统快照，**仅供参考，非实时数据**。请务必结合最新市场信息交叉验证后再做决策。",
        "en": (
            "> ⚠️ Data note: the valuation data below comes from a system "
            "snapshot, **for reference only, not real-time**. Always cross-check "
            "against current market information before deciding."
        ),
    },
    "valuation_table_header": {
        "zh-CN": "| 资产 | 类型 | 当前估值 | 历史%位 | 信号 | 更新日期 |",
        "en": "| Asset | Type | Current Valuation | Historical %ile | Signal | Updated |",
    },

    "technical_score": {"zh-CN": "评分{value}/100", "en": "Score {value}/100"},
    "technical_volume": {"zh-CN": "量能={value}", "en": "Volume={value}"},
    "technical_support": {"zh-CN": "支撑={value}", "en": "Support={value}"},
    "technical_resistance": {"zh-CN": "阻力={value}", "en": "Resistance={value}"},
    "technical_header": {"zh-CN": "## 近期技术分析\n", "en": "## Recent Technical Analysis\n"},

    "context_unavailable_fallback": {
        "zh-CN": "（持仓和市场数据暂不可用。请仅说明数据不足，不要编造分析。）",
        "en": (
            "(Holdings and market data are currently unavailable. State that data "
            "is insufficient rather than fabricating analysis.)"
        ),
    },
}


def _resolve_context_language(language: Optional[str]) -> str:
    """Normalize to a supported context-scaffolding language.

    Unlike ``language_resolver.resolve_language`` (which reads the
    request/user_profile/settings precedence for the LLM's own narrative
    output language), this is a pure fallback for the FIXED scaffolding this
    module renders: an unrecognised or missing code keeps the pre-existing
    Chinese output rather than guessing.
    """
    f = facade()
    if language in f.SUPPORTED_LANGUAGES:
        return language
    return f._DEFAULT_CONTEXT_LANGUAGE


def use_language(builder: Any, language: Optional[str]) -> None:
    """Set the scaffolding language on a ContextBuilder (or a test stand-in).

    Callers use this instead of the constructor so a substitute class without
    a ``language`` parameter still works; the code is normalized here.
    """
    f = facade()
    builder._language = f._resolve_context_language(language)


_LABELS.update(CURRENCY_LABELS)


def _label(key: str, language: str) -> str:
    f = facade()
    variants = f._LABELS[key]
    return variants.get(language) or variants[f._DEFAULT_CONTEXT_LANGUAGE]
