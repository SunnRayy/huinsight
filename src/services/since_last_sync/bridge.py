"""The net-worth bridge between two syncs (docs/api-specs/since-last-sync.md A3.2).

Every number per asset comes from the fx-effect asset engine between the two snapshot points (the
same rows ``/fx-effect?group_by=asset`` gives for that pair); nothing here prices an asset. ADR-030's
identity is ``V1·r1 − V0·r0 = currency + price + ΣF·r_i``. Where the engine gives the parts, each is
taken as computed, so the rounding left between them and the change shows in ``not_attributed``:

- exact group: market = price effect, currency = currency effect, trades = Σ F_i·r_i of the asset's
  own trades in the window;
- exact group, cash-like (a ``CASH_*`` id, an attribution cash class, a money-market fund, or the
  group's remainder row, which holds the account's cash): the price effect is a balance move (D4);
  the remainder's trades are the group's flows less its assets' trades;
- not included (QDII): currency 0 in both views, market = price + currency effect, trades as above;
- estimate group: balances = change − currency (balances cannot split a price from a flow);
- constant-value group (insurance): constant_value = change − currency, the values from the
  snapshots (A3.1), the currency effect from ``constant_calc`` on the end snapshot's value.

An asset unknown at either end is listed and left out of both ends (never 0).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional

from src.services.fx_effect.assets import _names, asset_calc, estimate_asset_rows, exact_asset_rows
from src.services.fx_effect.constant_value import constant_calc, is_constant, latest_values
from src.services.fx_effect.groups import dated_rate_in_r, flow_bounds, in_bounds, rate_in_r, snapshot_point
from src.services.fx_effect.methods import r2
from src.services.fx_effect.not_included import asset_data, group_calc_in_r
from src.services.since_last_sync.record import scope_flags

CAUSES = ("market", "currency", "trades", "balances", "constant_value")
NOT_INCLUDED = "not_included"
GAP_ABS = 1.0          # bridge_gap: |not_attributed| above max(1, 0.1 % of |before|), in R
GAP_PCT = 0.001


def _cash_classes() -> frozenset:
    """Registry classes whose non-trade change is a balance move (D4): the attribution cash classes
    and the money-market funds (units accrue at a NAV of 1)."""
    from src.financial_analysis.attribution import (
        ATTRIBUTION_CASH_CLASS_SQL, ATTRIBUTION_CASH_EQUIV_SUBCLASS_SQL,
    )
    from src.market_data.close_history import MONEY_FUND_CLASSES
    names = f"{ATTRIBUTION_CASH_CLASS_SQL}, {ATTRIBUTION_CASH_EQUIV_SUBCLASS_SQL}"
    return frozenset(part.strip().strip("'") for part in names.split(",") if part.strip()) \
        | frozenset(MONEY_FUND_CLASSES)


@dataclass
class Line:
    asset_id: str
    name: str
    group: str
    method: str                       # exact | estimate | constant | not_included
    v0: Optional[float]               # value in R at the start sync; None = unknown
    v1: Optional[float]
    parts: Dict[str, Optional[float]] = field(default_factory=dict)
    is_remainder: bool = False
    name_cn: Optional[str] = None     # the remainder row's Chinese label

    @property
    def known(self) -> bool:
        return self.v0 is not None and self.v1 is not None and all(
            v is not None for v in self.parts.values())


def _value(native: Optional[float], rate) -> Optional[float]:
    if native is None:
        return None
    if native == 0:
        return 0.0
    return None if rate is None else native * rate.rate


def _trade_value(inputs, data, currency: str, aid: str, p0, p1) -> Optional[float]:
    """Σ F_i·r_i of an asset's trades in the window, each at its date's rate into R; None unknown."""
    total = 0.0
    for day, amount in data.trades(aid, *flow_bounds(p0, p1, inputs.today)):
        if amount is None:
            return None
        if not amount:
            continue
        rate = dated_rate_in_r(inputs, currency, day)
        if rate is None:
            return None
        total += amount * rate.rate
    return total


def _flow_value(flows) -> Optional[float]:
    """Σ F·r of a group's flows as ``exact_group`` used them (``calc.flows``)."""
    total = 0.0
    for flow, rate in flows or []:
        if not flow.amount:
            continue
        if rate is None:
            return None
        total += flow.amount * rate.rate
    return total


def _exact_line(row, group, r0, r1, cash: bool, trades: Optional[float]) -> Line:
    calc = row.calc
    line = Line(row.key, row.label, group.key, "exact", None, None, is_remainder=row.is_remainder,
                name_cn=row.label_cn if row.is_remainder else None)
    if not calc.known or calc.price_effect is None:
        return line
    line.v0, line.v1 = _value(calc.native_start, r0), _value(calc.native_end, r1)
    if line.v0 is None or line.v1 is None:
        return line
    line.parts = {"currency": calc.currency_effect, "trades": trades,
                  ("balances" if cash else "market"): calc.price_effect}
    return line


