"""U2: the owner's 备注 note, appended to 交易原因 after '；', never changes a CN fund transaction's type."""

import pandas as pd
import pytest

from src.sources.hooks.cn_fund import cn_fund_transactions_from_sheet

HEADER = ['交易日期', '基金代码', '基金名称', '操作类型', '交易金额', '交易份额',
          '交易时基金单位净值', '手续费', '交易原因']


def _types(rows):
    df = cn_fund_transactions_from_sheet(pd.DataFrame(rows, columns=HEADER), {})
    return list(df['transaction_type'])


def _row(op_type, reason):
    return ['2026-02-10', '000001', 'Placeholder Fund', op_type, 1000.0, 500.0, 2.0, 0, reason]


@pytest.mark.parametrize("note", ["分红方式：红利再投资", "改为现金分红", "红利再投资；现金分红"])
def test_note_after_separator_does_not_reclassify_a_buy(note):
    assert _types([_row('申购', f'手动买入；{note}')]) == ['buy']


def test_note_does_not_reclassify_a_sell():
    assert _types([_row('赎回', '手动卖出；分红方式：现金分红')]) == ['sell']


@pytest.mark.parametrize(
    "reason, expected",
    [
        ('红利再投资；source_event_id=placeholder', 'dividend_reinvest'),  # reason part still overrides
        ('现金分红', 'dividend_cash'),
        ('红利再投资', 'dividend_reinvest'),
    ],
)
def test_reason_part_still_overrides(reason, expected):
    assert _types([_row('申购', reason)]) == [expected]


def test_no_memo_uses_the_type_map():
    assert _types([_row('红利再投资', None)]) == ['dividend_reinvest']
