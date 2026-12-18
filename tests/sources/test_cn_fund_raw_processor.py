"""Tests for CN Fund raw transaction/holdings processor.

TDD: Tests written FIRST before implementation.
Run: pytest tests/sources/test_cn_fund_raw_processor.py -v

The processor:
1. Reads raw_transactions_paste, finds rows not in 基金交易记录, appends them
2. Reads raw_holdings_paste, aggregates by fund, finds new snapshots, appends them
"""
import io
import pytest

pytestmark = pytest.mark.pipeline

from datetime import datetime, date
import openpyxl


# ---------------------------------------------------------------------------
# Helpers: build in-memory workbooks
# ---------------------------------------------------------------------------

def _make_workbook_bytes(sheets: dict) -> bytes:
    """Create an in-memory xlsx workbook with given sheet data.

    sheets: {sheet_name: [header_tuple, row_tuple, ...]}
    Returns bytes of the xlsx file.
    """
    wb = openpyxl.Workbook()
    first = True
    for sheet_name, rows in sheets.items():
        if first:
            ws = wb.active
            ws.title = sheet_name
            first = False
        else:
            ws = wb.create_sheet(sheet_name)
        for row in rows:
            ws.append(list(row))
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.read()


def _workbook_sheet_rows(wb_bytes: bytes, sheet_name: str):
    """Read all rows (as tuples) from a sheet in a workbook byte string."""
    wb = openpyxl.load_workbook(io.BytesIO(wb_bytes), data_only=True)
    ws = wb[sheet_name]
    return [tuple(c.value for c in row) for row in ws.iter_rows()]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

RAW_TX_HEADER = ('确认日期', '基金代码', '基金简称', '业务类型', '确认状态', '确认份额', '确认金额', '手续费', '确认净值', '关联银行卡')
PROCESSED_TX_HEADER = ('交易日期', '基金代码', '基金名称', '操作类型', '交易金额', '交易份额', '交易时基金单位净值', '手续费', '交易原因')

RAW_HOLD_HEADER = ('基金代码', '基金简称', '基金类型', '净值日期', '单位净值', '持有份额', '参考市值', '关联银行卡')
PROCESSED_HOLD_HEADER = ('Asset_ID', 'Asset_Name', 'Asset_Type_Raw', 'Snapshot_Date', 'Market_Price_Unit', 'Quantity', 'Market_Value_Raw')


@pytest.fixture
def workbook_with_new_dividend(tmp_path):
    """Workbook where raw_transactions_paste has a 现金分红 not in 基金交易记录."""
    wb_bytes = _make_workbook_bytes({
        'raw_transactions_paste': [
            RAW_TX_HEADER,
            (datetime(2026, 2, 10), '900012', '示例中证红利指数增强A', '现金分红', '成功', None, 3000.0, None, None, '工行|1234'),
        ],
        'raw_holdings_paste': [
            RAW_HOLD_HEADER,
        ],
        '基金持仓汇总': [
            PROCESSED_HOLD_HEADER,
        ],
        '基金交易记录': [
            PROCESSED_TX_HEADER,
            # Existing row for a different fund — should not deduplicate our new row
            (datetime(2026, 1, 20), '900014', '示例稳健货币B', '申购', 38000.0, 38000.0, 1.0, 0.0, '手动买入'),
        ],
    })
    p = tmp_path / 'funding_transactions.xlsx'
    p.write_bytes(wb_bytes)
    return p


@pytest.fixture
def workbook_already_processed(tmp_path):
    """Workbook where the dividend is already in 基金交易记录 — should be a no-op."""
    wb_bytes = _make_workbook_bytes({
        'raw_transactions_paste': [
            RAW_TX_HEADER,
            (datetime(2026, 2, 10), '900012', '示例中证红利指数增强A', '现金分红', '成功', None, 3000.0, None, None, '工行|1234'),
        ],
        'raw_holdings_paste': [RAW_HOLD_HEADER],
        '基金持仓汇总': [PROCESSED_HOLD_HEADER],
        '基金交易记录': [
            PROCESSED_TX_HEADER,
            # Same transaction already present
            (datetime(2026, 2, 10), '900012', '示例中证红利指数增强A', '现金分红', 3000.0, 0.0, None, None, 'Cash Dividend'),
        ],
    })
    p = tmp_path / 'funding_transactions.xlsx'
    p.write_bytes(wb_bytes)
    return p


@pytest.fixture
def workbook_failed_status(tmp_path):
    """Raw row with 确认状态='失败' — should be ignored."""
    wb_bytes = _make_workbook_bytes({
        'raw_transactions_paste': [
            RAW_TX_HEADER,
            (datetime(2026, 2, 10), '900012', '示例中证红利指数增强A', '现金分红', '失败', None, 3000.0, None, None, None),
        ],
        'raw_holdings_paste': [RAW_HOLD_HEADER],
        '基金持仓汇总': [PROCESSED_HOLD_HEADER],
        '基金交易记录': [PROCESSED_TX_HEADER],
    })
    p = tmp_path / 'funding_transactions.xlsx'
    p.write_bytes(wb_bytes)
    return p


