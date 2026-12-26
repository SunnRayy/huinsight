"""Monthly per-asset attribution engine (Attribution & Flows Program WS-1).

Decomposes Δmarket_value per (month, asset) into price / trade / transfer /
income effects + residual, per docs/api-specs/attribution.md (normative
computation model — read that file before changing formulas here).

Key rules (see CLAUDE.md / AGENTS.md):
  - Rule 3: NEVER global MAX(snapshot_date) — always per-asset.
  - Rule 7: NEVER asset_registry.is_rebalanceable — use taxonomy_classes via
    the COALESCE(tc.is_rebalanceable, r.is_rebalanceable, TRUE) pattern.
  - Attribution cash cost: cash-like assets carry cost=0 semantics; their
    delta is explained via cash_flow_tags, not price/trade effects.

FX (Program DCY WS-3c, docs/api-specs/fx-effect.md A7): the currency move is split out
of price_effect into fx_effect by src.services.attribution_fx (native prices and the
boundary rows' own rates; trades, vests and transfers at dated fx_daily rates). There
is no constant or today's-rate fallback any more: an unknown rate is unknown.

compute_month() / compute_range() are the WRITE path (delete month
partition + rewrite, idempotent). compute_month_raw() is the pure READ-ONLY
computation with no side effects, kept separate so callers (tests, ad-hoc
report queries) can inspect results without touching the DB.
"""
from __future__ import annotations

import json
import logging
from calendar import monthrange
from datetime import date
from typing import Optional

from src.services.attribution_fx import (
    FX_RATE_MISSING,
    RECOMPUTE_FLAG,
    RateBook,
    asset_effects,
    combine_native,
    exposure_estimates,
)
from src.services import attribution_balance as bal
from src.services import attribution_read_in_r as rr
from src.services.light_ledger.flow_feed import FlowFeed
from src.services.money.native import has_native_columns
from src.services.north_star_flows import FS_CASH_FLOW_MIN_CNY, _compose_fs_cash_key, _is_fs_cash_asset
from src.services.transaction_source_selector import LEGACY_TRANSACTION_SOURCES
from src.sync.phases._common import LEGACY_HOLDING_SOURCES

logger = logging.getLogger(__name__)

HISTORY_FLOOR_MONTH = date(2026, 1, 1)
# B38: holdings sources that are never added to a reader row at a boundary: the PIS family
# (LEGACY_HOLDING_SOURCES) and 'AIA', the deprecated AI-advisor import (nothing writes it any more;
# its 2026-02-06..09 rows are stale CNY copies of Schwab positions and were added to the Schwab,
# IBKR and Consolidated value at every later month end). Both are only a history floor: used when
# an asset has no other row on or before the boundary, and then never rolled forward. Local to
# attribution on purpose: LEGACY_HOLDING_SOURCES also drives the sync's shadowing and FX revalue.
BOUNDARY_LEGACY_SOURCES = frozenset(LEGACY_HOLDING_SOURCES) | {"AIA"}
# B44: sources whose every snapshot lists all their positions. An asset missing from such a source's
# newest snapshot on or before the boundary was closed there (a fund sold before its reader existed, a
# policy that was replaced) and nothing writes a zero row for it.
FULL_LIST_SOURCES = BOUNDARY_LEGACY_SOURCES | {"Insurance_Excel"}
# P9 (docs/archive/2026-12-11-attribution-stale-close.md): set once every stored month was recomputed
# with rolled-forward boundary values. v2 (B44): once more, after a snapshot price stored in CNY was
# converted twice (2025-12-31 opening value, so January) and with the balance-type rules
# (src/services/attribution_balance.py).
STALE_CLOSE_FLAG = "attribution_stale_close_v3"
# B33: a sync step that rewrote holdings history (src/sync/phases/rsu_restate.py) leaves the
# earliest month it changed here; recompute_after_sync starts there and clears it.
RECOMPUTE_FROM_KEY = "attribution_recompute_from"

_BUY_TYPES = ("buy",)
_SELL_TYPES = ("sell",)
_TRANSFER_IN_TYPES = ("transfer_in",)
_TRANSFER_OUT_TYPES = ("transfer_out",)
_VEST_TYPES = ("vest",)


def _month_start(month: date) -> date:
    return date(month.year, month.month, 1)


def _month_bounds(month: date) -> tuple[date, date, date]:
    """Return (month_start, prev_month_end, month_end) for the calendar month
    containing `month` (any day-of-month is normalized to the 1st)."""
    m_start = _month_start(month)
    if m_start.month == 1:
        prev_end = date(m_start.year - 1, 12, 31)
    else:
        prev_end = date(m_start.year, m_start.month - 1, monthrange(m_start.year, m_start.month - 1)[1])
    m_end = date(m_start.year, m_start.month, monthrange(m_start.year, m_start.month)[1])
    return m_start, prev_end, m_end


def _asset_universe(db, month_end: date) -> list[str]:
    """All asset_ids relevant for this month: those with a non-shadow holdings
    snapshot on/before month_end, or a transaction dated within the month."""
    m_start = date(month_end.year, month_end.month, 1)
    rows = db.execute(
        """
        SELECT DISTINCT asset_id FROM holdings
        WHERE snapshot_date <= ?
        UNION
        SELECT DISTINCT asset_id FROM transactions
        WHERE transaction_date >= ? AND transaction_date <= ?
        """,
        [str(month_end), str(m_start), str(month_end)],
    ).fetchall()
    return [r[0] for r in rows]


def _coauthority_sources() -> "frozenset[str]":
    """AuthorityResolver's co-authority source set (e.g. {Schwab_CSV, Broker_IBKR}).

    Wrapped in its own function (rather than imported at module scope) so tests can
    patch `src.services.attribution.AuthorityResolver` directly, matching the pattern
    in src/sync/reference_export.py. Failures degrade to an empty set (no co-authority
    exclusion) rather than breaking valuation.
    """
    from src.identity.authority_resolver import AuthorityResolver

    try:
        return AuthorityResolver().coauthority_sources()
    except Exception:
        logger.warning("AuthorityResolver().coauthority_sources() failed", exc_info=True)
        return frozenset()


def _latest_snapshot_by_asset(db, as_of_date: date, asset_ids: Optional[list[str]] = None) -> dict[str, dict]:
    """Per-asset valuation at as_of_date, using each SOURCE's own latest row.

    Rule 3: per-asset (and here, per-source) MAX, never global. CRITICAL: NO
    is_shadow filter in historical valuation — in this schema is_shadow on OLD
    reader rows means "superseded by a newer snapshot" (a current-state flag,
    not time-versioning), so filtering is_shadow=FALSE erases history and
    yields phantom mv_start=0 for long-held assets (2026-07-19 lead review).

    LOCKED VALUATION v2 (2026-07-20, fixes the v1 single-d* tombstone bug: a
    zero-qty tombstone written by source A with a snapshot_date LATER than
    source B's real holding row used to win the asset-wide MAX(snapshot_date)
    and zero out the whole asset — e.g. Schwab US_STK_VOO 2026-06-26 tombstone
    postdating Broker_IBKR's real 2026-06-25 row):
      1. Per (asset_id, source_system): take that source's own latest row with
         snapshot_date <= as_of_date. Every source contributes independently —
         one source's tombstone no longer hides another source's real row.
      2. Drop BOUNDARY_LEGACY_SOURCES (PIS family, ADR-003, plus the
         deprecated 'AIA' import, B38) rows from that set
         if any non-legacy source is present — existing history-floor
         semantics, now applied per-source. If ONLY legacy sources are present
         (early history), keep the newest one — that IS the floor. PIS and
         PIS_Historical are two copies of one baseline, never added (B44).
      2b. Drop a FULL_LIST_SOURCES row that is not in its source's newest
         snapshot on or before as_of_date: the position was closed (B44).
      3. If a 'Consolidated' row is in the remaining set, also drop rows from
         AuthorityResolver.coauthority_sources() (currently Schwab_CSV +
         Broker_IBKR) — Consolidated is the merged co-authority value, so its
         constituent brokers' OWN latest rows would double count (or, per the
         v1 bug, could be stale tombstones that no longer apply now that each
         source has its own d*).
      4. Sum market_value over what remains. A tombstone row only zeroes out
         its OWN source's contribution, not the asset's.
    """
    return {asset_id: _summarize(use, rows, legacy)
            for asset_id, (use, rows, legacy) in _used_rows_by_asset(db, as_of_date, asset_ids).items()}


