"""Monthly Attribution read path per reporting currency (Program DCY WS-5d; attribution.md AM.3,
AM.5, AM.6).

The readers in ``src/services/attribution.py`` (``get_monthly``, ``get_asset_history``,
``get_summary``) read the store of the served currency (``attribution_in_r.store_for``) through
one copy of their SQL; this module holds what they share:

- **Roll-up rules.** A member with ``fx_effect`` NULL and ``fx_basis 'not_included'`` (a QDII
  fund in the USD view, AM.3) does not null its group's currency effect: the group sums its
  other members' known ``fx_effect`` and counts it in ``fx_not_included``. Any other NULL member
  (``not_separated``) nulls it as before (fx-effect.md A9 item 14). A member that is unknown in
  R (``unknown_reason``, AM.2) makes every money field of its group, range row and total null,
  with ``unknown_reason`` and ``unknown_assets`` (never a partial sum). In the CNY view the store
  has neither column, so every rule reduces to today's.
- **The summary's flows** (``cash_flow_tags``). CNY: the stored tag amounts, exactly as before.
  In R each tag is converted on attribution's dated basis: a tag on a USD transaction is that
  transaction's native magnitude with the tag's sign; an FS-cash delta of a workbook exposure
  asset is its native-column delta (``north_star_flows_in_r.FlowAmounts``); any other tag is the
  stored CNY amount ÷ USDCNY(``flow_date``). A tag unknown in R makes its month's ``flows`` and
  ``invest_ratio`` null with ``flows_reason``. Dated flows of bank assets (``manual_asset_flows``)
  are added in both views, each at its own date's rate, and replace the FS-cash tags of the months
  they cover (light-web-ledger.md §2.2 item 7).
"""
from __future__ import annotations

import math
from datetime import date
from typing import Dict, List, Optional, Sequence, Tuple

from src.services.light_ledger.flow_feed import FlowFeed

NOT_INCLUDED = "not_included"
MONEY_KEYS = ("mv_start", "mv_end", "delta", "price_effect", "fx_effect", "trade_effect",
              "transfer_effect", "income_effect", "residual")

# SQL over a store (alias ``a``): the fx/price group rule, and the AM.6 counts.
FX_UNKNOWN = ("COUNT(*) FILTER (WHERE a.fx_effect IS NULL AND a.fx_basis IS DISTINCT FROM 'not_included')"
              " > 0")
FX_SUM_SQL = f"CASE WHEN {FX_UNKNOWN} THEN NULL ELSE COALESCE(SUM(a.fx_effect), 0) END"
PRICE_SUM_SQL = f"SUM(a.price_effect) + CASE WHEN {FX_UNKNOWN} THEN COALESCE(SUM(a.fx_effect), 0) ELSE 0 END"
AM6_SQL = ("COUNT(*) FILTER (WHERE a.fx_basis = 'not_included') AS fx_not_included, "
           "COUNT(*) FILTER (WHERE a.unknown_reason IS NOT NULL) AS unknown_assets, "
           "MIN(a.unknown_reason) AS unknown_reason")


def am6(out: dict, fx_not_included, unknown_assets, unknown_reason) -> dict:
    """``out`` with the AM.6 keys; an unknown member nulls every money field present."""
    out["fx_not_included"] = int(fx_not_included or 0)
    out["unknown_assets"] = int(unknown_assets or 0)
    out["unknown_reason"] = unknown_reason if out["unknown_assets"] else None
    if out["unknown_assets"]:
        for key in MONEY_KEYS:
            if key in out:
                out[key] = None
    return out


def am6_of(members: List[dict]) -> Tuple[int, int, Optional[str]]:
    """(fx_not_included, unknown_assets, unknown_reason) of a group of rows carrying AM.6 keys."""
    reasons = [m["unknown_reason"] for m in members if m.get("unknown_assets")]
    return (sum(m.get("fx_not_included", 0) for m in members),
            sum(m.get("unknown_assets", 0) for m in members), min(reasons) if reasons else None)


def fx_and_price(items: List[dict]) -> Tuple[Optional[float], float]:
    """(fx_effect, price_effect) of known items: NULL fx unless every NULL is a not-included one."""
    price = sum(i["price_effect"] for i in items)
    known = [i["fx_effect"] for i in items if i["fx_effect"] is not None]
    separated = sum(1 for i in items if i["fx_effect"] is not None or i.get("fx_not_included"))
    if separated < len(items):
        return None, price + sum(known)
    if not known and items and all(i.get("fx_not_included") for i in items):
        return None, price  # a not-included asset over a range: still not included
    return sum(known), price


def mv_order(row: dict):
    """Sort key ``mv_end`` descending with unknown (None) rows last."""
    return (row["mv_end"] is not None, row["mv_end"] or 0.0)


# ── The summary's flows ─────────────────────────────────────────────────────

