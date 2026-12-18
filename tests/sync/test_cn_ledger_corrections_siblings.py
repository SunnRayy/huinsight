"""B32: CN ledger corrections when different real rows share one frozen source_event_key.

With 原始业务类型 and 确认金额 empty the CN key reduces to (date, fund, units), so same-day cash
dividends to two bank cards, or a money-market buy and sell of the same units, share a key. A
corrected row must be paired with its own corrected version, never with a sibling, and never with
a guess. In-memory DuckDB with schema.sql; synthetic funds only.
"""
import logging
from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from src.sources.hooks.cn_fund import cn_fund_transactions_from_sheet
from src.sync.phases._ingest import _normalize_transactions_df, _replace_transactions
from src.sync.phases.cn_ledger_corrections import IDENTITY_FIELDS, pending, record_superseded

HEADER = ['交易日期', '基金代码', '基金名称', '操作类型', '交易金额', '交易份额', '交易时基金单位净值',
          '手续费', '交易原因', '原始业务类型', '确认状态', '关联银行卡', '确认金额']


@pytest.fixture
def db():
    """In-memory DuckDB with schema.sql (never the canonical DB)."""
    con = duckdb.connect(':memory:')
    con.execute(Path('src/database/schema.sql').read_text())
    yield con
    con.close()


def sync(db, *rows):
    """Import workbook rows (day, code, type, amount, units, nav, reason, card); 原始业务类型/确认金额 empty."""
    data = [[datetime(*day), code, 'Synthetic Fund', kind, amount, units, nav, 0, reason, None, '成功', card, None]
            for day, code, kind, amount, units, nav, reason, card in rows]
    _replace_transactions(db, _normalize_transactions_df(
        cn_fund_transactions_from_sheet(pd.DataFrame(data, columns=HEADER), {}), 'CN_Fund_Excel'))


def ids(db):
    return [r[0] for r in db.execute(
        "SELECT id FROM transactions WHERE source_system = 'CN_Fund_Excel' ORDER BY id").fetchall()]


def listed(db):
    return [(i['transaction_id'], i['replacement_id']) for i in pending(db)]


def head_rule(db, workbook_rows):
    """The pre-B32 rule (MIN(id) of same-key matched rows), computed directly as the reference."""
    db.execute(f"CREATE OR REPLACE TEMP TABLE _ref AS SELECT {', '.join(IDENTITY_FIELDS)} FROM transactions "
               "WHERE id IN (SELECT UNNEST(?))", [workbook_rows])
    def same(a, b):
        return ' AND '.join(f'{a}.{f} IS NOT DISTINCT FROM {b}.{f}' for f in IDENTITY_FIELDS)
    return [tuple(r) for r in db.execute(f"""
        WITH matched AS (SELECT r.id, r.source_event_key FROM transactions r
                         WHERE r.source_event_key IS NOT NULL
                           AND EXISTS (SELECT 1 FROM _ref i WHERE {same('r', 'i')}))
        SELECT t.id, MIN(m.id) FROM transactions t JOIN matched m ON m.source_event_key = t.source_event_key
        WHERE NOT EXISTS (SELECT 1 FROM _ref i WHERE {same('t', 'i')})
        GROUP BY t.id ORDER BY t.id""").fetchall()]


DAY = (2021, 8, 11)
CARD_A = (DAY, '000001', '现金分红', 700.10, 0, None, '现金分红', 'card A')
CARD_A_FIXED = (DAY, '000001', '现金分红', 700.15, 0, None, '现金分红', 'card A')
CARD_B = (DAY, '000001', '现金分红', 250.20, 0, None, '现金分红', 'card B')
CARD_B_FIXED = (DAY, '000001', '现金分红', 292.70, 0, None, '现金分红', 'card B')


@pytest.mark.parametrize('first', ['A', 'B'])
def test_same_day_dividends_to_two_cards_pair_the_edit_with_its_own_corrected_row(db, first):
    order = [CARD_A, CARD_B] if first == 'A' else [CARD_B, CARD_A]
    sync(db, *order)
    old_a = ids(db)[order.index(CARD_A)]
    sync(db, *[CARD_A_FIXED if r is CARD_A else r for r in order])     # the owner fixes 700.10 → 700.15
    new_a = ids(db)[-1]
    assert listed(db) == [(old_a, new_a)]
    [item] = pending(db)
    assert {c['field'] for c in item['changed']} == {'amount_gross', 'amount_net'}


def test_money_market_buy_and_sell_of_the_same_units_pair_the_edit_with_the_new_buy(db):
    buy = ((2026, 1, 6), '777777', '活期宝即充即用', 10000, 10000, 1, '', '')
    sell = ((2026, 1, 6), '777777', '快速取现', 10000, 10000, 1, '', '')
    sync(db, buy, sell)
    old_buy, old_sell = ids(db)
    sync(db, (buy[0], '777777', '活期宝即充即用', 10000, 10000, 1, '', 'card A'), sell)  # bank card added
    new_buy = ids(db)[-1]
    assert listed(db) == [(old_buy, new_buy)]
    assert db.execute('SELECT transaction_type FROM transactions WHERE id = ?', [new_buy]).fetchone()[0] == 'buy'