def _used_rows_by_asset(db, as_of_date: date, asset_ids: Optional[list[str]] = None
                        ) -> dict[str, tuple[list[dict], list[dict], bool]]:
    """Steps 1-3 of _latest_snapshot_by_asset: per asset ``(used rows, all rows, legacy floor)``."""
    asset_filter = ""
    params: list = [str(as_of_date)]
    if asset_ids:
        placeholders = ", ".join(["?"] * len(asset_ids))
        asset_filter = f"AND asset_id IN ({placeholders})"
        params.extend(asset_ids)

    # DCY WS-3c: the native amount and stored rate of each row (NULL on a pre-V212 DB).
    native_cols = ("h.market_value_native, h.fx_rate" if has_native_columns(db)
                   else "NULL AS market_value_native, NULL AS fx_rate")
    rows = db.execute(
        f"""
        WITH latest AS (
            SELECT asset_id, source_system, MAX(snapshot_date) AS max_date
            FROM holdings
            WHERE snapshot_date <= ?
            {asset_filter}
            GROUP BY asset_id, source_system
        )
        SELECT h.asset_id, h.source_system, h.quantity, h.market_value,
               h.market_price_unit, h.currency, h.snapshot_date, {native_cols}
        FROM holdings h
        JOIN latest l ON h.asset_id = l.asset_id
            AND h.source_system = l.source_system
            AND h.snapshot_date = l.max_date
        """,
        params,
    ).fetchall()

    by_asset: dict[str, list[dict]] = {}
    for asset_id, source, qty, mv, price, currency, snap_date, native, rate in rows:
        by_asset.setdefault(asset_id, []).append({
            "source_system": source,
            "quantity": float(qty or 0.0),
            "market_value": float(mv or 0.0),
            "market_price_unit": float(price) if price is not None else None,
            "currency": currency or "CNY",
            "snapshot_date": snap_date,
            "market_value_native": float(native) if native is not None else None,
            "fx_rate": float(rate) if rate is not None else None,
        })

    newest = dict(db.execute(  # per-source MAX (Rule 3), over every asset of the source
        f"SELECT source_system, MAX(snapshot_date) FROM holdings WHERE snapshot_date <= ? "
        f"AND source_system IN ({', '.join(['?'] * len(FULL_LIST_SOURCES))}) GROUP BY source_system",
        [str(as_of_date), *sorted(FULL_LIST_SOURCES)]).fetchall())

    coauthority: Optional["frozenset[str]"] = None
    out = {}
    for asset_id, asset_rows in by_asset.items():
        non_legacy = [r for r in asset_rows if r["source_system"] not in BOUNDARY_LEGACY_SOURCES]
        is_legacy_floor = not non_legacy  # step 2: history floor fallback (captured before reassignment below)
        use = [r for r in (non_legacy or asset_rows)  # step 2b
               if r["source_system"] not in newest or r["snapshot_date"] == newest[r["source_system"]]]
        if not use:
            continue  # closed before the boundary
        if is_legacy_floor:
            use = [max(use, key=lambda r: (r["snapshot_date"], r["source_system"]))]

        if any(r["source_system"] == "Consolidated" for r in use):
            if coauthority is None:
                coauthority = _coauthority_sources()
            use = [r for r in use if r["source_system"] not in coauthority]  # step 3
        out[asset_id] = (use, asset_rows, is_legacy_floor)
    return out


def _summarize(use: list[dict], asset_rows: list[dict], is_legacy_floor: bool) -> dict:
    """Step 4 of _latest_snapshot_by_asset: one asset's boundary value from its used rows."""
    qty = sum(r["quantity"] for r in use)
    mv = sum(r["market_value"] for r in use)
    # Native unit price: qty-weighted average across the summed rows
    # (sources report the same instrument, so prices agree; weighting only
    # matters when one source is missing a price).
    priced = [r for r in use if r["market_price_unit"] is not None]
    if priced:
        w_qty = sum(r["quantity"] for r in priced)
        if w_qty:
            price = sum(r["market_price_unit"] * r["quantity"] for r in priced) / w_qty
        else:
            price = priced[0]["market_price_unit"]
    else:
        price = None
    native, fx_rate = combine_native(use)  # DCY WS-3c: CNY rows → (Σ mv, 1)
    rolled = [dict(r["rolled"], source_system=r["source_system"]) for r in use if r.get("rolled")]
    return {
        "quantity": qty,
        "market_value": mv,
        "market_price_unit": price,
        "currency": use[0]["currency"] if use else asset_rows[0]["currency"],
        "snapshot_date": max((r["snapshot_date"] for r in use), default=asset_rows[0]["snapshot_date"]),
        # Tier used at this boundary — needed by _detect_source_transition
        # (Item D, 2026-07-20): is_legacy=True means the history-floor
        # fallback fired (step 2, ONLY legacy/PIS sources at this d*).
        "is_legacy": is_legacy_floor,
        "sources": sorted({r["source_system"] for r in use}),
        "native": native,
        "fx_rate": fx_rate,
        "rolled": rolled or None,  # P9: rows rolled forward to the boundary (diagnostics)
        # B50: the day of the close that priced the rows, and why a row kept its own price instead.
        "price_date": max((r["price_date"] for r in use if r.get("price_date")), default=None),
        "price_kept": next((r["price_kept"] for r in use if r.get("price_kept")), None),
        # B52: quantities the proven trade ledger changed; a money fund with nothing recorded by then.
        "from_ledger": [r["from_ledger"] for r in use if r.get("from_ledger")] or None,
        "not_opened": any(r.get("not_opened") for r in use),
    }


def _boundary_by_asset(db, boundary: date, *, today: Optional[date] = None, rates: Optional[RateBook] = None,
                       skip=(), asset_ids: Optional[list[str]] = None) -> dict[str, dict]:
    """The attribution boundary value (backlog P9): _latest_snapshot_by_asset with every used row at
    the quantity its proven trade ledger gives for the boundary (B52), else rolled forward over its unit-moving events dated (snapshot_date, boundary], then priced at the
    boundary's own close and rate (B50) (src/services/attribution_close.py). ``skip``: assets neither
    rolled nor priced (workbook exposure estimates). Open and close both come from here, so a
    month's close is the next one's open.
    A history-floor asset whose ledger is not proven (only BOUNDARY_LEGACY_SOURCES rows) is never rolled (B38: roll_forward
    already leaves PIS rows alone; an AIA floor row is left alone the same way), but it is priced."""
    from src.services.attribution_close import ledger_quantities, price_at_boundary, roll_forward

    used = _used_rows_by_asset(db, boundary, asset_ids)
    estimates = set(skip)
    today = today or date.today()
    consolidated = any(r["source_system"] == "Consolidated" for u, _, _ in used.values() for r in u)
    coauthority = _coauthority_sources() if consolidated else frozenset()
    used = ledger_quantities(db, used, boundary, today=today, coauthority=coauthority,
                             legacy_sources=BOUNDARY_LEGACY_SOURCES, skip=estimates)
    skip = estimates | {a for a, (_, _, legacy) in used.items() if legacy}
    rates = rates or RateBook(db)
    rolled = roll_forward(db, {a: u for a, (u, _, _) in used.items()}, boundary,
                          rates=rates, today=today, coauthority=coauthority, skip=skip)
    rolled = price_at_boundary(db, rolled, boundary, rates=rates, today=today, skip=estimates)
    return {a: _summarize(rolled[a], rows, legacy) for a, (_, rows, legacy) in used.items()}


def _detect_source_transition(start_info: Optional[dict], end_info: Optional[dict]) -> bool:
    """Item D (2026-07-20 owner review): detect a PIS(legacy)->reader (or
    otherwise incompatible) valuation-tier transition between mv_start's and
    mv_end's boundary rows, where qty/price conventions may differ and a
    naive qty x delta-price price_effect would be meaningless (verified case:
    Feb-2026 US_STK_AGG, price_effect -398,403.95 / residual +601,603.46 —
    purely a tier-mismatch artifact, not real price movement).

    Two independent triggers (either fires the guard):
      1. Tier mismatch: one boundary used ONLY legacy/PIS sources (history
         floor fallback) while the other used a non-legacy reader source.
      2. Implied-price convention mismatch: even within the same tier, if the
         mv/qty implied unit price jumps by more than 1 order of magnitude
         (|log10(p_end/p_start)| > 1), qty/price conventions differ (e.g. a
         per-100-shares vs per-share unit convention) and the delta is not a
         real price move.
    """
    if not start_info or not end_info:
        return False
    if bool(start_info.get("is_legacy")) != bool(end_info.get("is_legacy")):
        return True
    qty_s, mv_s = start_info.get("quantity"), start_info.get("market_value")
    qty_e, mv_e = end_info.get("quantity"), end_info.get("market_value")
    if qty_s and qty_e:
        p_s = mv_s / qty_s
        p_e = mv_e / qty_e
        if p_s > 0 and p_e > 0:
            import math
            if abs(math.log10(p_e / p_s)) > 1:
                return True
    return False


# B37: the transactions attribution counts. Legacy sources (LEGACY_TRANSACTION_SOURCES: the PIS
# family and 'AIA', the deprecated AI-advisor trade-log import) are not a ledger: every stored AIA
# row is a provisional CNY copy of a Schwab_CSV trade, some imported twice, so counting them
# tripled AGG's and ETHA's 2026-02 sales. Provisional rows are dropped too, as the P&L engine
# (xirr.build_source_filter_clauses) and fx_effect do. A row with no source is still counted.
_UNCOUNTED_TX_SOURCES = tuple(sorted(LEGACY_TRANSACTION_SOURCES))
_COUNTED_TX_SQL = (f"COALESCE(source_system, '') NOT IN ({', '.join(['?'] * len(_UNCOUNTED_TX_SOURCES))}) "
                   "AND COALESCE(is_provisional, FALSE) = FALSE")


def _month_transactions(db, asset_id: str, m_start: date, m_end: date) -> list[dict]:
    rows = db.execute(
        f"""
        SELECT transaction_date, LOWER(transaction_type) AS ttype, quantity,
               price_unit, amount_net, currency, source_system
        FROM transactions
        WHERE asset_id = ? AND transaction_date >= ? AND transaction_date <= ?
          AND {_COUNTED_TX_SQL}
        ORDER BY transaction_date
        """,
        [asset_id, str(m_start), str(m_end), *_UNCOUNTED_TX_SOURCES],
    ).fetchall()
    out = []
    for tx_date, ttype, qty, price_unit, amount_net, currency, source_system in rows:
        out.append({
            "date": tx_date,
            "type": ttype,
            "quantity": float(qty) if qty is not None else 0.0,
            "price_unit": float(price_unit) if price_unit is not None else None,
            "amount_net": float(amount_net) if amount_net is not None else 0.0,
            "currency": currency or "CNY",
            "source_system": source_system,
        })
    return out


