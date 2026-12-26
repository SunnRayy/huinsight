"""The Returns chart's latest point and its reconciliation to the Dashboard net worth (returns-latest-point.md).

The Returns series ends at the last confirmed month-end (the Financial Summary month rows, ``twr.py``).
This adds one point after it: today's value of the same investment accounts, read from the readers'
latest non-shadow holdings (the Dashboard's per-asset latest rows). It never feeds TWR or XIRR.

The reconciliation splits the Dashboard's net worth (``/dashboard/kpi``, same switch) into the investment
accounts and what sits outside them, so the chart's figure and the Dashboard's figure visibly add up.
Amounts are in the served currency R; an unknown part is null with ``*_reason``, never 0.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, Optional

from src.services.money.holdings_value import RTotal, r_sums_sql, round2, value_in_r, with_reason
from src.services.money.reporting import ensure_context
from src.services.pnl.bridge import LEDGER_SOURCE_GROUPS

#: The readers whose holdings make up the Returns boundary (the bridge's ledger groups cn/us/rsu/gold).
RETURNS_SOURCES = tuple(sorted(LEDGER_SOURCE_GROUPS))


def _rows(db, ctx, excluded):
    """Per (in Returns, excluded by the switch, asset class): CNY sum, the R-row sums, newest snapshot."""
    sources = ", ".join(f"'{s}'" for s in RETURNS_SOURCES)
    params: list = []
    excluded_sql = "FALSE"
    if excluded:
        excluded_sql = f"h.asset_id IN ({', '.join(['?'] * len(excluded))})"
        params = list(excluded)
    sql = f"""
        WITH latest_per_asset AS (
            SELECT asset_id, MAX(snapshot_date) AS latest_date
            FROM holdings WHERE is_shadow = FALSE GROUP BY asset_id
        )
        SELECT h.source_system IN ({sources}) AS in_returns, {excluded_sql} AS excluded,
               COALESCE(r.asset_class, 'Other') AS asset_class,
               MAX(h.snapshot_date) AS newest, SUM(h.market_value) AS total_cny
               {r_sums_sql(ctx)}
        FROM holdings h
        JOIN latest_per_asset lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
        LEFT JOIN asset_registry r ON h.asset_id = r.canonical_id
        WHERE h.is_shadow = FALSE
        GROUP BY ALL
    """
    return db.execute(sql, params).fetchall()


def _invested(db, ctx, as_of: Optional[str], until: date, last_invested: Optional[float]) -> RTotal:
    from src.services.money.holdings_value import RValue
    from src.services.returns_in_r import flow_in_r

    total = RTotal(float(last_invested)) if last_invested is not None else RTotal().add(RValue(None, "no_series"))
    if as_of is None or last_invested is None:
        return total
    for day, amount_cny, original, currency in db.execute(
            "SELECT event_date, amount_cny, original_amount, original_currency FROM investment_external_flows "
            "WHERE event_date > ? AND event_date <= ? ORDER BY event_date, flow_id",
            [date.fromisoformat(as_of), until]).fetchall():
        total.add(flow_in_r(ctx, min(day, ctx.today), amount_cny, original, currency))
    return total


def build_latest_point(db, *, as_of: Optional[str], last_invested: Optional[float] = None,
                       include_non_rebalanceable: bool = False, ctx=None) -> Dict[str, Any]:
    """``{"latest_point": ... | None, "scope_reconciliation": ... | None}`` in R.

    ``latest_point`` is None when there are no investment-account holdings or their newest snapshot
    is not after ``as_of`` (the series' last month-end). The investment-account value ignores the
    switch, like the series; the reconciliation follows it, like the Dashboard.

    ``invested`` continues the series' "Net amount invested" line: ``last_invested`` plus the external
    flows after ``as_of`` up to the point (each in R at its date, as the series converts them), so new
    money after the month-end is not drawn as a gain. Null (with a reason) when a flow is unknown in R
    or there is no ``last_invested``.
    """
    from src.services.rebalanceable_filter import fetch_non_rebalanceable_asset_ids

    tables = {r[0] for r in db.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    if not {"holdings", "asset_registry"} <= tables:   # a database with no holdings has no point to draw
        return {"latest_point": None, "scope_reconciliation": None}
    ctx = ensure_context(db, ctx)
    excluded = set() if include_non_rebalanceable else set(fetch_non_rebalanceable_asset_ids(db))
    rows = _rows(db, ctx, excluded)

    accounts, excluded_in_returns, net_worth = RTotal(), RTotal(), RTotal()
    outside: Dict[str, RTotal] = {}
    newest: Optional[date] = None
    seen_accounts = False
    for in_returns, is_excluded, asset_class, row_newest, total_cny, *sums in rows:
        part = value_in_r(ctx, None if total_cny is None else float(total_cny), sums)  # DuckDB DECIMAL
        if in_returns:
            seen_accounts = True
            accounts.add(part)
            if row_newest and (newest is None or row_newest > newest):
                newest = row_newest
            if is_excluded:
                excluded_in_returns.add(part)
        if is_excluded:
            continue
        net_worth.add(part)
        if not in_returns:
            outside.setdefault(asset_class, RTotal()).add(part)

    if not seen_accounts:
        return {"latest_point": None, "scope_reconciliation": None}

    newest_day = newest if isinstance(newest, date) else None
    after_series = newest_day is not None and (as_of is None or newest_day > date.fromisoformat(as_of))
    point = None
    if after_series:
        point = with_reason({"date": newest_day.isoformat(), "value": round2(accounts.value), "source": "readers"},
                            "value", accounts)
        invested = _invested(db, ctx, as_of, newest_day, last_invested)
        point["invested"] = round2(invested.value)
        with_reason(point, "invested", invested)

    names_cn = (dict(db.execute("SELECT name, name_cn FROM taxonomy_classes WHERE name_cn IS NOT NULL").fetchall())
                if "taxonomy_classes" in tables else {})
    outside_rows = [with_reason({"asset_class": name, "asset_class_cn": names_cn.get(name),
                                 "value": round2(total.value)}, "value", total)
                    for name, total in outside.items()]
    outside_rows.sort(key=lambda r: float("-inf") if r["value"] is None else r["value"], reverse=True)
    reconciliation = {
        "investment_accounts": round2(accounts.value),
        "excluded_from_net_worth": round2(excluded_in_returns.value),
        "outside": outside_rows,
        "net_worth": round2(net_worth.value),
        "include_non_rebalanceable": bool(include_non_rebalanceable),
    }
    for field, total in (("investment_accounts", accounts), ("excluded_from_net_worth", excluded_in_returns),
                         ("net_worth", net_worth)):
        with_reason(reconciliation, field, total)
    return {"latest_point": point, "scope_reconciliation": reconciliation}
