"""U3: the partial-snapshot check clears after a real sell-off, and its warning reaches the reader result."""

from datetime import datetime

from src.sources.cn_fund_values import partial_snapshot_warning

FUNDS = [f'0093{i:02d}' for i in range(10)]
FULL_DAY = datetime(2026, 8, 29)
NEW_DAY = datetime(2026, 11, 20)


def _snap(day, codes, qty=100.0):
    return [(code, day, qty) for code in codes]


def _sold(codes, day=datetime(2026, 10, 15), op='赎回', shares=100.0):
    return [(code, day, op, shares) for code in codes]


def test_sell_off_explained_by_the_ledger_is_not_partial():
    """8 of 10 funds fully redeemed after the last full snapshot: 2 left is the whole holding."""
    rows = _snap(FULL_DAY, FUNDS) + _snap(NEW_DAY, FUNDS[:2])
    assert partial_snapshot_warning(rows, _sold(FUNDS[2:])) is None


def test_smaller_set_becomes_the_baseline_for_later_snapshots():
    """After the sell-off, a later snapshot with the same 2 funds is full, not partial."""
    rows = _snap(FULL_DAY, FUNDS) + _snap(datetime(2026, 10, 20), FUNDS[:2]) + _snap(NEW_DAY, FUNDS[:2])
    assert partial_snapshot_warning(rows, _sold(FUNDS[2:])) is None


def test_conversion_out_counts_as_left():
    rows = _snap(FULL_DAY, FUNDS) + _snap(NEW_DAY, FUNDS[:2])
    assert partial_snapshot_warning(rows, _sold(FUNDS[2:], op='超级转换-转出')) is None


def test_shrink_the_ledger_does_not_explain_still_warns():
    rows = _snap(FULL_DAY, FUNDS) + _snap(NEW_DAY, FUNDS[:2])
    warning = partial_snapshot_warning(rows, _sold(FUNDS[2:4]))  # only 2 of the 8 missing were sold
    assert warning and '6 fund(s) drop out' in warning


def test_partial_redemption_does_not_excuse_a_missing_fund():
    rows = _snap(FULL_DAY, FUNDS) + _snap(NEW_DAY, FUNDS[:2])
    assert partial_snapshot_warning(rows, _sold(FUNDS[2:], shares=60.0)) is not None


def test_units_bought_after_the_snapshot_must_leave_too():
    """100 held, 50 bought, 100 redeemed: 50 are still held, so the fund's absence is a gap."""
    rows = _snap(FULL_DAY, FUNDS) + _snap(NEW_DAY, FUNDS[:2])
    ledger = _sold(FUNDS[2:]) + [(c, datetime(2026, 9, 5), '申购', 50.0) for c in FUNDS[2:]]
    assert partial_snapshot_warning(rows, ledger) is not None


def test_sale_before_the_full_snapshot_does_not_count():
    rows = _snap(FULL_DAY, FUNDS) + _snap(NEW_DAY, FUNDS[:2])
    assert partial_snapshot_warning(rows, _sold(FUNDS[2:], day=datetime(2026, 8, 1))) is not None


def test_sale_after_the_judged_window_does_not_excuse_it():
    """The 09-11 partial paste: a sale weeks later says nothing about the 09-11 window."""
    rows = _snap(FULL_DAY, FUNDS) + _snap(datetime(2026, 9, 11), FUNDS[:1])
    assert partial_snapshot_warning(rows, _sold(FUNDS[1:], day=datetime(2026, 10, 15))) is not None


def test_rows_without_quantity_excuse_nothing():
    rows = [(c, FULL_DAY) for c in FUNDS] + [(c, NEW_DAY) for c in FUNDS[:2]]
    assert partial_snapshot_warning(rows, _sold(FUNDS[2:])) is not None


# --- the workbook callers -------------------------------------------------------------

from tests.sources.test_cn_fund_raw_processor import (  # noqa: E402
    PROCESSED_HOLD_HEADER, RAW_HOLD_HEADER, _write,
)


def _hold_rows(day, codes):
    return [(c, '示例', '债券型', day, 1.0, 100.0, 100.0) for c in codes]


def _ledger(codes):
    return [(datetime(2026, 10, 15), c, '示例', '赎回', 100.0, 100.0, 1.0, 0, '手动卖出', None, '成功', None, 100.0)
            for c in codes]


def test_validator_passes_after_a_real_sell_off(tmp_path):
    from src.validation.source_format_validator import validate_cn_fund_format
    path = _write(tmp_path, {
        '基金持仓汇总': [PROCESSED_HOLD_HEADER] + _hold_rows(FULL_DAY, FUNDS) + _hold_rows(NEW_DAY, FUNDS[:2]),
    })
    assert validate_cn_fund_format(path).is_valid is False  # no ledger rows: still partial

    from tests.sources.test_cn_fund_raw_processor import PROCESSED_TX_HEADER_FULL
    path = _write(tmp_path, {
        '基金持仓汇总': [PROCESSED_HOLD_HEADER] + _hold_rows(FULL_DAY, FUNDS) + _hold_rows(NEW_DAY, FUNDS[:2]),
        '基金交易记录': [PROCESSED_TX_HEADER_FULL] + _ledger(FUNDS[2:]),
    })
    assert validate_cn_fund_format(path).is_valid is True


def test_process_all_and_hook_carry_the_partial_warning(tmp_path, monkeypatch):
    from src.sources.cn_fund_raw_processor import process_all
    from src.sources.hooks.cn_fund import cn_fund_raw_process
    monkeypatch.delenv("UIS_GCS_BUCKET", raising=False)
    sheets = {
        'raw_holdings_paste': [RAW_HOLD_HEADER,
                               ('009399', '示例新基金', '债券型', datetime(2026, 9, 11), 1.0, 10.0, 10.0, '工行|1234')],
        '基金持仓汇总': [PROCESSED_HOLD_HEADER] + _hold_rows(FULL_DAY, FUNDS),
    }
    assert process_all(_write(tmp_path, sheets)).partial_snapshot

    meta: dict = {}
    cn_fund_raw_process(_write(tmp_path, sheets), meta)
    assert meta["read_warnings"] and 'drop out' in meta["read_warnings"][0]


def test_sync_result_carries_the_partial_warning(tmp_path, monkeypatch):
    """The reader result's READ_WARNINGS_KEY holds the warning the sync result shows."""
    from src.sources.base import READ_WARNINGS_KEY, READ_STATUS_KEY, READ_STATUS_VALIDATION_FAILED
    from src.sync.cn_fund_sync import sync_cn_fund
    monkeypatch.delenv("UIS_GCS_BUCKET", raising=False)
    _write(tmp_path, {
        '基金持仓汇总': [PROCESSED_HOLD_HEADER] + _hold_rows(FULL_DAY, FUNDS) + _hold_rows(NEW_DAY, FUNDS[:2]),
    })
    config = {'source_registry': {'cn_fund': {
        'enabled': True, 'data_dir': str(tmp_path), 'file_patterns': {'workbook': 'funding_transactions.xlsx'},
    }}}
    result = sync_cn_fund(config)
    assert result[READ_STATUS_KEY] == READ_STATUS_VALIDATION_FAILED
    warnings = result[READ_WARNINGS_KEY]
    assert len(warnings) == 1 and '8 fund(s) drop out' in warnings[0]