def compute_month_raw(db, month: date, *, today: Optional[date] = None, exposure=None) -> list[dict]:
    """Pure READ-ONLY computation of the month's per-asset attribution rows.
    No DB writes. Returns a list of dicts (one per asset_id), including
    assets with all-zero effects (caller may filter). ``today`` and
    ``exposure`` (an ExposureConfig) are for tests; defaults: date.today()
    and config/fx_exposure.yaml.
    """
    m_start, prev_end, m_end = _month_bounds(month)
    asset_ids = sorted(set(_asset_universe(db, m_end)))

    # DCY WS-3c (fx-effect.md A7): dated rates for every event, and the workbook
    # exposure assets' monthly currency estimate (fx_effect engine, estimate method).
    today = today or date.today()
    rates = RateBook(db)
    rate_day = min(m_end, today)
    estimates = exposure_estimates(db, asset_ids, prev_end, m_end, today, exposure)

    # P9: open and close from the same rolled-forward boundary value (estimate assets never roll).
    mv_start_map = _boundary_by_asset(db, prev_end, today=today, rates=rates, skip=estimates)
    mv_end_map = _boundary_by_asset(db, m_end, today=today, rates=rates, skip=estimates)

    # WS-2 (plan 2026-07-20-fs-cash-flows-attribution.md): resolve this
    # month's cash_flow_tags for in-scope FS-cash assets (CASH_* /
    # Wealth_CMB) in ONE query, keyed by the stable fscash: natural key
    # (asset_id + YYYY-MM) — never a per-asset point query in the loop below.
    # A tagged month's move goes to transfer_effect/income_effect; an untagged
    # one stays in the residual (src/services/attribution_balance.py, B44).
    month_str = m_start.strftime("%Y-%m")
    fs_cash_asset_ids = [aid for aid in asset_ids if _is_fs_cash_asset(aid)]
    fs_cash_tag_by_asset: dict[str, str] = {}
    if fs_cash_asset_ids:
        key_to_asset = {_compose_fs_cash_key(aid, month_str): aid for aid in fs_cash_asset_ids}
        placeholders = ", ".join(["?"] * len(key_to_asset))
        tag_rows = db.execute(
            f"""
            SELECT source_row_key, classification FROM cash_flow_tags
            WHERE source_table = 'fs_cash_delta' AND source_row_key IN ({placeholders})
            """,
            list(key_to_asset.keys()),
        ).fetchall()
        for row_key, classification in tag_rows:
            aid = key_to_asset.get(row_key)
            if aid is not None:
                fs_cash_tag_by_asset[aid] = classification

    ledger = bal.broker_ledger(db, _coauthority_sources(), m_start, m_end, _COUNTED_TX_SQL,
                               _UNCOUNTED_TX_SOURCES)
    money_funds = bal.money_fund_ids(db)
    feed = FlowFeed(db)  # dated flows of bank assets take the place of the month's tag (light-web-ledger.md §2.2)

    results = []
    for asset_id in asset_ids:
        start = mv_start_map.get(asset_id)
        end = mv_end_map.get(asset_id)
        mv_start = round(start["market_value"], 2) if start else 0.0
        mv_end = round(end["market_value"], 2) if end else 0.0

        # source_transition guard (Item D, 2026-07-20): legacy-only vs reader
        # boundary rows, or implied prices >1 order of magnitude apart — no
        # price (or currency) term; the delta lands in residual with dq_flag.
        # _derive_dq_reason() re-detects the same condition at read time.
        source_transition = _detect_source_transition(start, end)
        events = _month_transactions(db, asset_id, m_start, m_end)
        is_estimate_asset = asset_id in estimates
        # B44: an asset held as a balance is not priced; its move is classified from evidence.
        kind = bal.balance_kind(asset_id, start, end, money_funds)
        source_transition = bal.guarded_transition(kind, start, end, source_transition)
        if source_transition and kind != bal.BANK_CASH:
            kind = None
        valued = bal.money_fund_events(start, end, events) if kind == bal.MONEY_FUND else events
        eff = asset_effects(start, end, valued, rates, source_transition=source_transition,
                            rate_day=rate_day, allow_split=not is_estimate_asset)
        if is_estimate_asset:
            # Workbook exposure asset: its balance is stored in CNY, so the currency move
            # sits in the held-quantity price term when there is one, else in the residual.
            eff["fx"] = estimates[asset_id]
            if eff["fx"] is not None and eff["held"]:
                eff["price"] -= eff["fx"]
        tag = fs_cash_tag_by_asset.get(asset_id)
        eff = bal.settle(kind, eff, delta=mv_end - mv_start, start=start, end=end, events=valued,
                         ledger=ledger, tag=tag, rates=rates, rate_day=rate_day)
        logged = None if source_transition and kind != bal.BANK_CASH else feed.settle(
            asset_id, eff, delta=mv_end - mv_start, prev_end=prev_end, m_end=m_end, priced=kind is None,
            rates=rates, rate_day=rate_day)
        eff = logged or eff

        price_effect, fx_effect = eff["price"], eff["fx"]
        price_effect = round(price_effect, 2)
        fx_effect = round(fx_effect, 2) if fx_effect is not None else None
        trade_effect = round(eff["trade"], 2)
        transfer_effect = round(eff["transfer"], 2)
        income_effect = round(eff["income"], 2)
        # Residual from the rounded parts, so the stored identity is exact.
        residual = round(mv_end - mv_start - price_effect - (fx_effect or 0.0)
                         - trade_effect - transfer_effect - income_effect, 2)
        threshold = max(0.01 * max(abs(mv_start), abs(mv_end)), 500.0)
        dq_flag = source_transition or (abs(residual) > threshold)

        if kind == bal.BANK_CASH and tag is None and logged is None:  # flagged when it can be tagged
            dq_flag = abs(mv_end - mv_start) >= FS_CASH_FLOW_MIN_CNY
        # WS-2 / B44: the rest of a classified balance move goes to its effect instead of the
        # residual. The identity delta == price+fx+trade+transfer+income+residual holds by
        # construction. For a workbook exposure asset the currency estimate is already out.
        if eff["absorb"] == "transfer":
            transfer_effect = round(transfer_effect + residual, 2)
        elif eff["absorb"] == "income":
            income_effect = round(income_effect + residual, 2)
        if eff["absorb"]:  # B52: a money fund's move the records do not explain keeps its flag
            residual, dq_flag, source_transition = 0.0, dq_flag and bool(eff.get("unrecorded")), False

        results.append({
            "month": m_start,
            "asset_id": asset_id,
            "mv_start": mv_start,
            "mv_end": mv_end,
            "price_effect": price_effect,
            "fx_effect": fx_effect,
            "trade_effect": trade_effect,
            "transfer_effect": transfer_effect,
            "income_effect": income_effect,
            "residual": residual,
            "dq_flag": bool(dq_flag),
            "source_transition": bool(source_transition),  # diagnostics only — not persisted
            FX_RATE_MISSING: eff["fx_rate_missing"],        # diagnostics only — not persisted
            "price_kept": (end or {}).get("price_kept"),    # diagnostics only — not persisted (B50)
            "from_ledger": _ledger_notes(m_start, start, end),  # diagnostics only — not persisted (B52)
            "events": events,
        })
    return results


def _ledger_notes(m_start: date, start: Optional[dict], end: Optional[dict]) -> list:
    """B52: ``[(month end, before, quantity)]`` of the quantities the trade ledger changed; a month names
    its own close, the first month its opening too."""
    _, prev_end, m_end = _month_bounds(m_start)
    sides = ([(prev_end, start)] if m_start <= HISTORY_FLOOR_MONTH else []) + [(m_end, end)]
    return [(day, n["before"], n["quantity"]) for day, info in sides for n in ((info or {}).get("from_ledger") or ())]


def compute_month(db, month: date) -> dict:
    """WRITE path: recompute one month, deleting + rewriting its partition
    in attribution_monthly (idempotent)."""
    m_start, _, _ = _month_bounds(month)
    rows = compute_month_raw(db, m_start)

    db.execute("DELETE FROM attribution_monthly WHERE month = ?", [str(m_start)])
    for row in rows:
        db.execute(
            """
            INSERT INTO attribution_monthly
                (month, asset_id, mv_start, mv_end, price_effect, fx_effect, trade_effect,
                 transfer_effect, income_effect, residual, dq_flag, computed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            """,
            [
                str(m_start), row["asset_id"], row["mv_start"], row["mv_end"],
                row["price_effect"], row["fx_effect"], row["trade_effect"],
                row["transfer_effect"], row["income_effect"], row["residual"], row["dq_flag"],
            ],
        )

    dq_count = sum(1 for r in rows if r["dq_flag"])
    summary = {"month": m_start.isoformat(), "rows": len(rows), "dq_count": dq_count,
               "price_kept": [f"{r['asset_id']} ({r['price_kept']})" for r in rows if r["price_kept"]],
               "from_ledger": [f"{day} {r['asset_id']} {before:.2f} -> {qty:.2f}"
                               for r in rows for day, before, qty in r["from_ledger"]]}
    try:  # DCY WS-5d (attribution.md AM.4): the USD rows after the CNY write; never fails it
        from src.services.attribution_in_r import compute_month_in_r
        summary.update(compute_month_in_r(db, m_start, "USD"))
    except Exception as exc:
        logger.warning("attribution: USD month %s not written", m_start, exc_info=True)
        summary.update({"usd_rows": 0, "usd_unknown": 0, "usd_skipped": False,
                        "usd_warning": f"Attribution in USD {m_start:%Y-%m} not written: {type(exc).__name__}"})
    return summary


