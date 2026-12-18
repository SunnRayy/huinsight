"""Value normalizers and the partial-snapshot check for the CN Fund raw processor.

Pasted cells arrive in whatever shape Excel or a PDF parser left them: fund codes as
numbers (009301 → 9301), dates as ISO strings, a dividend's amount as '--'. These
helpers turn each into the one form the processor compares and writes.
"""
from datetime import datetime, timedelta
from typing import Iterable, Optional

from openpyxl.utils.datetime import from_excel as _xl_to_datetime

from src.sources.cn_platform_events import _code as _six_digit_code

# The ledger's date display (display only; the cell value is a datetime).
DATE_FORMAT = r'yyyy\-mm\-dd\ h:mm:ss'

# Pasted amounts that mean "nothing confirmed" — on a dividend reinvestment they are 0.
_BLANK_AMOUNTS = ('--', '')

# A snapshot window holding fewer than this share of the funds in the last full one is partial.
PARTIAL_SNAPSHOT_RATIO = 0.5


def _code_key(v) -> Optional[str]:
    """A fund code for comparison and output: Excel turns '009301' into 9301 (or 9301.0).

    All-digit codes are zero-padded to 6 digits; anything else is returned stripped.
    """
    if v is None:
        return None
    code = _six_digit_code(v)
    if code is not None:
        return code
    text = str(v).strip()
    return text or None


def _amount_value(mapped_type: Optional[str], v):
    """A dividend reinvestment pasted with no confirmed amount ('--', blank) is amount 0."""
    if mapped_type == '红利再投资' and (v is None or (isinstance(v, str) and v.strip() in _BLANK_AMOUNTS)):
        return 0
    return v


def _amount_key(v) -> Optional[float]:
    if v is None:
        return None
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


def _card_key(v) -> Optional[str]:
    text = ''.join(str(v).split()) if v is not None else ''
    return text or None