@pytest.fixture
def workbook_type_mapping(tmp_path):
    """Various 业务类型 values to verify type mapping logic."""
    wb_bytes = _make_workbook_bytes({
        'raw_transactions_paste': [
            RAW_TX_HEADER,
            (datetime(2026, 2, 1), '900001', 'Fund A', '买入',    '成功', 1000.0, 1000.0, 1.5, 1.0, None),
            (datetime(2026, 2, 2), '900001', 'Fund A', '卖出',    '成功', 500.0,  500.0,  0.0, 1.0, None),
            (datetime(2026, 2, 3), '900001', 'Fund A', '定投',    '成功', 300.0,  300.0,  0.0, 1.0, None),
            (datetime(2026, 2, 4), '900001', 'Fund A', '快速取现', '成功', 200.0,  200.0,  0.0, 1.0, None),
            (datetime(2026, 2, 5), '900001', 'Fund A', '充值',    '成功', 100.0,  100.0,  0.0, 1.0, None),
            (datetime(2026, 2, 6), '900001', 'Fund A', '红利再投资', '成功', 50.0, 50.0,  0.0, 1.0, None),
        ],
        'raw_holdings_paste': [RAW_HOLD_HEADER],
        '基金持仓汇总': [PROCESSED_HOLD_HEADER],
        '基金交易记录': [PROCESSED_TX_HEADER],
    })
    p = tmp_path / 'funding_transactions.xlsx'
    p.write_bytes(wb_bytes)
    return p


@pytest.fixture
def workbook_with_new_holdings(tmp_path):
    """Workbook where raw_holdings_paste has a Feb snapshot not in 基金持仓汇总."""
    wb_bytes = _make_workbook_bytes({
        'raw_transactions_paste': [RAW_TX_HEADER],
        'raw_holdings_paste': [
            RAW_HOLD_HEADER,
            # Two rows for same fund (different bank accounts) → should aggregate
            (datetime(2026, 2, 27), '900001', '示例沪深300A', '指数型', datetime(2026, 2, 27), 2.5, 30000.0, 75000.0, '工行|1234'),
            (datetime(2026, 2, 27), '900001', '示例沪深300A', '指数型', datetime(2026, 2, 27), 2.5, 60000.0, 150000.0, '北京银行|5678'),
        ],
        '基金持仓汇总': [
            PROCESSED_HOLD_HEADER,
            # Only has Jan snapshot
            ('900001', '示例沪深300A', '指数型', datetime(2026, 1, 29), 2.65, 88000.0, 233200.0),
        ],
        '基金交易记录': [PROCESSED_TX_HEADER],
    })
    p = tmp_path / 'funding_transactions.xlsx'
    p.write_bytes(wb_bytes)
    return p


@pytest.fixture
def workbook_holdings_already_synced(tmp_path):
    """Holdings snapshot already in 基金持仓汇总 — should be a no-op."""
    wb_bytes = _make_workbook_bytes({
        'raw_transactions_paste': [RAW_TX_HEADER],
        'raw_holdings_paste': [
            RAW_HOLD_HEADER,
            (datetime(2026, 2, 27), '900001', '示例沪深300A', '指数型', datetime(2026, 2, 27), 2.5, 90000.0, 225000.0, '工行|1234'),
        ],
        '基金持仓汇总': [
            PROCESSED_HOLD_HEADER,
            # Feb 27 already present
            ('900001', '示例沪深300A', '指数型', datetime(2026, 2, 27), 2.5, 90000.0, 225000.0),
        ],
        '基金交易记录': [PROCESSED_TX_HEADER],
    })
    p = tmp_path / 'funding_transactions.xlsx'
    p.write_bytes(wb_bytes)
    return p


# ---------------------------------------------------------------------------
# Tests: process_raw_transactions
# ---------------------------------------------------------------------------

