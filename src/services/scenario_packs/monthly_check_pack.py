"""Monthly Check Scenario Pack (monthly_check) wrapping get_monthly_check_snapshot."""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from src.services.ai_advisor.context_money import Money
from src.services.money.reporting import ReportingContext
from src.services.monthly_check import get_monthly_check_snapshot
from src.services.scenario_packs._common import (
    fmt_money,
    fmt_native,
    fmt_num,
    fmt_pct,
    md_table,
    pack_header,
    tr,
)


def _degraded(lang: str, section: str, failed: Dict[str, str]) -> List[str]:
    err = failed.get(section)
    if err:
        return [tr(lang, f"> [Degraded: {section} failed ({err})]", f"> [降级提示：{section} 失败（{err}）]"), ""]
    return [tr(lang, "_No data available._", "_暂无数据。_"), ""]


def render_monthly_check_pack(
    db: Any,
    *,
    language: str,
    ctx: ReportingContext,
    today: date,
    settings: Optional[Dict[str, Any]] = None,
) -> str:
    snap = get_monthly_check_snapshot(db, ctx=ctx, today=today, settings=settings)
    money = Money(ctx, language)
    failed = {f["section"]: f["error_type"] for f in snap.get("failed_sections") or []}
    summary = snap["checklist_summary"]

    lines = pack_header(
        db,
        pack_id="monthly_check",
        title_en="Huinsight Scenario Pack — Monthly Check",
        title_zh="Huinsight 场景上下文包 — 月检包",
        language=language,
        ctx=ctx,
        as_of=today,
    )

    def _cnt(value: Any, *sections: str) -> str:
        if value is not None:
            return str(value)
        is_failed = any(sec in failed for sec in sections) or (
            "decisions_queue" in sections and any(k.startswith("decisions_") for k in failed)
        )
        return money.unknown("section_failed" if is_failed else "unavailable")

    # 1. Readiness
    lines.append(f"## 1. {tr(language, 'Readiness & Checklist Summary', '就绪状态与月检摘要')}")
    blockers = ", ".join(summary.get("blocker_reasons") or []) or tr(language, "None", "无")
    lines.extend([
        f"- {tr(language, 'Overall Status', '总体状态')}: `{summary['overall_status']}`",
        f"- {tr(language, 'Data Ready', '数据就绪')}: `{summary['data_ready']}`",
        f"- {tr(language, 'Blockers', '阻塞项')}: {blockers}",
        f"- {tr(language, 'Ratio Actions / Exceptions / Unexempted Drifting', '比例动作 / 异常 / 未豁免偏离')}: "
        f"{_cnt(summary.get('ratio_actions_count'), 'ratio_management')} / "
        f"{_cnt(summary.get('ratio_exception_count'), 'ratio_management')} / "
        f"{_cnt(summary.get('unexempted_drifting_count'), 'ratio_management')}",
        f"- {tr(language, 'Valuation Recheck / Vetoed / Incomplete / Anchors Alert', '估值复核 / 否决 / 未就绪 / 锚点预警')}: "
        f"{_cnt(summary.get('valuation_recheck_count'), 'valuation')} / "
        f"{_cnt(summary.get('valuation_vetoed_count'), 'valuation')} / "
        f"{_cnt(summary.get('valuation_incomplete_count'), 'valuation')} / "
        f"{_cnt(summary.get('anchors_alert_count'), 'valuation')}",
        f"- {tr(language, 'Deadlines Overdue / Due Soon / Theses Due / Expired Exemptions', '逾期 / 临期 / 待复盘逻辑 / 失效豁免')}: "
        f"{_cnt(summary.get('deadlines_overdue_count'), 'watchers')} / "
        f"{_cnt(summary.get('deadlines_due_soon_count'), 'watchers')} / "
        f"{_cnt(summary.get('theses_due_count'), 'watchers')} / "
        f"{_cnt(summary.get('exemptions_expired_count'), 'watchers')}",
        f"- {tr(language, 'Decisions Required / Valuation Not Assessed', '待决事项总数 / 未评估高估值')}: "
        f"{_cnt(summary.get('decisions_required_count'), 'decisions_queue')} / "
        f"{_cnt(summary.get('valuation_not_assessed_count'), 'decisions_queue', 'decisions_overvalued')}",
        "",
    ])

    # 2. Freshness & Coverage
    lines.append(f"## 2. {tr(language, 'Data Freshness & Month-End Coverage', '数据新鲜度与月末覆盖')}")
    intake = snap.get("intake_and_freshness")
    if intake is None:
        lines.extend(_degraded(language, "intake_and_freshness", failed))
    else:
        cov, src = intake["coverage"], intake["sources_summary"]
        lines.extend([
            f"- {tr(language, 'Coverage End / Frozen End / Next Month', '覆盖截止 / 冻结截止 / 下一月')}: "
            f"{cov.get('coverage_end') or '—'} / {cov.get('frozen_end') or '—'} / {cov.get('next_month') or '—'}",
            f"- {tr(language, 'Enabled Sources (Fresh/Aging/Stale/Exempt/Unknown)', '已启用数据源（新鲜/临期/过期/豁免/未知）')}: "
            f"{src['total_enabled']} ({src['fresh']}/{src['aging']}/{src['stale']}/{src['exempt']}/{src['unknown']})",
        ])
        if src.get("stale_sources"):
            rows = [
                [s["reader_key"], s.get("data_through") or "—", s.get("age_days"), s.get("threshold_days")]
                for s in src["stale_sources"]
            ]
            lines.extend(["", *md_table(
                [tr(language, "Stale Reader", "过期数据源"), tr(language, "Data Through", "数据截止"),
                 tr(language, "Age (d)", "滞后(天)"), tr(language, "Threshold (d)", "阈值(天)")],
                rows,
            )])
        lines.append("")

    # 3. Ratio Management & Allocation
    lines.append(f"## 3. {tr(language, 'Investable Denominator & Ratio Management', '可投资分母与比例管理')}")
    ratio = snap.get("ratio_management")
    if ratio is None:
        lines.extend(_degraded(language, "ratio_management", failed))
    else:
        st = ratio["status"]
        d = st["denominator"]
        lines.extend([
            f"- {tr(language, 'Denominator Basis / Mode', '分母口径 / 模式')}: `{d['basis']}` / `{d['mode']}`",
            f"- {tr(language, 'Investable Net Worth', '可投资净值')}: "
            f"{fmt_money(money, d.get('investable_net_worth'), d.get('investable_net_worth_reason'))}",
            f"- {tr(language, 'Emergency Fund', '应急金')}: "
            f"{fmt_money(money, d.get('emergency_fund_amount'), d.get('emergency_fund_reason'))} (`{d['emergency_fund_status']}`)",
            f"- {tr(language, 'Effective Denominator', '有效分母')}: "
            f"{fmt_money(money, d.get('effective_denominator'), d.get('effective_denominator_reason'))}",
        ])
        groups = st.get("groups") or []
        if groups:
            g_rows = [
                [
                    g["name"],
                    fmt_pct(money, g.get("current_pct"), g.get("current_pct_reason")),
                    f"{fmt_num(g.get('buy_below_pct'))}%–{fmt_num(g.get('sell_above_pct'))}% (T:{fmt_num(g.get('target_pct'))}%)",
                    g["status"],
                    g["action_direction"],
                    fmt_money(money, g.get("action_amount"), g.get("action_reason"))
                    if g.get("action_amount") is not None or g.get("action_reason")
                    else "—",
                ]
                for g in groups
            ]
            lines.extend(["", *md_table(
                [tr(language, "Group", "比例组"), tr(language, "Current %", "当前占比"),
                 tr(language, "Band", "区间"), tr(language, "Status", "状态"),
                 tr(language, "Action", "动作"), tr(language, "Amount", "金额")],
                g_rows,
            )])
        by_design = (ratio.get("allocation_summary") or {}).get("by_design_deviations") or []
        if by_design:
            lines.append("")
            lines.append(f"**{tr(language, 'By-Design Allocation Exemptions', '有意偏离豁免')}**:")
            for bd in by_design:
                lines.append(
                    f"- {bd['class_name']}: drift {fmt_pct(money, bd.get('drift_pct'), signed=True)} "
                    f"(`{bd['reason_code']}` — {bd['reason_note']}, expires {bd.get('expires_on') or '—'})"
                )
        lines.append("")

    # 4. Valuation D1 & Anchors
    lines.append(f"## 4. {tr(language, 'Authoritative Valuation Gates (D1) & Anchors', '权威估值闸门（D1）与个股锚点')}")
    val = snap.get("valuation")
    if val is None:
        lines.extend(_degraded(language, "valuation", failed))
    else:
        csi = val["d1"].get("csi") or []
        if csi:
            c_rows = []
            for r in csi:
                in_use = r.get("in_use")
                chosen = r.get(in_use) if in_use in ("auto", "manual") else None
                label = r.get("name_cn") if language == "zh-CN" and r.get("name_cn") else (r.get("name") or r.get("series_key"))
                c_rows.append([
                    label,
                    fmt_num(chosen.get("pe_ttm") if chosen else None),
                    fmt_pct(money, chosen.get("percentile") if chosen else None),
                    r.get("veto_gate") or "—",
                    r.get("dca_multiplier") if r.get("dca_multiplier") is not None else "—",
                    "YES" if r.get("needs_recheck") else "no",
                ])
            lines.extend(md_table(
                [tr(language, "Index", "指数"), "PE-TTM", tr(language, "Percentile", "分位"),
                 tr(language, "Veto Gate", "闸门"), tr(language, "DCA Mult", "定投系数"),
                 tr(language, "Recheck", "需复核")],
                c_rows,
            ))
        hsi = val["d1"].get("hsi") or {}
        if hsi:
            hsi_gate = hsi.get("veto_gate") or money.unknown("unavailable")
            dca_pause = hsi.get("dca_pause")
            pause_text = str(dca_pause) if dca_pause is not None else money.unknown("unavailable")
            lines.append(
                f"- HSI {tr(language, 'Veto Gate', '闸门')}: `{hsi_gate}` "
                f"(dca_pause=`{pause_text}`, {len(hsi.get('sources') or [])} sources)"
            )
        anchors = val.get("anchors") or []
        if anchors:
            a_rows = [
                [
                    a["ticker"],
                    a["metric"],
                    fmt_num(a.get("current_value")),
                    fmt_native(a.get("price"), a.get("price_currency")),
                    fmt_num(a.get("invalidation_threshold")),
                    fmt_num(a.get("recovery_threshold")),
                    a.get("status") or money.unknown(a.get("status_reason")),
                ]
                for a in anchors
            ]
            lines.extend(["", *md_table(
                [tr(language, "Ticker", "代码"), tr(language, "Metric", "指标"),
                 tr(language, "Current", "当前值"), tr(language, "Native Price", "原生价格"),
                 tr(language, "Invalidation", "失效线"), tr(language, "Recovery", "恢复线"),
                 tr(language, "Status", "状态")],
                a_rows,
            )])
        lines.append("")

    # 5. Watch Desk
    lines.append(f"## 5. {tr(language, 'Watch Desk (Deadlines, Cash Isolation, Theses)', '观察台（截止日、现金隔离、持有逻辑）')}")
    w = snap.get("watchers")
    if w is None:
        lines.extend(_degraded(language, "watchers", failed))
    else:
        rec = w["earmarks_reconciliation"]
        lines.extend([
            f"- {tr(language, 'Liquid Cash', '流动性现金')}: "
            f"{fmt_money(money, rec.get('liquid_cash_total'), rec.get('liquid_cash_reason'))}",
            f"- {tr(language, 'Emergency Fund in Liquid', '流动性内应急金')}: "
            f"{fmt_money(money, rec.get('emergency_fund_in_liquid'), rec.get('emergency_fund_in_liquid_reason'))}",
            f"- {tr(language, 'Active Earmarks (Liquid)', '活跃专款（流动性内）')}: "
            f"{fmt_money(money, rec.get('liquid_earmarks_total'), rec.get('liquid_earmarks_reason'))} "
            f"({_cnt(rec.get('active_earmarks_count'), 'watchers')} items)",
            f"- {tr(language, 'Unencumbered Free Cash', '未占用自由现金')}: "
            f"{fmt_money(money, rec.get('unencumbered_cash'), rec.get('unencumbered_cash_reason'))}",
            f"- {tr(language, 'Urgent/Upcoming Obligations', '紧急/临近事项')}: {len(w.get('urgent_obligations') or [])} | "
            f"{tr(language, 'Theses Due', '待复盘逻辑')}: {len(w.get('due_theses') or [])} | "
            f"{tr(language, 'Expired Exemptions', '失效豁免')}: {_cnt(w.get('expired_exemptions_count'), 'watchers')}",
        ])
        for ob in (w.get("urgent_obligations") or [])[:10]:
            lines.append(f"  - [{ob['urgency']}] {ob['title']} (due {ob['due_date']}, {ob['category']})")
        for th in (w.get("due_theses") or [])[:10]:
            lines.append(f"  - [thesis_due] {th['asset_id']} (next review {th.get('next_review_date') or '—'})")
        lines.append("")

    # 6. Decisions Queue
    lines.append(f"## 6. {tr(language, 'Bidirectional Required Decisions Queue', '双向待决事项队列')}")
    dq = snap.get("decisions_queue")
    if dq is None:
        lines.extend(_degraded(language, "decisions_queue", failed))
    else:
        ov, lr, av = dq.get("overvalued"), dq.get("loss_reviews"), dq.get("awaiting_verdict")
        ov_text = str(ov["counts"]["needs_decision"]) if ov else failed.get("decisions_overvalued", "unavailable")
        lr_text = (
            f"{lr['counts']['open']} / {lr['counts']['due_for_recheck']}"
            if lr
            else failed.get("decisions_loss_reviews", "unavailable")
        )
        av_text = (
            f"{av['counts']['awaiting_verdict']} ({av['counts']['due_for_verdict']} due)"
            if av
            else failed.get("decisions_awaiting_verdict", "unavailable")
        )
        lines.extend([
            f"- {tr(language, 'High-Valuation Reviews Needed', '高估值待裁决')}: {ov_text}",
            f"- {tr(language, 'Deep-Loss Reviews (Open / Recheck)', '深亏复盘（待裁决 / 待复核）')}: {lr_text}",
            f"- {tr(language, 'Trades Awaiting Verdict (Due)', '待评估交易（已到期）')}: {av_text}",
            "",
        ])

    # 7. Advisor Review Checklist
    lines.append(f"## 7. {tr(language, 'Monthly-Check Advisor Questions', '月检顾问核查清单')}")
    lines.extend([
        f"1. {tr(language, 'Are any blockers or stale sources distorting this month-end decision?', '是否存在阻塞项或过期数据源导致本月决策失真？')}",
        f"2. {tr(language, 'Which ratio-band buy/reduce actions pass D1 valuation veto gates and unencumbered-cash checks?', '哪些比例区间买卖动作同时通过了 D1 估值闸门与自由现金约束？')}",
        f"3. {tr(language, 'Do any high-valuation, deep-loss, or overdue obligation items require an explicit ruling before trading?', '是否有高估值、深亏复盘或逾期事项需要在交易前先行裁决？')}",
        "",
    ])
    return "\n".join(lines)