def _to_datetime(v) -> Optional[datetime]:
    """Normalize a value to a datetime, handling Excel float serials."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v
    if hasattr(v, 'year'):  # date object
        return datetime(v.year, v.month, v.day)
    if isinstance(v, (int, float)):
        try:
            return _xl_to_datetime(int(v))
        except Exception:
            return None
    if isinstance(v, str):
        text = v.strip()
        try:
            return datetime.fromisoformat(text)  # YYYY-MM-DD, with or without a time
        except ValueError:
            pass
        for fmt in ('%Y/%m/%d %H:%M:%S', '%Y/%m/%d %H:%M', '%Y/%m/%d'):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
    return None


def _to_date(v):
    """Extract a date object from a datetime, date, or Excel float serial."""
    dt = _to_datetime(v)
    return dt.date() if dt is not None else None


def _ledger_direction(op_type) -> int:
    """+1 when a 基金交易记录 操作类型 adds units, -1 when it removes them, 0 when unknown."""
    from src.database.mapping_seeds import CN_FUND_TYPE_MAP_SEED  # lazy, like the hook's map
    return _LEDGER_DIRECTION.get(CN_FUND_TYPE_MAP_SEED.get(str(op_type or '').strip()), 0)


# A fund's units leave (or arrive) through these mapped types; `other` (转换 etc.) has no
# known direction, so it never excuses a fund missing from a snapshot.
_LEDGER_DIRECTION = {
    'buy': 1, 'adjustment_buy': 1, 'transfer_in': 1, 'dividend_reinvest': 1,
    'sell': -1, 'transfer_out': -1,
}

# Units a fund may have left after the ledger's sells and still count as gone (0.01 share grid,
# as STALE_READER_LIQUIDATION_QTY_TOLERANCE in the shadow phase).
LEFT_QTY_TOLERANCE = 0.01


def _as_float(v) -> Optional[float]:
    try:
        return float(v) if v is not None and str(v).strip() not in _BLANK_AMOUNTS else None
    except (TypeError, ValueError):
        return None


def partial_snapshot_warning(rows: Iterable, transactions: Iterable = ()) -> Optional[str]:
    """Warn when the newest 基金持仓汇总 snapshot covers markedly fewer funds than the last full one.

    ``rows`` yields (Asset_ID, Snapshot_Date) or (Asset_ID, Snapshot_Date, Quantity). Snapshots
    are grouped into the reader's windows (``[d - 2 days, d]``, as in
    ``cn_fund_holdings_from_sheet``). Walking oldest to newest, a window is *full* unless it
    holds fewer than ``PARTIAL_SNAPSHOT_RATIO`` of the funds expected from the last full window,
    so two partial snapshots in a row are both caught.

    The expected funds are the last full window's funds minus those the ledger shows fully gone:
    ``transactions`` yields 基金交易记录 rows as (基金代码, 交易日期, 操作类型, 交易份额), and a fund
    whose snapshot quantity plus its later units in minus units out (up to the window being
    judged) is at most ``LEFT_QTY_TOLERANCE`` was sold or converted out, not dropped from the
    paste. After a real sell-off the check therefore clears and the smaller window becomes the
    new baseline (U3). Without quantities or ledger rows no fund is excused.

    The reader keeps only the newest window, so a partial newest snapshot hides every other
    fund. Returns the warning text, or None when the newest window is full.
    """
    by_date: dict = {}
    for row in rows:
        code, snap = _code_key(row[0]), _to_date(row[1])
        qty = _as_float(row[2]) if len(row) > 2 else None
        if code is not None and snap is not None:
            funds = by_date.setdefault(snap, {})
            if qty is None or (code in funds and funds[code] is None):
                funds[code] = None  # a quantity unknown on any row is unknown for the fund
            else:
                funds[code] = funds.get(code, 0.0) + qty
    if not by_date:
        return None

    moves: dict = {}  # fund code -> [(date, signed units)]
    for row in transactions:
        if not row or len(row) < 4:
            continue
        code, day, direction, units = _code_key(row[0]), _to_date(row[1]), _ledger_direction(row[2]), _as_float(row[3])
        if code is not None and day is not None and direction and units:
            moves.setdefault(code, []).append((day, direction * abs(units)))

    windows = []  # newest first: (window end date, {fund code: (quantity or None, snapshot date)})
    dates = sorted(by_date, reverse=True)
    i = 0
    while i < len(dates):
        end, funds = dates[i], {}
        while i < len(dates) and dates[i] >= end - timedelta(days=2):
            for code, qty in by_date[dates[i]].items():
                funds.setdefault(code, (qty, dates[i]))  # newest date in the window wins
            i += 1
        windows.append((end, funds))

    def expected(full, upto):
        """The full window's funds still held at ``upto`` as far as the ledger shows."""
        kept = set()
        for code, (qty, snap) in full[1].items():
            if qty is not None:
                net = sum(u for day, u in moves.get(code, ()) if snap < day <= upto)
                if qty + net <= LEFT_QTY_TOLERANCE:
                    continue
            kept.add(code)
        return kept

    def is_full(window, full):
        return full is None or len(window[1]) >= PARTIAL_SNAPSHOT_RATIO * len(expected(full, window[0]))

    last_full = None
    for window in reversed(windows[1:]):
        if is_full(window, last_full):
            last_full = window
    newest = windows[0]
    if is_full(newest, last_full):
        return None
    missing = sorted(expected(last_full, newest[0]) - set(newest[1]))
    return (
        f"基金持仓汇总: the newest snapshot ({newest[0]}) covers {len(newest[1])} fund(s), "
        f"the last full snapshot ({last_full[0]}) covered {len(last_full[1])}. The reader reads "
        f"only the newest snapshot, so {len(missing)} fund(s) drop out of it: {', '.join(missing)}. "
        "Paste a full holdings snapshot (every card) for that date."
    )