class TestProcessRawTransactions:

    def test_new_dividend_appended_to_processed_sheet(self, workbook_with_new_dividend):
        """A new 现金分红 in raw tab that isn't in 基金交易记录 gets appended."""
        from src.sources.cn_fund_raw_processor import process_raw_transactions

        result = process_raw_transactions(workbook_with_new_dividend)

        assert result.new_count == 1
        # Verify it was written to the file
        rows = _workbook_sheet_rows(workbook_with_new_dividend.read_bytes(), '基金交易记录')
        # Header + 1 existing + 1 new = 3 rows
        assert len(rows) == 3
        new_row = rows[2]
        assert new_row[1] == '900012'          # 基金代码
        assert new_row[3] == '现金分红'          # 操作类型 preserved
        assert new_row[4] == 3000.0            # 交易金额
        assert new_row[8] == 'Cash Dividend'   # 交易原因

    def test_already_processed_row_not_duplicated(self, workbook_already_processed):
        """Row already in 基金交易记录 is not appended again."""
        from src.sources.cn_fund_raw_processor import process_raw_transactions

        result = process_raw_transactions(workbook_already_processed)

        assert result.new_count == 0
        rows = _workbook_sheet_rows(workbook_already_processed.read_bytes(), '基金交易记录')
        assert len(rows) == 2  # header + 1 existing only

    def test_failed_status_row_skipped(self, workbook_failed_status):
        """Row with 确认状态='失败' is not appended."""
        from src.sources.cn_fund_raw_processor import process_raw_transactions

        result = process_raw_transactions(workbook_failed_status)

        assert result.new_count == 0
        rows = _workbook_sheet_rows(workbook_failed_status.read_bytes(), '基金交易记录')
        assert len(rows) == 1  # header only

    def test_type_mapping_buy_types(self, workbook_type_mapping):
        """买入 and 定投 map to 申购; 卖出 maps to 赎回."""
        from src.sources.cn_fund_raw_processor import process_raw_transactions

        result = process_raw_transactions(workbook_type_mapping)

        assert result.new_count == 6
        rows = _workbook_sheet_rows(workbook_type_mapping.read_bytes(), '基金交易记录')
        # Row 2 (index 1): 买入 → 申购
        assert rows[1][3] == '申购'
        # Row 3 (index 2): 卖出 → 赎回
        assert rows[2][3] == '赎回'
        # Row 4 (index 3): 定投 → 申购
        assert rows[3][3] == '申购'
        # Row 5 (index 4): 快速取现 → 快速取现 (passthrough)
        assert rows[4][3] == '快速取现'
        # Row 6 (index 5): 充值 → 活期宝即充即用
        assert rows[5][3] == '活期宝即充即用'
        # Row 7 (index 6): 红利再投资 → 红利再投资 (passthrough)
        assert rows[6][3] == '红利再投资'

    def test_date_and_fund_fields_mapped_correctly(self, workbook_with_new_dividend):
        """Date and fund fields land in the correct 基金交易记录 columns."""
        from src.sources.cn_fund_raw_processor import process_raw_transactions

        process_raw_transactions(workbook_with_new_dividend)

        rows = _workbook_sheet_rows(workbook_with_new_dividend.read_bytes(), '基金交易记录')
        new_row = rows[2]
        # 交易日期, 基金代码, 基金名称
        assert new_row[0].date() == date(2026, 2, 10) if hasattr(new_row[0], 'date') else new_row[0] == datetime(2026, 2, 10)
        assert new_row[1] == '900012'
        assert new_row[2] == '示例中证红利指数增强A'


# ---------------------------------------------------------------------------
# Tests: process_raw_holdings
# ---------------------------------------------------------------------------

class TestProcessRawHoldings:

    def test_new_snapshot_appended_aggregated(self, workbook_with_new_holdings):
        """Feb 27 snapshot aggregates two bank-account rows into one and appends it."""
        from src.sources.cn_fund_raw_processor import process_raw_holdings

        result = process_raw_holdings(workbook_with_new_holdings)

        assert result.new_count == 1
        rows = _workbook_sheet_rows(workbook_with_new_holdings.read_bytes(), '基金持仓汇总')
        # Header + 1 existing (Jan) + 1 new (Feb) = 3 rows
        assert len(rows) == 3
        new_row = rows[2]
        assert new_row[0] == '900001'                    # Asset_ID
        assert abs(new_row[5] - (30000.0 + 60000.0)) < 0.01  # Quantity aggregated
        assert abs(new_row[6] - (75000.0 + 150000.0)) < 0.01  # Market_Value aggregated

    def test_existing_snapshot_not_duplicated(self, workbook_holdings_already_synced):
        """Holdings snapshot already present is not added again."""
        from src.sources.cn_fund_raw_processor import process_raw_holdings

        result = process_raw_holdings(workbook_holdings_already_synced)

        assert result.new_count == 0
        rows = _workbook_sheet_rows(workbook_holdings_already_synced.read_bytes(), '基金持仓汇总')
        assert len(rows) == 2  # header + 1 existing only

    def test_snapshot_date_is_nav_date(self, workbook_with_new_holdings):
        """Snapshot_Date in 基金持仓汇总 comes from 净值日期 in raw_holdings_paste."""
        from src.sources.cn_fund_raw_processor import process_raw_holdings

        process_raw_holdings(workbook_with_new_holdings)

        rows = _workbook_sheet_rows(workbook_with_new_holdings.read_bytes(), '基金持仓汇总')
        new_row = rows[2]
        snap_date = new_row[3]
        assert snap_date.year == 2026
        assert snap_date.month == 2
        assert snap_date.day == 27


# ---------------------------------------------------------------------------
# Tests: process_all (combined entry point)
# ---------------------------------------------------------------------------