@pytest.mark.parametrize('correction', [
    (DAY, '000001', '现金分红', 700.15, 0, None, '现金分红', 'card A'),          # amount fixed
    (DAY, '000001', '红利再投资', 700.10, 0, None, '红利再投资', 'card A'),      # type fixed
])
def test_a_single_row_key_behaves_exactly_as_before(db, correction):
    other = ((2021, 8, 12), '000001', '现金分红', 50, 0, None, '现金分红', 'card A')
    sync(db, CARD_A, other)
    sync(db, correction, other)
    _, kept, new = ids(db)
    assert listed(db) == head_rule(db, [kept, new]) and len(listed(db)) == 1


def test_a_twice_corrected_row_lists_both_old_versions_against_the_latest(db):
    sync(db, CARD_B, CARD_A)
    sync(db, CARD_B, CARD_A_FIXED)
    latest = (DAY, '000001', '现金分红', 846.55, 0, None, '现金分红', 'card A')
    sync(db, CARD_B, latest)
    b, a, a_fixed, a_latest = ids(db)
    assert listed(db) == [(a, a_latest), (a_fixed, a_latest)]


def test_twin_conversions_sharing_a_key_are_never_listed(db):
    """Two real conversions, same day, fund, type, units and amount (only the note differs); nothing edited."""
    first = ((2025, 3, 3), '000002', '超级转换-转入', 5000, 4000, 1.25, 'conversion 1', '')
    second = ((2025, 3, 3), '000002', '超级转换-转入', 5000, 4000, 1.25, 'conversion 2', '')
    for _ in range(3):
        sync(db, first, second)
    assert len(ids(db)) == 2
    assert record_superseded(db, [tuple(r) for r in db.execute(
        f"SELECT {', '.join(IDENTITY_FIELDS)} FROM transactions ORDER BY id").fetchall()]) == 0
    assert pending(db) == []


def test_both_siblings_corrected_at_once_is_not_guessed(db, caplog):
    """Not paired with a guess: both are listed for the owner to choose (B32, the owner 12-11)."""
    sync(db, CARD_A, CARD_B)
    old_a, old_b = ids(db)
    sync(db, CARD_A_FIXED, CARD_B_FIXED)
    fixed_a, fixed_b = ids(db)[2:]
    with caplog.at_level(logging.WARNING, logger='src.sync.phases.cn_ledger_corrections'):
        identities = db.execute(f"SELECT {', '.join(IDENTITY_FIELDS)} FROM transactions "
                                "WHERE id > ? ORDER BY id", [old_b]).fetchall()
        assert record_superseded(db, [tuple(r) for r in identities]) == 2
    assert listed(db) == [(old_a, None), (old_b, None)]
    for item in pending(db):
        assert (item['status'], item['reason']) == ('needs_choice', 'several_fits')
        assert [c['transaction_id'] for c in item['candidates']] == [fixed_a, fixed_b]
    assert 'replacement unclear' in caplog.text and str(old_a) in caplog.text and str(old_b) in caplog.text


@pytest.mark.parametrize('first', ['A', 'B'])
def test_a_retyped_row_is_never_paired_with_its_unchanged_sibling(db, caplog, first):
    """A's type is fixed; its sibling B is of A's old kind. B (older or newer id than A) is not A's correction."""
    order = [CARD_A, CARD_B] if first == 'A' else [CARD_B, CARD_A]
    sync(db, *order)
    old_a = ids(db)[order.index(CARD_A)]
    retyped = (DAY, '000001', '红利再投资', 700.10, 0, None, '红利再投资', 'card A')
    with caplog.at_level(logging.WARNING, logger='src.sync.phases.cn_ledger_corrections'):
        sync(db, *[retyped if r is CARD_A else r for r in order])
    [item] = pending(db)
    assert (item['transaction_id'], item['replacement_id'], item['status']) == (old_a, None, 'needs_choice')
    by_id = {c['transaction_id']: c for c in item['candidates']}
    new_a = ids(db)[-1]
    assert set(by_id) == {ids(db)[order.index(CARD_B)], new_a}     # the sibling and the retyped row
    assert by_id[new_a]['transaction_type'] == 'dividend_reinvest'
    assert 'replacement unclear' in caplog.text and str(old_a) in caplog.text


def test_both_legs_corrected_at_once_pair_each_with_its_own_kind(db):
    buy = ((2026, 1, 6), '777777', '活期宝即充即用', 10000, 10000, 1, '', '')
    sell = ((2026, 1, 6), '777777', '快速取现', 10000, 10000, 1, '', '')
    sync(db, buy, sell)
    old_buy, old_sell = ids(db)
    sync(db, buy[:-1] + ('card A',), sell[:-1] + ('card A',))
    new_buy, new_sell = ids(db)[2:]
    assert listed(db) == [(old_buy, new_buy), (old_sell, new_sell)]