def _snapshot_native(snap: dict, aid: str) -> Optional[float]:
    entry = (snap.get("assets") or {}).get(aid)
    if not entry:
        return 0.0
    value = entry.get("native")
    return None if value is None else float(value)


def _constant_lines(inputs, group, p0, p1, start: dict, end: dict) -> List[Line]:
    ids = sorted({aid for snap in (start, end) for aid, entry in (snap.get("assets") or {}).items()
                  if (entry or {}).get("group") == group.key})
    names = _names(inputs, ids) if ids else {}
    r0, r1 = rate_in_r(inputs, group.currency, p0), rate_in_r(inputs, group.currency, p1)
    lines = []
    for aid in ids:
        native_end = _snapshot_native(end, aid)
        line = Line(aid, names.get(aid, aid), group.key, "constant",
                    _value(_snapshot_native(start, aid), r0), _value(native_end, r1))
        calc = constant_calc(inputs, group, native_end, p0, p1)  # the end snapshot's value, held
        currency = calc.currency_effect if calc.known else None
        if line.v0 is not None and line.v1 is not None and currency is not None:
            line.parts = {"currency": currency, "constant_value": line.v1 - line.v0 - currency}
        else:
            line.parts = {"currency": None}
        lines.append(line)
    return lines


def _not_included_lines(inputs, data, cfg, p0, p1, start: dict, end: dict) -> List[Line]:
    ids = sorted({aid for snap in (start, end) for aid, entry in (snap.get("assets") or {}).items()
                  if (entry or {}).get("group") == NOT_INCLUDED})
    if not ids:
        return []
    names = _names(inputs, ids)
    owner = next((g for g in cfg.all_groups() if getattr(g, "subtract_not_included", False)), None) \
        or next((g for g in cfg.all_groups() if g.currency == "CNY" and g.method == "exact"
                 and not is_constant(g)), None)
    if owner is None:
        return [Line(aid, names[aid], NOT_INCLUDED, NOT_INCLUDED, None, None) for aid in ids]
    r0, r1 = rate_in_r(inputs, owner.currency, p0), rate_in_r(inputs, owner.currency, p1)
    lines = []
    for aid in ids:
        calc, _trades = asset_calc(data, owner, aid, p0, p1, ids)
        line = Line(aid, names[aid], NOT_INCLUDED, NOT_INCLUDED, None, None)
        if calc.known and calc.price_effect is not None:
            line.v0, line.v1 = _value(calc.native_start, r0), _value(calc.native_end, r1)
            if line.v0 is not None and line.v1 is not None:
                line.parts = {"currency": 0.0,
                              "trades": _trade_value(inputs, data, owner.currency, aid, p0, p1),
                              "market": calc.price_effect + calc.currency_effect}
        lines.append(line)
    return lines


def collect_lines(inputs, cfg, start_snap: dict, end_snap: dict):
    """Every asset line of the pair, and ``{group: live asset ids}`` of the constant groups a
    snapshot lacks (A4)."""
    p0, p1 = snapshot_point(start_snap), snapshot_point(end_snap)
    data = asset_data(inputs)
    cash_classes = _cash_classes()
    lines: List[Line] = []
    not_recorded: Dict[str, List[str]] = {}
    qdii = {aid for snap in (start_snap, end_snap) for aid, entry in (snap.get("assets") or {}).items()
            if (entry or {}).get("group") == NOT_INCLUDED}
    for group in cfg.all_groups():
        if is_constant(group):
            if all(group.key in (snap.get("groups") or {}) for snap in (start_snap, end_snap)):
                lines += _constant_lines(inputs, group, p0, p1, start_snap, end_snap)
            else:
                not_recorded[group.key] = sorted(latest_values(inputs, group))
            continue
        r0, r1 = rate_in_r(inputs, group.currency, p0), rate_in_r(inputs, group.currency, p1)
        if group.method == "exact":
            gcalc = group_calc_in_r(inputs, group, p0, p1)
            # a fund the snapshots hold as not included is its own line, never also a group asset
            rows = [r for r in exact_asset_rows(data, group, gcalc, p0, p1) if r.key not in qdii]
            classes = inputs.classes([r.key for r in rows if not r.is_remainder])
            asset_trades = {r.key: _trade_value(inputs, data, group.currency, r.key, p0, p1)
                            for r in rows if not r.is_remainder}
            known_trades = [v for v in asset_trades.values() if v is not None]
            group_flows = _flow_value(getattr(gcalc, "flows", None))
            rest = (None if group_flows is None or len(known_trades) < len(asset_trades)
                    else group_flows - sum(known_trades))
            for row in rows:
                cash = row.is_remainder or row.key.startswith("CASH_") or \
                    (classes.get(row.key, (None, None))[0] in cash_classes)
                trades = rest if row.is_remainder else asset_trades[row.key]
                lines.append(_exact_line(row, group, r0, r1, cash, trades))
        else:
            for row in estimate_asset_rows(inputs, group, p0, p1):
                calc = row.calc
                line = Line(row.key, row.label, group.key, "estimate", None, None)
                if calc.known:
                    line.v0, line.v1 = _value(calc.native_start, r0), _value(calc.native_end, r1)
                    if line.v0 is not None and line.v1 is not None:
                        line.parts = {"currency": calc.currency_effect,
                                      "balances": line.v1 - line.v0 - calc.currency_effect}
                lines.append(line)
    lines += _not_included_lines(inputs, data, cfg, p0, p1, start_snap, end_snap)
    return lines, not_recorded