class TestProcessAll:

    def test_returns_combined_stats(self, workbook_with_new_dividend, workbook_with_new_holdings, tmp_path):
        """process_all returns new_transactions and new_holdings counts."""
        from src.sources.cn_fund_raw_processor import process_all

        # Build a single workbook with both new tx and new holdings
        wb_bytes = _make_workbook_bytes({
            'raw_transactions_paste': [
                RAW_TX_HEADER,
                (datetime(2026, 2, 10), '900012', '示例中证红利指数增强A', '现金分红', '成功', None, 3000.0, None, None, None),
            ],
            'raw_holdings_paste': [
                RAW_HOLD_HEADER,
                (datetime(2026, 2, 27), '900001', '示例沪深300A', '指数型', datetime(2026, 2, 27), 2.5, 90000.0, 225000.0, '工行|1234'),
            ],
            '基金持仓汇总': [PROCESSED_HOLD_HEADER],
            '基金交易记录': [PROCESSED_TX_HEADER],
        })
        p = tmp_path / 'combined.xlsx'
        p.write_bytes(wb_bytes)

        result = process_all(p)

        assert result.new_transactions == 1
        assert result.new_holdings == 1

    def test_no_new_data_is_noop(self, workbook_already_processed, workbook_holdings_already_synced, tmp_path):
        """process_all with nothing new returns zero counts and doesn't touch the file."""
        from src.sources.cn_fund_raw_processor import process_all

        wb_bytes = _make_workbook_bytes({
            'raw_transactions_paste': [
                RAW_TX_HEADER,
                (datetime(2026, 2, 10), '900012', '示例中证红利指数增强A', '现金分红', '成功', None, 3000.0, None, None, None),
            ],
            'raw_holdings_paste': [
                RAW_HOLD_HEADER,
                (datetime(2026, 2, 27), '900001', '示例沪深300A', '指数型', datetime(2026, 2, 27), 2.5, 90000.0, 225000.0, None),
            ],
            '基金持仓汇总': [
                PROCESSED_HOLD_HEADER,
                ('900001', '示例沪深300A', '指数型', datetime(2026, 2, 27), 2.5, 90000.0, 225000.0),
            ],
            '基金交易记录': [
                PROCESSED_TX_HEADER,
                (datetime(2026, 2, 10), '900012', '示例中证红利指数增强A', '现金分红', 3000.0, 0.0, None, None, 'Cash Dividend'),
            ],
        })
        p = tmp_path / 'noop.xlsx'
        p.write_bytes(wb_bytes)

        result = process_all(p)

        assert result.new_transactions == 0
        assert result.new_holdings == 0


# ---------------------------------------------------------------------------
# Tests: cn_fund_raw_process hook — GCS write-back (reader_hooks.py)
# ---------------------------------------------------------------------------

class TestCNFundRawProcessHookGCSWriteback:
    """Tests for the GCS write-back logic added to cn_fund_raw_process in V7.1.x.

    All tests mock process_all and upload_source_to_gcs — no real workbooks or
    network calls are made.  DatabaseConnector is never called.
    """

    @pytest.fixture()
    def fake_workbook(self, tmp_path):
        """A minimal placeholder file under a reader-named subfolder."""
        reader_dir = tmp_path / "cn_fund"
        reader_dir.mkdir()
        p = reader_dir / "funding_transactions.xlsx"
        p.write_bytes(b"fake")
        return p

    def _make_result(self, new_transactions=0, new_holdings=0):
        """Build a minimal ProcessResult-like object."""
        class _R:
            pass
        r = _R()
        r.new_transactions = new_transactions
        r.new_holdings = new_holdings
        r.partial_snapshot = None
        return r

    def test_upload_called_when_new_rows_and_env_set(
        self, fake_workbook, monkeypatch, tmp_path
    ):
        """new rows > 0 + both env vars set + file under cloud dir → upload called once."""
        from unittest.mock import patch

        cloud_dir = str(fake_workbook.parent.parent)  # tmp_path
        reader_name = fake_workbook.parent.name        # "cn_fund"

        monkeypatch.setenv("UIS_GCS_BUCKET", "test-bucket")
        monkeypatch.setenv("UIS_FINANCE_DIR", cloud_dir)

        mock_result = self._make_result(new_transactions=2, new_holdings=0)

        with patch(
            "src.sources.cn_fund_raw_processor.process_all", return_value=mock_result
        ), patch("src.storage.gcs.upload_source_to_gcs") as mock_upload:
            # Re-import to use patched modules
            import importlib
            import src.sources.reader_hooks as rh
            importlib.reload(rh)  # ensure lazy imports re-resolve
            rh.cn_fund_raw_process(str(fake_workbook), {})

            mock_upload.assert_called_once_with(
                "test-bucket", reader_name, str(fake_workbook)
            )

    def test_upload_not_called_when_no_new_rows(
        self, fake_workbook, monkeypatch, tmp_path
    ):
        """new_transactions=0 and new_holdings=0 → upload NOT called."""
        from unittest.mock import patch

        monkeypatch.setenv("UIS_GCS_BUCKET", "test-bucket")
        monkeypatch.setenv("UIS_FINANCE_DIR", str(fake_workbook.parent.parent))

        mock_result = self._make_result(new_transactions=0, new_holdings=0)

        with patch(
            "src.sources.cn_fund_raw_processor.process_all", return_value=mock_result
        ), patch("src.storage.gcs.upload_source_to_gcs") as mock_upload:
            from src.sources.reader_hooks import cn_fund_raw_process
            cn_fund_raw_process(str(fake_workbook), {})
            mock_upload.assert_not_called()

    def test_upload_not_called_when_env_vars_unset(
        self, fake_workbook, monkeypatch
    ):
        """Neither UIS_GCS_BUCKET nor UIS_FINANCE_DIR set → upload NOT called."""
        from unittest.mock import patch

        monkeypatch.delenv("UIS_GCS_BUCKET", raising=False)
        monkeypatch.delenv("UIS_FINANCE_DIR", raising=False)

        mock_result = self._make_result(new_transactions=1, new_holdings=0)

        with patch(
            "src.sources.cn_fund_raw_processor.process_all", return_value=mock_result
        ), patch("src.storage.gcs.upload_source_to_gcs") as mock_upload:
            from src.sources.reader_hooks import cn_fund_raw_process
            cn_fund_raw_process(str(fake_workbook), {})
            mock_upload.assert_not_called()

    def test_upload_not_called_when_file_not_under_finance_dir(
        self, tmp_path, monkeypatch
    ):
        """File lives outside UIS_FINANCE_DIR → upload NOT called (local dev with env vars)."""
        from unittest.mock import patch

        # finance_dir is a DIFFERENT tmp subdir from where the file lives
        finance_dir = tmp_path / "cloud"
        finance_dir.mkdir()
        file_dir = tmp_path / "local" / "cn_fund"
        file_dir.mkdir(parents=True)
        fake_file = file_dir / "funding_transactions.xlsx"
        fake_file.write_bytes(b"fake")

        monkeypatch.setenv("UIS_GCS_BUCKET", "test-bucket")
        monkeypatch.setenv("UIS_FINANCE_DIR", str(finance_dir))

        mock_result = self._make_result(new_transactions=1, new_holdings=0)

        with patch(
            "src.sources.cn_fund_raw_processor.process_all", return_value=mock_result
        ), patch("src.storage.gcs.upload_source_to_gcs") as mock_upload:
            from src.sources.reader_hooks import cn_fund_raw_process
            cn_fund_raw_process(str(fake_file), {})
            mock_upload.assert_not_called()

    def test_upload_failure_is_non_blocking(
        self, fake_workbook, monkeypatch, caplog
    ):
        """upload_source_to_gcs raises → hook does not raise, warning is logged."""
        import logging
        from unittest.mock import patch

        monkeypatch.setenv("UIS_GCS_BUCKET", "test-bucket")
        monkeypatch.setenv("UIS_FINANCE_DIR", str(fake_workbook.parent.parent))

        mock_result = self._make_result(new_transactions=1, new_holdings=0)

        with patch(
            "src.sources.cn_fund_raw_processor.process_all", return_value=mock_result
        ), patch(
            "src.storage.gcs.upload_source_to_gcs",
            side_effect=RuntimeError("GCS unavailable"),
        ), caplog.at_level(logging.WARNING, logger="src.sources.reader_hooks"):
            from src.sources.reader_hooks import cn_fund_raw_process
            # Must not raise
            cn_fund_raw_process(str(fake_workbook), {})

        assert any(
            "GCS write-back failed" in r.message for r in caplog.records
        ), f"Expected GCS write-back warning in logs; got: {[r.message for r in caplog.records]}"


