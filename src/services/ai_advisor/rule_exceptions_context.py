"""Deterministic rule-and-watcher exception context block for Brief (Rule-Exception Inspector).

Surfaces concrete rule breaches and due required decisions across the 7 rule/watcher engines,
explicitly separating unexempted allocation drift from active by-design exemptions that cover
current drift (labeled DO NOT flag), separating active exemptions that do NOT cover current
drift, flagging expired/lapsed exemptions, and surfacing any check that failed to run so an
all-clear statement is NEVER emitted on incomplete checks. Formats cash via ``Money``.
"""
from __future__ import annotations

import logging
from typing import Any, List, Optional

from src.services.ai_advisor.context_money import Money

logger = logging.getLogger(__name__)

_HEADERS = {
    "en": {
        "top": "## Rule & Watcher Exceptions",
        "all_clear": "- All checked rules and watchers are within bounds; no open required decisions.",
        "failed_heading": "### Checks That Could Not Run",
        "failed_line": "- Could not be checked: {checks}. Do NOT assume these areas are clear.",
        "ratio": "### 1. Ratio Management",
        "d1": "### 2. D1 Valuation Gates & Anchors",
        "obligations": "### 3. Obligations & Deadlines",
        "cash": "### 4. Cash Isolation",
        "theses": "### 5. Holding Theses",
        "drift": "### 6. Allocation Drift & By-Design Exemptions",
        "decisions": "### 7. Open Required Decisions",
        "hold_count": "- Within band (hold): {n} ratio group(s).",
        "exempt_heading": "Active By-Design Exemptions Covering Current Drift (DO NOT flag as drift alert):",
        "exempt_non_covering_heading": "Active exemptions not covering current drift:",
        "expired_heading": "Expired / Lapsed Exemptions (require renewal or cleanup):",
        "unexempt_heading": "Unexempted Drifting Classes:",
    },
    "zh-CN": {
        "top": "## 规则与监控例外汇总",
        "all_clear": "- 所有已检查的规则与监控均在合规范围内，无待裁决事项。",
        "failed_heading": "### 以下检查未能运行",
        "failed_line": "- 以下检查未能运行：{checks}。请勿假定这些领域正常。",
        "ratio": "### 1. 比例管理",
        "d1": "### 2. D1 估值门槛与锚点",
        "obligations": "### 3. 义务与截止日期",
        "cash": "### 4. 现金隔离",
        "theses": "### 5. 持仓逻辑",
        "drift": "### 6. 配置偏离与设计性豁免",
        "decisions": "### 7. 待裁决事项",
        "hold_count": "- 区间内持有（hold）：{n} 个比例分组。",
        "exempt_heading": "覆盖当前偏离的生效设计性豁免（请勿视为偏离预警）：",
        "exempt_non_covering_heading": "已生效但未覆盖当前偏离的豁免：",
        "expired_heading": "已过期或失效的豁免（需续期或清理）：",
        "unexempt_heading": "未豁免的偏离类别：",
    },
}


def _h(lang: str, key: str) -> str:
    return (_HEADERS.get(lang) or _HEADERS["zh-CN"])[key]