def _flag(snap: dict, aid: str) -> Optional[dict]:
    entry = (snap.get("assets") or {}).get(aid) or {}
    if "rebalanceable" not in entry:
        return None
    return {"rebalanceable": bool(entry["rebalanceable"]), "top_class": entry.get("top_class")}


def _scope(db, lines: List[Line], start_snap: dict, end_snap: dict):
    """``{asset_id: (in_scope, top_class)}``: the end sync's flag (start for a removed asset); a
    snapshot without flags → the live rule (A3.2 Scope). A remainder row follows its cash asset's
    flag, else is in scope when any asset of its group is."""
    ids = [ln.asset_id for ln in lines]
    live_needed = [aid for aid in ids if _flag(end_snap, aid) is None and _flag(start_snap, aid) is None]
    live = scope_flags(db, live_needed) if live_needed else {}
    out: Dict[str, tuple] = {}
    for ln in lines:
        removed = ln.v1 == 0 and ln.v0 not in (None, 0)
        first, second = (start_snap, end_snap) if removed else (end_snap, start_snap)
        flag = _flag(first, ln.asset_id) or _flag(second, ln.asset_id) or live.get(ln.asset_id)
        out[ln.asset_id] = (flag["rebalanceable"], flag.get("top_class")) if flag else (True, None)
    for ln in lines:
        if ln.is_remainder and _flag(end_snap, ln.asset_id) is None and _flag(start_snap, ln.asset_id) is None:
            members = [o for o in lines if o.group == ln.group and not o.is_remainder]
            out[ln.asset_id] = (any(out[m.asset_id][0] for m in members) if members else True, None)
    return out


def _classes_recorded(snap: dict) -> bool:
    assets = snap.get("assets") or {}
    return bool(assets) and all("top_class" in (e or {}) for e in assets.values())


def _recorded(row, scope_key: str, r: str) -> Optional[float]:
    value = ((row.metrics.get(scope_key) or {}).get("net_worth"))
    if value is None:
        return None
    if r == "CNY":
        return float(value)
    rate = ((row.snapshot.get("rates") or {}).get("USDCNY") or {}).get("rate")
    return float(value) / float(rate) if rate else None


def external_money_in(inputs, p0, p1) -> Optional[float]:
    """Σ ``investment_external_flows`` dated in the window at each date's rate into R (context)."""
    lower, upper = flow_bounds(p0, p1, inputs.today)
    try:
        rows = inputs.db.execute(
            "SELECT event_date, CAST(original_amount AS DOUBLE), UPPER(original_currency) "
            "FROM investment_external_flows WHERE event_date > ? AND event_date <= ?",
            [lower, upper]).fetchall()
    except Exception:
        return None
    total = 0.0
    for day, amount, currency in rows:
        if not amount:
            continue
        day = day if isinstance(day, date) else date.fromisoformat(str(day)[:10])
        if not in_bounds(day, lower, upper):
            continue
        try:
            rate = dated_rate_in_r(inputs, currency or "CNY", day)
        except KeyError:  # a currency the rate layer has no pair for: unknown, not a failed request
            return None
        if rate is None:
            return None
        total += amount * rate.rate
    return r2(total)


