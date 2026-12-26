"""Pure universe evaluation & trigger resolution for valuation_reviews (rules-and-watchers.md A6)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from src.services.freshness import is_cash_like
from src.services.rule_buckets import classify_asset_bucket
from src.services.valuation import anchors as anchors_svc
from src.services.valuation.collector import BOND_ETF_TICKERS, FUND_TO_INDEX_MAP, HK_ETF_PROXY_MAP
from src.services.valuation.fetchers.book_value import normalize_ticker
from src.services.valuation.latest_snapshots import get_latest_valuation_snapshots
from src.services.verification_config import load_verification_config
from src.services.watchers._common import QTY_TOL, as_date, table_exists

VALUATION_MAX_AGE_DAYS = 14
_ASSET_PREFIXES = ("US_STK_", "US_ETF_", "RSU_", "CN_FUND_", "HK_FUND_")


@dataclass(frozen=True)
class HoldingInfo:
    asset_id: str
    asset_name: str
    asset_class: Optional[str]
    asset_class_cn: Optional[str]
    valued: bool = True


@dataclass(frozen=True)
class LiveEval:
    live_state: str                     # triggered | clear | unknown
    trigger_source: Optional[str]       # valuation_high | anchor_invalidated | None
    trigger_metric: Optional[str]
    current_value: Optional[float]
    current_percentile: Optional[float]


def _strip_prefix(asset_id: str) -> str:
    for prefix in _ASSET_PREFIXES:
        if asset_id.startswith(prefix):
            return asset_id[len(prefix):]
    return asset_id


def _norm_ticker(asset_id: str) -> str:
    return normalize_ticker(_strip_prefix(asset_id))


def _load_active_holdings(db: Any) -> Dict[str, HoldingInfo]:
    rows = db.execute(
        """
        WITH latest_per_asset AS (
            SELECT asset_id, MAX(snapshot_date) AS latest_date
            FROM holdings WHERE is_shadow = FALSE GROUP BY asset_id
        )
        SELECT h.asset_id, COALESCE(MAX(r.display_name), MAX(h.asset_name), h.asset_id),
               MAX(r.asset_class), MAX(tc.name_cn),
               SUM(COALESCE(h.market_value, 0)) > 0
        FROM holdings h
        JOIN latest_per_asset lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
        LEFT JOIN asset_registry r ON h.asset_id = r.canonical_id
        LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
        WHERE h.is_shadow = FALSE
        GROUP BY h.asset_id
        HAVING SUM(COALESCE(h.quantity, 0)) > ?
        """,
        [float(QTY_TOL)],
    ).fetchall()
    return {
        str(r[0]): HoldingInfo(str(r[0]), str(r[1] or r[0]), r[2], r[3], bool(r[4]))
        for r in rows if r and r[0]
    }


def _load_theses_map(db: Any) -> Dict[str, Tuple[str, str, Optional[str]]]:
    if not table_exists(db, "asset_theses"):
        return {}
    rows = db.execute(
        "SELECT asset_id, thesis_summary, invalidation_criteria, anchor_ticker "
        "FROM asset_theses WHERE status = 'active'"
    ).fetchall()
    return {str(r[0]): (str(r[1]), str(r[2]), str(r[3]) if r[3] else None) for r in rows if r and r[0]}


def _load_source_ticker_map(db: Any) -> Dict[str, List[str]]:
    if not table_exists(db, "asset_source_mappings"):
        return {}
    rows = db.execute("SELECT canonical_id, source_id FROM asset_source_mappings").fetchall()
    out: Dict[str, List[str]] = {}
    for cid, sid in rows:
        if cid and sid:
            out.setdefault(str(cid), []).append(normalize_ticker(str(sid)))
    return out


def _index_snapshots(snaps: List[Dict[str, Any]]) -> Tuple[Dict[str, Dict[str, Any]], ...]:
    d_asset: Dict[str, Dict[str, Any]] = {}
    d_ticker: Dict[str, Dict[str, Any]] = {}
    t_ticker: Dict[str, Dict[str, Any]] = {}
    t_norm: Dict[str, Dict[str, Any]] = {}
    t_linked: Dict[str, Dict[str, Any]] = {}
    for row in snaps:
        kind = str(row.get("row_kind") or "")
        ticker = str(row.get("ticker") or "").strip()
        if kind in ("holding", "watchlist"):
            aid = row.get("asset_id")
            if aid and (str(aid) not in d_asset or kind == "holding"):
                d_asset[str(aid)] = row
            if ticker:
                nt = normalize_ticker(ticker)
                if nt not in d_ticker or kind == "holding":
                    d_ticker[nt] = row
        elif kind == "tracked_index":
            if ticker:
                t_ticker[ticker] = row
                t_norm[normalize_ticker(ticker)] = row
            linked = row.get("linked_ticker")
            if linked:
                lk = str(linked).strip()
                t_linked[lk] = row
                t_linked[normalize_ticker(lk)] = row
    return d_asset, d_ticker, t_ticker, t_norm, t_linked


def _extract_snap_metrics(
    row: Mapping[str, Any], source_row: Optional[Mapping[str, Any]] = None
) -> Tuple[Optional[str], Optional[float], Optional[float]]:
    pct_raw = row.get("percentile_value")
    pct = float(pct_raw) if pct_raw is not None else None
    metric = row.get("percentile_metric")
    if metric:
        metric_str = str(metric)
        holder = source_row if source_row is not None else row
        val = holder.get(metric_str)
        return metric_str, (float(val) if val is not None else None), pct
    cls = str(row.get("asset_class") or "")
    preferred = (
        ("pe_forward", "pe_ttm", "pb_ratio") if cls in ("US_STOCK", "US_ETF")
        else ("pe_ttm", "pb_ratio", "pe_forward")
    )
    for key in preferred:
        if row.get(key) is not None:
            return key, float(row[key]), pct
    return None, None, pct


def _eval_trigger_a(
    holding: HoldingInfo, direct: Optional[Dict[str, Any]],
    t_ticker: Mapping[str, Dict[str, Any]], t_norm: Mapping[str, Dict[str, Any]],
    t_linked: Mapping[str, Dict[str, Any]], today: date,
) -> Tuple[str, Optional[str], Optional[float], Optional[float]]:
    chosen = direct
    if chosen is None or chosen.get("valuation_signal") in (None, "N/A"):
        raw_code, norm = _strip_prefix(holding.asset_id), _norm_ticker(holding.asset_id)
        hk_proxy = HK_ETF_PROXY_MAP.get(raw_code, "")
        proxy = (
            t_ticker.get(FUND_TO_INDEX_MAP.get(raw_code, ""))
            or t_ticker.get(hk_proxy)
            or (t_norm.get(normalize_ticker(hk_proxy)) if hk_proxy else None)
            or t_linked.get(raw_code)
            or t_linked.get(norm)
        )
        if proxy is not None:
            chosen = proxy
    if chosen is None:
        return "unknown", None, None, None

    src_series = chosen.get("signal_source_series")
    source_row = t_ticker.get(str(src_series)) if src_series else None
    metric, val, pct = _extract_snap_metrics(chosen, source_row=source_row)
    if src_series:
        eff_date, eff_stale = as_date(chosen.get("canonical_snapshot_date")), bool(chosen.get("canonical_is_stale"))
    else:
        eff_date, eff_stale = as_date(chosen.get("snapshot_date")), bool(chosen.get("is_stale"))
    sig = chosen.get("valuation_signal")
    fresh = (
        not eff_stale and eff_date is not None
        and (today - eff_date).days <= VALUATION_MAX_AGE_DAYS and sig in ("LOW", "FAIR", "HIGH")
    )
    if fresh and sig == "HIGH":
        return "triggered", metric, val, pct
    if fresh and sig in ("LOW", "FAIR"):
        return "clear", metric, val, pct
    return "unknown", metric, val, pct


def _eval_trigger_b(
    holding: HoldingInfo, direct: Optional[Dict[str, Any]], thesis_anchor_ticker: Optional[str],
    source_tickers: Sequence[str], anchors_by_ticker: Mapping[str, List[Dict[str, Any]]],
) -> Tuple[str, Optional[str], Optional[float]]:
    candidates: List[str] = []
    if thesis_anchor_ticker:
        candidates.append(normalize_ticker(thesis_anchor_ticker))
    candidates.append(_norm_ticker(holding.asset_id))
    candidates.extend(source_tickers)
    if direct and direct.get("ticker"):
        candidates.append(normalize_ticker(str(direct["ticker"])))

    matched: List[Dict[str, Any]] = []
    seen: Set[Tuple[str, str]] = set()
    for ticker in candidates:
        for a in anchors_by_ticker.get(ticker, ()):
            key = (str(a["ticker"]), str(a["metric"]))
            if key not in seen:
                seen.add(key)
                matched.append(a)
    if not matched:
        return "not_applicable", None, None

    matched.sort(key=lambda a: (str(a["ticker"]), str(a["metric"])))
    triggered: List[Dict[str, Any]] = []
    unknowns: List[Dict[str, Any]] = []
    for a in matched:
        denom = a.get("denominator")
        fresh = (
            not bool(a.get("price_is_stale")) and denom is not None
            and not bool(denom.get("is_stale")) and a.get("status") is not None
        )
        if fresh and a["status"] == "invalidated":
            triggered.append(a)
        elif not (fresh and a["status"] in ("below_recovery", "neutral", "near_invalidation")):
            unknowns.append(a)

    if triggered:
        return "triggered", str(triggered[0]["metric"]), triggered[0].get("current_value")
    if unknowns:
        return "unknown", str(unknowns[0]["metric"]), unknowns[0].get("current_value")
    return "clear", str(matched[0]["metric"]), matched[0].get("current_value")


def _pick_reading(
    a_metric: Optional[str], a_val: Optional[float], a_pct: Optional[float],
    b_metric: Optional[str], b_val: Optional[float],
) -> Tuple[Optional[str], Optional[float], Optional[float]]:
    """Pair (metric, value, percentile) from one source only — never mix Trigger A and Trigger B."""
    if a_metric is not None or a_val is not None or a_pct is not None:
        return a_metric, a_val, a_pct
    if b_metric is not None or b_val is not None:
        return b_metric, b_val, None
    return None, None, None


def evaluate_universe(
    db: Any, today: date,
) -> Tuple[
    Dict[str, HoldingInfo],
    Dict[str, HoldingInfo],
    Dict[str, LiveEval],
    Dict[str, Tuple[str, str, Optional[str]]],
]:
    held_all = _load_active_holdings(db)
    cfg, theses, source_tickers = load_verification_config(), _load_theses_map(db), _load_source_ticker_map(db)
    snaps = get_latest_valuation_snapshots(db, today=today) if table_exists(db, "valuation_snapshots") else []
    d_asset, d_ticker, t_ticker, t_norm, t_linked = _index_snapshots(snaps)

    anchors_by_ticker: Dict[str, List[Dict[str, Any]]] = {}
    if table_exists(db, "valuation_anchors"):
        for a in anchors_svc.get_anchors(db, today=today).get("anchors", []):
            anchors_by_ticker.setdefault(normalize_ticker(str(a["ticker"])), []).append(a)

    eligible: Dict[str, HoldingInfo] = {}
    live: Dict[str, LiveEval] = {}
    for aid, h in held_all.items():
        if is_cash_like(aid, h.asset_class or "", cfg):
            continue
        if classify_asset_bucket(aid, cfg=cfg) in ("compliance", "ratio"):
            continue
        norm = _norm_ticker(aid)
        direct = d_asset.get(aid) or d_ticker.get(norm)
        if (
            h.asset_class == "US_BOND_ETF"
            or norm in BOND_ETF_TICKERS
            or (direct is not None and direct.get("asset_class") == "US_BOND_ETF")
        ):
            continue
        eligible[aid] = h
        if not h.valued:
            # Temporarily unpriced or zero-value holding stays in held_all/eligible (so open reviews
            # are never closed as resolved_sold/resolved_cooled) but stays out of live/scanned/not_assessed.
            continue
        a_state, a_metric, a_val, a_pct = _eval_trigger_a(h, direct, t_ticker, t_norm, t_linked, today)
        thesis_anchor = theses[aid][2] if aid in theses else None
        b_state, b_metric, b_val = _eval_trigger_b(
            h, direct, thesis_anchor, source_tickers.get(aid, ()), anchors_by_ticker
        )
        # Precedence: anchor_invalidated > valuation_high; any unknown blocks clear.
        if b_state == "triggered":
            live[aid] = LiveEval("triggered", "anchor_invalidated", b_metric, b_val, None)
        elif a_state == "triggered":
            live[aid] = LiveEval("triggered", "valuation_high", a_metric, a_val, a_pct)
        elif a_state == "unknown" or b_state == "unknown":
            m, v, p = _pick_reading(a_metric, a_val, a_pct, b_metric, b_val)
            live[aid] = LiveEval("unknown", None, m, v, p)
        elif a_state == "clear" or b_state == "clear":
            m, v, p = _pick_reading(a_metric, a_val, a_pct, b_metric, b_val)
            live[aid] = LiveEval("clear", None, m, v, p)
        else:
            m, v, p = _pick_reading(a_metric, a_val, a_pct, b_metric, b_val)
            live[aid] = LiveEval("unknown", None, m, v, p)
    return held_all, eligible, live, theses