def _ratio_block(db: Any, lang: str, money: Money) -> List[str]:
    from src.services import ratio_management  # noqa: PLC0415

    status = ratio_management.get_ratio_management_status(db, **money.ctx_kw)
    denom = status.get("denominator") or {}
    groups = status.get("groups") or []
    overlaps = status.get("overlap_warnings") or []
    lines: List[str] = []

    if denom.get("basis") == "unavailable" or denom.get("emergency_fund_status") in ("not_set", "unknown", "partial"):
        lines.append(
            f"- Denominator basis={denom.get('basis')}, emergency_fund_status={denom.get('emergency_fund_status')}"
            + (f" ({denom.get('effective_denominator_reason') or denom.get('emergency_fund_reason')})"
               if denom.get("effective_denominator_reason") or denom.get("emergency_fund_reason") else "")
        )

    hold_count = 0
    for g in groups:
        st = g.get("status")
        invalid_refs = g.get("invalid_match_references") or []
        if st == "hold" and not invalid_refs:
            hold_count += 1
            continue
        amt = g.get("action_amount")
        amt_txt = f", action={g.get('action_direction')} {money.fmt(amt)}" if amt is not None else ""
        pct = f"{g['current_pct']:.1f}%" if g.get("current_pct") is not None else "unknown"
        ref_txt = f", invalid_refs={invalid_refs}" if invalid_refs else ""
        lines.append(
            f"- {g.get('name')} ({g.get('group_key')}): status={st}, current={pct} "
            f"(target {g.get('target_pct')}%, band {g.get('buy_below_pct')}%–{g.get('sell_above_pct')}%){amt_txt}{ref_txt}"
        )
    for ov in overlaps:
        lines.append(f"- Overlap warning: {ov.get('asset_id')} in groups {', '.join(ov.get('group_keys') or [])}")
    if lines and hold_count:
        lines.append(_h(lang, "hold_count").format(n=hold_count))
    return lines


