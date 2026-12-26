"""Quarterly North Star Scenario Pack (quarterly_north_star)."""
from __future__ import annotations

import json
from datetime import date
from typing import Any, List

from src.services import advisor_pages, advisor_strategy
from src.services.ai_advisor.context_money import Money
from src.services.compass_allocation import build_compass_allocation
from src.services.fx_effect import compute_fx_effect
from src.services.investment_returns import build_investment_returns
from src.services.investment_risk import build_investment_risk
from src.services.money.reporting import ReportingContext
from src.services.north_star import north_star_panel
from src.services.portfolio_semantics_in_r import summary_semantics_in_r
from src.services.scenario_packs._common import (
    fmt_fx_currency_effect,
    fmt_money,
    fmt_num,
    fmt_pct,
    md_table,
    pack_header,
    run_section,
    tr,
)
from src.services.watchers._common import table_exists


def render_quarterly_pack(
    db: Any,
    *,
    language: str,
    ctx: ReportingContext,
    today: date,
) -> str:
    money = Money(ctx, language)
    lines = pack_header(
        db,
        pack_id="quarterly_north_star",
        title_en="Huinsight Scenario Pack — Quarterly North Star",
        title_zh="Huinsight 场景上下文包 — 季度北极星包",
        language=language,
        ctx=ctx,
        as_of=today,
    )

    # 1. Portfolio Headline & Allocation Drift
    lines.append(f"## 1. {tr(language, 'Portfolio Headline & Allocation Alignment', '组合概览与资产配置偏离')}")

    def _sec_portfolio() -> List[str]:
        summary = summary_semantics_in_r(db, False, ctx)
        reasons = summary.get("reasons") or {}
        out = [
            f"- {tr(language, 'Snapshot Date', '快照日期')}: {summary.get('snapshot_date') or '—'} "
            f"({summary.get('asset_count', 0)} {tr(language, 'assets', '项资产')})",
            f"- {tr(language, 'Net Worth (Rebalanceable)', '可再平衡净值')}: "
            f"{fmt_money(money, summary.get('net_worth'), reasons.get('net_worth_reason'))}",
            f"- {tr(language, 'Cost Basis', '成本基础')}: "
            f"{fmt_money(money, summary.get('total_cost_basis'), reasons.get('total_cost_basis_reason'))}",
            f"- {tr(language, 'Unrealized P&L', '浮动盈亏')}: "
            f"{fmt_money(money, summary.get('total_unrealized_pl'), reasons.get('total_unrealized_pl_reason'), signed=True)} "
            f"({fmt_pct(money, summary.get('unrealized_pl_pct'), reasons.get('unrealized_pl_pct_reason'))})",
            f"- {tr(language, 'Realized / Lifetime P&L', '已实现 / 累计盈亏')}: "
            f"{fmt_money(money, summary.get('total_realized_pl'), reasons.get('total_realized_pl_reason'), signed=True)} / "
            f"{fmt_money(money, summary.get('total_lifetime_pl'), reasons.get('total_lifetime_pl_reason'), signed=True)}",
        ]
        alloc_rows = build_compass_allocation(db, include_non_rebalanceable=False, include_pending=False, ctx=ctx)
        top_rows = [r for r in alloc_rows if isinstance(r, dict) and r.get("is_top_level")]
        align = advisor_strategy.allocation_vs_profile(db, today=today)
        exempt_by_cls = {
            c["class_name"]: c.get("by_design_exemption") for c in align.get("classes") or []
        }
        if top_rows:
            t_rows = []
            for r in top_rows:
                ex = exempt_by_cls.get(r["class_name"])
                ex_label = ex["reason_code"] if ex else "—"
                t_rows.append([
                    r["class_name"],
                    fmt_money(money, r.get("current_value"), r.get("current_pct_reason")),
                    fmt_pct(money, r.get("current_pct"), r.get("current_pct_reason")),
                    fmt_pct(money, r.get("target_pct")) if r.get("has_target") else "—",
                    fmt_pct(money, r.get("drift_pct"), signed=True) if r.get("has_target") else "—",
                    r.get("status") or "—",
                    ex_label,
                ])
            out.extend(["", *md_table(
                [tr(language, "Class", "资产类别"), tr(language, "Value", "市值"),
                 tr(language, "Actual %", "当前%"), tr(language, "Target %", "目标%"),
                 tr(language, "Drift", "偏离"), tr(language, "Status", "状态"),
                 tr(language, "By-Design Exemption", "有意偏离豁免")],
                t_rows,
            )])
        out.append("")
        return out

    lines.extend(run_section("portfolio_allocation", language, _sec_portfolio))

    # 2. North Star Panel
    lines.append(f"## 2. {tr(language, 'North Star Metrics', '北极星指标')}")

    def _sec_north_star() -> List[str]:
        panel = north_star_panel(db, ctx=ctx)
        contrib = panel.get("contributions") or {}
        tim = panel.get("time_in_market") or {}
        glide = panel.get("glide_path") or {}
        errors = panel.get("unforced_errors") or []
        out = [
            f"- {tr(language, 'Contributions YTD / Trailing 12m', '年内净投入 / 近12月净投入')}: "
            f"{fmt_money(money, contrib.get('ytd_sum'), contrib.get('unavailable_reason'))} / "
            f"{fmt_money(money, contrib.get('trailing_12m_sum'), contrib.get('unavailable_reason'))} "
            f"({tr(language, 'unclassified', '未分类')}: {contrib.get('unclassified_count', 0)})",
        ]
        if tim.get("insufficient_data"):
            out.append(f"- {tr(language, 'Time in Market', '在场时间')}: {tim.get('reason') or 'insufficient_data'}")
        else:
            ratio_pct = None if tim.get("ratio") is None else float(tim["ratio"]) * 100.0
            out.append(
                f"- {tr(language, 'Time in Market', '在场时间')}: "
                f"{fmt_pct(money, ratio_pct, digits=1)} "
                f"({tim.get('in_market_months')}/{tim.get('total_months')} months, floor {fmt_num(tim.get('band_floor_pct'))}%)"
            )
        headline = glide.get("headline") or {}
        assumptions = glide.get("assumptions") or {}
        target_val = assumptions.get("target")
        target_reason = assumptions.get("target_in_view_reason") or (
            "missing_rate" if target_val is None else None
        )
        out.extend([
            f"- {tr(language, 'Glide Path Current / Target', '目标净值当前 / 目标')}: "
            f"{fmt_money(money, assumptions.get('current_nw'), assumptions.get('current_nw_reason'))} / "
            f"{fmt_money(money, target_val, target_reason)}",
            f"- {tr(language, 'Projected Years to Target', '预计达成目标年限')}: "
            f"{fmt_num(headline.get('years_to_target'))} "
            f"({headline.get('scenario_used') or '—'}, run-rate status: {glide.get('run_rate_status') or '—'})",
            f"- {tr(language, 'Unforced Errors Logged', '已记录非受迫性失误')}: {len(errors)}",
        ])
        for err in errors[:5]:
            est_val = err.get("est_cost_in_view")
            est_reason = err.get("est_cost_in_view_reason")
            cost_str = "—" if est_val is None and est_reason is None else fmt_money(money, est_val, est_reason)
            out.append(f"  - {err.get('error_date')}: {err.get('description')} ({tr(language, 'est. cost', '估算成本')}: {cost_str})")
        out.append("")
        return out

    lines.extend(run_section("north_star", language, _sec_north_star))

    # 3. Returns, Risk & FX Effect
    lines.append(f"## 3. {tr(language, 'Multi-Horizon Returns, Risk & Currency Effect', '多周期收益、风险与汇率效应')}")

    def _sec_returns_risk() -> List[str]:
        ret_all = build_investment_returns(db, period="all_time", ctx=ctx)
        ret_12m = build_investment_returns(db, period="last_12m", ctx=ctx)
        risk = build_investment_risk(db, period="all_time", account_result=ret_all, ctx=ctx)
        fx_res = compute_fx_effect(db, period="all", today=today, ctx=ctx)
        fx_tot = fx_res.get("total") or {}
        out = [
            f"- {tr(language, 'All-Time TWR (Cum / Ann) & XIRR', '全周期 TWR（累计/年化）与 XIRR')}: "
            f"{fmt_pct(money, ret_all.get('twr_cumulative'), ret_all.get('twr_unavailable_reason'))} / "
            f"{fmt_pct(money, ret_all.get('twr_annualized'), ret_all.get('twr_unavailable_reason'))} / "
            f"{fmt_pct(money, ret_all.get('mwr_xirr'), ret_all.get('mwr_unavailable_reason'))}",
            f"- {tr(language, 'Last 12m TWR & XIRR', '近12个月 TWR 与 XIRR')}: "
            f"{fmt_pct(money, ret_12m.get('twr_cumulative'), ret_12m.get('twr_unavailable_reason'))} / "
            f"{fmt_pct(money, ret_12m.get('mwr_xirr'), ret_12m.get('mwr_unavailable_reason'))}",
            f"- {tr(language, 'Risk (Vol / Max DD / Sharpe / Sortino)', '风险指标（年化波动/最大回撤/夏普/索提诺）')}: "
            f"{fmt_pct(money, risk.get('volatility_annual'), risk.get('reason'))} / "
            f"{fmt_pct(money, risk.get('max_drawdown'), risk.get('reason'))} / "
            f"{fmt_num(risk.get('sharpe_ratio'))} / {fmt_num(risk.get('sortino_ratio'))}",
            f"- {tr(language, 'Currency Effect (All-Time)', '累计汇率效应')}: "
            f"{fmt_fx_currency_effect(money, fx_tot, language)} "
            f"({tr(language, 'price effect', '价格效应')}: "
            f"{fmt_money(money, fx_tot.get('price_effect'), fx_tot.get('price_reason'), signed=True)})",
            "",
        ]
        return out

    lines.extend(run_section("returns_and_risk", language, _sec_returns_risk))

    # 4. Decision Scoreboard & Recent Strategy Memos
    lines.append(f"## 4. {tr(language, '12-Month Decision Scoreboard & Strategy Memos', '近12个月决策记分牌与策略备忘录')}")

    def _sec_decisions_memos() -> List[str]:
        sb = advisor_pages.scoreboard(db, today=today, months=12)
        hr = sb.get("hit_rate") or {}
        by_v = sb.get("by_verdict") or {}
        out = [
            f"- {tr(language, 'Decision Hit Rate (12m)', '近12个月决策胜率')}: "
            f"{fmt_pct(money, hr.get('rate'), digits=1)} "
            f"(good_call={by_v.get('good_call', 0)}, regret={by_v.get('regret', 0)}, "
            f"bullet_dodged={by_v.get('bullet_dodged', 0)}, missed={by_v.get('missed_opportunity', 0)})",
        ]
        memos: List[tuple] = []
        if table_exists(db, "strategy_memos"):
            memos = db.execute(
                "SELECT memo_date, title, strategic_bias, key_directives "
                "FROM strategy_memos ORDER BY memo_date DESC, id DESC LIMIT 5"
            ).fetchall()
        if memos:
            out.append(f"- **{tr(language, 'Recent Strategy Memos', '近期策略备忘录')}**:")
            for m_date, m_title, m_bias, m_dir in memos:
                directives = m_dir
                if isinstance(directives, str):
                    try:
                        parsed = json.loads(directives)
                        directives = "; ".join(str(x) for x in parsed[:3]) if isinstance(parsed, list) else directives
                    except Exception:
                        pass
                elif isinstance(directives, list):
                    directives = "; ".join(str(x) for x in directives[:3])
                out.append(f"  - {m_date} | {m_title or 'Untitled'} ({m_bias or '—'}): {directives or '—'}")
        else:
            out.append(f"- {tr(language, 'Recent Strategy Memos: None recorded.', '近期策略备忘录：暂无记录。')}")
        out.append("")
        return out

    lines.extend(run_section("decisions_and_memos", language, _sec_decisions_memos))

    # 5. Quarterly Review Questions
    lines.append(f"## 5. {tr(language, 'Quarterly Strategy Review Questions', '季度战略复盘清单')}")
    lines.extend([
        f"1. {tr(language, 'Are savings contributions and time-in-market keeping the glide path on track?', '储蓄净投入与在场时间是否足以支撑目标净值路径？')}",
        f"2. {tr(language, 'Which unexempted allocation drifts or strategy directives need an updated memo or ratio band?', '哪些未豁免的配置偏离或策略指令需要更新备忘录或比例区间？')}",
        f"3. {tr(language, 'What patterns appear across recent unforced errors and decision verdicts?', '近期的非受迫性失误与决策评估暴露了哪些行为模式？')}",
        "",
    ])
    return "\n".join(lines)