class TestTypeMapCoverageV717:
    """V7.1.7 — 卖基金/买基金 and 超级转换份额调减 must be recognized end to end."""

    def test_raw_processor_keeps_bank_labels_verbatim(self):
        """卖基金/买基金/超级转换份额调减 pass through unchanged in the processed tab
        (identity) so raw-processor dedup is not broken; the reader hook resolves
        them to transaction types. Mapping them to 赎回/申购 here would duplicate."""
        from src.sources.cn_fund_raw_processor import _map_type
        assert _map_type("卖基金") == "卖基金"
        assert _map_type("买基金") == "买基金"
        assert _map_type("超级转换份额调减") == "超级转换份额调减"

    def test_reader_hook_maps_to_transaction_types(self):
        from src.sources.reader_hooks import _CN_FUND_TYPE_MAP
        assert _CN_FUND_TYPE_MAP["卖基金"] == "sell"
        assert _CN_FUND_TYPE_MAP["买基金"] == "buy"
        assert _CN_FUND_TYPE_MAP["超级转换份额调减"] == "transfer_out"
        # mirror still intact
        assert _CN_FUND_TYPE_MAP["超级转换份额调增"] == "transfer_in"
        assert _CN_FUND_TYPE_MAP["份额调增"] == "adjustment_buy"


# ---------------------------------------------------------------------------
# Fund-code padding, robust paste values, memo column, partial snapshots
# (2026-11-22: numeric codes pasted from the web duplicated rows already present)
# ---------------------------------------------------------------------------

RAW_TX_HEADER_MEMO = RAW_TX_HEADER + ('备注',)
PROCESSED_TX_HEADER_FULL = PROCESSED_TX_HEADER + ('原始业务类型', '确认状态', '关联银行卡', '确认金额')
LEDGER_DATE_FORMAT = r'yyyy\-mm\-dd\ h:mm:ss'


def _write(tmp_path, sheets):
    base = {'raw_transactions_paste': [RAW_TX_HEADER], 'raw_holdings_paste': [RAW_HOLD_HEADER],
            '基金持仓汇总': [PROCESSED_HOLD_HEADER], '基金交易记录': [PROCESSED_TX_HEADER_FULL]}
    base.update(sheets)
    p = tmp_path / 'funding_transactions.xlsx'
    p.write_bytes(_make_workbook_bytes(base))
    return p


def _sheet(path, name):
    return openpyxl.load_workbook(path)[name]


# Synthetic codes with leading zeros: 009301 is pasted back as 9301 by Excel.
_RECORDED_TX = (datetime(2026, 11, 10), '009301', '示例转出基金', '超级转换-转出', 1000.0, 500.0, 2.0, 0,
                '超级转换-转出', '超级转换-转出', '成功', '工行|1234', 1000.0)


