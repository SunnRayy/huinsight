"""Monthly Attribution in a non-CNY reporting currency R (Program DCY WS-5d;
docs/api-specs/attribution.md AM.1-AM.4, AM.8).

The CNY rows stay in ``attribution_monthly`` (``attribution.compute_month``, unchanged). This
module writes the USD rows of ``attribution_monthly_in_r`` with the same per-asset loop
(``attribution_fx.asset_effects``) on boundary values in R, native first:

- N = R (a USD asset): ``mv`` = Σ ``market_value_native``, rate 1, no currency effect.
- N = CNY: ``mv`` = Σ ``market_value`` × c(t) with c = 1 ÷ USDCNY(t); N = HKD: native ×
  HKDCNY(t) ÷ USDCNY(t). t0 = the previous month end, t1 = min(month end, today).
- Workbook exposure assets (``accounts`` estimate groups, stored CNY): their exposure currency E
  and the workbook native column. The assets of the estimate groups listed for R
  (``hkd_deposit``, ``cny_balances``) carry the fx_effect engine's monthly estimate in R, taken
  out of the held-quantity price term (AM.2 table).
- QDII funds (not-included sub classes, AM.3): ``fx_effect`` NULL, ``fx_basis 'not_included'``,
  the combined move in ``price_effect``.
- Unknown (AM.2): a needed boundary rate (``missing_rate``) or a USD asset's native amount
  (``missing_native``): the row is stored with every money column NULL. Never CNY ÷ u.

The data-quality threshold is ``max(1% · max(|mv_start|, |mv_end|), 500 ÷ USDCNY(t1))``: the
CNY constant at the row's own month-end rate, so a stored flag does not move daily.

Rates: one ``RateBook(db, to=R)`` per month, preloaded for ``[t0, month end]``. Pipeline code:
no ReportingContext and never the configured fallback. The one-time backfill from 2026-01 runs
from the post-sync slot, guarded by the ``sync_state`` flag ``dcy_attribution_usd_v1``.

Read side (AM.5): ``store_for(ctx)`` names the store a view reads; the roll-up rules and the
summary's flows in R are in ``attribution_read_in_r``.
"""
from __future__ import annotations

import json
import logging
from datetime import date
from typing import Dict, List, Optional, Tuple

from src.services import attribution as attr
from src.services import attribution_balance as bal
from src.services.attribution_fx import FX_RATE_MISSING, RateBook, _code, asset_effects, exposure_estimates
from src.services.light_ledger.flow_feed import FlowFeed

logger = logging.getLogger(__name__)

SUPPORTED_CURRENCIES = ("USD",)
USD_BACKFILL_FLAG = "dcy_attribution_usd_v1"
MISSING_RATE, MISSING_NATIVE = "missing_rate", "missing_native"
NOT_SEPARATED, NOT_INCLUDED = "not_separated", "not_included"
DQ_FLOOR_CNY = 500.0
MONEY_FIELDS = ("mv_start", "mv_end", "price_effect", "fx_effect", "trade_effect",
                "transfer_effect", "income_effect", "residual")

_INSERT = """
    INSERT INTO attribution_monthly_in_r
        (reporting_currency, month, asset_id, mv_start, mv_end, price_effect, fx_effect,
         trade_effect, transfer_effect, income_effect, residual, dq_flag, fx_basis,
         unknown_reason, usd_cny_start, usd_cny_end, computed_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
"""


def _currency(currency) -> str:
    code = str(currency or "").strip().upper()
    if code not in SUPPORTED_CURRENCIES:
        raise ValueError(f"attribution in R: unsupported reporting currency {code or '(none)'}")
    return code


