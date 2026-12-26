"""The ledgers as an Excel archive (light-web-ledger.md §4). Reads only.

Values only: no cell holds a formula, and text that starts with "=" stays text. The gold and RSU sheets have the
layout of the owner's workbooks, so an archive can go back in through the same reader. Amounts are in the currency
each sheet names; the bank sheets are in CNY, apart from the flows, which keep the currency they were typed in.
"""
from __future__ import annotations

import io
from datetime import date
from typing import Any, Callable, Dict, List, Sequence, Tuple

from src.services.light_ledger.authority import GOLD, RSU
from src.services.light_ledger.clock import app_today
from src.services.light_ledger.errors import invalid
from src.services.light_ledger.ledger import WEB_KEY, held, ledger, unit_cost

SCOPES = {"all": "Huinsight_Ledger_Archive", "gold": "Gold_transactions_archive", "rsu": "RSU_transactions_archive",
          "manual_flows": "Manual_Asset_Flows_archive"}
_GOLD_NAME, _ALL_ACCOUNTS = "纸黄金", "汇总"
_GOLD_TYPES = {"buy": "买入", "sell": "卖出", "interest": "结息"}
_RSU_TYPES = {"vest": "RSU Vest", "rsu_vest": "RSU Vest", "sell": "Sell", "sell_to_cover": "Sell"}
_DIRECTIONS = {"opening": "期初", "in": "转入", "out": "转出"}
_FROM_WEB, _FROM_WORKBOOK = "网页录入", "工作簿"

GOLD_HOLDINGS = ("标的名称", "持有数量", "单位", "平均成本价", "单价", "当前市值", "未实现盈亏", "交易账户")
GOLD_TRADES = ("交易日期", "标的名称", "交易类型", "金额", "数量", "价格", "手续费", "交易账户", "来源")
RSU_TRADES = ("交易日期", "资产名称", "交易类型", "单位", "数量", "单位价格_USD", "总金额_USD", "手续费_USD", "备注",
              "到账金额", "代扣税股数", "来源")
FLOWS = ("流水日期", "资产ID", "资产名称", "方向", "金额", "币种", "备注", "记录时间")
RECONCILIATION = ("资产ID", "资产名称", "期初本金", "累计转入", "累计转出", "净投入", "当前市值", "累计收益", "月度核对状态")
#: Why a return is not stated, in the owner's words.
_REASONS = {"no_balance_since_opening": "期初之后尚无余额", "no_flows": "未记录流水",
            "superseded_by_reader_ledger": "以交易账本为准", "missing_rate": "缺少汇率"}

Row = Sequence[Any]
Sheet = Tuple[str, Sequence[str], List[Row]]


def build_archive_workbook(db, *, scope: str = "all") -> Tuple[bytes, str]:
    """``(xlsx bytes, file name)`` for one of ``SCOPES``."""
    if scope not in SCOPES:
        raise invalid("ERR_INVALID_SCOPE", f"scope must be one of {', '.join(SCOPES)}.", field="scope")
    sheets: List[Sheet] = []
    if scope in ("all", "gold"):
        sheets += _gold_sheets(db)
    if scope in ("all", "rsu"):
        sheets.append(("Transactions", RSU_TRADES, _rsu_trades(db)))
    if scope in ("all", "manual_flows"):
        sheets += _flow_sheets(db)
    return _workbook(sheets), f"{SCOPES[scope]}_{app_today():%Y%m%d}.xlsx"


# ── cells ────────────────────────────────────────────────────────────────────

def _workbook(sheets: Sequence[Sheet]) -> bytes:
    import openpyxl
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    book = openpyxl.Workbook()
    book.remove(book.active)
    for title, header, rows in sheets:
        sheet = book.create_sheet(title)
        for r, row in enumerate([header, *rows], start=1):
            for c, value in enumerate(row, start=1):
                _put(sheet.cell(row=r, column=c), value)
        for c, name in enumerate(header, start=1):
            sheet.cell(row=1, column=c).font = Font(bold=True)
            sheet.column_dimensions[get_column_letter(c)].width = max(12, 2 * len(name) + 4)
        sheet.freeze_panes = "A2"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def _put(cell, value: Any) -> None:
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"                    # openpyxl would make a formula of a memo such as "=B2"
    elif isinstance(value, date):
        cell.number_format = "yyyy-mm-dd"


def _number(value: Any, places: int = 8):
    return None if value is None else round(float(value), places)


def _origin(key: Any) -> str:
    return _FROM_WEB if str(key or "").startswith(WEB_KEY) else _FROM_WORKBOOK


def _trades(db, source: str) -> List[tuple]:
    return db.execute(
        """SELECT transaction_date, asset_id, LOWER(transaction_type), quantity, price_unit, amount_gross,
                  commission_fee, account, memo, bank_receipt, tax_withheld_shares, source_event_key, transaction_type
           FROM transactions WHERE source_system = ? ORDER BY transaction_date, id""", [source]).fetchall()