class TestFundCodePadding:

    @pytest.mark.parametrize('pasted_code', [9301, 9301.0, ' 9301 ', '009301'])
    def test_numeric_paste_matches_recorded_text_code(self, tmp_path, pasted_code):
        from src.sources.cn_fund_raw_processor import process_raw_transactions
        path = _write(tmp_path, {
            'raw_transactions_paste': [RAW_TX_HEADER, (datetime(2026, 11, 10), pasted_code, '示例转出基金',
                                       '超级转换-转出', '成功', 500.0, 1000.0, 0, 2.0, '工行|1234')],
            '基金交易记录': [PROCESSED_TX_HEADER_FULL, _RECORDED_TX],
        })
        assert process_raw_transactions(path).new_count == 0

    def test_text_paste_matches_recorded_legacy_short_code(self, tmp_path):
        from src.sources.cn_fund_raw_processor import process_raw_transactions
        path = _write(tmp_path, {
            'raw_transactions_paste': [RAW_TX_HEADER, (datetime(2026, 3, 2), '009301', '示例基金', '买入',
                                       '成功', 100.0, 200.0, 0, 2.0, '工行|1234')],
            # Legacy row (no 原始业务类型) with the code Excel shortened.
            '基金交易记录': [PROCESSED_TX_HEADER_FULL,
                          (datetime(2026, 3, 2), '9301', '示例基金', '申购', 200.0, 100.0, 2.0, 0, '手动买入')],
        })
        assert process_raw_transactions(path).new_count == 0

    def test_holdings_mixed_codes_aggregate_into_one_snapshot(self, tmp_path):
        from src.sources.cn_fund_raw_processor import process_raw_holdings
        path = _write(tmp_path, {'raw_holdings_paste': [
            RAW_HOLD_HEADER,
            ('009302', '示例债基', '债券型', datetime(2026, 11, 20), 1.5, 100.0, 150.0, '工行|1234'),
            (9302, '示例债基', '债券型', datetime(2026, 11, 20), 1.5, 300.0, 450.0, '北京银行|5678'),
        ]})
        assert process_raw_holdings(path).new_count == 1
        rows = list(_sheet(path, '基金持仓汇总').iter_rows(min_row=2, values_only=True))
        assert len(rows) == 1
        assert rows[0][0] == '009302' and rows[0][5] == 400.0 and rows[0][6] == 600.0

    def test_holdings_mixed_codes_match_existing_snapshot(self, tmp_path):
        from src.sources.cn_fund_raw_processor import process_raw_holdings
        path = _write(tmp_path, {
            'raw_holdings_paste': [
                RAW_HOLD_HEADER,
                ('009302', '示例债基', '债券型', datetime(2026, 11, 20), 1.5, 100.0, 150.0, '工行|1234'),
                (9302, '示例债基', '债券型', datetime(2026, 11, 20), 1.5, 300.0, 450.0, '北京银行|5678'),
            ],
            '基金持仓汇总': [PROCESSED_HOLD_HEADER,
                         ('009302', '示例债基', '债券型', datetime(2026, 11, 20), 1.5, 400.0, 600.0)],
        })
        assert process_raw_holdings(path).new_count == 0

    def test_appended_rows_carry_six_digit_text_and_ledger_date_format(self, tmp_path):
        from src.sources.cn_fund_raw_processor import process_raw_holdings, process_raw_transactions
        path = _write(tmp_path, {
            'raw_transactions_paste': [RAW_TX_HEADER, (datetime(2026, 11, 13), 9303, '示例红利基金', '红利再投资',
                                       '成功', 12.5, 25.0, 0, 2.0, '工行|1234')],
            'raw_holdings_paste': [RAW_HOLD_HEADER,
                                   (9303, '示例红利基金', '股票型', datetime(2026, 11, 20), 2.0, 12.5, 25.0, '工行|1234')],
        })
        assert process_raw_transactions(path).new_count == 1
        assert process_raw_holdings(path).new_count == 1
        tx = _sheet(path, '基金交易记录')
        assert tx.cell(2, 2).value == '009303'
        assert tx.cell(2, 1).number_format == LEDGER_DATE_FORMAT
        hold = _sheet(path, '基金持仓汇总')
        assert hold.cell(2, 1).value == '009303'
        assert hold.cell(2, 4).number_format == LEDGER_DATE_FORMAT

    @pytest.mark.parametrize('value, expected', [
        (9301, '009301'), (9301.0, '009301'), (' 009301 ', '009301'), ('4545', '004545'),
        ('ABC1 ', 'ABC1'), (None, None), ('', None),
    ])
    def test_code_key(self, value, expected):
        from src.sources.cn_fund_raw_processor import _code_key
        assert _code_key(value) == expected


