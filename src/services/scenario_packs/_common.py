"""Shared helpers, formatting, and asset catalog for Scenario Context Export 2.0."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from src.config import load_config
from src.database.connector import project_root
from src.services.ai_advisor.context_money import Money
from src.services.money.reporting import ReportingContext
from src.services.valuation.fetchers.book_value import normalize_ticker
from src.services.watchers._common import QTY_TOL, load_active_holding_quantities, load_asset_meta, table_exists

logger = logging.getLogger(__name__)

SCENARIO_PACK_IDS = (
    "monthly_check",
    "quarterly_north_star",
    "single_asset_decision",
    "risk_verification",
)
PACK_IDS = SCENARIO_PACK_IDS + ("full",)

PACK_DESCRIPTORS: Tuple[Dict[str, Any], ...] = (
    {
        "id": "monthly_check",
        "requires_asset_id": False,
        "default_filename_prefix": "Huinsight_Monthly_Check_Pack",
        "section_keys": [
            "readiness",
            "freshness",
            "ratio_management",
            "valuation_d1",
            "watch_desk",
            "decisions_queue",
            "agent_checklist",
        ],
    },
    {
        "id": "quarterly_north_star",
        "requires_asset_id": False,
        "default_filename_prefix": "Huinsight_Quarterly_North_Star_Pack",
        "section_keys": [
            "portfolio_allocation",
            "north_star",
            "returns_and_risk",
            "decisions_and_memos",
            "agent_checklist",
        ],
    },
    {
        "id": "single_asset_decision",
        "requires_asset_id": True,
        "default_filename_prefix": "Huinsight_Single_Asset",
        "section_keys": [
            "position_summary",
            "holding_thesis",
            "valuation_and_anchors",
            "watchers_and_reviews",
            "decision_history",
            "agent_checklist",
        ],
    },
    {
        "id": "risk_verification",
        "requires_asset_id": False,
        "default_filename_prefix": "Huinsight_Risk_Verification_Pack",
        "section_keys": [
            "concentration_and_ratios",
            "liquidity_isolation",
            "risk_and_fx",
            "valuation_and_drift_risks",
            "freshness_caveats",
            "agent_checklist",
        ],
    },
    {
        "id": "full",
        "requires_asset_id": False,
        "default_filename_prefix": "Personal_Investment_Analysis_Context",
        "section_keys": [
            "portfolio_state",
            "performance",
            "market_environment",
            "holdings_detail",
            "valuation_dashboard",
        ],
    },
)

_SAFE_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")
_PACKAGE_ROOT = Path(__file__).resolve().parents[3]


def load_pack_config() -> Dict[str, Any]:
    """Load config/settings.yaml via project_root(), falling back to package root in DB-isolated runs."""
    candidate = project_root() / "config" / "settings.yaml"
    if candidate.exists() or candidate.with_suffix(".example.yaml").exists():
        return load_config(str(candidate))
    return load_config(str(_PACKAGE_ROOT / "config" / "settings.yaml"))


class ScenarioPackError(ValueError):
    """Domain validation error for scenario pack export (HTTP 422 / MCP isError)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ScenarioPackNotFoundError(ScenarioPackError):
    """Target asset not found for single_asset_decision (HTTP 404 / MCP isError)."""


@dataclass(frozen=True)
class ScenarioPackResult:
    pack: str
    language: str
    as_of: str
    filename: str
    markdown: str
    asset_id: Optional[str] = None


def safe_asset_slug(asset_id: str) -> str:
    """Strictly ASCII filename slug so Content-Disposition stays latin-1 safe."""
    cleaned = _SAFE_SLUG_RE.sub("_", asset_id or "").strip("._-")[:64]
    return cleaned or "asset"


def pack_filename(pack: str, as_of: date, asset_id: Optional[str] = None) -> str:
    ymd = as_of.strftime("%Y%m%d")
    if pack == "full":
        return f"Personal_Investment_Analysis_Context_{ymd}.md"
    if pack == "monthly_check":
        return f"Huinsight_Monthly_Check_Pack_{ymd}.md"
    if pack == "quarterly_north_star":
        return f"Huinsight_Quarterly_North_Star_Pack_{ymd}.md"
    if pack == "single_asset_decision":
        return f"Huinsight_Single_Asset_{safe_asset_slug(asset_id or '')}_{ymd}.md"
    if pack == "risk_verification":
        return f"Huinsight_Risk_Verification_Pack_{ymd}.md"
    raise ScenarioPackError("ERR_EXPORT_PACK_INVALID", "Unsupported scenario pack")


def tr(lang: str, en: str, zh: str) -> str:
    return zh if lang == "zh-CN" else en


def pack_header(
    db: Any,
    *,
    pack_id: str,
    title_en: str,
    title_zh: str,
    language: str,
    ctx: ReportingContext,
    as_of: date,
) -> List[str]:
    """Deterministic 3-line header: title, date-only as_of (no wall clock), T10.2 amounts_line."""
    money = Money(ctx, language)
    return [
        f"# {tr(language, title_en, title_zh)}",
        f"As of: {as_of.isoformat()} | Pack: {pack_id}",
        money.amounts_line(db),
        "",
    ]


def fmt_money(
    money: Money,
    value: Optional[float],
    reason: Optional[str] = None,
    *,
    signed: bool = False,
    digits: int = 0,
) -> str:
    """Format a monetary amount in served currency R; never fabricate 0 for unknown."""
    if value is None:
        return money.unknown(reason)
    num = float(value)
    if signed:
        prefix = "−" if num < 0 else ("+" if num > 0 else "")
        return f"{prefix}{money.symbol}{abs(num):,.{digits}f}"
    return f"{money.symbol}{num:,.{digits}f}"


