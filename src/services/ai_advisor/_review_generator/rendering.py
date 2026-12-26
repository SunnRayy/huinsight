"""Review payload normalization and the markdown of the saved review."""

from __future__ import annotations

from typing import Optional

from src.services.ai_advisor._review_generator import facade
from src.services.ai_advisor.context_money import Money
from src.services.ai_advisor.section_ids import DEFAULT_LANGUAGE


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
    f = facade()
    money = money or f.Money(None, "en")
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
    f = facade()
    md_labels = f._REVIEW_MARKDOWN_LABELS.get(language) or f._REVIEW_MARKDOWN_LABELS[f.DEFAULT_LANGUAGE]
    lines: list[str] = []

    for key in f.REVIEW_SECTION_IDS:
        section = content_json.get(key, {})
        narrative = (
            section.get("narrative", "") if isinstance(section, dict) else str(section)
        )
        lines.append(f"## {f.section_label(key, language)}")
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
