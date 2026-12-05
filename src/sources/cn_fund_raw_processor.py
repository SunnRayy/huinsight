"""CN Fund raw transaction/holdings processor.

Reads raw_transactions_paste and raw_holdings_paste sheets from the CN Fund Excel
workbook, finds rows not yet in the organized sheets (基金交易记录 / 基金持仓汇总),
and appends them.

This runs before CNFundReader so that the organized sheets are always up to date.
"""
import logging
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

import openpyxl

from src.sources.cn_fund_values import (  # noqa: F401 — re-exported for callers and tests
    DATE_FORMAT, _amount_key, _amount_value, _card_key, _code_key, _to_date, _to_datetime,
    partial_snapshot_warning,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Type mapping tables
# ---------------------------------------------------------------------------

TYPE_MAP = {
    # Buy types → 申购
    '申购': '申购', '买入': '申购', '定投': '申购',
    # Sell types → 赎回
    '赎回': '赎回', '卖出': '赎回', '普通取现': '赎回',
    '活期宝转出': '赎回', '预约取现': '赎回',
    '信用卡还款': '赎回', '解散': '赎回',
    # Money market
    '快速取现': '快速取现',
    '充值': '活期宝即充即用', '自动充值': '活期宝即充即用',
    '活期宝即充即用': '活期宝即充即用',
    # Dividends (passthrough)
    '现金分红': '现金分红', '分红': '现金分红',
    '红利再投资': '红利再投资',
    '结转收益': '红利再投资', '每日收益': '红利再投资',
    # Conversions
    '超级转换-转入': '超级转换-转入',
    '超级转换-转出': '超级转换-转出',
    '超级转换份额调增': '超级转换份额调增',
    '转换': '转换', '互转': '转换', '调仓': '转换', '组合调仓': '转换',
    # Newer bank labels — kept as identity so the processed tab mirrors the bank
    # verbatim (the Huinsight reader hook resolves them to sell/buy/transfer_out).
    # Mapping these to 赎回/申购 would break raw-processor dedup against rows
    # already written as 卖基金/超级转换份额调减 → duplicate processed rows.
    '卖基金': '卖基金', '买基金': '买基金',
    '超级转换份额调减': '超级转换份额调减',
}

REASON_MAP = {
    '申购': '手动买入', '买入': '手动买入',
    '定投': '定投',
    '赎回': '手动卖出', '卖出': '手动卖出',
    '普通取现': '普通取现', '快速取现': '快速取现',
    '活期宝转出': '活期宝转出', '预约取现': '预约取现',
    '信用卡还款': '信用卡还款', '解散': '解散',
    '充值': '活期宝充值', '自动充值': '活期宝充值', '活期宝即充即用': '活期宝充值',
    '现金分红': 'Cash Dividend', '分红': 'Cash Dividend',
    '红利再投资': 'Dividend Reinvestment',
    '结转收益': '结转收益', '每日收益': '每日收益',
}


# ---------------------------------------------------------------------------
# Result dataclasses
# ---------------------------------------------------------------------------

@dataclass
class TransactionProcessResult:
    new_count: int  # Number of new rows appended to 基金交易记录
    ambiguous: int = 0  # Pasted orders that competed for fewer recorded rows whose card is unknown


@dataclass
class HoldingsProcessResult:
    new_count: int  # Number of new snapshot rows appended to 基金持仓汇总
    partial_snapshot: Optional[str] = None  # warning when the newest snapshot covers too few funds


@dataclass
class ProcessAllResult:
    new_transactions: int
    new_holdings: int
    partial_snapshot: Optional[str] = None  # HoldingsProcessResult.partial_snapshot, for the sync result


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _map_type(raw_type: str) -> str:
    if raw_type in TYPE_MAP:
        return TYPE_MAP[raw_type]
    logger.warning(f"CN Fund raw processor: unknown type '{raw_type}', using as-is")
    return raw_type


def _map_reason(raw_type: str) -> str:
    return REASON_MAP.get(raw_type, raw_type)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def process_raw_transactions(workbook_path: Path) -> TransactionProcessResult:
    """Append new rows from raw_transactions_paste to 基金交易记录.

    RAW columns:  确认日期, 基金代码, 基金简称, 业务类型, 确认状态, 确认份额, 确认金额, 手续费, 确认净值, 关联银行卡
    OUT columns:  交易日期, 基金代码, 基金名称, 操作类型, 交易金额, 交易份额, 交易时基金单位净值, 手续费, 交易原因
    """
    wb = openpyxl.load_workbook(workbook_path)
    raw_ws = wb['raw_transactions_paste']
    processed_ws = wb['基金交易记录']

    extra_headers = ('原始业务类型', '确认状态', '关联银行卡', '确认金额')
    headers = [cell.value for cell in processed_ws[1]]
    headers_changed = False
    for header in extra_headers:
        if header not in headers:
            headers.append(header)
            processed_ws.cell(1, len(headers), header)
            headers_changed = True

    # Existing rows are counted, not just remembered: two equal orders on one day are
    # two rows, and a paste that repeats both must not add either. Processed cols:
    # [0]=交易日期 [1]=基金代码 [3]=操作类型 [4]=交易金额 [5]=交易份额
    existing_raw = Counter()      # (date, fund, raw type, amount, shares, card)
    existing_legacy = Counter()   # rows written before raw type was kept: (date, fund, op, amount, shares)
    for row in processed_ws.iter_rows(min_row=2, values_only=True):
        tx_date = _to_date(row[0])
        if tx_date is None:
            continue
        fund_code = _code_key(row[1])
        raw_type = row[headers.index('原始业务类型')]
        if raw_type is not None:
            amount = _amount_value(TYPE_MAP.get(str(raw_type), str(raw_type)),
                                   row[headers.index('确认金额')])
            existing_raw[(str(tx_date), fund_code, str(raw_type),
                          _amount_key(amount), str(float(row[5] or 0)),
                          _card_key(row[headers.index('关联银行卡')]))] += 1
        else:
            op_type = str(row[3]) if row[3] is not None else None
            existing_legacy[(str(tx_date), fund_code, op_type, _amount_key(_amount_value(op_type, row[4])),
                             str(float(row[5] or 0)))] += 1

    existing_raw_original = Counter(existing_raw)

    # Raw cols: [0]=确认日期 [1]=基金代码 [2]=基金简称 [3]=业务类型 [4]=确认状态
    #           [5]=确认份额 [6]=确认金额 [7]=手续费 [8]=确认净值 [9]=关联银行卡
    #           [10]=备注 (optional; appended to 交易原因)
    pasted = []
    for row in raw_ws.iter_rows(min_row=2, values_only=True):
        if not row or row[0] is None:
            continue

        confirm_date = row[0]
        fund_code = _code_key(row[1])
        fund_name = row[2]
        raw_type = str(row[3]) if row[3] is not None else ''
        status = str(row[4]) if row[4] is not None else ''
        shares = row[5]
        raw_amount = row[6]
        fee = row[7]
        nav = row[8]

        # Skip formula strings (e.g. '=F4*I4') — compute from shares × nav instead
        if isinstance(raw_amount, str) and raw_amount.startswith('='):
            try:
                amount = round(float(shares) * float(nav), 4) if shares is not None and nav is not None else None
            except (TypeError, ValueError):
                amount = None
        else:
            amount = raw_amount

        # Only process confirmed rows
        if status != '成功':
            continue

        tx_datetime = _to_datetime(confirm_date)
        tx_date = tx_datetime.date() if tx_datetime is not None else None
        mapped_type = _map_type(raw_type)
        amount = _amount_value(mapped_type, amount)
        card = row[9] if len(row) > 9 else None
        memo = row[10] if len(row) > 10 else None
        memo = str(memo).strip() if memo is not None else ''
        reason = _map_reason(raw_type)
        if memo:
            reason = f"{reason}；{memo}"
        pasted.append({
            'legacy_key': (str(tx_date), fund_code, mapped_type, _amount_key(amount),
                           str(float(shares or 0))),
            'raw_key': (str(tx_date), fund_code, raw_type, _amount_key(amount),
                        str(float(shares or 0)), _card_key(card)),
            'output': [tx_datetime if tx_datetime is not None else confirm_date, fund_code,
                       fund_name, mapped_type, amount,
                       float(shares) if shares is not None else 0.0, nav, fee, reason],
            'extra': (raw_type, status, card, amount),
            'matched': False,
        })

    # Match in three passes so a looser match never takes a row a tighter one needs:
    # the same row (card included); a row recorded before its card was known; a legacy row.
    def _match(key_of, pool, card_unknown=False):
        candidates = {}
        for item in pasted:
            key = key_of(item)
            if not item['matched'] and key is not None and pool[key] > 0:
                candidates.setdefault(key, []).append(item)
        ambiguous = 0
        for key, items in candidates.items():
            cards = {item['raw_key'][-1] for item in items}
            if card_unknown and len(items) > pool[key] and len(cards) > 1:
                # Recorded rows without a card cannot say which account's order they are.
                ambiguous += len(items)
                logger.warning(
                    "CN Fund raw processor: %d pasted orders on %s fund %s match %d recorded "
                    "row(s) without a card; the first are taken as recorded, check 基金交易记录",
                    len(items), key[0], key[1], pool[key])
            for item in items[:pool[key]]:
                item['matched'] = True
            pool[key] -= min(pool[key], len(items))
        return ambiguous

    _match(lambda i: i['raw_key'], existing_raw)
    ambiguous = _match(lambda i: i['raw_key'][:-1] + (None,) if i['raw_key'][-1] is not None else None,
                       existing_raw, card_unknown=True)
    ambiguous += _match(lambda i: i['legacy_key'], existing_legacy, card_unknown=True)

    # Ingest tells orders apart by memo when every other field is equal, so the
    # second and later of identical orders carry their ordinal there.
    recorded = Counter(existing_raw_original)
    new_count = 0
    for item in pasted:
        if item['matched']:
            continue
        output = item['output']
        recorded[item['raw_key']] += 1
        if recorded[item['raw_key']] > 1:
            output[8] = f"{output[8]}；同日第{recorded[item['raw_key']]}笔"
        output.extend([None] * (len(headers) - len(output)))
        for header, value in zip(extra_headers, item['extra']):
            output[headers.index(header)] = value
        processed_ws.append(output)
        processed_ws.cell(processed_ws.max_row, 1).number_format = DATE_FORMAT
        new_count += 1

    if new_count > 0 or headers_changed:
        wb.save(workbook_path)

    return TransactionProcessResult(new_count=new_count, ambiguous=ambiguous)


def process_raw_holdings(workbook_path: Path) -> HoldingsProcessResult:
    """Aggregate and append new snapshots from raw_holdings_paste to 基金持仓汇总.

    RAW columns:  基金代码, 基金简称, 基金类型, 净值日期, 单位净值, 持有份额, 参考市值, 关联银行卡
    OUT columns:  Asset_ID, Asset_Name, Asset_Type_Raw, Snapshot_Date, Market_Price_Unit, Quantity, Market_Value_Raw
    """
    wb = openpyxl.load_workbook(workbook_path)
    raw_ws = wb['raw_holdings_paste']
    processed_ws = wb['基金持仓汇总']

    # Aggregate raw rows by (fund_code, nav_date).
    #
    # Column layout detection: the real bank export has 8 columns matching the header
    # exactly (基金代码 at col 0).  Test fixtures prepend an extra "record date" datetime
    # making 9 columns (基金代码 at col 1).  We detect the format per-row by checking
    # whether col 0 is a datetime (test fixture) or a string (real file).
    aggregated: dict = {}
    for row in raw_ws.iter_rows(min_row=2, values_only=True):
        if not row:
            continue

        # Detect offset: if col 0 is a datetime it's the test-fixture 9-column format
        offset = 1 if isinstance(row[0], datetime) else 0

        if row[offset] is None:
            continue

        fund_code = _code_key(row[offset])
        fund_name = row[offset + 1] if len(row) > offset + 1 else None
        fund_type = row[offset + 2] if len(row) > offset + 2 else None
        nav_date  = row[offset + 3] if len(row) > offset + 3 else None
        nav       = row[offset + 4] if len(row) > offset + 4 else None
        shares_raw = row[offset + 5] if len(row) > offset + 5 else None
        shares    = float(shares_raw) if shares_raw is not None else 0.0

        # 参考市值 at offset+6; may be 关联银行卡 (string) if the column is absent.
        # Fall back to shares × nav in that case.
        market_raw = row[offset + 6] if len(row) > offset + 6 else None
        try:
            market_value = float(market_raw) if market_raw is not None else shares * (float(nav) if nav else 0.0)
        except (TypeError, ValueError):
            market_value = shares * (float(nav) if nav is not None else 0.0)

        nav_date_dt = _to_datetime(nav_date)
        if nav_date_dt is None:
            logger.warning(f"CN Fund raw processor: skipping holdings row with unparseable nav_date={nav_date!r}")
            continue
        agg_key = (fund_code, nav_date_dt.date())
        if agg_key not in aggregated:
            aggregated[agg_key] = {
                'Asset_ID': fund_code,
                'Asset_Name': fund_name,
                'Asset_Type_Raw': fund_type,
                'Snapshot_Date': nav_date_dt,  # always a datetime
                'Market_Price_Unit': nav,
                'Quantity': 0.0,
                'Market_Value_Raw': 0.0,
            }
        aggregated[agg_key]['Quantity'] += shares
        aggregated[agg_key]['Market_Value_Raw'] += market_value

    # Build dedup set from existing processed rows (skip header)
    # Processed cols: [0]=Asset_ID [3]=Snapshot_Date
    existing_keys: set = set()
    for row in processed_ws.iter_rows(min_row=2, values_only=True):
        asset_id = _code_key(row[0])
        snap_date = _to_date(row[3])
        if asset_id is not None and snap_date is not None:
            existing_keys.add((asset_id, snap_date))

    new_count = 0
    for (fund_code, nav_date_d), data in aggregated.items():
        if (fund_code, nav_date_d) in existing_keys:  # nav_date_d is already a date object
            continue

        processed_ws.append([
            data['Asset_ID'],
            data['Asset_Name'],
            data['Asset_Type_Raw'],
            data['Snapshot_Date'],
            data['Market_Price_Unit'],
            data['Quantity'],
            data['Market_Value_Raw'],
        ])
        processed_ws.cell(processed_ws.max_row, 4).number_format = DATE_FORMAT
        existing_keys.add((fund_code, nav_date_d))
        new_count += 1

    partial = None
    if new_count > 0:
        wb.save(workbook_path)
        partial = partial_snapshot_warning(
            ((row[0], row[3], row[5]) for row in processed_ws.iter_rows(min_row=2, values_only=True)),
            _ledger_rows(wb),
        )
        if partial:
            logger.warning("CN Fund raw processor: %s", partial)

    return HoldingsProcessResult(new_count=new_count, partial_snapshot=partial)


def _ledger_rows(wb):
    """基金交易记录 rows as (基金代码, 交易日期, 操作类型, 交易份额) for the partial-snapshot check."""
    if '基金交易记录' not in wb.sheetnames:
        return ()
    # [0]=交易日期 [1]=基金代码 [3]=操作类型 [5]=交易份额
    return [(r[1], r[0], r[3], r[5]) for r in wb['基金交易记录'].iter_rows(min_row=2, values_only=True)
            if r and len(r) > 5]


def process_all(workbook_path: Path) -> ProcessAllResult:
    """Process both raw transactions and holdings. Entry point for cn_fund_sync."""
    tx = process_raw_transactions(workbook_path)
    hld = process_raw_holdings(workbook_path)
    return ProcessAllResult(new_transactions=tx.new_count, new_holdings=hld.new_count,
                            partial_snapshot=hld.partial_snapshot)