def _d1_block(db: Any, failed_checks: List[str]) -> List[str]:
    from src.services.valuation import anchors as anchors_svc, d1_service  # noqa: PLC0415

    lines: List[str] = []
    try:
        panel = d1_service.get_d1_panel(db)
        for row in panel.get("csi") or []:
            gate = row.get("veto_gate")
            mult = row.get("dca_multiplier")
            recheck = bool(row.get("needs_recheck"))
            if gate in ("vetoed", "incomplete") or recheck or (mult is not None and mult != 1.0):
                in_use = row.get("in_use")
                pct = (row.get(in_use) or {}).get("percentile") if in_use else None
                lines.append(
                    f"- Index {row.get('name')} ({row.get('code')}): veto_gate={gate}, "
                    f"percentile={pct}, dca_multiplier={mult}, needs_recheck={recheck}"
                )
        hsi = panel.get("hsi") or {}
        hsi_gate = hsi.get("veto_gate")
        hsi_recheck = any(s.get("needs_recheck") for s in (hsi.get("sources") or []))
        if hsi_gate in ("vetoed", "incomplete") or hsi.get("dca_pause") or hsi_recheck:
            lines.append(
                f"- Index HSI: veto_gate={hsi_gate}, dca_pause={bool(hsi.get('dca_pause'))}, "
                f"needs_recheck={hsi_recheck}"
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("rule_exceptions d1_panel failed: %s", exc)
        failed_checks.append("d1_panel")

    try:
        for a in (anchors_svc.get_anchors(db).get("anchors") or []):
            st = a.get("status")
            denom_stale = bool((a.get("denominator") or {}).get("is_stale"))
            price_stale = bool(a.get("price_is_stale"))
            if st in ("invalidated", "near_invalidation", "below_recovery") or st is None or denom_stale or price_stale:
                lines.append(
                    f"- Anchor {a.get('ticker')} ({a.get('metric')}): status={st or a.get('status_reason')}, "
                    f"current={a.get('current_value')}, invalidation={a.get('invalidation_threshold')}, "
                    f"recovery={a.get('recovery_threshold')}, stale={price_stale or denom_stale}"
                )
    except Exception as exc:  # noqa: BLE001
        logger.warning("rule_exceptions valuation_anchors failed: %s", exc)
        failed_checks.append("valuation_anchors")
    return lines


def _obligations_block(db: Any) -> List[str]:
    from src.services.watchers import obligations  # noqa: PLC0415

    rows = obligations.list_obligations(db, status="active").get("obligations") or []
    lines: List[str] = []
    for ob in rows:
        if ob.get("urgency") in ("overdue", "due_soon"):
            lines.append(
                f"- [{ob.get('urgency')}] {ob.get('title')} ({ob.get('category')}): "
                f"due {ob.get('due_date')} (days_until_due={ob.get('days_until_due')})"
            )
    return lines


def _cash_block(db: Any, money: Money) -> List[str]:
    from src.services.watchers import earmarks  # noqa: PLC0415

    res = earmarks.list_cash_earmarks(db, status="active", **money.ctx_kw)
    rec = res.get("reconciliation") or {}
    lines: List[str] = []
    unenc = rec.get("unencumbered_cash")
    unenc_reason = rec.get("unencumbered_cash_reason")
    if unenc is None or float(unenc) < 0:
        lines.append(
            f"- Unencumbered cash: {money.fmt(unenc, unenc_reason)} "
            f"(liquid_cash={money.fmt(rec.get('liquid_cash_total'), rec.get('liquid_cash_reason'))}, "
            f"liquid_earmarks={money.fmt(rec.get('liquid_earmarks_total'), rec.get('liquid_earmarks_reason'))})"
        )
    for ov in rec.get("overlap_warnings") or []:
        lines.append(f"- Earmark/Emergency-Fund overlap: {ov.get('earmark_name')} on {ov.get('asset_id')}")
    for oa in rec.get("over_allocated_assets") or []:
        lines.append(
            f"- Over-allocated earmark asset {oa.get('asset_id')}: "
            f"earmarked={money.fmt(oa.get('earmarked_total'))} vs holding={money.fmt(oa.get('holding_value'))}"
        )
    return lines


def _theses_block(db: Any) -> List[str]:
    from src.services.watchers import theses  # noqa: PLC0415

    rows = theses.list_asset_theses(db, status="active").get("theses") or []
    lines: List[str] = []
    for th in rows:
        if not th.get("is_held"):
            continue
        anchor_inv = (th.get("linked_anchor") or {}).get("status") == "invalidated"
        if th.get("review_due") or anchor_inv:
            flags = []
            if th.get("review_due"):
                flags.append(f"review_due ({th.get('next_review_date')})")
            if anchor_inv:
                flags.append(f"anchor_invalidated ({th.get('anchor_ticker')})")
            lines.append(f"- {th.get('asset_id')} ({th.get('asset_name') or th.get('asset_id')}): {', '.join(flags)}")
    return lines


def _format_exemption_line(ex: dict[str, Any]) -> str:
    cap = f", cap={ex['max_exempt_drift_pp']}pp" if ex.get("max_exempt_drift_pp") is not None else ""
    exp = f", expires={ex['expires_on']}" if ex.get("expires_on") else ""
    return (
        f"- {ex.get('asset_class')} ({ex.get('direction')}, reason={ex.get('reason_code')}{cap}{exp}): "
        f"{ex.get('reason_note')}"
    )


def _drift_and_exemptions_block(db: Any, lang: str) -> List[str]:
    from src.services import advisor_strategy  # noqa: PLC0415
    from src.services.watchers import exemptions  # noqa: PLC0415

    alloc = advisor_strategy.allocation_vs_profile(db)
    all_ex = exemptions.list_deviation_exemptions(db).get("exemptions") or []
    classes = alloc.get("classes") or []
    unexempted = [
        c for c in classes
        if c.get("status") in ("over", "under") and c.get("by_design_exemption") is None
    ]
    matched_ex_ids = {
        int(c["by_design_exemption"]["id"])
        for c in classes
        if c.get("status") in ("over", "under") and isinstance(c.get("by_design_exemption"), dict)
    }
    active_ex = [ex for ex in all_ex if ex.get("effective_state") == "active"]
    covering_ex = [ex for ex in active_ex if int(ex["id"]) in matched_ex_ids]
    non_covering_ex = [ex for ex in active_ex if int(ex["id"]) not in matched_ex_ids]
    lapsed_ex = [
        ex for ex in all_ex
        if ex.get("is_active") and ex.get("effective_state") in ("expired", "lapsed_earmark")
    ]

    lines: List[str] = []
    if unexempted:
        lines.append(_h(lang, "unexempt_heading"))
        for c in unexempted:
            lines.append(
                f"- {c.get('class_name')}: actual {c.get('actual_pct')}% vs target {c.get('target_pct')}% "
                f"(drift {c.get('drift_pct'):+.1f}pp, status={c.get('status')})"
            )
    if covering_ex:
        lines.append(_h(lang, "exempt_heading"))
        for ex in covering_ex:
            lines.append(_format_exemption_line(ex))
    if non_covering_ex:
        lines.append(_h(lang, "exempt_non_covering_heading"))
        for ex in non_covering_ex:
            lines.append(_format_exemption_line(ex))
    if lapsed_ex:
        lines.append(_h(lang, "expired_heading"))
        for ex in lapsed_ex:
            lines.append(
                f"- [{ex.get('effective_state')}] {ex.get('asset_class')} ({ex.get('direction')}, "
                f"reason={ex.get('reason_code')}, expires={ex.get('expires_on')}): {ex.get('reason_note')}"
            )
    return lines


def _decisions_block(db: Any, failed_checks: List[str]) -> List[str]:
    from src.services import loss_review_loop, loss_review_rules  # noqa: PLC0415
    from src.services.watchers import valuation_reviews  # noqa: PLC0415

    lines: List[str] = []
    try:
        vr = valuation_reviews.list_valuation_reviews(db)
        for item in vr.get("reviews") or []:
            if item.get("needs_decision") or item.get("status") == "open":
                lines.append(
                    f"- Overvalued review ({item.get('status')}): {item.get('asset_id')} "
                    f"({item.get('trigger_source')}, {item.get('trigger_metric')}={item.get('current_value') or item.get('trigger_value')})"
                )
    except Exception as exc:  # noqa: BLE001
        logger.warning("rule_exceptions valuation_reviews failed: %s", exc)
        failed_checks.append("valuation_reviews")

    try:
        counts = loss_review_rules.loss_review_counts(db)
        rows = loss_review_loop.list_review_rows(db, status="due")
        if counts.get("overdue", 0) > 0 or counts.get("due_for_recheck", 0) > 0 or rows:
            lines.append(
                f"- Deep-loss reviews: overdue={counts.get('overdue', 0)}, "
                f"due_for_recheck={counts.get('due_for_recheck', 0)}"
            )
            for r in rows[:5]:
                lines.append(
                    f"  - {r.get('asset_id')} ({r.get('status')}, return={r.get('unrealized_return_pct')}%)"
                )
    except Exception as exc:  # noqa: BLE001
        logger.warning("rule_exceptions loss_reviews failed: %s", exc)
        failed_checks.append("loss_reviews")
    return lines


def build_rule_exceptions_context(
    db: Any,
    *,
    language: str = "zh-CN",
    ctx: Optional[Any] = None,
) -> str:
    """Assemble the 7-part deterministic rule-exception context block."""
    lang = language if language in _HEADERS else "zh-CN"
    money = Money(ctx, lang)
    sections: List[str] = [_h(lang, "top")]
    failed_checks: List[str] = []
    parts = [
        ("ratio", "ratio_management", lambda: _ratio_block(db, lang, money)),
        ("d1", "d1_valuation", lambda: _d1_block(db, failed_checks)),
        ("obligations", "obligations", lambda: _obligations_block(db)),
        ("cash", "cash_earmarks", lambda: _cash_block(db, money)),
        ("theses", "asset_theses", lambda: _theses_block(db)),
        ("drift", "allocation_drift", lambda: _drift_and_exemptions_block(db, lang)),
        ("decisions", "required_decisions", lambda: _decisions_block(db, failed_checks)),
    ]
    any_lines = False
    for key, check_name, builder in parts:
        try:
            sub_lines = builder()
        except Exception as exc:  # noqa: BLE001
            logger.warning("rule_exceptions section %s failed: %s", check_name, exc)
            failed_checks.append(check_name)
            continue
        if sub_lines:
            any_lines = True
            sections.append("\n".join([_h(lang, key), *sub_lines]))

    if failed_checks:
        unique_failed = list(dict.fromkeys(failed_checks))
        sections.append(
            "\n".join([
                _h(lang, "failed_heading"),
                _h(lang, "failed_line").format(checks=", ".join(unique_failed)),
            ])
        )
    elif not any_lines:
        sections.append(_h(lang, "all_clear"))
    return "\n\n".join(sections)