class _Month:
    """What one month's loop in R reads once: bounds, rates, the exposure config and inputs."""

    def __init__(self, db, month: date, r: str, today: date, cfg):
        from src.services.fx_effect.groups import Point
        from src.services.fx_effect.inputs import Inputs

        self.m_start, self.prev_end, self.m_end = attr._month_bounds(month)
        self.r, self.today, self.cfg = r, today, cfg
        self.t1 = min(self.m_end, today)
        self.inputs = Inputs(db, cfg, today, r)
        self.book = RateBook(db, to=r)
        self.book.preload(self.prev_end, self.m_end)
        self.u0 = self.book.cny("USD", self.prev_end)
        self.u1 = self.book.cny("USD", self.t1)
        self.point0 = Point("month_end", self.prev_end)
        self.point1 = Point("now", today) if self.m_end >= today else Point("month_end", self.m_end)
        # Workbook exposure assets of the accounts estimate groups: asset_id → (E, ExposureAsset).
        self.workbook = {a.asset_id: (g.currency, a) for g in cfg.groups.values()
                         if g.method == "estimate" for a in g.assets}
        self.estimates: Dict[str, Optional[float]] = {}
        self.ledger = bal.broker_ledger(db, attr._coauthority_sources(), self.m_start, self.m_end,
                                        attr._COUNTED_TX_SQL, attr._UNCOUNTED_TX_SOURCES)
        self.money_funds = bal.money_fund_ids(db)
        self.feed = FlowFeed(db)


def _boundary(mo: _Month, asset_id: str, info: Optional[dict], day: date, point
              ) -> Tuple[Optional[dict], Optional[str], bool]:
    """(boundary row in R, unknown reason, a workbook native column missing with CNY held)."""
    if info is None:
        return None, None, False
    qty, mv = info["quantity"], info["market_value"]
    held = bool(qty or mv)
    workbook = mo.workbook.get(asset_id)
    if workbook is not None:
        from src.services.fx_effect.groups import estimate_asset_native_at

        code, asset = workbook
        native = estimate_asset_native_at(mo.inputs, asset, point)
        if native is None:
            if mv:
                return None, MISSING_NATIVE, True
            native = 0.0
        price = native / qty if qty else None
    elif _code(info["currency"]) == "CNY":
        code, native, price = "CNY", mv, info["market_price_unit"]
    else:
        code, native, price = _code(info["currency"]), info["native"], info["market_price_unit"]
        if native is None:
            if held:
                return None, MISSING_NATIVE, False
            native = 0.0
    rate = mo.book.get(code, day)
    if rate is None and (held or native):
        return None, MISSING_RATE, False
    return {"quantity": qty, "market_value": native * rate if rate is not None else 0.0,
            "native": native, "fx_rate": rate, "currency": code, "market_price_unit": price,
            "sources": info.get("sources") or []}, None, False


def _is_not_included(mo: _Month, asset_id: str, start: Optional[dict], end: Optional[dict]) -> bool:
    """A CNY fund of the not-included sources whose registry class is a not-included sub class."""
    from src.services.fx_effect.not_included import is_not_included

    info = end or start
    if not info or asset_id in mo.workbook or _code(info["currency"]) != "CNY":
        return False
    sources = set((start or {}).get("sources") or ()) | set((end or {}).get("sources") or ())
    if not sources & set(mo.cfg.not_included.holdings_sources):
        return False
    return is_not_included(mo.inputs, asset_id)