def compute_range(db, start_month: date, end_month: date) -> list[dict]:
    """WRITE path: recompute every calendar month in [start_month, end_month]."""
    out = []
    cur = _month_start(start_month)
    end = _month_start(end_month)
    while cur <= end:
        out.append(compute_month(db, cur))
        if cur.month == 12:
            cur = date(cur.year + 1, 1, 1)
        else:
            cur = date(cur.year, cur.month + 1, 1)
    return out


def _one_time_recompute_due(db) -> tuple[bool, Optional[str]]:
    """(due, warning). Due when the DCY flag is unset and the V214 archive is recorded."""
    if db.execute("SELECT 1 FROM sync_state WHERE key = ?", [RECOMPUTE_FLAG]).fetchone():
        return False, None
    if not db.execute("SELECT 1 FROM schema_version WHERE version = 214").fetchone():
        return False, ("Attribution full recompute postponed: the V214 archive is not in place "
                       "(fx-effect.md A7); current and previous month only")
    return True, None


def _set_flag(db, key: str, months: int, this_month: date) -> None:
    db.execute(
        """
        INSERT INTO sync_state (key, value, updated_at)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at
        """,
        [key, json.dumps({"months": months, "from": HISTORY_FLOOR_MONTH.isoformat(),
                          "to": this_month.isoformat()})],
    )


def _stale_close_recompute_due(db) -> bool:
    """P9: the stored months predate the rolled-forward boundary values (same V214 gate)."""
    if db.execute("SELECT 1 FROM sync_state WHERE key = ?", [STALE_CLOSE_FLAG]).fetchone():
        return False
    return db.execute("SELECT 1 FROM schema_version WHERE version = 214").fetchone() is not None


def _recompute_from_hint(db) -> Optional[date]:
    """B33: the month a sync step asked to recompute from, or None."""
    row = db.execute("SELECT value FROM sync_state WHERE key = ?", [RECOMPUTE_FROM_KEY]).fetchone()
    if not row or not row[0]:
        return None
    try:
        return _month_start(date.fromisoformat(json.loads(row[0])["from"]))
    except (ValueError, KeyError, TypeError):
        logger.warning("attribution: unreadable %s hint %r ignored", RECOMPUTE_FROM_KEY, row[0])
        return None


def _clear_recompute_hint(db, hint: Optional[date]) -> None:
    if hint is not None:
        db.execute("UPDATE sync_state SET value = NULL, updated_at = CURRENT_TIMESTAMP WHERE key = ?",
                   [RECOMPUTE_FROM_KEY])


def _price_kept_warning(summaries: list) -> Optional[str]:
    """B50: month ends valued at another day's price, in one line."""
    items = [f"{s['month'][:7]} {item}" for s in summaries if isinstance(s, dict)
             for item in (s.get("price_kept") or ())]
    if not items:
        return None
    more = f" (+{len(items) - 5} more)" if len(items) > 5 else ""
    return f"Attribution month ends without that day's price: {', '.join(items[:5])}{more}"


def _ledger_info(summaries: list) -> str:
    """B52: month-end quantities taken from the trades because the snapshot did not hold them."""
    items = [item for s in summaries if isinstance(s, dict) for item in (s.get("from_ledger") or ())]
    if not items:
        return ""
    more = f" (+{len(items) - 8} more)" if len(items) > 8 else ""
    return f"; month-end quantities from the trades: {', '.join(items[:8])}{more}"


def _first_changed_month(db, before: date, today: date) -> Optional[date]:
    """B52: the earliest stored month before ``before`` whose opening or close is no longer what the data
    say (a snapshot that proves an older quantity, a corrected trade date or close), or None."""
    stored: dict[date, dict[str, list[float]]] = {}
    for month, asset_id, mv_start, mv_end in db.execute(
            "SELECT month, asset_id, mv_start, mv_end FROM attribution_monthly WHERE month >= ? AND month < ?",
            [str(HISTORY_FLOOR_MONTH), str(before)]).fetchall():
        stored.setdefault(_as_date(month), {})[asset_id] = [float(mv_start or 0), float(mv_end or 0)]
    rates = RateBook(db)

    def differs(boundary: date, side: int, month: date) -> bool:
        fresh = {a: i["market_value"] for a, i in _boundary_by_asset(db, boundary, today=today, rates=rates).items()}
        held = {a: v[side] for a, v in stored[month].items()}
        return any(abs(fresh.get(a, 0.0) - held.get(a, 0.0)) > 1.0 for a in fresh.keys() | held.keys())

    for i, month in enumerate(sorted(stored)):
        _, prev_end, m_end = _month_bounds(month)
        if (i == 0 and differs(prev_end, 0, month)) or differs(m_end, 1, month):
            return month
    return None


def recompute_after_sync(db, today: Optional[date] = None) -> tuple[str, Optional[str]]:
    """Post-P8 attribution slot: (info message, warning or None). A month end that kept a row's own price
    (B50: no close, no rate, unit guard, currency) is named in the warning.

    Normally the current and previous month. Once (DCY WS-3c, fx-effect.md A7), after the V214
    archive exists, every month from HISTORY_FLOOR_MONTH, then the sync_state flag
    ``dcy_attribution_recomputed_v1`` is set; a failure leaves it unset so the next sync retries.
    Once more for P9 (flag ``STALE_CLOSE_FLAG``, same gate): every month from the floor,
    so the stored months take the rolled-forward boundary values; the DCY recompute sets it too.
    B33: a ``RECOMPUTE_FROM_KEY`` hint left by a sync step moves the start back to its month (not
    before the floor); it is cleared once the months are written, so a failure keeps it.
    B52: an older month whose stored opening or close no longer matches the data moves the start back too
    (``_first_changed_month``): a quantity can be proven, or a trade date corrected, months later.
    """
    from src.services.attribution_in_r import backfill_usd_once

    this_month = (today or date.today()).replace(day=1)
    hint = _recompute_from_hint(db)
    due, warning = _one_time_recompute_due(db)
    if due:
        summaries = compute_range(db, HISTORY_FLOOR_MONTH, this_month)
        _set_flag(db, RECOMPUTE_FLAG, len(summaries), this_month)
        _set_flag(db, STALE_CLOSE_FLAG, len(summaries), this_month)
        _clear_recompute_hint(db, hint)
        _, usd_warning = backfill_usd_once(db, this_month, written=summaries)  # DCY WS-5d, AM.4
        return (f"Attribution monthly recomputed from {HISTORY_FLOOR_MONTH:%Y-%m} "
                f"({len(summaries)} months, one-time currency split)"), (
                    "; ".join(w for w in (usd_warning, _price_kept_warning(summaries)) if w) or None)
    usd_info, usd_warning = backfill_usd_once(db, this_month)  # once, guarded by its flag
    warnings = [w for w in (warning, usd_warning) if w]
    prev = date(this_month.year - 1, 12, 1) if this_month.month == 1 else date(
        this_month.year, this_month.month - 1, 1)
    stale_due = _stale_close_recompute_due(db)
    first = HISTORY_FLOOR_MONTH if stale_due else prev
    if hint is not None and hint < first:
        first = max(hint, HISTORY_FLOOR_MONTH)
    restated = first < prev
    if not stale_due:
        changed = _first_changed_month(db, first, today or date.today())
        first = min(first, changed) if changed else first
    summaries = compute_range(db, first, this_month)
    _clear_recompute_hint(db, hint)
    for summary in summaries:
        if isinstance(summary, dict) and isinstance(summary.get("usd_warning"), str):
            warnings.append(summary["usd_warning"])
    if stale_due:
        _set_flag(db, STALE_CLOSE_FLAG, len(summaries), this_month)
        info = (f"Attribution monthly recomputed from {first:%Y-%m} "
                f"({len(summaries)} months, one-time stale-close roll-forward)")
    elif first < prev:
        info = (f"Attribution monthly recomputed from {first:%Y-%m} "
                f"({len(summaries)} months, {'holdings history restated' if restated else 'month-end values changed'})")
    else:
        info = "Attribution monthly recomputed (current + previous month)"
    info += _ledger_info(summaries)
    kept = _price_kept_warning(summaries)
    if kept:
        warnings.insert(0, kept)
    if len(warnings) > 3:
        warnings = warnings[:3] + [f"(+{len(warnings) - 3} more)"]
    return (f"{info}; {usd_info}" if usd_info else info), ("; ".join(warnings) or None)


# ── Read / roll-up helpers (API layer) ──────────────────────────────────────

def _as_date(v) -> Optional[date]:
    if v is None:
        return None
    return v if isinstance(v, date) else date.fromisoformat(str(v))


