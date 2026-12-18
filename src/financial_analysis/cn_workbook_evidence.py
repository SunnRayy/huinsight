"""TTFund activity known from the CN Funds workbook (read-only).

Running a script and uploading its JSON every month is a chore. The owner already pastes TTFund holdings into
the CN Funds workbook after each month-end and records the trades in 基金交易记录. Two rules make
that routine enough for Returns; the export and the declaration become fallbacks.

1. Units check (completeness): every fund's units in the newest full holdings paste equal its
   units at its own previous snapshot plus what the recorded trades add or remove in between.
   Money funds (货币型) may grow a little more: daily income is booked as units without a trade.
2. Workbook trades after the TTFund list (classification): a buy, sell or cash dividend dated after
   the platform frontier carries no 关联账户, so it is classified from a recorded bank card or asked
   once (money in / money out / inside the account).

Spec: docs/api-specs/returns-owner-actions.md → "TTFund from the CN Funds workbook".
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from src.financial_analysis.twr import _to_date

SOURCE = 'CN_Fund_Excel'
MONEY_FUND_TYPE = '货币型'
SESSION_DAYS = 3          # QDII rows carry a NAV date a day or two before the paste
MIN_SESSION_FUNDS = 3     # fewer funds = a partial paste, not a full holdings list
UNIT_TOLERANCE = 0.05     # rounding in pasted units
MONEY_DRIFT = 0.01        # money funds: up to 1% more units than the trades explain (income)
UNIT_SIGN = {'buy': 1, 'transfer_in': 1, 'dividend_reinvest': 1, 'adjustment_buy': 1,
             'sell': -1, 'transfer_out': -1}
LEDGER_REVIEW_REASON = 'CN workbook trade needs bank card confirmation'
_ASKED_TYPES = ('buy', 'sell', 'dividend_cash')
# A shadowed zero-quantity row is a tombstone written at sync time, not a pasted holding.
_PASTED = "source_system = ? AND NOT (is_shadow AND COALESCE(quantity, 0) = 0)"


def _sessions(db) -> List[Dict[str, Any]]:
    """Holdings pastes, newest first: {'end', 'start', 'units': {asset: units}, 'days': {asset: day}}."""
    days = [_to_date(d) for (d,) in db.execute(
        f"SELECT DISTINCT snapshot_date FROM holdings WHERE {_PASTED} ORDER BY 1 DESC", [SOURCE]).fetchall()]
    sessions: List[Dict[str, Any]] = []
    for day in days:
        if sessions and sessions[-1]['end'] - day <= timedelta(days=SESSION_DAYS):
            sessions[-1]['start'] = day
        else:
            sessions.append({'end': day, 'start': day})
    for session in sessions:
        rows = db.execute(f"""
            SELECT asset_id, snapshot_date, SUM(COALESCE(quantity, 0)) FROM holdings
            WHERE {_PASTED} AND snapshot_date BETWEEN ? AND ?
            GROUP BY asset_id, snapshot_date ORDER BY snapshot_date""",
            [SOURCE, session['start'], session['end']]).fetchall()
        session['units'] = {asset: float(units) for asset, _, units in rows}   # latest day wins
        session['days'] = {asset: _to_date(day) for asset, day, _ in rows}
    return sessions


def _previous(db, asset: str, before: date):
    row = db.execute(f"""
        SELECT snapshot_date, SUM(COALESCE(quantity, 0)) FROM holdings
        WHERE {_PASTED} AND asset_id = ? AND snapshot_date < ?
        GROUP BY snapshot_date ORDER BY snapshot_date DESC LIMIT 1""", [SOURCE, asset, before]).fetchone()
    return (_to_date(row[0]), float(row[1])) if row else (None, 0.0)


def _recorded_change(db, asset: str, since: Optional[date], through: date) -> float:
    rows = db.execute("""
        SELECT LOWER(transaction_type), SUM(ABS(COALESCE(quantity, 0))) FROM transactions
        WHERE source_system = ? AND asset_id = ? AND transaction_date <= ?
          AND (CAST(? AS DATE) IS NULL OR transaction_date > ?)
        GROUP BY 1""", [SOURCE, asset, through, since, since]).fetchall()
    return sum(UNIT_SIGN.get(kind, 0) * float(units) for kind, units in rows)


def _fund_info(db, asset: str):
    row = db.execute(f"""
        SELECT asset_name, asset_type FROM holdings WHERE {_PASTED} AND asset_id = ?
        ORDER BY snapshot_date DESC LIMIT 1""", [SOURCE, asset]).fetchone()
    return (row[0], row[1]) if row else (None, None)


def units_check(db) -> Optional[Dict[str, Any]]:
    """Compare the newest full paste with each fund's previous snapshot and the trades between.

    Returns None when there are not two full pastes to compare.
    """
    full = [s for s in _sessions(db) if len(s['units']) >= MIN_SESSION_FUNDS]
    if len(full) < 2:
        return None
    latest, base = full[0], full[1]
    mismatches, since_days = [], []
    for asset in sorted(set(latest['units']) | set(base['units'])):
        since, before = _previous(db, asset, latest['start'])
        after = latest['units'].get(asset, 0.0)
        through = latest['days'].get(asset, latest['end'])
        change = _recorded_change(db, asset, since, through)
        gap = after - before - change
        name, kind = _fund_info(db, asset)
        money = kind == MONEY_FUND_TYPE
        ok = abs(gap) <= UNIT_TOLERANCE or (money and 0 <= gap <= MONEY_DRIFT * max(abs(before), abs(after)))
        if since is not None:
            since_days.append(since)
        if not ok:
            mismatches.append(dict(fund_code=asset[-6:], fund_name=name, since=since.isoformat() if since else None,
                                   units_before=round(before, 4), units_after=round(after, 4),
                                   recorded_change=round(change, 4), gap=round(gap, 4), money_fund=money))
    return dict(through=latest['end'].isoformat(), checked_from=min(since_days).isoformat() if since_days else None,
                ok=not mismatches, funds=len(set(latest['units']) | set(base['units'])), mismatches=mismatches)


def holdings_coverage(db) -> Optional[Dict[str, Any]]:
    """The derived coverage record ``coverage_frontier`` joins (``basis = holdings_check``)."""
    check = units_check(db)
    if not check or not check['ok'] or not check['checked_from']:
        return None
    start = date.fromisoformat(check['checked_from']) + timedelta(days=1)
    return dict(covered_from=start, covered_to=date.fromisoformat(check['through']), basis='holdings_check')


def ledger_trade_rows(db, after, priced=frozenset()) -> List[Dict[str, Any]]:
    """Workbook buys, sells and cash dividends after the platform frontier, shaped like web rows.

    ``priced``: ledger ids a TTFund list event already used (a confirmation dated a few days after
    the application); those are that event, not another trade. Skipped entirely before any TTFund
    list exists (no frontier): the old behaviour.
    """
    from src.sources.ttfund_cli import coverage_frontier
    frontier, _ = coverage_frontier(db, include_holdings=False)
    if frontier is None:
        return []
    start = max(_to_date(after), _to_date(frontier))
    cursor = db.execute(f"""
        SELECT * FROM transactions WHERE source_system = ? AND transaction_date > ?
          AND LOWER(transaction_type) IN ({', '.join('?' for _ in _ASKED_TYPES)})
        ORDER BY transaction_date, id""", [SOURCE, start, *_ASKED_TYPES])
    names = [c[0] for c in cursor.description]
    rows = []
    for values in cursor.fetchall():
        entry = dict(zip(names, values))
        if entry['id'] in priced:
            continue
        kind = entry['transaction_type'].lower()
        card = str(entry.get('counterparty') or '').strip()
        if '活期宝' in card:
            continue            # paid from or into 活期宝: inside the account
        gross, net = entry.get('amount_gross'), entry.get('amount_net')
        paid = next((abs(float(v)) for v in (gross, net) if v is not None), None)       # money in: gross
        received = next((abs(float(v)) for v in (net, gross) if v is not None), None)   # money out: net
        business = {'buy': '银行卡支付买入', 'sell': '卖出回银行卡', 'dividend_cash': '现金分红'}[kind]
        key = 'cn-ledger:' + str(entry.get('source_event_key') or entry['id'])
        rows.append(dict(
            source_system=SOURCE, event_key=key, id=entry['id'], transaction_date=entry['transaction_date'],
            event_date=entry['transaction_date'], transaction_type='workbook', business_type=business,
            status='成功', account=card, fund_code=str(entry['asset_id'])[-6:], fund_name=entry.get('asset_name'),
            applied_value=paid, applied_unit='元', confirmed_value=received, confirmed_unit='元',
            ledger_cash=received, ledger_transaction_id=entry['id'],
            review_reason=None if card and card not in {'-', '--'} else LEDGER_REVIEW_REASON))
    return rows
