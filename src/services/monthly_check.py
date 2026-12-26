"""Pure Monthly-Check Cockpit domain aggregator (docs/api-specs/monthly-check-cockpit.md).

Composes Phase 1A/1B/1C/2A/P7 domain services directly without recalculating figures and with
zero FastAPI or ``settings_manager`` imports, so Phase 3 MCP can wrap this exact function.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, time
from typing import Any, Callable, Optional

import duckdb

from src.config import load_config
from src.financial_analysis.flow_coverage import coverage_status
from src.services import advisor_pages, advisor_strategy, loss_review_loop
from src.services.intake.commit import get_latest_intake_run
from src.services.light_ledger.clock import app_today
from src.services.loss_review_rules import loss_review_counts
from src.services.money.reporting import ENVELOPE_PAIR, ReportingContext, cny_context, with_envelope
from src.services.ratio_management import get_ratio_management_status
from src.services.source_freshness import get_sources_freshness
from src.services.valuation import anchors as anchors_svc
from src.services.valuation import d1_service
from src.services.watchers import earmarks, exemptions, obligations, theses, valuation_reviews

logger = logging.getLogger(__name__)

_ENVELOPE_KEYS = frozenset({"reporting_currency", "fx_rate", "fx_as_of", "currency_meta"})
_DATA_BLOCKERS = frozenset({
    "no_coverage_data", "month_end_overdue", "coverage_far_behind", "sources_stale", "sources_unknown",
})
_AWAITING_ITEMS_CAP = 20
_UPCOMING_OBLIGATIONS_CAP = 5


def _serialize_month_item(item: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"month": item["month"], "end": item["end"], "state": item["state"]}
    for key in ("overdue", "overdue_after", "done", "total"):
        if key in item:
            out[key] = bool(item[key]) if key == "overdue" else (int(item[key]) if key in ("done", "total") else item[key])
    if "inputs" in item:
        out["inputs"] = [
            {
                "code": str(inp.get("code", "")), "done": bool(inp.get("done")),
                "latest_date": inp.get("latest_date"), "needed_through": inp.get("needed_through"),
                **({"action": inp["action"]} if inp.get("action") else {}),
                **({k: (int(inp[k]) if k == "count" else inp[k]) for k in ("source", "source_system", "count", "evidence", "units_check") if inp.get(k) is not None}),
            }
            for inp in item["inputs"]
        ]
    return out


def _build_intake_and_freshness(db: Any, *, today: date, settings: Optional[dict[str, Any]]) -> dict[str, Any]:
    cfg = settings if settings is not None else load_config()
    cov = coverage_status(db, today=today)
    months = (cov.get("month_end") or {}).get("months") or []
    waiting = [m for m in months if m.get("state") == "waiting"]
    queued = [m for m in months if m.get("state") == "queued"]
    raw_current = waiting[0] if waiting else (queued[0] if queued else (months[-1] if months else None))

    freshness = get_sources_freshness(db, cfg, today=today)
    enabled = [f for f in freshness.values() if f.stale_status != "disabled"]
    stale = sorted((f for f in enabled if f.stale_status == "stale"), key=lambda f: f.reader_key)
    unknown = sorted((f for f in enabled if f.stale_status == "unknown"), key=lambda f: f.reader_key)

    try:
        raw_run = get_latest_intake_run(db)
    except duckdb.CatalogException:
        raw_run = None
    latest_run = None if raw_run is None else {
        "batch_id": raw_run["batch_id"], "target_month": raw_run["target_month"],
        "file_count": int(raw_run["file_count"]), "pass_count": int(raw_run["pass_count"]),
        "warn_count": int(raw_run["warn_count"]), "fail_count": int(raw_run["fail_count"]),
        "committed_at": raw_run.get("committed_at"),
    }
    return {
        "coverage": {
            "frozen_end": cov.get("frozen_end"), "coverage_end": cov.get("coverage_end"),
            "next_month": cov.get("next_month"), "in_progress": bool(cov.get("in_progress")),
            "blockers_count": len(cov.get("blockers") or []), "queued_open_count": len(queued),
            "current_month_item": _serialize_month_item(raw_current) if raw_current is not None else None,
        },
        "sources_summary": {
            "total_enabled": len(enabled),
            "fresh": sum(1 for f in enabled if f.stale_status == "fresh"),
            "aging": sum(1 for f in enabled if f.stale_status == "aging"),
            "stale": len(stale),
            "exempt": sum(1 for f in enabled if f.stale_status == "exempt"),
            "unknown": len(unknown),
            "stale_sources": [
                {"reader_key": f.reader_key, "data_through": f.data_through, "age_days": f.age_days,
                 "threshold_days": f.threshold_days, "web_managed": bool(f.web_managed)}
                for f in stale
            ],
            "unknown_sources": [
                {"reader_key": f.reader_key, "threshold_days": f.threshold_days, "web_managed": bool(f.web_managed)}
                for f in unknown
            ],
        },
        "latest_intake_run": latest_run,
        "links": {"intake": "/import", "data_sources": "/data-sources#month-end"},
    }


def _build_ratio_management(db: Any, *, ctx: ReportingContext, today: date) -> dict[str, Any]:
    raw_status = get_ratio_management_status(db, ctx=ctx)
    status = {k: v for k, v in raw_status.items() if k not in _ENVELOPE_KEYS}
    alloc = advisor_strategy.allocation_vs_profile(db, today=today)
    profile, classes = alloc.get("risk_profile"), alloc.get("classes") or []
    unexempted = [
        {"class_name": c["class_name"], "class_name_cn": c.get("class_name_cn"),
         "actual_pct": c["actual_pct"], "target_pct": c["target_pct"],
         "drift_pct": c["drift_pct"], "status": c["status"]}
        for c in classes
        if c.get("drift_pct") is not None and c.get("status") in ("over", "under") and c.get("by_design_exemption") is None
    ]
    by_design = [
        {"class_name": c["class_name"], "class_name_cn": c.get("class_name_cn"), "drift_pct": c.get("drift_pct"),
         "reason_code": c["by_design_exemption"]["reason_code"], "reason_note": c["by_design_exemption"]["reason_note"],
         "expires_on": c["by_design_exemption"].get("expires_on")}
        for c in classes if c.get("by_design_exemption") is not None
    ]
    return {
        "status": status,
        "allocation_summary": {
            "risk_profile_name": profile.get("name") if isinstance(profile, dict) else None,
            "drifting_count": alloc.get("drifting_count"),
            "exempted_drifting_count": alloc.get("exempted_drifting_count"),
            "unexempted_drifting_classes": unexempted,
            "by_design_deviations": by_design,
        },
        "links": {"compass": "/compass", "settings": "/settings", "alignment": "/advisor/strategy?tab=alignment"},
    }


def _build_valuation(db: Any, *, today: date) -> dict[str, Any]:
    return {"d1": d1_service.get_d1_panel(db, today=today), "anchors": anchors_svc.get_anchors(db, today=today)["anchors"], "links": {"valuation": "/valuation"}}


def _build_watchers(db: Any, *, ctx: ReportingContext, today: date) -> dict[str, Any]:
    ob = obligations.list_obligations(db, status="active", today=today)
    all_active = ob["obligations"]
    urgent = [i for i in all_active if i.get("urgency") in ("overdue", "due_soon")]
    upcoming = [i for i in all_active if i.get("urgency") == "upcoming"][:_UPCOMING_OBLIGATIONS_CAP]
    em = earmarks.list_cash_earmarks(db, status="active", ctx=ctx, today=today)
    th = theses.list_asset_theses(db, status="active", today=today)
    ex = exemptions.list_deviation_exemptions(db, today=today)
    expired_count = sum(
        1 for item in ex["exemptions"]
        if item.get("is_active") and item.get("effective_state") in ("expired", "lapsed_earmark")
    )
    return {
        "obligations_summary": ob["summary"], "urgent_obligations": urgent + upcoming,
        "earmarks_reconciliation": em["reconciliation"], "active_earmarks": em["earmarks"],
        "theses_summary": th["summary"], "due_theses": [t for t in th["theses"] if t.get("review_due")],
        "expired_exemptions_count": expired_count, "links": {"watch_desk": "/advisor/strategy?tab=watch-desk"},
    }


def _build_overvalued(db: Any, *, today: date) -> dict[str, Any]:
    vr = valuation_reviews.list_valuation_reviews(db, today=today)
    return {"counts": vr["counts"], "items": [i for i in vr["reviews"] if i.get("needs_decision")]}


def _build_loss_reviews(db: Any, *, today: date, now: datetime) -> dict[str, Any]:
    counts = loss_review_counts(db, today=today, now=now)
    rows = loss_review_loop.list_review_rows(db, status="all", now=now)
    items = [
        {"id": int(r["id"]), "asset_id": r["asset_id"], "asset_name": r.get("asset_name"),
         "status": r["status"], "unrealized_return_pct": r.get("unrealized_return_pct"),
         "trigger_threshold_pct": r.get("trigger_threshold_pct"), "ruling": r.get("ruling"),
         "next_review_date": r.get("next_review_date"), "days_open": r.get("days_open"),
         "recheck_due": bool(r.get("recheck_due"))}
        for r in rows if r.get("status") == "open" or r.get("recheck_due")
    ]
    return {"counts": counts, "items": items}


def _build_awaiting_verdict(db: Any, *, today: date) -> dict[str, Any]:
    res = advisor_pages.list_decisions(db, today=today, status="awaiting", limit=200)
    summary = res["summary"]
    raw_items = sorted(
        res["decisions"],
        key=lambda d: (0 if (d.get("verdict") or {}).get("status") == "due" else 1, str(d.get("date") or ""), int(d.get("id") or 0)),
    )
    truncated = int(res.get("total", len(raw_items))) > _AWAITING_ITEMS_CAP or len(raw_items) > _AWAITING_ITEMS_CAP
    items = [
        {"id": int(d["id"]), "log_date": d["date"], "asset_id": d["asset_id"], "asset_name": d.get("asset_name"),
         "action": d["action"], "verification_status": d.get("verification_status") or "pending",
         "verdict_status": (d.get("verdict") or {}).get("status") or "awaiting", "currency": d.get("currency")}
        for d in raw_items[:_AWAITING_ITEMS_CAP]
    ]
    return {
        "counts": {
            "awaiting_verdict": int(summary["awaiting_verdict"]), "due_for_verdict": int(summary["due_for_verdict"]),
            "due_not_verifiable": int(summary["due_not_verifiable"]),
        },
        "truncated": truncated, "items": items,
    }


def _build_checklist_summary(
    *,
    intake: Optional[dict[str, Any]],
    ratio: Optional[dict[str, Any]],
    valuation: Optional[dict[str, Any]],
    watchers: Optional[dict[str, Any]],
    decisions: Optional[dict[str, Any]],
    failed_sections: list[dict[str, str]],
) -> dict[str, Any]:
    blockers: list[str] = []
    month_end_state: Optional[str] = None
    month_end_waiting_incomplete = month_end_overdue = False
    stale_count = unknown_count = None
    if intake is not None:
        cov, src = intake["coverage"], intake["sources_summary"]
        cur = cov["current_month_item"]
        stale_count, unknown_count = int(src["stale"]), int(src["unknown"])
        month_end_state = cur["state"] if cur is not None else None
        is_waiting = cur is not None and cur.get("state") == "waiting"
        done_less = is_waiting and (cur.get("done") or 0) < (cur.get("total") or 0)
        month_end_waiting_incomplete, month_end_overdue = bool(done_less), bool(done_less and cur.get("overdue") is True)
        if cur is None and cov["coverage_end"] is None:
            blockers.append("no_coverage_data")
        if month_end_overdue:
            blockers.append("month_end_overdue")
        if cov["queued_open_count"] > 0 and not is_waiting:
            blockers.append("coverage_far_behind")
        if stale_count > 0:
            blockers.append("sources_stale")
        if unknown_count > 0:
            blockers.append("sources_unknown")

    ratio_actions = ratio_exceptions = unexempted_drifting = None
    ratio_has_overlap = ratio_has_unknown = False
    if ratio is not None:
        r_status = ratio["status"]
        groups = r_status.get("groups") or []
        if r_status["denominator"].get("basis") == "unavailable":
            blockers.append("denominator_unavailable")
        ratio_actions = sum(1 for g in groups if g.get("action_direction") in ("buy", "reduce") or g.get("requires_exception_review"))
        ratio_exceptions = sum(1 for g in groups if g.get("requires_exception_review"))
        ratio_has_overlap = bool(r_status.get("overlap_warnings"))
        ratio_has_unknown = any(g.get("status") == "unknown" for g in groups)
        alloc_sum = ratio["allocation_summary"]
        unexempted_drifting = None if alloc_sum["drifting_count"] is None else len(alloc_sum["unexempted_drifting_classes"])

    val_recheck = val_vetoed = val_incomplete = anchors_alert = None
    anchor_unassessed = False
    if valuation is not None:
        csi, hsi = valuation["d1"].get("csi") or [], valuation["d1"].get("hsi") or {}
        hsi_sources = hsi.get("sources") or []
        val_recheck = sum(1 for r in csi if r.get("needs_recheck")) + sum(1 for s in hsi_sources if s.get("needs_recheck"))
        val_vetoed = sum(1 for r in csi if r.get("veto_gate") == "vetoed") + (1 if hsi.get("veto_gate") == "vetoed" else 0)
        val_incomplete = sum(1 for r in csi if r.get("veto_gate") == "incomplete") + (1 if hsi.get("veto_gate") == "incomplete" else 0)
        if val_incomplete > 0:
            blockers.append("valuation_gate_incomplete")
        anchor_list = valuation.get("anchors") or []
        anchors_alert = sum(1 for a in anchor_list if a.get("status") in ("near_invalidation", "invalidated"))
        anchor_unassessed = any(a.get("status") is None and a.get("status_reason") != "thresholds_not_set" for a in anchor_list)

    deadlines_overdue = deadlines_due_soon = theses_due = exemptions_expired = None
    earmarks_attention = False
    if watchers is not None:
        deadlines_overdue = int(watchers["obligations_summary"]["overdue"])
        deadlines_due_soon = int(watchers["obligations_summary"]["due_soon"])
        theses_due = int(watchers["theses_summary"]["review_due_count"])
        exemptions_expired = int(watchers["expired_exemptions_count"])
        rec = watchers["earmarks_reconciliation"]
        unenc = rec.get("unencumbered_cash")
        earmarks_attention = bool(rec.get("overlap_warnings") or rec.get("over_allocated_assets") or unenc is None or float(unenc) < 0)

    decisions_required = val_not_assessed = None
    if decisions is not None:
        ov, lr, av = decisions["overvalued"], decisions["loss_reviews"], decisions["awaiting_verdict"]
        if ov is not None:
            val_not_assessed = int(ov["counts"]["not_assessed"])
        if ov is not None and lr is not None and av is not None:
            decisions_required = (
                int(ov["counts"]["needs_decision"]) + int(lr["counts"]["open"])
                + int(lr["counts"]["due_for_recheck"]) + int(av["counts"]["due_for_verdict"])
            )

    partial, has_blockers = len(failed_sections) > 0, len(blockers) > 0
    data_ready = intake is not None and not any(r in _DATA_BLOCKERS for r in blockers) and not month_end_waiting_incomplete
    needs_attention = (
        month_end_waiting_incomplete or month_end_state in ("waiting", "queued")
        or (ratio_actions or 0) > 0 or ratio_has_overlap or ratio_has_unknown
        or (ratio is not None and (unexempted_drifting is None or unexempted_drifting > 0))
        or (val_recheck or 0) > 0 or (val_vetoed or 0) > 0 or (anchors_alert or 0) > 0 or anchor_unassessed
        or (deadlines_overdue or 0) > 0 or (deadlines_due_soon or 0) > 0 or (theses_due or 0) > 0 or (exemptions_expired or 0) > 0
        or earmarks_attention or (decisions_required or 0) > 0 or (val_not_assessed or 0) > 0
    )
    overall_status = (
        "partial_error" if partial else "blocked_data" if has_blockers else "attention_needed" if needs_attention else "ready"
    )
    return {
        "overall_status": overall_status, "partial": partial, "has_blockers": has_blockers,
        "blocker_reasons": blockers, "data_ready": data_ready,
        "month_end_waiting_incomplete": month_end_waiting_incomplete, "month_end_overdue": month_end_overdue,
        "stale_sources_count": stale_count, "unknown_sources_count": unknown_count, "month_end_state": month_end_state,
        "ratio_actions_count": ratio_actions, "ratio_exception_count": ratio_exceptions,
        "unexempted_drifting_count": unexempted_drifting, "valuation_recheck_count": val_recheck,
        "valuation_vetoed_count": val_vetoed, "valuation_incomplete_count": val_incomplete,
        "anchors_alert_count": anchors_alert, "deadlines_overdue_count": deadlines_overdue,
        "deadlines_due_soon_count": deadlines_due_soon, "theses_due_count": theses_due,
        "exemptions_expired_count": exemptions_expired, "decisions_required_count": decisions_required,
        "valuation_not_assessed_count": val_not_assessed,
    }


def get_monthly_check_snapshot(
    db: Any,
    *,
    ctx: Optional[ReportingContext] = None,
    today: Optional[date] = None,
    settings: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Build the 5-section Monthly-Check Cockpit snapshot (read-only, MCP-ready)."""
    on = today if today is not None else app_today()
    rctx = ctx if isinstance(ctx, ReportingContext) else cny_context(db, today=on)
    now = datetime.combine(on, time(12, 0))

    failed_sections: list[dict[str, str]] = []
    top_level_failures = 0
    last_exc: Optional[Exception] = None

    def _run(name: str, fn: Callable[[], dict[str, Any]]) -> Optional[dict[str, Any]]:
        nonlocal top_level_failures, last_exc
        try:
            return fn()
        except Exception as exc:
            logger.exception("monthly_check: section %s failed", name)
            failed_sections.append({"section": name, "error_type": type(exc).__name__})
            top_level_failures += 1
            last_exc = exc
            return None

    intake = _run("intake_and_freshness", lambda: _build_intake_and_freshness(db, today=on, settings=settings))
    ratio = _run("ratio_management", lambda: _build_ratio_management(db, ctx=rctx, today=on))
    valuation = _run("valuation", lambda: _build_valuation(db, today=on))
    watchers = _run("watchers", lambda: _build_watchers(db, ctx=rctx, today=on))

    sub_builders: tuple[tuple[str, str, Callable[[], dict[str, Any]]], ...] = (
        ("overvalued", "decisions_overvalued", lambda: _build_overvalued(db, today=on)),
        ("loss_reviews", "decisions_loss_reviews", lambda: _build_loss_reviews(db, today=on, now=now)),
        ("awaiting_verdict", "decisions_awaiting_verdict", lambda: _build_awaiting_verdict(db, today=on)),
    )
    sub_results: dict[str, Optional[dict[str, Any]]] = {}
    sub_failures: list[dict[str, str]] = []
    last_sub_exc: Optional[Exception] = None
    for key, sec_name, fn in sub_builders:
        try:
            sub_results[key] = fn()
        except Exception as exc:
            logger.exception("monthly_check: sub-queue %s failed", sec_name)
            sub_results[key] = None
            sub_failures.append({"section": sec_name, "error_type": type(exc).__name__})
            last_sub_exc = exc

    decisions_queue: Optional[dict[str, Any]]
    if len(sub_failures) == len(sub_builders) and last_sub_exc is not None:
        decisions_queue = None
        failed_sections.append({"section": "decisions_queue", "error_type": type(last_sub_exc).__name__})
        top_level_failures += 1
        last_exc = last_sub_exc
    else:
        failed_sections.extend(sub_failures)
        decisions_queue = {
            "overvalued": sub_results["overvalued"], "loss_reviews": sub_results["loss_reviews"],
            "awaiting_verdict": sub_results["awaiting_verdict"],
            "links": {
                "valuation_reviews": "/advisor/reviews?tab=valuation-reviews",
                "loss_reviews": "/advisor/reviews?tab=loss-reviews",
                "awaiting_verdict": "/advisor/decisions?tab=awaiting-verdict",
            },
        }

    if top_level_failures == 5 and last_exc is not None:
        raise last_exc

    rctx.today_rate(ENVELOPE_PAIR)
    summary = _build_checklist_summary(
        intake=intake, ratio=ratio, valuation=valuation, watchers=watchers,
        decisions=decisions_queue, failed_sections=failed_sections,
    )
    return with_envelope({
        "as_of": on.isoformat(), "checklist_summary": summary, "failed_sections": failed_sections,
        "intake_and_freshness": intake, "ratio_management": ratio, "valuation": valuation,
        "watchers": watchers, "decisions_queue": decisions_queue,
    }, rctx)