def net_worth_change(db, inputs, cfg, start, end, *, all_assets: bool) -> dict:
    """``NetWorthChange`` (A2) and the problems it raises."""
    lines, not_recorded = collect_lines(inputs, cfg, start.snapshot, end.snapshot)
    scope = _scope(db, lines, start.snapshot, end.snapshot)
    kept = [ln for ln in lines if all_assets or scope[ln.asset_id][0]]
    unknown = sorted(ln.asset_id for ln in kept if not ln.known)
    known = [ln for ln in kept if ln.known]

    sums = {key: 0.0 for key in CAUSES}
    counts = {key: 0 for key in CAUSES}
    assets = []
    for ln in known:
        change = ln.v1 - ln.v0
        for key, value in ln.parts.items():
            sums[key] += value
            if r2(value):
                counts[key] += 1
        status = ("traded" if ln.v0 == 0 and ln.v1 == 0 else "new" if ln.v0 == 0 else
                  "removed" if ln.v1 == 0 else "continuing")
        if not any(r2(v) for v in (ln.v0, ln.v1, change, *ln.parts.values())):
            continue  # held neither at the ends nor moved (an empty remainder row too)
        assets.append({
            "asset_id": ln.asset_id, "name": ln.name, "name_cn": ln.name_cn,
            "top_class": scope[ln.asset_id][1],
            "status": "continuing" if ln.is_remainder else status, "method": ln.method,
            "value_before": r2(ln.v0), "value_after": r2(ln.v1), "change": r2(change),
            "market": r2(ln.parts["market"]) if "market" in ln.parts else None,
            "currency": r2(ln.parts.get("currency", 0.0)),
            "trades": r2(ln.parts["trades"]) if "trades" in ln.parts else None,
            "balances": r2(ln.parts["balances"]) if "balances" in ln.parts else None,
            "constant_value": r2(ln.parts["constant_value"]) if "constant_value" in ln.parts else None,
        })
    assets.sort(key=lambda a: (-abs(a["change"] or 0.0), a["asset_id"]))

    before = r2(sum(ln.v0 for ln in known))
    after = r2(sum(ln.v1 for ln in known))
    change = r2(after - before)
    # an unrecorded insurance group is named only where it would count (all assets, or in scope)
    unrecorded_in_scope = bool(not_recorded) and (all_assets or any(
        flag["rebalanceable"] for flag in scope_flags(
            db, [aid for ids in not_recorded.values() for aid in ids]).values()))
    causes = [{"key": key, "amount": r2(sums[key]), "asset_count": counts[key],
               "reason": "not_recorded" if key == "constant_value" and unrecorded_in_scope else None}
              for key in CAUSES]
    not_attributed = r2(change - sum(c["amount"] for c in causes))
    problems = []
    if abs(not_attributed) > max(GAP_ABS, GAP_PCT * abs(before)):
        problems.append("bridge_gap")

    scope_key = "all_assets" if all_assets else "rebalanceable"
    recorded_before, recorded_after = (_recorded(start, scope_key, inputs.r),
                                       _recorded(end, scope_key, inputs.r))
    reclassified, reclassified_reason = None, "classes_not_recorded"
    if _classes_recorded(start.snapshot) and _classes_recorded(end.snapshot):
        reclassified, reclassified_reason = [], None
        s_assets, e_assets = start.snapshot["assets"], end.snapshot["assets"]
        values = {ln.asset_id: ln.v1 for ln in known}
        for aid in sorted(set(s_assets) & set(e_assets)):
            a, b = s_assets[aid], e_assets[aid]
            if a.get("top_class") != b.get("top_class") and (all_assets or b.get("rebalanceable")
                                                              or a.get("rebalanceable")):
                reclassified.append({
                    "asset_id": aid, "name": next((ln.name for ln in lines if ln.asset_id == aid), aid),
                    "from_class": a.get("top_class"), "to_class": b.get("top_class"),
                    "value": r2(values.get(aid)) if values.get(aid) is not None else None,
                    "moves_scope": bool(a.get("rebalanceable")) != bool(b.get("rebalanceable"))})
    qdii = [ln for ln in known if ln.method == NOT_INCLUDED and (ln.v0 or ln.v1)]
    return {
        "before": before, "after": after, "change": change,
        "change_pct": round(change / before * 100.0, 2) if before else None,
        "causes": causes, "not_attributed": not_attributed,
        "recorded_before": r2(recorded_before), "recorded_after": r2(recorded_after),
        "valuation_basis_before": r2(recorded_before - before) if recorded_before is not None else None,
        "valuation_basis_after": r2(recorded_after - after) if recorded_after is not None else None,
        "external_money_in": external_money_in(inputs, snapshot_point(start.snapshot),
                                               snapshot_point(end.snapshot)),
        "assets": assets,
        "new_assets": sorted(a["asset_id"] for a in assets if a["status"] == "new"),
        "removed_assets": sorted(a["asset_id"] for a in assets if a["status"] == "removed"),
        "unknown_assets": unknown,
        "reclassified": reclassified, "reclassified_reason": reclassified_reason,
        "not_included_note": ({"count": len(qdii), "value_after": r2(sum(ln.v1 for ln in qdii))}
                              if qdii else None),
    }, problems