# ── gold ─────────────────────────────────────────────────────────────────────

def _gold_sheets(db) -> List[Sheet]:
    trades = [(day, _GOLD_NAME, _GOLD_TYPES.get(kind, stored), abs(_number(gross, 2) or 0.0), abs(_number(qty) or 0.0),
               _number(price) or 0.0, _number(fee, 4) or 0.0, account or _ALL_ACCOUNTS, _origin(key))
              for day, _, kind, qty, price, gross, fee, account, _, _, _, key, stored in _trades(db, GOLD)]
    return [("黄金持仓", GOLD_HOLDINGS, [_gold_position(db)]), ("黄金交易记录", GOLD_TRADES, trades)]


def _gold_position(db) -> Row:
    """One row for all accounts: the ledger's grams, at the newest stored price. Sold out: a row of zeros."""
    books = ledger(db, GOLD)
    grams = held(r for rows in books.values() for r in rows)
    if not grams:
        return (_GOLD_NAME, 0, "克", 0, 0, 0, 0, _ALL_ACCOUNTS)
    price, cost = db.execute(
        "SELECT market_price_unit, cost_price_unit FROM holdings WHERE source_system = ? AND is_shadow = FALSE "
        "AND quantity <> 0 ORDER BY snapshot_date DESC LIMIT 1", [GOLD]).fetchone() or (None, None)
    price, cost = _number(price), _number(cost)
    if cost is None and len(books) == 1:
        asset_id, rows = next(iter(books.items()))
        cost = unit_cost(GOLD, asset_id, rows)
    value = None if price is None else round(grams * price, 2)
    gain = None if value is None or cost is None else round(value - grams * cost, 2)
    return (_GOLD_NAME, grams, "克", cost, price, value, gain, _ALL_ACCOUNTS)


# ── RSU ──────────────────────────────────────────────────────────────────────

def rsu_names(db) -> Callable[[str], str]:
    """``asset_id`` -> the name the workbook uses. The reader puts ``RSU_`` in front of what it finds, so the id
    itself must never be written back."""
    from src.services.reader_mappings import load_id_field_maps

    names: Dict[str, str] = {}
    for label, code in load_id_field_maps(db, "rsu").get("asset_name", {}).items():
        names.setdefault(f"RSU_{code}", label)

    def name(asset_id: str) -> str:
        return names.get(asset_id) or (asset_id[4:] if asset_id.startswith("RSU_") else asset_id)

    return name


def _rsu_trades(db) -> List[Row]:
    name = rsu_names(db)
    out: List[Row] = []
    for day, asset, kind, qty, price, gross, fee, _, memo, receipt, withheld, key, stored in _trades(db, RSU):
        sign = 1 if kind in ("vest", "rsu_vest") else -1 if kind.startswith("sell") else None
        qty, gross = _number(qty), _number(gross, 2)
        if sign is not None:
            qty = None if qty is None else sign * abs(qty)
            gross = None if gross is None else sign * abs(gross)
        out.append((day, name(asset), _RSU_TYPES.get(kind, stored), "股", qty, _number(price), gross,
                    abs(_number(fee, 4) or 0.0), memo, _number(receipt, 2), _number(withheld), _origin(key)))
    return out


# ── bank products ────────────────────────────────────────────────────────────

def _flow_sheets(db) -> List[Sheet]:
    from src.services.light_ledger.manual_flows_view import manual_flows_payload

    assets = manual_flows_payload(db)["assets"]
    flows = [(date.fromisoformat(f["flow_date"]), a["asset_id"], a["asset_name"], _DIRECTIONS[f["direction"]],
              f["amount"], f["currency"], f["memo"], f["created_at"][:19]) for a in assets for f in a["flows"]]
    flows.sort(key=lambda row: (row[0], row[1]))
    summary = []
    for a in assets:
        pnl = a["pnl"]
        summary.append((a["asset_id"], a["asset_name"], pnl["opening_amount"], pnl["total_in"], pnl["total_out"],
                        pnl["net_in"], pnl["market_value"], pnl["lifetime_return"], _checked(a)))
    return [("资金流水", FLOWS, flows), ("汇总核对", RECONCILIATION, summary)]


def _checked(asset: Dict[str, Any]) -> str:
    """What the monthly check found, or why there is no result."""
    notes = []
    reason = asset["pnl"]["reason"]
    if reason:
        notes.append(_REASONS.get(reason, reason))
    if asset["anomalies"]:
        notes.append("待核对: " + ", ".join(a["month"] for a in asset["anomalies"]))
    pending = asset["pending_flows"]["pending_flow_count"]
    if pending:
        notes.append(f"{pending} 笔流水晚于最新余额")
    return "; ".join(notes) or "一致"
