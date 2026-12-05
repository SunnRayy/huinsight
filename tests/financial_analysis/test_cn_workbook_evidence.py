"""TTFund activity known from the CN Funds workbook (synthetic in-memory data only).

Spec: docs/api-specs/returns-owner-actions.md → "TTFund from the CN Funds workbook".
Fixture: reviewed through 2026-08-31, a TTFund web event on 2026-10-31 (the platform frontier).
"""
from datetime import date

from src.financial_analysis.cn_workbook_evidence import (
    LEDGER_REVIEW_REASON, holdings_coverage, ledger_trade_rows, units_check,
)
from src.financial_analysis.flow_rules import derive_flows
from src.financial_analysis.month_end import _ttfund_input
from src.sources.ttfund_cli import coverage_frontier, ttfund_evidence, ttfund_known_through
from tests.financial_analysis.test_flow_rules import tx

NOV = date(2026, 11, 30)


def paste(db, day, units, types=None):
    """One holdings paste: {fund code: units}; money funds listed in ``types`` as 货币型."""
    for code, quantity in units.items():
        kind = (types or {}).get(code, '指数型')
        db.execute("INSERT INTO holdings(snapshot_date, asset_id, asset_name, asset_type, source_system, quantity) "
                   "VALUES (?, ?, ?, ?, 'CN_Fund_Excel', ?)", [day, f'CN_FUND_{code}', f'Fund {code}', kind, quantity])


def ledger(db, day, code, kind, units, **extra):
    tx(db, transaction_date=day, asset_id=f'CN_FUND_{code}', transaction_type=kind, quantity=units,
       raw_business_type=None, counterparty=None, confirmation_status=None,
       source_event_key=f'{code}-{day}-{kind}', **extra)


MONEY = {'000003': '货币型'}


def two_pastes(db, nov_units):
    paste(db, '2026-10-30', {'000001': 100, '000002': 50, '000003': 1000}, MONEY)
    ledger(db, '2026-11-15', '000001', 'dividend_reinvest', 2)
    paste(db, '2026-11-30', nov_units, MONEY)


def test_matching_units_make_ttfund_known_through_the_paste(reviewed_flow_db):
    db = reviewed_flow_db
    assert not ttfund_known_through(db, NOV)
    two_pastes(db, {'000001': 102, '000002': 50, '000003': 1003})   # money fund: +0.3% income
    check = units_check(db)
    assert check['ok'] and check['through'] == '2026-11-30' and check['funds'] == 3
    assert holdings_coverage(db)['covered_from'] == date(2026, 10, 31)
    assert coverage_frontier(db)[0] == NOV and coverage_frontier(db, include_holdings=False)[0] == date(2026, 10, 31)
    assert ttfund_known_through(db, NOV) and ttfund_evidence(db, NOV) == 'holdings_check'
    assert ttfund_evidence(db, date(2026, 10, 31)) == 'web_list'


def test_a_units_gap_names_the_fund_and_keeps_the_month_open(reviewed_flow_db):
    db = reviewed_flow_db
    two_pastes(db, {'000001': 102, '000002': 49, '000003': 1003})
    check = units_check(db)
    assert not check['ok'] and holdings_coverage(db) is None and not ttfund_known_through(db, NOV)
    [gap] = check['mismatches']
    assert (gap['fund_code'], gap['gap'], gap['since'], gap['money_fund']) == ('000002', -1.0, '2026-10-30', False)


def test_money_funds_may_only_grow_by_income(reviewed_flow_db):
    db = reviewed_flow_db
    two_pastes(db, {'000001': 102, '000002': 50, '000003': 900})     # 10% fewer: a withdrawal?
    assert [m['fund_code'] for m in units_check(db)['mismatches']] == ['000003']


def test_partial_pastes_are_skipped_and_each_fund_uses_its_own_previous_snapshot(reviewed_flow_db):
    db = reviewed_flow_db
    paste(db, '2026-10-30', {'000001': 100, '000002': 50, '000003': 1000}, MONEY)
    ledger(db, '2026-11-10', '000002', 'dividend_reinvest', 5)
    paste(db, '2026-11-10', {'000002': 55})                            # one-fund paste: not a full list
    ledger(db, '2026-11-10', '000002', 'dividend_reinvest', 5)        # recorded twice in the ledger
    paste(db, '2026-11-30', {'000001': 100, '000002': 55, '000003': 1000}, MONEY)
    check = units_check(db)
    assert check['ok'], check['mismatches']                           # 000002 compares with 11-10


def test_a_paste_before_month_end_points_at_the_workbook(reviewed_flow_db):
    db = reviewed_flow_db
    paste(db, '2026-09-30', {'000001': 100, '000002': 50, '000003': 1000}, MONEY)
    paste(db, '2026-10-30', {'000001': 100, '000002': 50, '000003': 1000}, MONEY)
    row = _ttfund_input(db, NOV, ttfund_known_through(db, NOV))
    assert row['done'] is False and row['evidence'] is None and row['action'] == 'upload_reader:cn_fund'
    assert row['units_check']['through'] == '2026-10-30'


def test_workbook_buy_after_the_platform_frontier_is_asked_once(reviewed_flow_db):
    db = reviewed_flow_db
    ledger(db, '2026-10-15', '000001', 'buy', 10, amount_gross=120, amount_net=119)   # covered by the web list
    ledger(db, '2026-11-05', '000001', 'buy', 10, amount_gross=120, amount_net=119)
    ledger(db, '2026-11-06', '000001', 'dividend_reinvest', 1)                         # internal: never asked
    flows, reviews = derive_flows(db, date(2026, 8, 31))
    [review] = [r for r in reviews if r['reason'] == LEDGER_REVIEW_REASON]
    assert review['event_key'] == 'cn-ledger:000001-2026-11-05-buy' and review['amount'] == 120
    assert review['source'] == 'TTFund' and not [f for f in flows if f['event_date'] == date(2026, 11, 5)]

    db.execute("INSERT INTO external_flow_decisions(event_key, decision) VALUES ('cn-ledger:000001-2026-11-05-buy', 'external_in')")
    flows, reviews = derive_flows(db, date(2026, 8, 31))
    [flow] = [f for f in flows if f['event_date'] == date(2026, 11, 5)]
    assert flow['amount_cny'] == 120 and flow['evidence_status'] == 'owner_decision'
    assert not [r for r in reviews if r['reason'] == LEDGER_REVIEW_REASON]


def test_a_recorded_bank_card_classifies_without_asking(reviewed_flow_db):
    db = reviewed_flow_db
    ledger(db, '2026-11-05', '000001', 'buy', 10, amount_gross=120, amount_net=119)
    db.execute("UPDATE transactions SET counterparty = '测试银行 | 0000' WHERE transaction_date = '2026-11-05'")
    ledger(db, '2026-11-08', '000002', 'sell', 5, amount_gross=60, amount_net=59)
    db.execute("UPDATE transactions SET counterparty = '活期宝' WHERE transaction_date = '2026-11-08'")
    flows, reviews = derive_flows(db, date(2026, 8, 31))
    assert [(f['event_date'], f['amount_cny'], f['kind']) for f in flows if f['event_date'] > date(2026, 10, 31)] == [
        (date(2026, 11, 5), 120.0, 'cn_bank_in')]
    assert not [r for r in reviews if r['reason'] == LEDGER_REVIEW_REASON]


def test_no_web_list_at_all_keeps_the_old_behaviour(flow_db):
    ledger(flow_db, '2026-11-05', '000001', 'buy', 10, amount_gross=120, amount_net=119)
    assert ledger_trade_rows(flow_db, date(2026, 8, 31)) == []
