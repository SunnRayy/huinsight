"""Month-end data: what each month needs before Returns add it (read-only).

Spec: ``docs/api-specs/returns-owner-actions.md`` → "Month-end data" (P10, 2026-12-04).
It explains the gate ``extend_flow_coverage`` applies (``flow_coverage._month_blockers``) from the
same helpers, and reports the inputs that are already in, so the Data Sources checklist can tick
them. It never decides anything the gate does not.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from src.financial_analysis.flow_rules import (
    SOURCE_NAMES, UPLOAD_KEYS, source_completeness,
)
from src.sources.ttfund_cli import ttfund_evidence, ttfund_known_through
from src.financial_analysis.twr import _month_end, _to_date
from src.services.light_ledger.authority import web_cutovers
from src.services.light_ledger.evidence import web_evidence

#: A waiting month becomes "needs you" this many days after its end (owner question 8).
OVERDUE_AFTER_DAYS = 15
#: Months shown: this many calendar months ending with the current one.
MONTHS_SHOWN = 6

_NO_ACTIVITY_PREFIX = 'no-activity:'


def _iso(value) -> Optional[str]:
    return _to_date(value).isoformat() if value else None


#: The CN Funds workbook, named apart from the TTFund trades row (both are "TTFund" in SOURCE_NAMES).
_DISPLAY_NAMES = {'CN_Fund_Excel': 'CN Funds'}


def _source_latest(db, source: str):
    """The date shown as "data ends". A shadowed zero-quantity tombstone is written at sync time,
    not read from a file, so it is left out (same rule as the Data Sources "Data through" column).
    Whether the input is done still comes from ``source_completeness``, unchanged."""
    return db.execute("""
        SELECT MAX(day) FROM (
            SELECT MAX(transaction_date) AS day FROM transactions WHERE source_system = ?
            UNION ALL SELECT MAX(snapshot_date) FROM holdings WHERE source_system = ?
                AND NOT (is_shadow AND COALESCE(quantity, 0) = 0)
        )""", [source, source]).fetchone()[0]


def _ttfund_latest(db):
    from src.sources.ttfund_cli import coverage_frontier
    cn_latest = db.execute('SELECT MAX(event_date) FROM cn_platform_events').fetchone()[0]
    covered_to, _ = coverage_frontier(db)
    days = [_to_date(d) for d in (cn_latest, covered_to) if d is not None]
    return max(days) if days else None


def _ttfund_input(db, end: date, known: bool) -> Dict[str, Any]:
    """TTFund trades through ``end``: known from the CN Funds workbook's holdings paste (units
    check), the web list, an export or a declaration (returns-owner-actions.md "TTFund from the CN
    Funds workbook"). The next step is always the workbook: a newer paste, or a fixed trade; the
    export and the declaration are the fallbacks."""
    from src.financial_analysis.cn_workbook_evidence import units_check
    return dict(code='ttfund', done=known, latest_date=_iso(_ttfund_latest(db)), needed_through=end.isoformat(),
                evidence=ttfund_evidence(db, end) if known else None, units_check=units_check(db),
                action='upload_reader:cn_fund')


def _inputs(db, end: date, reviews: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    from src.financial_analysis.flow_coverage import carried_sources, fs_month_present

    needed = end.isoformat()
    fs_latest = db.execute('SELECT MAX(snapshot_date) FROM balance_sheet_monthly').fetchone()[0]
    inputs: List[Dict[str, Any]] = [
        dict(code='fs_row', done=fs_month_present(db, end), latest_date=_iso(fs_latest),
             needed_through=needed, action='upload_reader:financial_summary'),
    ]
    cn_known = ttfund_known_through(db, end)
    web = web_cutovers(db)
    inputs.append(_ttfund_input(db, end, cn_known))
    for source in carried_sources(db, end):
        if source not in SOURCE_NAMES or (source == 'CN_Fund_Excel' and cn_known):
            continue
        blocker, review = source_completeness(db, source, end)
        row = dict(code='source', source=_DISPLAY_NAMES.get(source, SOURCE_NAMES[source]), source_system=source,
                   done=blocker is None, latest_date=_iso(_source_latest(db, source)),
                   needed_through=needed, action=f'upload_reader:{UPLOAD_KEYS[source]}')
        if blocker and blocker.get('action_hint') == 'confirm_no_activity_or_upload' and review:
            row.update(action='confirm_no_activity', event_key=review['event_key'],
                       upload=UPLOAD_KEYS[source])
        if source in web:       # nothing to upload: record the trade, or confirm there was none
            row.update(web_managed=True, upload=None, latest_date=_iso(web_evidence(db, source, end).latest))
            if row['action'].startswith('upload_reader:'):
                row['action'] = 'log_web_entry'
        inputs.append(row)

    # Open confirmations through the month end, grouped as the gate groups them. The
    # "no activity" items are the source rows above, so they are not counted twice.
    pending = [r for r in reviews if _to_date(r['event_date']) <= end
               and not str(r.get('event_key', '')).startswith(_NO_ACTIVITY_PREFIX)]
    ibkr = [r for r in pending if r['reason'] == 'IBKR deposits unknown']
    fx = [r for r in pending if r['reason'] == 'Dated FX unavailable']
    fs_checks = [r for r in pending if r['reason'].startswith('fs_')]
    others = [r for r in pending if r not in ibkr and r not in fx and r not in fs_checks]
    if others:
        inputs.append(dict(code='reviews', done=False, count=len(others), action='confirm_reviews'))
    if fs_checks:
        inputs.append(dict(code='fs_value_check', done=False, count=len(fs_checks), action='confirm_reviews'))
    if ibkr:
        inputs.append(dict(code='ibkr_cash_transactions', done=False, count=len(ibkr), action='confirm_reviews'))
    if fx:
        inputs.append(dict(code='fx', done=False, count=len(fx), action='confirm_reviews'))
    return inputs


def month_end_view(db, *, frozen: Optional[date], included: Optional[date],
                   reviews: Optional[List[Dict[str, Any]]], today: Optional[date] = None) -> Optional[dict]:
    """The ``month_end`` block of ``coverage_status``.

    ``frozen`` / ``included`` are the reviewed (frozen) end and the coverage end. ``reviews`` are the
    open confirmations ``coverage_status`` already derived (None while the next month is unfinished).
    """
    if included is None:
        return None
    today = today or date.today()
    waiting_end = _month_end(included + timedelta(days=1))
    first = today.replace(day=1)
    for _ in range(MONTHS_SHOWN - 1):
        first = (first - timedelta(days=1)).replace(day=1)

    months: List[Dict[str, Any]] = []
    month = first
    while month <= today:
        end = _month_end(month)
        if frozen and end <= frozen:
            state = 'reviewed'
        elif end <= included:
            state = 'included'
        elif end >= today:
            state = 'in_progress'
        elif end == waiting_end:
            state = 'waiting'
        else:
            state = 'queued'
        entry: Dict[str, Any] = dict(month=month.strftime('%Y-%m'), end=end.isoformat(), state=state)
        if state == 'waiting':
            inputs = _inputs(db, end, reviews or [])
            overdue_after = end + timedelta(days=OVERDUE_AFTER_DAYS)
            entry.update(overdue=today > overdue_after, overdue_after=overdue_after.isoformat(),
                         done=sum(1 for i in inputs if i['done']), total=len(inputs), inputs=inputs)
        months.append(entry)
        month = end + timedelta(days=1)
    return dict(reviewed_through=_iso(frozen), included_through=included.isoformat(), months=months)