def _asset_row(db, mo: _Month, asset_id: str, start: Optional[dict], end: Optional[dict],
               fs_cash_tag: Optional[str]) -> dict:
    source_transition = attr._detect_source_transition(start, end)
    events = attr._month_transactions(db, asset_id, mo.m_start, mo.m_end)
    kind = bal.balance_kind(asset_id, start, end, mo.money_funds)  # B44, as attribution.compute_month_raw
    source_transition = bal.guarded_transition(kind, start, end, source_transition)
    if source_transition and kind != bal.BANK_CASH:
        kind = None
    if kind == bal.MONEY_FUND:
        events = bal.money_fund_events(start, end, events)
    qdii = _is_not_included(mo, asset_id, start, end)
    s_r, reason0, missing0 = _boundary(mo, asset_id, start, mo.prev_end, mo.point0)
    e_r, reason1, missing1 = _boundary(mo, asset_id, end, mo.t1, mo.point1)
    row = {"month": mo.m_start, "asset_id": asset_id, "fx_basis": NOT_INCLUDED if qdii else None,
           "unknown_reason": reason0 or reason1, "dq_flag": False,
           "usd_cny_start": mo.u0, "usd_cny_end": mo.u1,
           "source_transition": bool(source_transition),        # diagnostics only — not persisted
           "exposure_native_missing": missing0 or missing1,     # diagnostics only — not persisted
           FX_RATE_MISSING: 0}                                   # diagnostics only — not persisted
    if row["unknown_reason"]:
        row.update({k: None for k in MONEY_FIELDS})
        return row

    is_estimate = asset_id in mo.estimates
    same_currency = not (s_r and e_r) or s_r["currency"] == e_r["currency"]
    eff = asset_effects(s_r, e_r, events, mo.book, source_transition=source_transition,
                        rate_day=mo.t1, allow_split=not (is_estimate or qdii) and same_currency,
                        reporting=mo.r)
    if is_estimate:  # the estimate engine's figure in R, out of the held-quantity term (A9 item 14)
        eff["fx"] = mo.estimates[asset_id]
        if eff["fx"] is not None and eff["held"]:
            eff["price"] -= eff["fx"]

    mv_start = round(s_r["market_value"], 2) if s_r else 0.0
    mv_end = round(e_r["market_value"], 2) if e_r else 0.0
    eff = bal.settle(kind, eff, delta=mv_end - mv_start, start=s_r, end=e_r, events=events,
                     ledger=mo.ledger, tag=fs_cash_tag, rates=mo.book, rate_day=mo.t1)
    logged = None if source_transition and kind != bal.BANK_CASH else mo.feed.settle(
        asset_id, eff, delta=mv_end - mv_start, prev_end=mo.prev_end, m_end=mo.m_end, priced=kind is None,
        rates=mo.book, rate_day=mo.t1)
    eff = logged or eff
    price_effect, fx_effect = eff["price"], eff["fx"]
    price_effect = round(price_effect, 2)
    fx_effect = round(fx_effect, 2) if fx_effect is not None else None
    trade_effect, transfer_effect = round(eff["trade"], 2), round(eff["transfer"], 2)
    income_effect = round(eff["income"], 2)
    residual = round(mv_end - mv_start - price_effect - (fx_effect or 0.0)
                     - trade_effect - transfer_effect - income_effect, 2)
    floor = DQ_FLOOR_CNY / mo.u1 if mo.u1 else 0.0
    dq_flag = source_transition or abs(residual) > max(0.01 * max(abs(mv_start), abs(mv_end)), floor)
    if kind == bal.BANK_CASH and fs_cash_tag is None and logged is None:
        dq_flag = abs(mv_end - mv_start) >= attr.FS_CASH_FLOW_MIN_CNY / (mo.u1 or 1.0)
    if eff["absorb"]:  # the CNY rule (attribution.compute_month_raw), on R amounts
        if eff["absorb"] == "transfer":
            transfer_effect, residual = round(transfer_effect + residual, 2), 0.0
        else:
            income_effect, residual = round(income_effect + residual, 2), 0.0
        dq_flag = dq_flag and bool(eff.get("unrecorded"))
        row["source_transition"] = False
    if not qdii and fx_effect is None:
        row["fx_basis"] = NOT_SEPARATED
    row.update({"mv_start": mv_start, "mv_end": mv_end, "price_effect": price_effect,
                "fx_effect": fx_effect, "trade_effect": trade_effect,
                "transfer_effect": transfer_effect, "income_effect": income_effect,
                "residual": residual, "dq_flag": bool(dq_flag),
                FX_RATE_MISSING: eff["fx_rate_missing"]})
    return row