def _tag_asset(db, row_key) -> Optional[str]:
    """A transactions tag's asset: from its nk: key, else a legacy id lookup (None = orphaned)."""
    from src.services.north_star_flows import parse_natural_key

    parsed = parse_natural_key(row_key) if isinstance(row_key, str) else None
    if parsed is not None:
        return parsed["asset_id"]
    hit = db.execute("SELECT asset_id FROM transactions WHERE CAST(id AS VARCHAR) = ?", [str(row_key)]).fetchone()
    return hit[0] if hit is not None else None


def _rebalanceable_in(db, amounts_by_asset: Dict[str, float]) -> float:
    if not amounts_by_asset:
        return 0.0
    placeholders = ", ".join("?" for _ in amounts_by_asset)
    reb_assets = {r[0] for r in db.execute(
        f"""
        SELECT r.canonical_id FROM asset_registry r
        LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
        WHERE r.canonical_id IN ({placeholders})
          AND COALESCE(tc.is_rebalanceable, r.is_rebalanceable, TRUE) = TRUE
        """,
        list(amounts_by_asset.keys()),
    ).fetchall()}
    return sum(v for k, v in amounts_by_asset.items() if k in reb_assets)


def month_flows_cny(db, mo_start: date, next_month: date, replaced: Sequence[str] = ()
                    ) -> Tuple[Optional[dict], Optional[float]]:
    """(flows, invest_ratio) from the stored CNY tag amounts (the CNY view, unchanged).

    n counts tags of ANY classification: a month whose only tags are internal transfers HAS been
    classified, so its external flows are a genuine ¥0, not unknown (owner review 2026-07-20).
    No tag at all → (None, None): "nothing classified yet", rendered "—".
    invest_ratio: the external inflow into rebalanceable assets ÷ all external inflows. Its
    numerator is scoped to source_table='transactions' ON PURPOSE (plan 2026-07-20 WS-2): an
    FS-cash contribution sits in a bank account, so it is in ext_in but never in reb_in.
    ``replaced`` = FS-cash keys whose month dated flows cover: not counted (``SummaryFlows`` adds the flows).
    """
    skip, keys = _not_replaced(replaced)
    ext_in, ext_out, n_classified = db.execute(
        f"""
        SELECT
            SUM(amount_cny) FILTER (WHERE classification = 'external_contribution' AND amount_cny > 0) AS ext_in,
            SUM(amount_cny) FILTER (WHERE classification = 'external_contribution' AND amount_cny < 0) AS ext_out,
            COUNT(*) AS n
        FROM cash_flow_tags
        WHERE flow_date >= ? AND flow_date < ? {skip}
        """,
        [str(mo_start), str(next_month), *keys],
    ).fetchone()
    ext_in, ext_out = float(ext_in or 0.0), float(ext_out or 0.0)
    if int(n_classified or 0) == 0:
        return None, None
    tag_rows = db.execute(
        """
        SELECT source_row_key, amount_cny FROM cash_flow_tags
        WHERE source_table = 'transactions'
          AND classification = 'external_contribution'
          AND flow_date >= ? AND flow_date < ? AND amount_cny > 0
        """,
        [str(mo_start), str(next_month)],
    ).fetchall()
    amounts_by_asset: Dict[str, float] = {}
    for row_key, amount_cny in tag_rows:
        asset_id = _tag_asset(db, row_key)
        if asset_id is None:
            continue  # orphaned legacy tag — unresolvable, excluded
        amounts_by_asset[asset_id] = amounts_by_asset.get(asset_id, 0.0) + float(amount_cny or 0.0)
    reb_in = _rebalanceable_in(db, amounts_by_asset)
    flows = {"external_in": ext_in, "external_out": ext_out, "net_external": ext_in + ext_out}
    return flows, (reb_in / ext_in) if ext_in > 0 else None


def _not_replaced(keys: Sequence[str]) -> Tuple[str, Sequence[str]]:
    if not keys:
        return "", ()
    return f"AND NOT (source_table = 'fs_cash_delta' AND source_row_key IN ({', '.join('?' for _ in keys)}))", keys