def _derive_dq_reason(db, asset_id: str, month: date) -> dict:
    """READ-time explainability for a dq-flagged asset-month (Item A + Item D,
    2026-07-20 owner review). No schema change — recomputes the same tiered
    valuation + a live transactions lookup, so this always agrees with
    whatever compute_month_raw() would produce right now (even if the stored
    attribution_monthly row is from an older recompute).

    Checked in order (first match wins):
      -1. fs_cash_untagged — an in-scope FS-cash asset (CASH_* / Wealth_CMB)
          reaching this function is, by construction, untagged for this month
          (compute_month_raw() clears dq_flag whenever a cash_flow_tags row
          exists for it — see the fs_cash_tag_by_asset adjustment there), so
          this is always the right, actionable message for these assets.
          Checked FIRST — before source_transition — so an FS-cash asset that
          also happens to trip the tier-mismatch guard (e.g. a PIS->reader
          boundary) still gets pointed at the tagging page instead of the
          generic "估值来源变更" message, which the owner cannot act on.
          Not for a month that dated flows cover (light-web-ledger.md §2.2 item 7): there the kind is
          manual_flows_unreconciled, manual_flows_opening_month or fx_rate_missing, after reason 0.
      0. source_transition — same tier-mismatch guard as compute_month_raw's
         price_effect suppression (Item D). Checked next: a legacy->reader
         boundary transition is the root cause even when post-boundary
         transactions also exist, so it must win over reason 1.
      0a. policy_value_updated — an insurance policy's recorded value changed,
         appeared or was replaced (B44): never a price move.
      0a'. money_move_unrecorded — a money fund's balance moved by more than its records and
         interest explain (B52): the rest is in transfer_effect, the flag stays.
      0b. fx_rate_missing — a foreign-currency event of the month has no dated
         fx_daily rate, so its terms stayed in the residual (DCY WS-3c).
      1. snapshot_lag — transactions exist after mv_end's own d* within the
         month (the classic "Excel/reader data is a few days stale" case) and
         the close could not be rolled forward over them (P9: no price or
         no dated rate; a rolled close already holds them).
      2. first_seen — no snapshot <= month start (mv_start is a true absence,
         not a zero-value snapshot).
      3. stale_end_snapshot — d* (the QUANTITY's snapshot; the price is the month end's
         own since B50) exists but is >7 days before month-end, with
         no explaining post-snapshot transactions (would otherwise be case 1).
      4. unexplained — keep the flag, generic reason (no known root cause).
    """
    logged = FlowFeed(db).reason(asset_id, month, RateBook(db))
    if logged is None and _is_fs_cash_asset(asset_id) and asset_id != bal.BROKER_CASH_ID:
        _, _, m_end_fs = _month_bounds(month)
        end_info_fs = _latest_snapshot_by_asset(db, m_end_fs, asset_ids=[asset_id]).get(asset_id)
        d_end_fs = _as_date(end_info_fs["snapshot_date"]) if end_info_fs else None
        return {
            "dq_reason": "现金余额变动未分类 — 请在现金流分类页标记 (存入/支出/内部转账)",
            "dq_detail": {
                "kind": "fs_cash_untagged",
                "asset_id": asset_id,
                "snapshot_end_date": d_end_fs.isoformat() if d_end_fs else None,
                "post_snapshot_tx_count": 0,
                "post_snapshot_tx_sum": 0.0,
            },
        }

    _, prev_end, m_end = _month_bounds(month)

    # P9: the same rolled-forward boundary values as compute_month_raw. Workbook exposure
    # assets are Financial_Summary_Excel rows, which never roll, so no skip set is needed here.
    rates = RateBook(db)
    start_info = _boundary_by_asset(db, prev_end, rates=rates, asset_ids=[asset_id]).get(asset_id)
    end_info = _boundary_by_asset(db, m_end, rates=rates, asset_ids=[asset_id]).get(asset_id)
    d_end = _as_date(end_info["snapshot_date"]) if end_info else None

    if _detect_source_transition(start_info, end_info) and not (logged and _is_fs_cash_asset(asset_id)):
        return {
            "dq_reason": "估值来源变更 (PIS→reader) — 本月无法分解价格效应",
            "dq_detail": {
                "kind": "source_transition",
                "snapshot_end_date": d_end.isoformat() if d_end else None,
                "post_snapshot_tx_count": 0,
                "post_snapshot_tx_sum": 0.0,
            },
        }

    if logged is not None:  # the dated flows cover the month: the owner completes them, not a tag
        return {
            "dq_reason": logged[1],
            "dq_detail": {
                "kind": logged[0],
                "asset_id": asset_id,
                "snapshot_end_date": d_end.isoformat() if d_end else None,
                "post_snapshot_tx_count": 0,
                "post_snapshot_tx_sum": 0.0,
            },
        }

    if asset_id.startswith("INS_"):  # B44: a recorded value, not a market price
        return {
            "dq_reason": "保单价值更新 — 记录的保单价值变更，非市场价格变动",
            "dq_detail": {
                "kind": "policy_value_updated",
                "snapshot_end_date": d_end.isoformat() if d_end else None,
                "post_snapshot_tx_count": 0,
                "post_snapshot_tx_sum": 0.0,
            },
        }

    if bal.balance_kind(asset_id, start_info, end_info, bal.money_fund_ids(db)) == bal.MONEY_FUND:
        return {  # B52: the move is in transfer_effect; the records do not say all of it
            "dq_reason": "货币基金资金进出未完整记录 — 差额计入转账",
            "dq_detail": {
                "kind": "money_move_unrecorded",
                "snapshot_end_date": d_end.isoformat() if d_end else None,
                "post_snapshot_tx_count": 0,
                "post_snapshot_tx_sum": 0.0,
            },
        }

    # DCY WS-3c: an event with no dated rate leaves its terms in the residual.
    m_start_d = _month_start(month)
    missing = asset_effects(
        start_info, end_info, _month_transactions(db, asset_id, m_start_d, m_end), rates,
        source_transition=False, rate_day=min(m_end, date.today()),
    )[FX_RATE_MISSING]
    if missing:
        return {
            "dq_reason": (f"汇率缺失 — {missing} 笔交易无当日汇率 "
                          f"(FX rate missing for {missing} transaction(s))"),
            "dq_detail": {
                "kind": FX_RATE_MISSING,
                "snapshot_end_date": d_end.isoformat() if d_end else None,
                "post_snapshot_tx_count": 0,
                "post_snapshot_tx_sum": 0.0,
                "missing_rate_tx_count": missing,
            },
        }

    post_tx_count = 0
    post_tx_sum, post_tx_currency = 0.0, None
    if d_end is not None and not end_info.get("rolled"):  # P9: a rolled close holds those trades
        row = db.execute(
            f"""
            SELECT COUNT(*), SUM(ABS(amount_net)), COUNT(DISTINCT COALESCE(currency, 'CNY')),
                   MIN(COALESCE(currency, 'CNY'))
            FROM transactions
            WHERE asset_id = ? AND transaction_date > ? AND transaction_date <= ?
              AND {_COUNTED_TX_SQL}
            """,
            [asset_id, str(d_end), str(m_end), *_UNCOUNTED_TX_SOURCES],
        ).fetchone()
        post_tx_count = int(row[0] or 0)
        # DCY WS-5d (attribution.md AM.7): a native sum, so only in one currency, with its symbol.
        post_tx_currency = str(row[3]).upper() if row[2] == 1 else None
        post_tx_sum = float(row[1] or 0.0) if post_tx_currency else None

    if post_tx_count > 0:
        amount = (f"共 {_SYMBOLS.get(post_tx_currency, post_tx_currency + ' ')}{post_tx_sum:,.0f}"
                  if post_tx_currency else "多币种 mixed currencies")
        return {
            "dq_reason": f"月末快照 {d_end.isoformat()} 早于 {post_tx_count} 笔交易 ({amount}) — Excel/reader 数据滞后",
            "dq_detail": {
                "kind": "snapshot_lag",
                "snapshot_end_date": d_end.isoformat(),
                "post_snapshot_tx_count": post_tx_count,
                "post_snapshot_tx_sum": round(post_tx_sum, 2) if post_tx_sum is not None else None,
                "post_snapshot_tx_currency": post_tx_currency,
            },
        }

    if start_info is None:
        return {
            "dq_reason": "本月首次出现 — 无期初快照 (mv_start=0)",
            "dq_detail": {
                "kind": "first_seen",
                "snapshot_end_date": d_end.isoformat() if d_end else None,
                "post_snapshot_tx_count": 0,
                "post_snapshot_tx_sum": 0.0,
            },
        }

    if d_end is not None and (m_end - d_end).days > 7:
        return {
            "dq_reason": f"月末持仓数量来自 {d_end.isoformat()} 的快照，距月末 >7 天",
            "dq_detail": {
                "kind": "stale_end_snapshot",
                "snapshot_end_date": d_end.isoformat(),
                "post_snapshot_tx_count": 0,
                "post_snapshot_tx_sum": 0.0,
            },
        }

    return {
        "dq_reason": "unexplained residual",
        "dq_detail": {
            "kind": "unexplained",
            "snapshot_end_date": d_end.isoformat() if d_end else None,
            "post_snapshot_tx_count": 0,
            "post_snapshot_tx_sum": 0.0,
        },
    }


_SYMBOLS = {"CNY": "¥", "USD": "$", "HKD": "HK$"}


def _taxonomy_join(store) -> str:
    """FROM the view's store (``attribution_in_r.Store``, DCY WS-5d AM.5) with the taxonomy joins."""
    return f"""
    FROM {store.source} a
    JOIN asset_registry r ON a.asset_id = r.canonical_id
    LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
    LEFT JOIN taxonomy_classes parent_tc ON tc.parent_id = parent_tc.id
"""

# Additive _cn companions (Program BIL / WS-9) — mirror the English
# COALESCE precedence exactly so a _cn value is only ever attached to the
# taxonomy row that actually produced the English name next to it. `tc`/
# `parent_tc` are LEFT JOINs from _taxonomy_join; name_cn is NULL when the
# row has none set or when the join didn't match — the frontend resolver
# falls back to the English name in both cases.
_SUB_CLASS_CN_EXPR = "tc.name_cn"
_TOP_CLASS_CN_EXPR = (
    "CASE WHEN parent_tc.name IS NOT NULL THEN parent_tc.name_cn "
    "WHEN tc.name IS NOT NULL THEN tc.name_cn ELSE NULL END"
)