def _fs_cash_tags(db, asset_ids: List[str], m_start: date) -> Dict[str, str]:
    """This month's ``fs_cash_delta`` classification per in-scope FS-cash asset (one query)."""
    from src.services.north_star_flows import _compose_fs_cash_key, _is_fs_cash_asset

    month_str = m_start.strftime("%Y-%m")
    key_to_asset = {_compose_fs_cash_key(a, month_str): a for a in asset_ids if _is_fs_cash_asset(a)}
    if not key_to_asset:
        return {}
    placeholders = ", ".join(["?"] * len(key_to_asset))
    rows = db.execute(
        f"SELECT source_row_key, classification FROM cash_flow_tags "
        f"WHERE source_table = 'fs_cash_delta' AND source_row_key IN ({placeholders})",
        list(key_to_asset)).fetchall()
    return {key_to_asset[k]: c for k, c in rows if k in key_to_asset}


def compute_month_raw_in_r(db, month: date, currency: str = "USD", *, today: Optional[date] = None,
                           exposure=None) -> List[dict]:
    """READ-ONLY: the month's per-asset rows in R (AM.2). ``today``/``exposure`` are for tests."""
    from src.services.money.exposure import load_exposure

    r = _currency(currency)
    today = today or date.today()
    cfg = exposure if exposure is not None else load_exposure(db)
    mo = _Month(db, month, r, today, cfg)
    # P9: the CNY writer's rolled-forward boundary values (workbook exposure assets never roll).
    start_map = attr._boundary_by_asset(db, mo.prev_end, today=today, skip=mo.workbook)
    end_map = attr._boundary_by_asset(db, mo.m_end, today=today, skip=mo.workbook)
    asset_ids = sorted(set(attr._asset_universe(db, mo.m_end)))
    mo.inputs.classes(asset_ids)  # one registry query for the QDII test
    mo.estimates = exposure_estimates(db, asset_ids, mo.prev_end, mo.m_end, today, cfg,
                                      currency=r, inputs=mo.inputs)
    tags = _fs_cash_tags(db, asset_ids, mo.m_start)
    return [_asset_row(db, mo, aid, start_map.get(aid), end_map.get(aid), tags.get(aid))
            for aid in asset_ids]


def _has_stored_rate(db) -> bool:
    try:
        return db.execute("SELECT 1 FROM fx_daily WHERE pair = 'USDCNY' AND rate > 0 LIMIT 1"
                          ).fetchone() is not None
    except Exception:  # no fx_daily table on an old DB
        return False


def _write(db, r: str, m_start: date, rows: List[dict]) -> None:
    """Delete and rewrite the (currency, month) partition in one transaction."""
    params = [[r, str(m_start), x["asset_id"], *(x[k] for k in MONEY_FIELDS), x["dq_flag"],
               x["fx_basis"], x["unknown_reason"], x["usd_cny_start"], x["usd_cny_end"]] for x in rows]
    db.execute("BEGIN TRANSACTION")
    try:
        db.execute("DELETE FROM attribution_monthly_in_r WHERE reporting_currency = ? AND month = ?",
                   [r, str(m_start)])
        if params:
            db.executemany(_INSERT, params)
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise


def compute_month_in_r(db, month: date, currency: str = "USD", *, today: Optional[date] = None,
                       exposure=None) -> dict:
    """WRITE path (AM.4): recompute one month's R partition. No stored USDCNY row at all → skipped
    with a warning. Returns ``usd_rows``, ``usd_unknown``, ``usd_skipped``, ``usd_warning``."""
    r = _currency(currency)
    m_start = attr._month_start(month)
    if not _has_stored_rate(db):
        return {"usd_rows": 0, "usd_unknown": 0, "usd_skipped": True,
                "usd_warning": f"Attribution in {r} skipped for {m_start:%Y-%m}: no stored USDCNY rate"}
    rows = compute_month_raw_in_r(db, m_start, r, today=today, exposure=exposure)
    _write(db, r, m_start, rows)
    return {"usd_rows": len(rows), "usd_unknown": sum(1 for x in rows if x["unknown_reason"]),
            "usd_skipped": False, "usd_warning": None}