class TestRobustPasteValues:

    @pytest.mark.parametrize('pasted_date', ['2026-11-10', '2026-11-10 00:00:00', ' 2026-11-10T00:00:00 '])
    def test_iso_string_dates_dedup(self, tmp_path, pasted_date):
        from src.sources.cn_fund_raw_processor import process_raw_transactions
        path = _write(tmp_path, {
            'raw_transactions_paste': [RAW_TX_HEADER, (pasted_date, '009301', '示例转出基金', '超级转换-转出',
                                       '成功', 500.0, 1000.0, 0, 2.0, '工行|1234')],
            '基金交易记录': [PROCESSED_TX_HEADER_FULL, _RECORDED_TX],
        })
        assert process_raw_transactions(path).new_count == 0

    def test_iso_string_date_appended_as_datetime(self, tmp_path):
        from src.sources.cn_fund_raw_processor import process_raw_transactions
        path = _write(tmp_path, {
            'raw_transactions_paste': [RAW_TX_HEADER, ('2026-11-11 15:00:00', '009304', '示例基金', '买入',
                                       '成功', 100.0, 200.0, 0, 2.0, '工行|1234')],
        })
        assert process_raw_transactions(path).new_count == 1
        assert _sheet(path, '基金交易记录').cell(2, 1).value == datetime(2026, 11, 11, 15, 0)

    def test_iso_string_nav_date_in_holdings(self, tmp_path):
        from src.sources.cn_fund_raw_processor import process_raw_holdings
        path = _write(tmp_path, {
            'raw_holdings_paste': [RAW_HOLD_HEADER,
                                   ('009302', '示例债基', '债券型', '2026-11-20', 1.5, 100.0, 150.0, '工行|1234')],
            '基金持仓汇总': [PROCESSED_HOLD_HEADER,
                         ('009302', '示例债基', '债券型', datetime(2026, 11, 20), 1.5, 100.0, 150.0)],
        })
        assert process_raw_holdings(path).new_count == 0

    @pytest.mark.parametrize('pasted_amount', ['--', '', None, ' -- '])
    def test_dividend_reinvest_without_amount_matches_zero_amount_row(self, tmp_path, pasted_amount):
        from src.sources.cn_fund_raw_processor import process_raw_transactions
        path = _write(tmp_path, {
            'raw_transactions_paste': [RAW_TX_HEADER, (datetime(2026, 11, 13), '009305', '示例债基C', '红利再投资',
                                       '成功', 3.21, pasted_amount, 0, 1.1, '工行|1234')],
            '基金交易记录': [PROCESSED_TX_HEADER_FULL,
                          (datetime(2026, 11, 13), '009305', '示例债基C', '红利再投资', 0, 3.21, 1.1, 0,
                           'Dividend Reinvestment', '红利再投资', '成功', '工行|1234', 0)],
        })
        assert process_raw_transactions(path).new_count == 0

    def test_dividend_reinvest_without_amount_appended_as_zero(self, tmp_path):
        from src.sources.cn_fund_raw_processor import process_raw_transactions
        path = _write(tmp_path, {
            'raw_transactions_paste': [RAW_TX_HEADER, (datetime(2026, 11, 13), '009305', '示例债基C', '红利再投资',
                                       '成功', 3.21, '--', 0, 1.1, '工行|1234')],
        })
        assert process_raw_transactions(path).new_count == 1
        assert _sheet(path, '基金交易记录').cell(2, 5).value == 0

    def test_dash_amount_on_other_types_is_not_zeroed(self):
        from src.sources.cn_fund_raw_processor import _amount_value
        assert _amount_value('申购', '--') == '--'


class TestMemoColumn:

    def test_memo_appended_to_reason(self, tmp_path):
        from src.sources.cn_fund_raw_processor import process_raw_transactions
        path = _write(tmp_path, {'raw_transactions_paste': [
            RAW_TX_HEADER_MEMO,
            (datetime(2026, 11, 10), '009301', '示例基金', '卖出', '成功', 500.0, 1000.0, 0, 2.0, '工行|1234',
             '示例备注（Q4 v2）'),
            (datetime(2026, 11, 10), '009306', '示例基金B', '卖出', '成功', 50.0, 100.0, 0, 2.0, '工行|1234', None),
        ]})
        assert process_raw_transactions(path).new_count == 2
        ws = _sheet(path, '基金交易记录')
        assert ws.cell(2, 9).value == '手动卖出；示例备注（Q4 v2）'
        assert ws.cell(3, 9).value == '手动卖出'

    def test_memo_does_not_change_dedup(self, tmp_path):
        from src.sources.cn_fund_raw_processor import process_raw_transactions
        path = _write(tmp_path, {
            'raw_transactions_paste': [RAW_TX_HEADER_MEMO, (datetime(2026, 11, 10), 9301, '示例转出基金',
                                       '超级转换-转出', '成功', 500.0, 1000.0, 0, 2.0, '工行|1234', '示例备注')],
            '基金交易记录': [PROCESSED_TX_HEADER_FULL, _RECORDED_TX],
        })
        assert process_raw_transactions(path).new_count == 0

    def test_ten_column_paste_unchanged(self, tmp_path):
        from src.sources.cn_fund_raw_processor import process_raw_transactions
        path = _write(tmp_path, {'raw_transactions_paste': [
            RAW_TX_HEADER, (datetime(2026, 11, 10), '009301', '示例基金', '卖出', '成功', 500.0, 1000.0, 0, 2.0, '工行|1234'),
        ]})
        assert process_raw_transactions(path).new_count == 1
        row = next(_sheet(path, '基金交易记录').iter_rows(min_row=2, values_only=True))
        assert row[:9] == (datetime(2026, 11, 10), '009301', '示例基金', '赎回', 1000.0, 500.0, 2.0, 0, '手动卖出')
        assert row[9:] == ('卖出', '成功', '工行|1234', 1000.0)


