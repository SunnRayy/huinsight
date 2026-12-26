"""Single-Asset Decision Scenario Pack (single_asset_decision)."""
from __future__ import annotations

from datetime import date, datetime, time
from typing import Any, Dict, List, Optional

from src.services import advisor_pages, loss_review_loop
from src.services.ai_advisor.context_money import Money
from src.services.drilldown import build_lifetime_gain_drilldown, build_unrealized_pnl_drilldown
from src.services.money.reporting import ReportingContext
from src.services.portfolio_semantics import fetch_wealthos_active_holdings
from src.services.portfolio_semantics_in_r import active_holdings_in_r
from src.services.ratio_management import get_ratio_management_status
from src.services.scenario_packs._common import (
    ScenarioPackError,
    ScenarioPackNotFoundError,
    asset_anchor_keys,
    fmt_money,
    fmt_native,
    fmt_num,
    fmt_pct,
    md_table,
    pack_header,
    run_section,
    tr,
)
from src.services.valuation import anchors as anchors_svc
from src.services.valuation.fetchers.book_value import normalize_ticker
from src.services.valuation.latest_snapshots import get_latest_valuation_snapshots
from src.services.watchers import earmarks, obligations, theses, valuation_reviews
from src.services.watchers._common import QTY_TOL, load_active_holding_quantities, table_exists


def _asset_exists(db: Any, asset_id: str) -> bool:
    qty_map = load_active_holding_quantities(db)
    if asset_id in qty_map and qty_map[asset_id][0] > QTY_TOL:
        return True
    if table_exists(db, "asset_registry"):
        if db.execute("SELECT 1 FROM asset_registry WHERE canonical_id = ?", [asset_id]).fetchone():
            return True
    if table_exists(db, "asset_theses"):
        if db.execute("SELECT 1 FROM asset_theses WHERE asset_id = ?", [asset_id]).fetchone():
            return True
    if table_exists(db, "valuation_anchors"):
        norm = normalize_ticker(asset_id)
        if db.execute(
            "SELECT 1 FROM valuation_anchors WHERE ticker = ? OR ticker = ?", [asset_id, norm]
        ).fetchone():
            return True
    return False


def _find_drilldown_asset(payload: Dict[str, Any], asset_id: str) -> Optional[Dict[str, Any]]:
    for key in ("assets", "uncosted_assets", "excluded_assets"):
        for item in payload.get(key) or []:
            if item.get("asset_id") == asset_id:
                return item
    for bucket in (payload.get("buckets") or {}).values():
        for item in (bucket.get("assets") or []) if isinstance(bucket, dict) else []:
            if item.get("asset_id") == asset_id:
                return item
    return None