def fmt_fx_currency_effect(money: Money, fx_tot: Dict[str, Any], language: str) -> str:
    """Format total currency effect, explicitly labelling partial totals with missing group names."""
    base = fmt_money(money, fx_tot.get("currency_effect"), fx_tot.get("reason"), signed=True)
    if fx_tot.get("currency_effect") is not None and fx_tot.get("complete") is False:
        missing = [str(m) for m in (fx_tot.get("missing") or []) if m]
        missing_str = ", ".join(missing) if missing else tr(language, "some groups", "部分分组")
        return f"{base} ({tr(language, f'Partial: {missing_str}', f'部分：{missing_str}')})"
    return base


def fmt_pct(
    money: Money,
    value: Optional[float],
    reason: Optional[str] = None,
    *,
    digits: int = 2,
    signed: bool = False,
) -> str:
    if value is None:
        return money.unknown(reason) if reason else "—"
    num = float(value)
    if signed and num > 0:
        return f"+{num:.{digits}f}%"
    return f"{num:.{digits}f}%"


def fmt_num(value: Optional[float], *, digits: int = 2, blank: str = "—") -> str:
    return blank if value is None else f"{float(value):.{digits}f}"


def fmt_native(value: Optional[float], currency: Optional[str], *, digits: int = 2) -> str:
    if value is None:
        return "—"
    cur = f"{currency} " if currency else ""
    return f"{cur}{float(value):,.{digits}f}"


def _escape_cell(value: Any) -> str:
    if value is None:
        return "—"
    return str(value).replace("\n", " ").replace("|", "\\|").strip() or "—"


def md_table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> List[str]:
    lines = [
        "| " + " | ".join(_escape_cell(h) for h in headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(_escape_cell(cell) for cell in row) + " |")
    return lines


def run_section(name: str, language: str, fn: Callable[[], List[str]]) -> List[str]:
    """Run one pack section in isolation; emit bilingual degraded notice on failure."""
    try:
        return fn()
    except Exception as exc:
        logger.exception("scenario_packs: section %s failed", name)
        return [
            tr(
                language,
                f"> [Degraded: {name} unavailable ({type(exc).__name__})]",
                f"> [降级提示：{name} 暂不可用（{type(exc).__name__}）]",
            ),
            "",
        ]


def asset_anchor_keys(asset_id: str, anchor_ticker: Optional[str] = None, extra: Sequence[str] = ()) -> set[str]:
    """Candidate normalized anchor tickers associated with an asset_id."""
    keys: set[str] = set()
    for candidate in (asset_id, anchor_ticker, *extra):
        if candidate:
            norm = normalize_ticker(str(candidate))
            if norm:
                keys.add(norm)
    if "_" in asset_id:
        tail = normalize_ticker(asset_id.rsplit("_", 1)[-1])
        if tail:
            keys.add(tail)
    return keys


def list_candidate_assets(db: Any) -> List[Dict[str, Any]]:
    """Held-first candidate assets for single_asset_decision picker (ZERO money fields)."""
    meta = load_asset_meta(db)
    qty_map = load_active_holding_quantities(db)
    held_ids = {aid for aid, (qty, _cur, _name) in qty_map.items() if qty > QTY_TOL}

    thesis_anchors: Dict[str, Optional[str]] = {}
    if table_exists(db, "asset_theses"):
        for r in db.execute("SELECT asset_id, anchor_ticker FROM asset_theses").fetchall():
            if r and r[0]:
                thesis_anchors[str(r[0])] = str(r[1]) if r[1] else None

    anchor_tickers: set[str] = set()
    if table_exists(db, "valuation_anchors"):
        for r in db.execute("SELECT DISTINCT ticker FROM valuation_anchors").fetchall():
            if r and r[0]:
                anchor_tickers.add(normalize_ticker(str(r[0])))

    snap_tickers: Dict[str, List[str]] = {}
    if table_exists(db, "valuation_snapshots"):
        for r in db.execute(
            "SELECT DISTINCT asset_id, ticker, linked_ticker FROM valuation_snapshots WHERE asset_id IS NOT NULL"
        ).fetchall():
            if r and r[0]:
                bucket = snap_tickers.setdefault(str(r[0]), [])
                if r[1]:
                    bucket.append(str(r[1]))
                if r[2]:
                    bucket.append(str(r[2]))

    candidate_ids = held_ids | set(thesis_anchors.keys())
    matched_anchors: set[str] = set()
    items: List[Dict[str, Any]] = []

    for aid in sorted(candidate_ids):
        info = meta.get(aid, {})
        h_name = qty_map[aid][2] if aid in qty_map else None
        display = str(info.get("asset_name") or h_name or aid)
        keys = asset_anchor_keys(aid, thesis_anchors.get(aid), snap_tickers.get(aid, ()))
        hits = keys & anchor_tickers
        matched_anchors.update(hits)
        items.append({
            "asset_id": aid,
            "display_name": display,
            "asset_class": info.get("asset_class"),
            "asset_class_cn": info.get("asset_class_cn"),
            "is_held": aid in held_ids,
            "has_thesis": aid in thesis_anchors,
            "has_anchor": bool(hits),
        })

    for ticker in sorted(anchor_tickers - matched_anchors):
        info = meta.get(ticker, {})
        items.append({
            "asset_id": ticker,
            "display_name": str(info.get("asset_name") or ticker),
            "asset_class": info.get("asset_class"),
            "asset_class_cn": info.get("asset_class_cn"),
            "is_held": False,
            "has_thesis": ticker in thesis_anchors,
            "has_anchor": True,
        })

    items.sort(key=lambda it: (not it["is_held"], it["display_name"].lower(), it["asset_id"]))
    return items