def _snapshot(day, codes):
    return [(code, day) for code in codes]


_FULL = [f'0093{i:02d}' for i in range(10)]


class TestPartialSnapshotGuard:

    def test_full_newest_snapshot_passes(self):
        from src.sources.cn_fund_raw_processor import partial_snapshot_warning
        rows = _snapshot(datetime(2026, 8, 29), _FULL) + _snapshot(datetime(2026, 11, 20), _FULL[1:]) \
            + _snapshot(datetime(2026, 11, 19), _FULL[:1])  # QDII one day earlier
        assert partial_snapshot_warning(rows) is None

    def test_single_fund_newest_snapshot_warns(self):
        from src.sources.cn_fund_raw_processor import partial_snapshot_warning
        rows = _snapshot(datetime(2026, 8, 29), _FULL) + _snapshot(datetime(2026, 9, 11), ['009399'])
        warning = partial_snapshot_warning(rows)
        assert warning and '2026-09-11' in warning and '2026-08-29' in warning
        assert '10 fund(s) drop out' in warning

    def test_two_partial_snapshots_in_a_row_still_warn(self):
        from src.sources.cn_fund_raw_processor import partial_snapshot_warning
        rows = (_snapshot(datetime(2026, 8, 29), _FULL) + _snapshot(datetime(2026, 9, 11), ['009399'])
                + _snapshot(datetime(2026, 9, 20), ['009398']))
        assert '2026-08-29' in partial_snapshot_warning(rows)

    def test_mixed_codes_count_as_one_fund(self):
        from src.sources.cn_fund_raw_processor import partial_snapshot_warning
        rows = _snapshot(datetime(2026, 8, 29), [int(c) for c in _FULL]) + _snapshot(datetime(2026, 11, 20), _FULL)
        assert partial_snapshot_warning(rows) is None

    def test_modest_shrink_is_not_partial(self):
        from src.sources.cn_fund_raw_processor import partial_snapshot_warning
        rows = _snapshot(datetime(2026, 8, 29), _FULL) + _snapshot(datetime(2026, 11, 20), _FULL[:5])
        assert partial_snapshot_warning(rows) is None

    def test_processor_reports_partial_snapshot(self, tmp_path):
        from src.sources.cn_fund_raw_processor import process_raw_holdings
        path = _write(tmp_path, {
            'raw_holdings_paste': [RAW_HOLD_HEADER,
                                   ('009399', '示例新基金', '债券型', datetime(2026, 9, 11), 1.0, 10.0, 10.0, '工行|1234')],
            '基金持仓汇总': [PROCESSED_HOLD_HEADER] + [
                (code, '示例', '债券型', datetime(2026, 8, 29), 1.0, 10.0, 10.0) for code in _FULL],
        })
        result = process_raw_holdings(path)
        assert result.new_count == 1 and result.partial_snapshot

    def test_validator_fails_on_partial_snapshot(self, tmp_path):
        from src.validation.source_format_validator import validate_cn_fund_format
        path = _write(tmp_path, {'基金持仓汇总': [PROCESSED_HOLD_HEADER] + [
            (code, '示例', '债券型', datetime(2026, 8, 29), 1.0, 10.0, 10.0) for code in _FULL
        ] + [('009399', '示例新基金', '债券型', datetime(2026, 9, 11), 1.0, 10.0, 10.0)]})
        result = validate_cn_fund_format(path)
        assert result.is_valid is False
        assert any('drop out' in w for w in result.warnings)

    def test_validator_passes_full_snapshot(self, tmp_path):
        from src.validation.source_format_validator import validate_cn_fund_format
        path = _write(tmp_path, {'基金持仓汇总': [PROCESSED_HOLD_HEADER] + [
            (code, '示例', '债券型', day, 1.0, 10.0, 10.0)
            for day in (datetime(2026, 8, 29), datetime(2026, 11, 20)) for code in _FULL]})
        assert validate_cn_fund_format(path).is_valid is True


class TestReaderDedupsMixedCodes:

    def test_window_with_numeric_and_text_code_yields_one_row(self):
        import pandas as pd
        from src.sources.hooks.cn_fund import cn_fund_holdings_from_sheet
        df = pd.DataFrame([
            {'Asset_ID': 2, 'Asset_Name': '示例债基', 'Asset_Type_Raw': '债券型',
             'Snapshot_Date': pd.Timestamp('2026-11-19'), 'Market_Price_Unit': 1.4, 'Quantity': 100.0,
             'Market_Value_Raw': 140.0},
            {'Asset_ID': '000002', 'Asset_Name': '示例债基', 'Asset_Type_Raw': '债券型',
             'Snapshot_Date': pd.Timestamp('2026-11-20'), 'Market_Price_Unit': 1.5, 'Quantity': 400.0,
             'Market_Value_Raw': 600.0},
        ])
        out = cn_fund_holdings_from_sheet(df, {})
        assert list(out['asset_id']) == ['CN_FUND_000002']
        assert out.iloc[0]['quantity'] == 400.0
