"""Risk Verification Scenario Pack (risk_verification)."""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any, Dict, List, Optional

from src.financial_analysis.flow_coverage import coverage_status
from src.services import advisor_strategy
from src.services.ai_advisor.context_money import Money
from src.services.fx_effect import compute_fx_effect
from src.services.investment_risk import build_investment_risk
from src.services.money.reporting import ReportingContext
from src.services.portfolio_semantics import fetch_wealthos_active_holdings
from src.services.portfolio_semantics_in_r import active_holdings_in_r
from src.services.price_freshness import compute_price_freshness
from src.services.ratio_management import get_ratio_management_status
from src.services.scenario_packs._common import (
    fmt_fx_currency_effect,
    fmt_money,
    fmt_num,
    fmt_pct,
    load_pack_config,
    md_table,
    pack_header,
    run_section,
    tr,
)
from src.services.source_freshness import get_sources_freshness
from src.services.valuation import anchors as anchors_svc
from src.services.valuation import d1_service
from src.services.watchers import earmarks, exemptions


def render_risk_pack(
    db: Any,
    *,
    language: str,
    ctx: ReportingContext,
    today: date,
    settings: Optional[Dict[str, Any]] = None,
) -> str:
    money = Money(ctx, language)
    now = datetime.combine(today, time(12, 0))
    cfg = settings if settings is not None else load_pack_config()
    lines = pack_header(
        db,
        pack_id="risk_verification",
        title_en="Huinsight Scenario Pack — Risk Verification",
        title_zh="Huinsight 场景上下文包 — 风控核验包",
        language=language,
        ctx=ctx,
        as_of=today,
    )

    # 1. Concentration & Ratio Exceptions
    lines.append(f"## 1. {tr(language, 'Position Concentration & Ratio-Band Exceptions', '持仓集中度与比例区间异常')}")

    def _sec_concentration() -> List[str]:
        raw_rows = fetch_wealthos_active_holdings(db, include_non_rebalanceable=False, ctx=ctx)
        rows = active_holdings_in_r(db, raw_rows, ctx)
        total_mv, total_reason = Money.holdings_total(rows)
        ratio = get_ratio_management_status(db, ctx=ctx)
        out: List[str] = []
        if rows:
            top10 = rows[:10]
            t_rows = []
            for r in top10:
                mv = r.get("market_value")
                w = (
                    fmt_pct(money, None, r.get("market_value_reason") or total_reason)
                    if mv is None or total_mv is None
                    else fmt_pct(money, float(mv) / float(total_mv) * 100.0)
                )
                t_rows.append([
                    r["asset_id"],
                    r["name"],
                    r["asset_class"],
                    fmt_money(money, mv, r.get("market_value_reason")),
                    w,
                ])
            out.extend(md_table(
                [tr(language, "Asset ID", "标的ID"), tr(language, "Name", "名称"),
                 tr(language, "Class", "类别"), tr(language, "Value", "市值"),
                 tr(language, "Weight", "权重")],
                t_rows,
            ))
        else:
            out.append(tr(language, "_No active rebalanceable holdings._", "_暂无活跃可再平衡持仓。_"))

        exc_groups = [g for g in ratio.get("groups") or [] if g.get("requires_exception_review")]
        overlaps = ratio.get("overlap_warnings") or []
        out.append("")
        out.append(
            f"- {tr(language, 'Ratio Exception Groups', '触及异常线的比例组')}: {len(exc_groups)} | "
            f"{tr(language, 'Group Overlap Warnings', '比例组重叠告警')}: {len(overlaps)}"
        )
        for g in exc_groups:
            out.append(
                f"  - `{g['group_key']}` ({g['name']}): {fmt_pct(money, g.get('current_pct'), g.get('current_pct_reason'))} "
                f"status=`{g['status']}`"
            )
        for ov in overlaps:
            out.append(f"  - overlap `{ov['asset_id']}` in {', '.join(ov['group_keys'])}")
        out.append("")
        return out

    lines.extend(run_section("concentration_and_ratios", language, _sec_concentration))

    # 2. Liquidity Isolation Stress
    lines.append(f"## 2. {tr(language, 'Liquidity Isolation Stress (Liquid − EF − Earmarks)', '流动性隔离压力测试（流动现金 − 应急金 − 专款）')}")

    def _sec_liquidity() -> List[str]:
        em = earmarks.list_cash_earmarks(db, status="active", ctx=ctx, today=today)
        rec = em["reconciliation"]
        out = [
            f"- {tr(language, 'Liquid Cash Total', '流动性现金总额')}: "
            f"{fmt_money(money, rec.get('liquid_cash_total'), rec.get('liquid_cash_reason'))}",
            f"- {tr(language, 'Emergency Fund (Mode / In Liquid)', '应急金（模式 / 流动性内）')}: "
            f"`{rec.get('emergency_fund_mode')}` / "
            f"{fmt_money(money, rec.get('emergency_fund_in_liquid'), rec.get('emergency_fund_in_liquid_reason'))}",
            f"- {tr(language, 'Active Earmarks (Liquid / Non-Liquid)', '活跃专款（流动性内 / 非流动性）')}: "
            f"{fmt_money(money, rec.get('liquid_earmarks_total'), rec.get('liquid_earmarks_reason'))} / "
            f"{fmt_money(money, rec.get('non_liquid_earmarks_total'), rec.get('non_liquid_earmarks_reason'))}",
            f"- {tr(language, 'Unencumbered Free Cash', '未占用自由现金')}: "
            f"{fmt_money(money, rec.get('unencumbered_cash'), rec.get('unencumbered_cash_reason'))}",
            f"- {tr(language, 'EF-Earmark Overlaps / Over-Allocated Assets', '应急金与专款重叠 / 超额占用标的')}: "
            f"{len(rec.get('overlap_warnings') or [])} / {len(rec.get('over_allocated_assets') or [])}",
            "",
        ]
        return out

    lines.extend(run_section("liquidity_isolation", language, _sec_liquidity))

    # 3. Volatility, Drawdown & FX Exposure
    lines.append(f"## 3. {tr(language, 'Volatility, Max Drawdown & FX Exposure', '波动率、最大回撤与汇率敞口')}")

    def _sec_risk_fx() -> List[str]:
        risk = build_investment_risk(db, period="all_time", ctx=ctx)
        fx_res = compute_fx_effect(db, period="all", today=today, ctx=ctx)
        fx_tot = fx_res.get("total") or {}
        problems = ", ".join(fx_res.get("problems") or []) or tr(language, "None", "无")
        return [
            f"- {tr(language, 'Annualized Volatility / Max Drawdown', '年化波动率 / 最大回撤')}: "
            f"{fmt_pct(money, risk.get('volatility_annual'), risk.get('reason'))} / "
            f"{fmt_pct(money, risk.get('max_drawdown'), risk.get('reason'))}",
            f"- {tr(language, 'Sharpe / Sortino / Calmar', '夏普 / 索提诺 / 卡尔玛比率')}: "
            f"{fmt_num(risk.get('sharpe_ratio'))} / {fmt_num(risk.get('sortino_ratio'))} / {fmt_num(risk.get('calmar_ratio'))}",
            f"- {tr(language, 'Currency Effect / Price Effect', '汇率效应 / 价格效应')}: "
            f"{fmt_fx_currency_effect(money, fx_tot, language)} / "
            f"{fmt_money(money, fx_tot.get('price_effect'), fx_tot.get('price_reason'), signed=True)}",
            f"- {tr(language, 'FX Data Caveats', '汇率口径提示')}: {problems}",
            "",
        ]

    lines.extend(run_section("risk_and_fx", language, _sec_risk_fx))

    # 4. Valuation Vetoes, Anchor Alerts & Unexempted Drift
    lines.append(f"## 4. {tr(language, 'Valuation Vetoes, Anchor Alerts & Unexempted Drift', '估值否决、锚点预警与未豁免偏离')}")

    def _sec_val_drift() -> List[str]:
        d1 = d1_service.get_d1_panel(db, today=today)
        anchors = anchors_svc.get_anchors(db, today=today)["anchors"]
        alloc = advisor_strategy.allocation_vs_profile(db, today=today)
        ex_list = exemptions.list_deviation_exemptions(db, today=today)["exemptions"]
        vetoed = [
            (r.get("name") or r.get("series_key"))
            for r in d1.get("csi") or []
            if r.get("veto_gate") == "vetoed"
        ]
        if (d1.get("hsi") or {}).get("veto_gate") == "vetoed":
            vetoed.append("HSI")
        incomplete_gates = [
            (r.get("name") or r.get("series_key"))
            for r in d1.get("csi") or []
            if r.get("veto_gate") == "incomplete"
        ]
        if (d1.get("hsi") or {}).get("veto_gate") == "incomplete":
            incomplete_gates.append("HSI")
        alert_anchors = [a for a in anchors if a.get("status") in ("near_invalidation", "invalidated")]
        unassessed_anchors = [a for a in anchors if a.get("status") is None]
        unexempted = [
            c for c in alloc.get("classes") or []
            if c.get("drift_pct") is not None and c.get("status") in ("over", "under") and c.get("by_design_exemption") is None
        ]
        lapsed_ex = [e for e in ex_list if e.get("is_active") and e.get("effective_state") in ("expired", "lapsed_earmark")]
        out = [
            f"- {tr(language, 'Vetoed D1 Indexes', '触及估值否决的 D1 指数')}: {', '.join(vetoed) or tr(language, 'None', '无')}",
            f"- {tr(language, 'Incomplete Valuation Gates', '未就绪估值闸门')}: {', '.join(incomplete_gates) or tr(language, 'None', '无')}",
            f"- {tr(language, 'Anchors Near/At Invalidation', '临近或触及失效线的锚点')}: {len(alert_anchors)}",
            f"- {tr(language, 'Unassessed Anchors', '未评估锚点')}: {len(unassessed_anchors)}",
            f"- {tr(language, 'Unexempted Drifting Classes', '未豁免的配置偏离类别')}: {len(unexempted)}",
            f"- {tr(language, 'Expired / Lapsed Exemptions', '已过期或失效豁免')}: {len(lapsed_ex)}",
        ]
        for a in alert_anchors:
            out.append(f"  - anchor `{a['ticker']}` ({a['metric']}): current={fmt_num(a.get('current_value'))}, status=`{a['status']}`")
        for a in unassessed_anchors:
            out.append(
                f"  - unassessed anchor `{a['ticker']}` ({a['metric']}): "
                f"{money.unknown(a.get('status_reason'))}"
            )
        for c in unexempted:
            out.append(f"  - drift `{c['class_name']}`: {fmt_pct(money, c.get('drift_pct'), signed=True)} (status=`{c['status']}`)")
        out.append("")
        return out

    lines.extend(run_section("valuation_and_drift_risks", language, _sec_val_drift))

    # 5. Data Staleness & Unknown-Value Caveats
    lines.append(f"## 5. {tr(language, 'Data Staleness & Coverage Caveats', '数据滞后与覆盖完整性提示')}")

    def _sec_freshness() -> List[str]:
        sources = get_sources_freshness(db, cfg, today=today)
        stale_keys = sorted(k for k, v in sources.items() if v.stale_status in ("stale", "unknown"))
        pf = compute_price_freshness(db, now=now)
        cov = coverage_status(db, today=today)
        return [
            f"- {tr(language, 'Price Freshness', '行情价格新鲜度')}: `{pf['status']}` "
            f"(unpriced_share={fmt_pct(money, pf['unpriced_share'] * 100.0)}, holding_count={pf['holding_count']})",
            f"- {tr(language, 'Stale / Unknown Readers', '过期/未知数据源')}: {', '.join(stale_keys) or tr(language, 'None', '无')}",
            f"- {tr(language, 'Coverage End / Blockers', '账期覆盖截止 / 阻塞项')}: "
            f"{cov.get('coverage_end') or '—'} / {len(cov.get('blockers') or [])}",
            "",
        ]

    lines.extend(run_section("freshness_caveats", language, _sec_freshness))

    # 6. Risk Stress-Test Checklist
    lines.append(f"## 6. {tr(language, 'Risk Verification Stress-Test Checklist', '风控核验压力测试清单')}")
    lines.extend([
        f"1. {tr(language, 'Does unencumbered free cash remain positive under simultaneous emergency-fund and earmark draws?', '若应急金与活跃专款同时动用，未占用自由现金是否仍为正值？')}",
        f"2. {tr(language, 'Which top-10 holdings or unexempted class drifts dominate downside tail risk?', '哪些前十大持仓或未豁免偏离主导了组合下行尾部风险？')}",
        f"3. {tr(language, 'Are any stale prices or incomplete coverage months hiding true risk exposure?', '是否存在过期行情或未闭合账期掩盖了真实风险敞口？')}",
        "",
    ])
    return "\n".join(lines)