class SummaryFlows:
    """One summary request's per-month flows in the served currency (AM.5)."""

    def __init__(self, db, ctx, first: Optional[date] = None, last: Optional[date] = None):
        from src.services.money.reporting import ensure_context
        from src.services.north_star_flows_in_r import FlowAmounts

        self.db, self.ctx = db, ensure_context(db, ctx)
        self.cny = self.ctx.currency == "CNY"
        self.feed = FlowFeed(db)          # dated flows of bank assets (light-web-ledger.md §2.2 item 7)
        self._fs_candidates: Optional[dict] = None
        if not self.cny:
            self.flows_r = FlowAmounts(db, self.ctx)
            if first is not None and last is not None:
                self.ctx.preload_rates("USDCNY", first, last)  # one query for every tag date

    def month(self, mo_start: date, next_month: date) -> Tuple[Optional[dict], Optional[float], Optional[str]]:
        """(flows, invest_ratio, flows_reason) of one month: its tags, plus the dated flows of bank assets."""
        from src.services.north_star_flows import _compose_fs_cash_key

        replaced = [_compose_fs_cash_key(a, f"{mo_start:%Y-%m}") for a in self.feed.replaced_assets(f"{mo_start:%Y-%m}")]
        tagged = ((*month_flows_cny(self.db, mo_start, next_month, replaced), None) if self.cny
                  else self._tagged(mo_start, next_month, replaced))
        logged = self.feed.external_flows(mo_start, next_month)
        if not logged or tagged[2] is not None:
            return tagged
        money_in = money_out = 0.0
        for flow in logged:
            converted = self.ctx.to_r(flow.amount, flow.currency, min(flow.day, self.ctx.today))
            if converted.amount is None:
                return None, None, converted.reason
            money_in, money_out = money_in + max(converted.amount, 0.0), money_out + min(converted.amount, 0.0)
        flows, ratio = tagged[0] or {"external_in": 0.0, "external_out": 0.0}, tagged[1] or 0.0
        ext_in, ext_out = flows["external_in"] + money_in, flows["external_out"] + money_out
        return ({"external_in": round(ext_in, 2), "external_out": round(ext_out, 2),
                 "net_external": round(ext_in + ext_out, 2)},
                ratio * flows["external_in"] / ext_in if ext_in > 0 else None, None)

    def _tagged(self, mo_start: date, next_month: date, replaced: Sequence[str]
                ) -> Tuple[Optional[dict], Optional[float], Optional[str]]:
        """One month's tags in a view other than CNY."""
        skip, keys = _not_replaced(replaced)
        rows = self.db.execute(
            "SELECT source_table, source_row_key, classification, amount_cny, flow_date FROM cash_flow_tags "
            f"WHERE flow_date >= ? AND flow_date < ? {skip}", [str(mo_start), str(next_month), *keys]).fetchall()
        if not rows:
            return None, None, None
        ext_in = ext_out = 0.0
        amounts_by_asset: Dict[str, float] = {}
        for source_table, key, classification, amount_cny, flow_date in rows:
            if classification != "external_contribution" or not amount_cny:
                continue
            value, reason = self._amount(source_table, key, float(amount_cny), flow_date)
            if value is None:
                return None, None, reason
            if amount_cny > 0:
                ext_in += value
                asset_id = _tag_asset(self.db, key) if source_table == "transactions" else None
                if asset_id is not None:
                    amounts_by_asset[asset_id] = amounts_by_asset.get(asset_id, 0.0) + value
            else:
                ext_out += value
        reb_in = _rebalanceable_in(self.db, amounts_by_asset)
        flows = {"external_in": round(ext_in, 2), "external_out": round(ext_out, 2),
                 "net_external": round(ext_in + ext_out, 2)}
        return flows, (reb_in / ext_in) if ext_in > 0 else None, None

    def _amount(self, source_table: str, key, amount_cny: float, flow_date) -> Tuple[Optional[float], Optional[str]]:
        """One tag in R: (amount, None) or (None, reason)."""
        from src.services.north_star_flows import _parse_fs_cash_key, _resolve_transactions_row

        if source_table == "transactions":
            resolved = _resolve_transactions_row(self.db, key)
            if (resolved is not None and str(resolved.get("currency") or "").upper() == self.ctx.currency
                    and resolved.get("amount_net") is not None):
                return math.copysign(abs(float(resolved["amount_net"])), amount_cny), None  # native
        elif source_table == "fs_cash_delta":
            parsed = _parse_fs_cash_key(key)
            if parsed is not None and parsed["asset_id"] in self.flows_r._exposure_assets():
                value = self.flows_r.fs_cash(self._fs_info(key, parsed, amount_cny, flow_date))
                return value, (self.flows_r.last_reason if value is None else None)
        converted = self.ctx.to_r(amount_cny, "CNY", flow_date)  # the stored CNY at its date
        return converted.amount, converted.reason

    def _fs_info(self, key: str, parsed: dict, amount_cny: float, flow_date) -> dict:
        """The FS-cash candidate of the tag (its baseline month); the previous month if it is gone."""
        if self._fs_candidates is None:
            from src.services.north_star_flows import fs_cash_flow_candidates

            self._fs_candidates = fs_cash_flow_candidates(self.db)
        info = self._fs_candidates.get(("fs_cash_delta", key))
        if info is not None:
            return info
        year, month = (int(x) for x in parsed["month"].split("-"))
        prev = f"{year - 1}-12" if month == 1 else f"{year}-{month - 1:02d}"
        return {"amount_cny": amount_cny, "flow_date": flow_date, "asset_id": parsed["asset_id"],
                "prev_month": prev}