# DCY WS-3c (fx-effect.md A7): a group's fx_effect is NULL when any member's is NULL
# (never a partial sum); its price_effect then carries the members' known fx too, so
# delta = price + fx + trade + transfer + income + residual holds with NULL read as 0.
# DCY WS-5d (attribution.md AM.3, AM.5): a not-included (QDII) member does not null it, and a
# member unknown in R nulls the group's money; the rules live in attribution_read_in_r.
_FX_SUM_SQL, _PRICE_SUM_SQL, _AM6_SQL = rr.FX_SUM_SQL, rr.PRICE_SUM_SQL, rr.AM6_SQL
_fx_and_price = rr.fx_and_price


def _opt(v) -> Optional[float]:
    return float(v) if v is not None else None


def _unavailable(body: dict, available: bool = True) -> dict:
    """``body`` + AM.6 ``available`` / ``unavailable_reason`` (``not_computed`` when not available)."""
    return {**body, "available": available, "unavailable_reason": None if available else "not_computed"}


def get_monthly(
    db,
    month: date,
    level: str = "sub_class",
    include_non_rebalanceable: bool = True,
    month_to: Optional[date] = None,
    *,
    ctx=None,
) -> dict:
    """Read the stored attribution_monthly rows for one month (or, when
    `month_to` is given, a month range [month, month_to] inclusive — Item B,
    2026-07-20 owner review), rolled up to the requested level.

    Single-month path (month_to=None) is unchanged from WS-1. Range path
    aggregates per asset across months: mv_start = first month's mv_start,
    mv_end = last month's mv_end, all effects summed, dq_flag = OR across
    months. Response `month` becomes "YYYY-MM..YYYY-MM" only when month_to
    is explicitly passed (even if it equals `month`).

    DCY WS-5d (AM.5): the rows come from the store of ``ctx``'s currency (CNY without one). A
    month with CNY rows but none in that store answers ``rows: []``, ``totals: null``,
    ``available: false``, ``unavailable_reason: "not_computed"``; never computed on request.
    """
    from src.services.attribution_in_r import store_for

    store = store_for(ctx)
    m_start = _month_start(month)
    m_last = m_start if month_to is None else _month_start(month_to)
    if store.missing_months(db, m_start, m_last):
        label = m_start.strftime("%Y-%m") if month_to is None else f"{m_start:%Y-%m}..{m_last:%Y-%m}"
        return _unavailable({"month": label, "level": level, "rows": [], "totals": None,
                             "dq_flagged_assets": [], "computed_at": None}, available=False)
    where_reb = "" if include_non_rebalanceable else "AND COALESCE(tc.is_rebalanceable, r.is_rebalanceable, TRUE) = TRUE"

    if month_to is None:
        return _unavailable(_get_monthly_single(db, m_start, level, where_reb, store))
    return _unavailable(_get_monthly_range(db, m_start, m_last, level, where_reb, store))


def _get_monthly_single(db, m_start: date, level: str, where_reb: str, store) -> dict:
    if level == "asset":
        sql = f"""
            SELECT a.asset_id, r.display_name AS asset_name,
                   COALESCE(tc.name, r.asset_class, 'Unclassified') AS sub_class,
                   COALESCE(parent_tc.name, tc.name, r.asset_class, 'Unclassified') AS top_class,
                   {_SUB_CLASS_CN_EXPR} AS sub_class_cn,
                   {_TOP_CLASS_CN_EXPR} AS top_class_cn,
                   a.mv_start, a.mv_end, a.price_effect, a.trade_effect,
                   a.transfer_effect, a.income_effect, a.residual, a.dq_flag, a.fx_effect,
                   a.fx_basis, a.unknown_reason
            {_taxonomy_join(store)}
            WHERE a.month = ? {where_reb}
            ORDER BY a.mv_end DESC
        """
        rows = db.execute(sql, [str(m_start)]).fetchall()
        out_rows = []
        for (asset_id, asset_name, sub_class, top_class, sub_class_cn, top_class_cn, mv_start, mv_end, price_e, trade_e,
             transfer_e, income_e, residual, dq_flag, fx_e, fx_basis, unknown) in rows:
            dq_flag = bool(dq_flag)
            dq_reason = None
            dq_detail = None
            if dq_flag:
                reason = _derive_dq_reason(db, asset_id, m_start)
                dq_reason = reason["dq_reason"]
                dq_detail = reason["dq_detail"]
            out_rows.append(rr.am6({
                "key": asset_id, "asset_id": asset_id, "asset_name": asset_name,
                "top_class": top_class, "sub_class": sub_class,
                "top_class_cn": top_class_cn, "sub_class_cn": sub_class_cn,
                "mv_start": _opt(mv_start), "mv_end": _opt(mv_end),
                "delta": float(mv_end) - float(mv_start) if not unknown else None,
                "price_effect": _opt(price_e), "fx_effect": _opt(fx_e), "trade_effect": _opt(trade_e),
                "transfer_effect": _opt(transfer_e), "income_effect": _opt(income_e),
                "residual": _opt(residual), "dq_flag": dq_flag,
                "dq_reason": dq_reason, "dq_detail": dq_detail, "asset_count": 1,
            }, fx_basis == rr.NOT_INCLUDED, 1 if unknown else 0, unknown))
    else:
        if level == "top_class":
            key_expr = "COALESCE(parent_tc.name, tc.name, r.asset_class, 'Unclassified')"
            top_class_expr = key_expr
            key_cn_expr = _TOP_CLASS_CN_EXPR
            top_class_cn_expr = key_cn_expr
        elif level == "total":
            key_expr = "'Total'"
            top_class_expr = "NULL"
            # 'Total' is a literal, not a taxonomy_classes value — no cn companion.
            key_cn_expr = "NULL"
            top_class_cn_expr = "NULL"
        else:  # sub_class (default)
            key_expr = "COALESCE(tc.name, r.asset_class, 'Unclassified')"
            top_class_expr = "COALESCE(parent_tc.name, tc.name, r.asset_class, 'Unclassified')"
            key_cn_expr = _SUB_CLASS_CN_EXPR
            top_class_cn_expr = _TOP_CLASS_CN_EXPR

        sql = f"""
            SELECT {key_expr} AS key, {top_class_expr} AS top_class,
                   MAX({key_cn_expr}) AS key_cn, MAX({top_class_cn_expr}) AS top_class_cn,
                   SUM(a.mv_start) AS mv_start, SUM(a.mv_end) AS mv_end,
                   {_PRICE_SUM_SQL} AS price_effect, {_FX_SUM_SQL} AS fx_effect,
                   SUM(a.trade_effect) AS trade_effect,
                   SUM(a.transfer_effect) AS transfer_effect, SUM(a.income_effect) AS income_effect,
                   SUM(a.residual) AS residual, BOOL_OR(a.dq_flag) AS dq_flag,
                   COUNT(*) AS asset_count, {_AM6_SQL}
            {_taxonomy_join(store)}
            WHERE a.month = ? {where_reb}
            GROUP BY key, top_class
            ORDER BY mv_end DESC
        """
        rows = db.execute(sql, [str(m_start)]).fetchall()
        out_rows = []
        for row in rows:
            (key, top_class, key_cn, top_class_cn, mv_start, mv_end, price_e, fx_e, trade_e,
             transfer_e, income_e, residual, dq_flag, asset_count, *am6) = row
            out_rows.append(rr.am6({
                "key": key, "top_class": top_class if level != "top_class" else key,
                "key_cn": key_cn, "top_class_cn": top_class_cn if level != "top_class" else key_cn,
                "mv_start": float(mv_start or 0), "mv_end": float(mv_end or 0),
                "delta": float(mv_end or 0) - float(mv_start or 0),
                "price_effect": float(price_e or 0), "fx_effect": _opt(fx_e),
                "trade_effect": float(trade_e or 0),
                "transfer_effect": float(transfer_e or 0), "income_effect": float(income_e or 0),
                "residual": float(residual or 0), "dq_flag": bool(dq_flag),
                "dq_reason": None, "dq_detail": None,  # rollup rows aggregate multiple assets — no single reason
                "asset_count": int(asset_count),
            }, *am6))

    totals_row = db.execute(
        f"""
        SELECT SUM(a.mv_end) - SUM(a.mv_start) AS delta, {_PRICE_SUM_SQL}, SUM(a.trade_effect),
               SUM(a.transfer_effect), SUM(a.income_effect), SUM(a.residual), {_FX_SUM_SQL}, {_AM6_SQL}
        {_taxonomy_join(store)}
        WHERE a.month = ? {where_reb}
        """,
        [str(m_start)],
    ).fetchone()
    totals = rr.am6({
        "delta": float(totals_row[0] or 0), "price_effect": float(totals_row[1] or 0),
        "fx_effect": _opt(totals_row[6]) if totals_row[0] is not None else 0.0,
        "trade_effect": float(totals_row[2] or 0), "transfer_effect": float(totals_row[3] or 0),
        "income_effect": float(totals_row[4] or 0), "residual": float(totals_row[5] or 0),
    }, *totals_row[7:])

    dq_rows = db.execute(
        f"SELECT asset_id FROM {store.source} a WHERE month = ? AND dq_flag = TRUE",
        [str(m_start)],
    ).fetchall()
    dq_flagged_assets = [r[0] for r in dq_rows]

    computed_at_row = db.execute(
        f"SELECT MAX(computed_at) FROM {store.source} a WHERE month = ?", [str(m_start)]
    ).fetchone()
    computed_at = computed_at_row[0].isoformat() if computed_at_row and computed_at_row[0] else None

    return {
        "month": m_start.strftime("%Y-%m"),
        "level": level,
        "rows": out_rows,
        "totals": totals,
        "dq_flagged_assets": dq_flagged_assets,
        "computed_at": computed_at,
    }