def render_single_asset_pack(
    db: Any,
    *,
    asset_id: Optional[str],
    language: str,
    ctx: ReportingContext,
    today: date,
) -> str:
    clean_id = (asset_id or "").strip()
    if not clean_id:
        raise ScenarioPackError("ERR_EXPORT_ASSET_REQUIRED", "asset_id is required for single_asset_decision pack")
    if not _asset_exists(db, clean_id):
        raise ScenarioPackNotFoundError("ERR_EXPORT_ASSET_NOT_FOUND", "Asset not found")

    money = Money(ctx, language)
    now = datetime.combine(today, time(12, 0))
    lines = pack_header(
        db,
        pack_id="single_asset_decision",
        title_en=f"Huinsight Scenario Pack — Single-Asset Decision ({clean_id})",
        title_zh=f"Huinsight 场景上下文包 — 单标的决策包（{clean_id}）",
        language=language,
        ctx=ctx,
        as_of=today,
    )

    thesis_row: Optional[Dict[str, Any]] = None
    if table_exists(db, "asset_theses"):
        all_theses = theses.list_asset_theses(db, status="all", today=today)["theses"]
        thesis_row = next((t for t in all_theses if t["asset_id"] == clean_id), None)

    # 1. Position Summary & Ratio Membership
    lines.append(f"## 1. {tr(language, 'Position Summary & Ratio Group Membership', '持仓概览与比例组归属')}")

    def _sec_position() -> List[str]:
        raw_rows = fetch_wealthos_active_holdings(db, include_non_rebalanceable=True, ctx=ctx)
        rows = active_holdings_in_r(db, raw_rows, ctx)
        holding = next((r for r in rows if r["asset_id"] == clean_id), None)
        total_mv, total_reason = Money.holdings_total(rows)
        ratio = get_ratio_management_status(db, ctx=ctx)
        groups = [
            g for g in ratio.get("groups") or []
            if any(m["asset_id"] == clean_id for m in g.get("matched_assets") or [])
        ]
        out: List[str] = []
        if holding is None:
            out.append(
                f"- {tr(language, 'Holding Status', '持仓状态')}: "
                f"**{tr(language, 'Not currently held (Watchlist / candidate)', '当前未持有（观察标的）')}**"
            )
        else:
            mv = holding.get("market_value")
            weight = (
                fmt_pct(money, None, holding.get("market_value_reason") or total_reason)
                if mv is None or total_mv is None
                else fmt_pct(money, float(mv) / float(total_mv) * 100.0)
            )
            out.extend([
                f"- {tr(language, 'Asset', '标的')}: {holding['name']} (`{clean_id}` · {holding['asset_class']})",
                f"- {tr(language, 'Quantity', '数量')}: {fmt_num(holding.get('total_quantity'), digits=4)}",
                f"- {tr(language, 'Market Value / Weight', '市值 / 组合权重')}: "
                f"{fmt_money(money, mv, holding.get('market_value_reason'))} ({weight})",
                f"- {tr(language, 'Cost Basis / Lifetime P&L', '成本基础 / 累计盈亏')}: "
                f"{fmt_money(money, holding.get('cost_basis'), holding.get('cost_basis_reason')) if holding.get('cost_basis') is not None or holding.get('cost_basis_reason') else '—'} / "
                f"{fmt_money(money, holding.get('lifetime_pl'), holding.get('lifetime_pl_reason'), signed=True) if holding.get('lifetime_pl') is not None or holding.get('lifetime_pl_reason') else '—'}",
                f"- {tr(language, 'Unrealized % / Lifetime Return %', '浮动收益率 / 累计收益率')}: "
                f"{fmt_pct(money, holding.get('unrealized_pct'), holding.get('unrealized_pct_reason'))} / "
                f"{fmt_pct(money, holding.get('lifetime_return_pct'), holding.get('lifetime_return_pct_reason'))}",
            ])
            unrl_dd = _find_drilldown_asset(build_unrealized_pnl_drilldown(db, include_non_rebalanceable=True, ctx=ctx), clean_id)
            life_dd = _find_drilldown_asset(build_lifetime_gain_drilldown(db, include_non_rebalanceable=True, ctx=ctx), clean_id)
            if unrl_dd or life_dd:
                u_val = unrl_dd.get("unrealized") if unrl_dd else (life_dd.get("unrealized") if life_dd else None)
                u_rsn = unrl_dd.get("unrealized_reason") if unrl_dd else (life_dd.get("unrealized_reason") if life_dd else None)
                r_val = life_dd.get("realized") if life_dd else None
                r_rsn = life_dd.get("realized_reason") if life_dd else None
                out.append(
                    f"- {tr(language, 'Drill-Down Unrealized / Realized', '穿透拆分（浮盈 / 已实现）')}: "
                    f"{fmt_money(money, u_val, u_rsn, signed=True) if u_val is not None or u_rsn else '—'} / "
                    f"{fmt_money(money, r_val, r_rsn, signed=True) if r_val is not None or r_rsn else '—'}"
                )
        if groups:
            for g in groups:
                m_entry = next(m for m in g["matched_assets"] if m["asset_id"] == clean_id)
                out.append(
                    f"- {tr(language, 'Ratio Group', '所属比例组')}: {g['name']} (`{g['group_key']}`) — "
                    f"group {fmt_pct(money, g.get('current_pct'), g.get('current_pct_reason'))} (`{g['status']}`), "
                    f"asset share of denominator {fmt_pct(money, m_entry.get('share_pct'))}"
                )
        else:
            out.append(f"- {tr(language, 'Ratio Group Membership: None', '所属比例组：无')}")
        out.append("")
        return out

    lines.extend(run_section("position_summary", language, _sec_position))

    # 2. Holding Thesis
    lines.append(f"## 2. {tr(language, 'Holding Thesis & Invalidation Criteria', '持有逻辑与失效条件')}")
    if thesis_row is None:
        lines.extend([tr(language, "_No holding thesis recorded for this asset._", "_该标的尚未记录持有逻辑。_"), ""])
    else:
        lines.extend([
            f"- {tr(language, 'Status / Rule Bucket / Review Due', '状态 / 规则桶 / 待复盘')}: "
            f"`{thesis_row['status']}` / `{thesis_row.get('rule_bucket') or thesis_row.get('effective_bucket')}` / `{thesis_row['review_due']}`",
            f"- {tr(language, 'Thesis Summary', '核心逻辑')}: {thesis_row['thesis_summary']}",
            f"- {tr(language, 'Invalidation Criteria', '证伪/失效条件')}: {thesis_row['invalidation_criteria']}",
            f"- {tr(language, 'Exit Plan', '退出计划')}: {thesis_row.get('exit_plan') or '—'}",
            f"- {tr(language, 'Next Review / Anchor Ticker', '下次复盘 / 关联锚点')}: "
            f"{thesis_row.get('next_review_date') or '—'} / {thesis_row.get('anchor_ticker') or '—'}",
            "",
        ])

    # 3. Valuation & Anchors
    lines.append(f"## 3. {tr(language, 'Valuation Snapshot & Anchors', '估值快照与锚点距离')}")

    def _sec_valuation() -> List[str]:
        snaps = get_latest_valuation_snapshots(db, today=today)
        matching_snaps = [
            s for s in snaps
            if s.get("asset_id") == clean_id
            or normalize_ticker(str(s.get("ticker") or "")) == normalize_ticker(clean_id)
        ]
        extra_tickers = [str(s.get("ticker") or "") for s in matching_snaps] + [
            str(s.get("linked_ticker") or "") for s in matching_snaps
        ]
        keys = asset_anchor_keys(clean_id, thesis_row.get("anchor_ticker") if thesis_row else None, extra_tickers)
        anchors = [
            a for a in anchors_svc.get_anchors(db, today=today)["anchors"]
            if normalize_ticker(str(a["ticker"])) in keys
        ]
        out: List[str] = []
        if matching_snaps:
            s_rows = [
                [s.get("ticker"), s.get("snapshot_date"), fmt_num(s.get("pe_ttm")), fmt_num(s.get("pb_ratio")),
                 fmt_pct(money, s.get("percentile_value")), s.get("valuation_signal") or "—"]
                for s in matching_snaps
            ]
            out.extend(md_table(
                [tr(language, "Ticker", "代码"), tr(language, "Date", "日期"), "PE-TTM", "PB",
                 tr(language, "Percentile", "分位"), tr(language, "Signal", "信号")],
                s_rows,
            ))
        if anchors:
            out.append("")
            a_rows = [
                [a["ticker"], a["metric"], fmt_num(a.get("current_value")),
                 fmt_native(a.get("price"), a.get("price_currency")),
                 fmt_num(a.get("invalidation_threshold")), fmt_num(a.get("recovery_threshold")),
                 a.get("status") or money.unknown(a.get("status_reason"))]
                for a in anchors
            ]
            out.extend(md_table(
                [tr(language, "Anchor", "锚点"), tr(language, "Metric", "指标"), tr(language, "Current", "当前值"),
                 tr(language, "Native Price", "原生价格"), tr(language, "Invalidation", "失效线"),
                 tr(language, "Recovery", "恢复线"), tr(language, "Status", "状态")],
                a_rows,
            ))
        if not out:
            out.append(tr(language, "_No valuation snapshots or anchors linked to this asset._", "_暂无关联的估值快照或锚点。_"))
        out.append("")
        return out

    lines.extend(run_section("valuation_and_anchors", language, _sec_valuation))

    # 4. Watchers & Reviews
    lines.append(f"## 4. {tr(language, 'Linked Deadlines, Earmarks & Reviews', '关联截止日、专款与复盘记录')}")

    def _sec_watchers() -> List[str]:
        obs = [o for o in obligations.list_obligations(db, status="all", today=today)["obligations"] if o.get("asset_id") == clean_id]
        ems = [e for e in earmarks.list_cash_earmarks(db, status="all", ctx=ctx, today=today)["earmarks"] if e.get("asset_id") == clean_id]
        vrs = [v for v in valuation_reviews.list_valuation_reviews(db, today=today)["reviews"] if v.get("asset_id") == clean_id]
        lrs = [r for r in loss_review_loop.list_review_rows(db, status="all", now=now) if r.get("asset_id") == clean_id]
        out: List[str] = []
        for o in obs:
            out.append(f"- [obligation:{o['urgency']}] {o['title']} (due {o['due_date']}, status={o['status']})")
        for e in ems:
            out.append(f"- [earmark:{e['status']}] {e['name']} ({fmt_money(money, e.get('resolved_value'), e.get('resolved_value_reason'))})")
        for v in vrs:
            out.append(f"- [valuation_review:{v['status']}] {v['trigger_source']} (ruling={v.get('ruling') or '—'}, needs_decision={v['needs_decision']})")
        for r in lrs:
            out.append(f"- [loss_review:{r['status']}] return={fmt_pct(money, r.get('unrealized_return_pct'))} (ruling={r.get('ruling') or '—'})")
        if not out:
            out.append(tr(language, "_No linked deadlines, earmarks, or reviews._", "_无关联的截止日、专款或复盘记录。_"))
        out.append("")
        return out

    lines.extend(run_section("watchers_and_reviews", language, _sec_watchers))

    # 5. Decision History
    lines.append(f"## 5. {tr(language, 'Asset Decision History', '标的交易决策历史')}")

    def _sec_decisions() -> List[str]:
        res = advisor_pages.list_decisions(db, today=today, asset_id=clean_id, limit=20)
        decs = res.get("decisions") or []
        if not decs:
            return [tr(language, "_No recorded decisions for this asset._", "_暂无该标的的决策记录。_"), ""]
        d_rows = [
            [d["date"], d["action"], fmt_native(d.get("amount"), d.get("currency")),
             (d.get("why") or {}).get("reason") or "—",
             (d.get("verdict") or {}).get("label") or (d.get("verdict") or {}).get("status") or "—"]
            for d in decs
        ]
        return [*md_table(
            [tr(language, "Date", "日期"), tr(language, "Action", "动作"),
             tr(language, "Native Amount", "原生金额"), tr(language, "Rationale", "理由"),
             tr(language, "Verdict", "裁决")],
            d_rows,
        ), ""]

    lines.extend(run_section("decision_history", language, _sec_decisions))

    # 6. Single-Asset Checklist
    lines.append(f"## 6. {tr(language, 'Buy / Hold / Trim Decision Checklist', '买入 / 持有 / 减仓决策核查清单')}")
    lines.extend([
        f"1. {tr(language, 'Is the core thesis intact and are all invalidation criteria still unbreached?', '核心持有逻辑是否仍然成立，且未触发任何证伪条件？')}",
        f"2. {tr(language, 'Does valuation / anchor distance support adding, holding, or trimming?', '当前估值分位与锚点距离支持加仓、持有还是减仓？')}",
        f"3. {tr(language, 'How would the trade affect ratio-group bands, earmarked cash, or open reviews?', '该操作将如何影响比例组区间、专款隔离或未结复盘事项？')}",
        "",
    ])
    return "\n".join(lines)