class Store:
    """The attribution store a view reads (AM.5): one SQL ``source`` aliased ``a`` by the readers.

    CNY: ``attribution_monthly`` exactly as stored, with ``fx_basis`` / ``unknown_reason`` NULL
    (the CNY rows have neither). R ≠ CNY: that currency's partition of ``attribution_monthly_in_r``.
    """

    def __init__(self, currency: str):
        self.currency = "CNY" if currency == "CNY" else _currency(currency)
        self.cny = self.currency == "CNY"
        self.source = (
            "(SELECT *, CAST(NULL AS VARCHAR) AS fx_basis, CAST(NULL AS VARCHAR) AS unknown_reason "
            "FROM attribution_monthly)" if self.cny else
            f"(SELECT * FROM attribution_monthly_in_r WHERE reporting_currency = '{self.currency}')")

    def missing_months(self, db, first: date, last: date) -> int:
        """Months of ``[first, last]`` with CNY rows but none in this store (``not_computed``)."""
        if self.cny:
            return 0
        return int(db.execute(
            f"SELECT COUNT(DISTINCT month) FROM attribution_monthly WHERE month >= ? AND month <= ? "
            f"AND month NOT IN (SELECT DISTINCT month FROM {self.source} s)",
            [str(first), str(last)]).fetchone()[0] or 0)


def store_for(ctx) -> Store:
    """The store of the context's served currency; CNY without a context."""
    return Store(getattr(ctx, "currency", None) or "CNY")


def _months(first: date, last: date) -> List[date]:
    out, cur = [], attr._month_start(first)
    while cur <= attr._month_start(last):
        out.append(cur)
        cur = date(cur.year + 1, 1, 1) if cur.month == 12 else date(cur.year, cur.month + 1, 1)
    return out


def _written(summary) -> bool:
    return (isinstance(summary, dict) and isinstance(summary.get("usd_rows"), int)
            and not summary.get("usd_skipped") and not summary.get("usd_warning"))


def _set_flag(db, months: List[date], unknown: int) -> None:
    db.execute(
        """
        INSERT INTO sync_state (key, value, updated_at)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at
        """,
        [USD_BACKFILL_FLAG, json.dumps({"months": len(months), "from": months[0].isoformat(),
                                        "to": months[-1].isoformat(), "unknown_rows": unknown})])


def backfill_usd_once(db, through_month: date, *, written: Optional[list] = None
                      ) -> Tuple[Optional[str], Optional[str]]:
    """The one-time USD backfill (AM.4): ``(info, warning)``; never raises.

    Flag set → nothing. ``written`` = the summaries of a CNY full recompute that already wrote
    every month from the floor (both currencies): the flag is set when every USD month was
    written. Otherwise every month from ``HISTORY_FLOOR_MONTH`` through ``through_month`` is
    computed in USD. Any month not written leaves the flag unset (the next sync retries).
    """
    try:
        if db.execute("SELECT 1 FROM sync_state WHERE key = ?", [USD_BACKFILL_FLAG]).fetchone():
            return None, None
        months = _months(attr.HISTORY_FLOOR_MONTH, through_month)
        if written is None:
            written = []
            for m in months:
                try:
                    summary = compute_month_in_r(db, m, "USD")
                except Exception as exc:
                    logger.warning("attribution: USD backfill %s failed", m, exc_info=True)
                    summary = {"usd_warning": f"{m:%Y-%m}: {type(exc).__name__}"}
                written.append(summary)
                if summary.get("usd_skipped"):
                    break  # no stored rate at all: every month would say the same
        problems = [s.get("usd_warning") or "not written" for s in written if not _written(s)]
        if problems or len(written) < len(months):
            return None, ("Attribution in USD backfill incomplete (" + "; ".join(problems[:3])
                          + "); retried at the next sync")
        _set_flag(db, months, sum(s["usd_unknown"] for s in written))
        return (f"Attribution in USD backfilled from {months[0]:%Y-%m} "
                f"({len(months)} months, one-time)"), None
    except Exception as exc:  # AM.4: never fails the CNY write or the sync
        logger.warning("attribution: USD backfill failed", exc_info=True)
        return None, f"Attribution in USD backfill failed: {type(exc).__name__}"