def _get_monthly_range(db, m_start: date, m_end_range: date, level: str, where_reb: str, store) -> dict:
    """Item B (2026-07-20): aggregate stored attribution_monthly rows across
    [m_start, m_end_range] inclusive. Always builds the per-asset aggregate
    first (mv_start/mv_end need first/last-month semantics, not a flat SUM),
    then rolls that up in Python for sub_class/top_class/total levels — SUMs
    of already-additive fields (price/trade/transfer/income/residual) are
    associative either way, but mv_start/mv_end are NOT, so they must come
    from the per-asset first/last computation, never a flat SQL SUM."""
    sql = f"""
        SELECT a.asset_id, r.display_name AS asset_name,
               COALESCE(tc.name, r.asset_class, 'Unclassified') AS sub_class,
               COALESCE(parent_tc.name, tc.name, r.asset_class, 'Unclassified') AS top_class,
               {_SUB_CLASS_CN_EXPR} AS sub_class_cn,
               {_TOP_CLASS_CN_EXPR} AS top_class_cn,
               a.month, a.mv_start, a.mv_end, a.price_effect, a.trade_effect,
               a.transfer_effect, a.income_effect, a.residual, a.dq_flag, a.fx_effect,
               a.fx_basis, a.unknown_reason
        {_taxonomy_join(store)}
        WHERE a.month >= ? AND a.month <= ? {where_reb}
        ORDER BY a.asset_id, a.month
    """
    rows = db.execute(sql, [str(m_start), str(m_end_range)]).fetchall()

    by_asset: dict[str, dict] = {}
    for (asset_id, asset_name, sub_class, top_class, sub_class_cn, top_class_cn, mo, mv_start, mv_end, price_e, trade_e,
         transfer_e, income_e, residual, dq_flag, fx_e, fx_basis, unknown) in rows:
        mo_date = _as_date(mo)
        entry = by_asset.setdefault(asset_id, {
            "asset_id": asset_id, "asset_name": asset_name,
            "sub_class": sub_class, "top_class": top_class,
            "sub_class_cn": sub_class_cn, "top_class_cn": top_class_cn,
            "months": [],
        })
        entry["months"].append({
            "month": mo_date, "mv_start": _opt(mv_start), "mv_end": _opt(mv_end),
            "price_effect": _opt(price_e), "fx_effect": _opt(fx_e), "trade_effect": _opt(trade_e),
            "transfer_effect": _opt(transfer_e), "income_effect": _opt(income_e),
            "residual": _opt(residual), "dq_flag": bool(dq_flag),
            "fx_not_included": int(fx_basis == rr.NOT_INCLUDED), "unknown": unknown,
        })

    asset_rows = []
    for asset_id, entry in by_asset.items():
        months = entry["months"]  # already ORDER BY month asc within this asset_id group
        first, last = months[0], months[-1]
        unknown = next((m["unknown"] for m in months if m["unknown"]), None)  # AM.5: the whole row
        mv_start = first["mv_start"] or 0.0
        mv_end = last["mv_end"] or 0.0
        fx_effect, price_effect = _fx_and_price(months) if not unknown else (None, 0.0)
        trade_effect = sum(m["trade_effect"] or 0.0 for m in months)
        transfer_effect = sum(m["transfer_effect"] or 0.0 for m in months)
        income_effect = sum(m["income_effect"] or 0.0 for m in months)
        residual = sum(m["residual"] or 0.0 for m in months)
        dq_flag = any(m["dq_flag"] for m in months)

        dq_reason = None
        dq_detail = None
        if dq_flag:
            flagged = [m for m in months if m["dq_flag"]]
            worst = max(flagged, key=lambda m: abs(m["residual"] or 0.0))
            reason = _derive_dq_reason(db, asset_id, worst["month"])
            dq_reason = reason["dq_reason"]
            dq_detail = reason["dq_detail"]

        asset_rows.append(rr.am6({
            "key": asset_id, "asset_id": asset_id, "asset_name": entry["asset_name"],
            "top_class": entry["top_class"], "sub_class": entry["sub_class"],
            "top_class_cn": entry["top_class_cn"], "sub_class_cn": entry["sub_class_cn"],
            "mv_start": round(mv_start, 2), "mv_end": round(mv_end, 2),
            "delta": round(mv_end - mv_start, 2),
            "price_effect": round(price_effect, 2),
            "fx_effect": round(fx_effect, 2) if fx_effect is not None else None,
            "trade_effect": round(trade_effect, 2),
            "transfer_effect": round(transfer_effect, 2), "income_effect": round(income_effect, 2),
            "residual": round(residual, 2), "dq_flag": dq_flag,
            "dq_reason": dq_reason, "dq_detail": dq_detail, "asset_count": 1,
        }, max(m["fx_not_included"] for m in months), 1 if unknown else 0, unknown))

    if level == "asset":
        out_rows = sorted(asset_rows, key=rr.mv_order, reverse=True)
    else:
        if level == "top_class":
            key_fn = lambda r: r["top_class"] or "Unclassified"  # noqa: E731
            top_class_fn = key_fn
            key_cn_fn = lambda r: r["top_class_cn"]  # noqa: E731
            top_class_cn_fn = key_cn_fn
        elif level == "total":
            key_fn = lambda r: "Total"  # noqa: E731
            top_class_fn = lambda r: None  # noqa: E731
            # 'Total' is a literal, not a taxonomy_classes value — no cn companion.
            key_cn_fn = lambda r: None  # noqa: E731
            top_class_cn_fn = lambda r: None  # noqa: E731
        else:  # sub_class (default)
            key_fn = lambda r: r["sub_class"] or "Unclassified"  # noqa: E731
            top_class_fn = lambda r: r["top_class"] or "Unclassified"  # noqa: E731
            key_cn_fn = lambda r: r["sub_class_cn"]  # noqa: E731
            top_class_cn_fn = lambda r: r["top_class_cn"]  # noqa: E731

        groups: dict = {}
        for r in asset_rows:
            key = key_fn(r)
            top_class = top_class_fn(r)
            g = groups.setdefault((key, top_class), {
                "key": key, "top_class": top_class,
                "key_cn": key_cn_fn(r), "top_class_cn": top_class_cn_fn(r),
                "mv_start": 0.0, "mv_end": 0.0, "price_effect": 0.0, "trade_effect": 0.0,
                "transfer_effect": 0.0, "income_effect": 0.0, "residual": 0.0,
                "dq_flag": False, "dq_reason": None, "dq_detail": None, "asset_count": 0,
                "_members": [],
            })
            for f in ("mv_start", "mv_end", "trade_effect", "transfer_effect", "income_effect", "residual"):
                g[f] += r[f] or 0.0  # an unknown member nulls the group below (AM.5)
            g["_members"].append(r)
            g["dq_flag"] = g["dq_flag"] or r["dq_flag"]
            g["asset_count"] += 1

        out_rows = []
        for g in groups.values():
            members = g.pop("_members")
            am6 = rr.am6_of(members)
            g["delta"] = g["mv_end"] - g["mv_start"]
            g["fx_effect"], g["price_effect"] = _fx_and_price(members) if not am6[1] else (None, 0.0)
            for f in ("mv_start", "mv_end", "delta", "price_effect", "trade_effect",
                      "transfer_effect", "income_effect", "residual"):
                g[f] = round(g[f], 2)
            if g["fx_effect"] is not None:
                g["fx_effect"] = round(g["fx_effect"], 2)
            out_rows.append(rr.am6(g, *am6))
        out_rows.sort(key=rr.mv_order, reverse=True)

    am6 = rr.am6_of(asset_rows)
    total_fx, total_price = _fx_and_price(asset_rows) if not am6[1] else (None, 0.0)
    totals = rr.am6({
        "delta": round(sum(r["delta"] or 0.0 for r in asset_rows), 2),
        "price_effect": round(total_price, 2),
        "fx_effect": round(total_fx, 2) if total_fx is not None else None,
        "trade_effect": round(sum(r["trade_effect"] or 0.0 for r in asset_rows), 2),
        "transfer_effect": round(sum(r["transfer_effect"] or 0.0 for r in asset_rows), 2),
        "income_effect": round(sum(r["income_effect"] or 0.0 for r in asset_rows), 2),
        "residual": round(sum(r["residual"] or 0.0 for r in asset_rows), 2),
    }, *am6)

    dq_flagged_assets = [r["asset_id"] for r in asset_rows if r["dq_flag"]]

    computed_at_row = db.execute(
        f"SELECT MAX(computed_at) FROM {store.source} a WHERE month >= ? AND month <= ?",
        [str(m_start), str(m_end_range)],
    ).fetchone()
    computed_at = computed_at_row[0].isoformat() if computed_at_row and computed_at_row[0] else None

    return {
        "month": f"{m_start.strftime('%Y-%m')}..{m_end_range.strftime('%Y-%m')}",
        "level": level,
        "rows": out_rows,
        "totals": totals,
        "dq_flagged_assets": dq_flagged_assets,
        "computed_at": computed_at,
    }


