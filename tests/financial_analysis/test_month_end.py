"""Month-end data (P10 Workstream B), synthetic in-memory data only.

Spec: docs/api-specs/returns-owner-actions.md → "Month-end data".
Fixture: reviewed through 2026-08-31, TTFund web events through 2026-10-31.
"""
import asyncio
from datetime import date

from src.financial_analysis.flow_coverage import coverage_status, extend_flow_coverage
from src.financial_analysis.flow_rules import derive_flows, no_activity_reviews
from src.financial_analysis.month_end import month_end_view
from tests.financial_analysis.test_flow_coverage import month

TODAY = date(2026, 12, 4)


def _holding(db, day, source, asset='SYNTHETIC'):
    db.execute("INSERT INTO holdings(snapshot_date, asset_id, source_system, quantity) VALUES (?, ?, ?, 1)",
               [day, asset, source])


def _view(db, included=date(2026, 8, 31)):
    reviews = derive_flows(db, date(2026, 8, 31))[1]
    return month_end_view(db, frozen=date(2026, 8, 31), included=included, reviews=reviews, today=TODAY)


def _waiting(view):
    return next(m for m in view['months'] if m['state'] == 'waiting')


def test_month_states_and_overdue(reviewed_flow_db):
    view = _view(reviewed_flow_db)
    assert [(m['month'], m['state']) for m in view['months']] == [
        ('2026-07', 'reviewed'), ('2026-08', 'reviewed'), ('2026-09', 'waiting'),
        ('2026-10', 'queued'), ('2026-11', 'queued'), ('2026-12', 'in_progress')]
    waiting = _waiting(view)
    assert waiting['overdue'] is True and waiting['overdue_after'] == '2026-10-15'
    assert view['reviewed_through'] == view['included_through'] == '2026-08-31'


def test_inputs_report_done_and_missing(reviewed_flow_db):
    db = reviewed_flow_db
    _holding(db, '2026-08-29', 'Gold_Excel')
    waiting = _waiting(_view(db))
    by_code = {(i['code'], i.get('source_system')): i for i in waiting['inputs']}
    assert by_code[('fs_row', None)]['done'] is False
    assert by_code[('ttfund', None)]['done'] is True          # web events reach 2026-10-31
    gold = by_code[('source', 'Gold_Excel')]
    assert gold['done'] is False and gold['latest_date'] == '2026-08-29'
    assert gold['action'] == 'confirm_no_activity' and gold['event_key'] == 'no-activity:Gold_Excel:2026-09'
    assert gold['upload'] == 'gold'
    # The "no activity" item is the Gold row, not also a separate confirmation.
    assert not any(i['code'] == 'reviews' for i in waiting['inputs'])
    assert (waiting['done'], waiting['total']) == (1, 3)

    month(db, '2026-09-01')
    db.execute("INSERT INTO external_flow_decisions(event_key, decision) VALUES ('no-activity:Gold_Excel:2026-09', 'internal')")
    waiting = _waiting(_view(db))
    assert (waiting['done'], waiting['total']) == (3, 3)
    assert coverage_status(db)['blockers'] == []                # the gate agrees
    assert extend_flow_coverage(db)['coverage_end'] == '2026-09-30'


def test_activity_inside_the_month_asks_for_a_newer_file(reviewed_flow_db):
    _holding(reviewed_flow_db, '2026-09-10', 'Gold_Excel')
    gold = next(i for i in _waiting(_view(reviewed_flow_db))['inputs'] if i.get('source_system') == 'Gold_Excel')
    assert gold['action'] == 'upload_reader:gold' and 'event_key' not in gold


def test_ttfund_to_month_end_clears_the_cn_funds_file(reviewed_flow_db):
    """Owner question 3: TTFund coverage to month-end satisfies the CN_Fund_Excel gate."""
    db = reviewed_flow_db
    month(db, '2026-09-01')
    _holding(db, '2026-08-29', 'CN_Fund_Excel', asset='CN_FUND_000001')
    status = coverage_status(db)
    assert status['blockers'] == []
    assert not any(i.get('source_system') == 'CN_Fund_Excel' for i in _waiting(_view(db))['inputs'])
    assert not any(r['event_key'].startswith('no-activity:CN_Fund_Excel') for r in derive_flows(db, date(2026, 8, 31))[1])
    assert extend_flow_coverage(db)['coverage_end'] == '2026-09-30'

    # Without TTFund evidence for the month, the CN Funds file is asked for again.
    db.execute('DELETE FROM cn_platform_events')
    codes = [b['code'] for b in coverage_status(db)['blockers']]
    assert 'cn_web_list_missing' in codes and 'source_data_behind' in codes


def test_no_activity_offered_for_the_month_after_coverage_end(reviewed_flow_db):
    """B2 regression: frozen 08-31, coverage 10-31, no November Financial Summary row yet."""
    db = reviewed_flow_db
    month(db, '2026-09-01')
    month(db, '2026-10-01')
    db.execute("UPDATE investment_twr_source SET coverage_end = '2026-10-31' WHERE id = 1")
    _holding(db, '2026-10-30', 'Gold_Excel')
    keys = [r['event_key'] for r in no_activity_reviews(db, date(2026, 8, 31))]
    assert 'no-activity:Gold_Excel:2026-11' in keys


def test_cn_funds_file_is_named_apart_and_tombstones_are_not_data(reviewed_flow_db):
    db = reviewed_flow_db
    db.execute('DELETE FROM cn_platform_events')          # TTFund not known: the CN Funds file is asked for
    _holding(db, '2026-08-29', 'CN_Fund_Excel', asset='CN_FUND_000001')
    db.execute("INSERT INTO holdings(snapshot_date, asset_id, source_system, quantity, is_shadow) "
               "VALUES ('2026-09-05', 'CN_FUND_000002', 'CN_Fund_Excel', 0, TRUE)")
    row = next(i for i in _waiting(_view(db))['inputs'] if i.get('source_system') == 'CN_Fund_Excel')
    assert row['source'] == 'CN Funds'
    assert row['latest_date'] == '2026-08-29'


def test_returns_inputs_reports_needs_review(reviewed_flow_db, monkeypatch):
    from src.api.routes.returns_owner import returns_inputs
    monkeypatch.setattr('src.financial_analysis.twr_rereview.pending_corrections', lambda db, cfg: 0)
    body = asyncio.run(returns_inputs(reviewed_flow_db))
    assert body['needs_review'] is False and body['history_changed_since_review'] is False
    assert body['coverage']['month_end']['included_through'] == '2026-08-31'
    reviewed_flow_db.execute('UPDATE investment_twr_source SET history_changed_since_review = TRUE WHERE id = 1')
    body = asyncio.run(returns_inputs(reviewed_flow_db))
    assert body['needs_review'] is True and body['corrections'] == 0