def get_asset_history(db, asset_id: str, months: int = 6, *, ctx=None) -> Optional[dict]:
    """Per-asset attribution history, newest month first, from the store of ``ctx``'s currency
    (DCY WS-5d AM.5). None if the asset has never appeared in attribution_monthly (caller maps to
    404); CNY rows but none in the view's store → ``months: []``, ``available: false``,
    ``not_computed``. ``events`` (the newest month) are native in both views (AM.7)."""
    from src.services.attribution_in_r import store_for

    store = store_for(ctx)
    exists = db.execute(
        "SELECT 1 FROM attribution_monthly WHERE asset_id = ? LIMIT 1", [asset_id]
    ).fetchone()
    if not exists:
        return None
    if not store.cny and not db.execute(f"SELECT 1 FROM {store.source} a WHERE asset_id = ? LIMIT 1",
                                        [asset_id]).fetchone():
        name = db.execute("SELECT display_name FROM asset_registry WHERE canonical_id = ?", [asset_id]).fetchone()
        return _unavailable({"asset_id": asset_id, "asset_name": name[0] if name else None, "months": []},
                            available=False)

    rows = db.execute(
        f"""
        SELECT a.month, a.mv_start, a.mv_end, a.price_effect, a.trade_effect,
               a.transfer_effect, a.income_effect, a.residual, a.dq_flag, r.display_name, a.fx_effect,
               a.fx_basis, a.unknown_reason
        FROM {store.source} a
        LEFT JOIN asset_registry r ON a.asset_id = r.canonical_id
        WHERE a.asset_id = ? AND a.month >= ?
        ORDER BY a.month DESC
        LIMIT ?
        """,
        [asset_id, str(HISTORY_FLOOR_MONTH), months],
    ).fetchall()

    out_months = []
    asset_name = None
    for idx, row in enumerate(rows):
        (mo, mv_start, mv_end, price_e, trade_e, transfer_e, income_e, residual, dq_flag, name, fx_e,
         fx_basis, unknown) = row
        asset_name = asset_name or name
        month_date = mo if isinstance(mo, date) else date.fromisoformat(str(mo))
        dq_flag = bool(dq_flag)
        dq_reason = None
        dq_detail = None
        if dq_flag:
            reason = _derive_dq_reason(db, asset_id, month_date)
            dq_reason = reason["dq_reason"]
            dq_detail = reason["dq_detail"]
        item = rr.am6({
            "key": asset_id, "asset_id": asset_id, "asset_name": name,
            "mv_start": _opt(mv_start), "mv_end": _opt(mv_end),
            "delta": float(mv_end) - float(mv_start) if not unknown else None,
            "price_effect": _opt(price_e), "fx_effect": _opt(fx_e), "trade_effect": _opt(trade_e),
            "transfer_effect": _opt(transfer_e), "income_effect": _opt(income_e),
            "residual": _opt(residual), "dq_flag": dq_flag,
            "dq_reason": dq_reason, "dq_detail": dq_detail,
        }, fx_basis == rr.NOT_INCLUDED, 1 if unknown else 0, unknown)
        if idx == 0:
            # Expanded month — the underlying qty events. AM.7 (field-renames-cny.md row 27):
            # native magnitude + currency, never converted; the direction is `type` (Rule 26).
            m_start, _, m_end = _month_bounds(month_date)
            item["events"] = [
                {
                    "date": e["date"].isoformat() if hasattr(e["date"], "isoformat") else str(e["date"]),
                    "type": e["type"], "qty": e["quantity"], "amount_native": abs(e["amount_net"]),
                    "currency": e["currency"], "price": e["price_unit"],
                }
                for e in _month_transactions(db, asset_id, m_start, m_end)
            ]
        out_months.append(item)

    return _unavailable({"asset_id": asset_id, "asset_name": asset_name, "months": out_months})


def get_summary(db, months: int = 12, *, ctx=None) -> dict:
    """Multi-month totals series + savings/invest-ratio metrics from
    cash_flow_tags (Rule: savings metrics derived ONLY from cash_flow_tags).

    Top-level (not per-month) trailing-12m contribution/savings fields —
    `savings_rate_ttm`, `net_external_ttm`, `internal_realloc_ttm`,
    `gross_invested_ttm`, `income_ttm`, `window_start_month`,
    `window_end_month` — are sourced from
    `src.services.investment_contributions.contributions_summary_v2`, the
    月度收支-derived authority for portfolio contributions/savings (plan
    2026-07-20-investment-contributions-savings.md §Reconciliation). This is
    a DIFFERENT source than the per-month `flows`/`invest_ratio` fields below
    (still cash_flow_tags-derived, unchanged) — the two must never be summed
    together (§Reconciliation). Each month's `savings_rate` stays None
    (per-month savings rate is proven meaningless on this data — see the
    module docstring on investment_contributions.py); only the trailing
    aggregate is filled in.

    DCY WS-5d (attribution.md AM.5): ``months[]`` come from the store of ``ctx``'s currency, the
    flows are converted per tag on a dated basis (``attribution_read_in_r.SummaryFlows``) and the
    ``*_ttm`` fields are ``contributions_summary_v2`` in that currency. A window whose CNY months
    are not all in the view's store answers ``months: []`` with ``not_computed``.
    """
    from src.services.attribution_in_r import store_for

    store = store_for(ctx)
    window = [r[0] for r in db.execute(
        "SELECT DISTINCT month FROM attribution_monthly WHERE month >= ? ORDER BY month DESC LIMIT ?",
        [str(HISTORY_FLOOR_MONTH), months]).fetchall()]
    available = not (window and store.missing_months(db, _as_date(window[-1]), _as_date(window[0])))
    rows = db.execute(
        f"""
        SELECT a.month, SUM(a.mv_end) - SUM(a.mv_start) AS delta, {_PRICE_SUM_SQL}, SUM(a.trade_effect),
               SUM(a.transfer_effect), SUM(a.income_effect), SUM(a.residual),
               COUNT(*) FILTER (WHERE a.dq_flag) AS dq_count, {_FX_SUM_SQL}, {_AM6_SQL}
        FROM {store.source} a
        WHERE a.month >= ?
        GROUP BY a.month
        ORDER BY a.month DESC
        LIMIT ?
        """,
        [str(HISTORY_FLOOR_MONTH), months],
    ).fetchall() if available else []

    flows_in_view = rr.SummaryFlows(db, ctx, _as_date(rows[-1][0]) if rows else None,
                                    min(date.today(), _month_bounds(_as_date(rows[0][0]))[2]) if rows else None)
    out = []
    for (mo, delta, price_e, trade_e, transfer_e, income_e, residual, dq_count, fx_e, *am6) in rows:
        mo_date = mo if isinstance(mo, date) else date.fromisoformat(str(mo))
        mo_start = _month_start(mo_date)
        next_month = date(mo_start.year + 1, 1, 1) if mo_start.month == 12 else date(mo_start.year, mo_start.month + 1, 1)
        flows, invest_ratio, flows_reason = flows_in_view.month(mo_start, next_month)
        out.append(rr.am6({
            "month": mo_start.strftime("%Y-%m"),
            "delta": float(delta or 0), "price_effect": float(price_e or 0), "fx_effect": _opt(fx_e),
            "trade_effect": float(trade_e or 0), "transfer_effect": float(transfer_e or 0),
            "income_effect": float(income_e or 0), "residual": float(residual or 0),
            "flows": flows, "savings_rate": None,  # TODO: no income-basis source wired yet
            "invest_ratio": invest_ratio, "dq_count": int(dq_count or 0), "flows_reason": flows_reason,
        }, *am6))

    # Trailing-12m contribution/savings authority (§Reconciliation): sourced
    # from income_expense_monthly via contributions_summary_v2, NOT from the
    # cash_flow_tags flows/invest_ratio above. Guard: an empty
    # income_expense_monthly table (e.g. a fresh/test DB) must still let
    # get_summary return cleanly with defaulted fields; a genuine exception
    # from a non-empty table is logged and re-raised, never swallowed.
    # WS-G (2026-08-01): savings_rate_ttm and investment_rate_ttm are DIFFERENT
    # metrics and both ship — `savings_rate` is everything not spent
    # ((income_basis - expense_basis)/income_basis), `investment_rate` is the
    # share that actually reached an investment account. Their difference is
    # undeployed_cash_ttm. A consumer that shows one under the other's label is
    # wrong by ~19pp on live data; see docs/decisions/ADR-025 Amendment 2.
    # Keys here MUST stay identical to the ttm_fields block below — a default
    # set that is missing a key changes the response shape on empty data.
    ttm_defaults = {
        "savings_rate_ttm": None,
        "investment_rate_ttm": None,
        "income_basis_ttm": 0.0,
        "expense_basis_ttm": 0.0,
        "undeployed_cash_ttm": 0.0,
        "net_external_ttm": 0.0,
        "rsu_retained_ttm": 0.0,
        "internal_realloc_ttm": 0.0,
        "gross_invested_ttm": 0.0,
        "income_ttm": 0.0,
        "window_start_month": None,
        "window_end_month": None,
    }
    try:
        from src.services.investment_contributions import contributions_summary_v2

        inv_summary = contributions_summary_v2(db, ctx=ctx)  # in the view's currency (AM.5, G5)
        ttm_fields = {key: inv_summary[key] for key in ttm_defaults}
        if inv_summary.get("unavailable_reason"):  # a window month unknown in R; absent in CNY
            ttm_fields["ttm_unavailable_reason"] = inv_summary["unavailable_reason"]
    except Exception:
        logger.exception("contributions_summary_v2 failed in get_summary")
        row_count = db.execute("SELECT COUNT(*) FROM income_expense_monthly").fetchone()[0]
        if row_count == 0:
            ttm_fields = ttm_defaults
        else:
            raise

    return _unavailable({"months": out, **ttm_fields}, available)
