"""Complete and correct the stored daily closes (BACKLOG B49 + B50; docs/archive/2026-12-14-month-end-prices.md).

Monthly Attribution values each month end at that day's close (``attribution_close.price_at_boundary``),
and other readers of ``market_daily`` count rows as days, so a missing, dividend-adjusted or intraday
"close" gives a wrong figure. Sync step ``P3.c_close_history`` runs :func:`complete_closes`:

- **codes**: market-priced assets (US, RSU, CN fund, gold) held or traded since ``HISTORY_START``, from asset
  ids. Money funds are skipped: their price is 1;
- **source**, one request each: US one batched Yahoo download of closes as traded
  (``yfinance_fetcher.fetch_us_closes``), CN funds the published unit NAV history, gold the SGE Au99.99
  history. Never the paged fund scraper;
- **when**: ``sync_state`` keeps per code the newest date its source returned (``confirmed``). A code is asked
  for again when that date is before the last month end or more than ``REFRESH_DAYS`` old, which also
  replaces a quote stored while the market was open. A code no longer held is asked for only until
  ``TAIL_DAYS`` after its last row or trade;
- **write** (:func:`store_closes`), one transaction per code: archive each changed close in
  ``market_daily_close_archive``, update it, insert missing days, leave the attribution recompute hint for the
  earliest month end whose close was inserted or changed, save the confirmed date.

A stored close the new data cannot explain (US: outside the day's adjusted low to the day's high; others:
more than 10% away) is left and reported; when most of a code's stored days are like that (a split the
source applied, a unit error) the whole code is refused and nothing is written for it.
Non-critical: a failed code keeps its closes and is asked for again at the next sync.

The archive holds one row per code and day, the close before its first correction, so it cannot outgrow
``market_daily`` (AGENTS.md Rule 25). Reversal: copy ``old_close`` and ``old_data_source`` back by code and
date, remove the ``sync_state`` key ``CONFIRMED_KEY``, set the attribution recompute hint.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo

from src.market_data.fetchers.types import DayClose

logger = logging.getLogger(__name__)

HISTORY_START = date(2025, 11, 17)  # the first month end used is 2025-11-30 (the 1-year view)
REFRESH_DAYS = 7
OVERLAP_DAYS = 10       # days before the confirmed date that are read again
TAIL_DAYS = 35          # a sold asset still needs the close of the month end after its last day
MONTH_END_LOOKBACK = 7  # the window of attribution_close.price_at_boundary
BUDGET_SECONDS = 60.0
INSERT_ROWS = 200
CONFIRMED_KEY = "market_close_confirmed_v1"
PRICED_PATTERNS = ("US\\_STK\\_%", "US\\_ETF\\_%", "RSU\\_%", "CN\\_FUND\\_%", "GOLD\\_%", "ALTS\\_Paper\\_Gold")
MONEY_FUND_CLASSES = ("Money Market", "货币市场")
SAME_CLOSE = 1e-5       # relative difference below this is rounding
US_BAND = 0.001
OTHER_BAND = 0.10
MARKET_ZONE = {"us": "America/New_York", "cn_fund": "Asia/Shanghai", "gold": "Asia/Shanghai"}
SOURCE_LABEL = {"us": "yfinance", "cn_fund": "akshare_fund", "gold": "gold_sge"}


@dataclass
class StoreResult:
    inserted: int = 0
    changed: int = 0
    skipped: List[str] = field(default_factory=list)  # days the new data cannot explain
    refused: Optional[str] = None
    recompute_from: Optional[date] = None


@dataclass
class Summary:
    asked: int = 0
    stored: int = 0
    inserted: int = 0
    changed: int = 0
    failed: List[str] = field(default_factory=list)
    refused: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)
    unreached: List[str] = field(default_factory=list)

    @property
    def warnings(self) -> List[str]:
        out = []
        for label, items in (("not downloaded", self.failed),
                             ("refused, stored prices do not match", self.refused),
                             ("days left as stored", self.skipped),
                             ("not reached in time, next sync", self.unreached)):
            if items:
                more = f" (+{len(items) - 5} more)" if len(items) > 5 else ""
                out.append(f"Close history, {label}: {', '.join(items[:5])}{more}")
        return out


def _as_date(v) -> date:
    if isinstance(v, datetime):
        return v.date()
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def market_today(market: str, today: Optional[date] = None) -> date:
    """The market's own calendar date: a bar of that day is not a close yet."""
    return today or datetime.now(ZoneInfo(MARKET_ZONE[market])).date()


def _market(asset_id: str) -> str:
    if asset_id.startswith("CN_FUND_"):
        return "cn_fund"
    return "gold" if asset_id == "ALTS_Paper_Gold" or asset_id.startswith("GOLD_") else "us"


def needed_codes(db, today: date) -> Dict[str, Tuple[str, date]]:
    """``code -> (market, needed through)`` for every market-priced asset held or traded since
    ``HISTORY_START``; a currently held one is needed through ``today``."""
    from src.validation.reader_validator import extract_symbol

    like = " OR ".join("asset_id LIKE ? ESCAPE '\\'" for _ in PRICED_PATTERNS)
    classes = ", ".join("?" * len(MONEY_FUND_CLASSES))
    rows = db.execute(
        f"""
        SELECT asset_id, MAX(day), BOOL_OR(held) FROM (
            SELECT asset_id, snapshot_date AS day, NOT COALESCE(is_shadow, FALSE) AS held
            FROM holdings WHERE quantity > 0 AND (snapshot_date >= ? OR NOT COALESCE(is_shadow, FALSE))
            UNION ALL
            SELECT asset_id, transaction_date, FALSE FROM transactions WHERE transaction_date >= ?
        ) WHERE ({like}) AND asset_id NOT IN (
            SELECT canonical_id FROM asset_registry WHERE asset_class IN ({classes}))
        GROUP BY asset_id
        """, [str(HISTORY_START), str(HISTORY_START), *PRICED_PATTERNS, *MONEY_FUND_CLASSES]).fetchall()
    out: Dict[str, Tuple[str, date]] = {}
    for asset_id, last, held in rows:
        code = extract_symbol(asset_id)
        through = today if held else min(today, _as_date(last) + timedelta(days=TAIL_DAYS))
        known = out.get(code)
        out[code] = (_market(asset_id), max(through, known[1]) if known else through)
    return out


def confirmed_dates(db) -> Dict[str, date]:
    row = db.execute("SELECT value FROM sync_state WHERE key = ?", [CONFIRMED_KEY]).fetchone()
    if not row or not row[0]:
        return {}
    try:
        return {code: date.fromisoformat(day) for code, day in json.loads(row[0]).items()}
    except (ValueError, AttributeError, TypeError):
        logger.warning("close history: unreadable %s, every code is read again", CONFIRMED_KEY)
        return {}


def _save_confirmed(db, code: str, day: date) -> None:
    dates = confirmed_dates(db)
    dates[code] = max(day, dates.get(code, day))
    db.execute(
        """
        INSERT INTO sync_state (key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = EXCLUDED.updated_at
        """, [CONFIRMED_KEY, json.dumps({c: d.isoformat() for c, d in sorted(dates.items())})])


def _due(confirmed: Optional[date], through: date, today: date) -> bool:
    if confirmed is None:
        return True
    if confirmed >= through:
        return False
    month_end = today.replace(day=1) - timedelta(days=1)
    while month_end.weekday() >= 5:  # a weekend month end has no bar of its own
        month_end -= timedelta(days=1)
    return confirmed < min(month_end, through) or (today - confirmed).days > REFRESH_DAYS


def _explained(stored: float, bar: DayClose) -> bool:
    if bar.low is not None and bar.high is not None:
        return bar.low * (1 - US_BAND) <= stored <= bar.high * (1 + US_BAND)
    return abs(stored / bar.close - 1) <= OTHER_BAND


def _recompute_month(touched: Iterable[date], days: Iterable[date], today: date) -> Optional[date]:
    """First day of the earliest month whose end (before ``today``) takes its close from a touched day."""
    touched, days = set(touched), sorted(days)
    if not touched:
        return None
    month = min(touched).replace(day=1)
    while True:
        next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
        month_end = next_month - timedelta(days=1)
        if month_end >= today:
            return None
        used = [d for d in days if month_end - timedelta(days=MONTH_END_LOOKBACK) <= d <= month_end]
        if used and used[-1] in touched:
            return month
        month = next_month


def store_closes(db, code: str, market: str, bars: List[DayClose], *, today: date,
                 insert_from: Optional[date] = None, confirm: bool = True) -> StoreResult:
    """Write one code's closes in one transaction (module docstring). Bars of ``today`` or later are ignored."""
    from src.sync.phases.rsu_restate import _request_attribution_recompute

    result = StoreResult()
    fresh = {b.date: b for b in bars if b.date < today and b.close and b.close > 0}
    if not fresh:
        result.refused = "no closes"
        return result
    stored = {_as_date(d): float(c) for d, c in db.execute(
        "SELECT date, close FROM market_daily WHERE code = ? AND close > 0", [code]).fetchall()}
    common = [d for d in sorted(fresh) if d in stored]
    unexplained = [d for d in common if not _explained(stored[d], fresh[d])]
    if len(unexplained) >= 3 and len(unexplained) * 2 > len(common):
        result.refused = f"{len(unexplained)} of {len(common)} days"
        return result
    result.skipped = [d.isoformat() for d in unexplained]
    skip = set(unexplained)
    change = [d for d in common if d not in skip and abs(stored[d] / fresh[d].close - 1) > SAME_CLOSE
              and round(stored[d], 4) != round(fresh[d].close, 4)]
    insert = [d for d in sorted(fresh) if d not in stored and (insert_from is None or d >= insert_from)]
    source = SOURCE_LABEL[market]
    db.execute("BEGIN TRANSACTION")
    try:
        for day in change:
            close = round(fresh[day].close, 4)
            db.execute(
                "INSERT INTO market_daily_close_archive (code, date, old_close, new_close, old_data_source) "
                "SELECT code, date, close, ?, data_source FROM market_daily WHERE code = ? AND date = ? "
                "ON CONFLICT (code, date) DO NOTHING", [close, code, str(day)])
            db.execute("UPDATE market_daily SET close = ?, data_source = ? WHERE code = ? AND date = ?",
                       [close, source, code, str(day)])
        for i in range(0, len(insert), INSERT_ROWS):  # multi-row: one statement per row took ~5 ms each
            rows = insert[i:i + INSERT_ROWS]
            db.execute(  # ON CONFLICT: a row can exist without a close
                "INSERT INTO market_daily (code, date, close, data_source) VALUES "
                + ", ".join(["(?, ?, ?, ?)"] * len(rows)) +
                " ON CONFLICT (code, date) DO UPDATE SET close = EXCLUDED.close, data_source = EXCLUDED.data_source",
                [v for d in rows for v in (code, str(d), round(fresh[d].close, 4), source)])
        result.recompute_from = _recompute_month([*change, *insert], {*stored, *insert}, today)
        if result.recompute_from:
            _request_attribution_recompute(db, result.recompute_from, by="close_history")
        if confirm:
            _save_confirmed(db, code, max(fresh))
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise
    result.inserted, result.changed = len(insert), len(change)
    return result


def complete_closes(db, *, today: Optional[date] = None, budget: float = BUDGET_SECONDS,
                    fetch_us=None, fetch_cn=None, fetch_gold=None) -> Summary:
    """The sync step. Never raises for a source: failures are named in the summary."""
    from src.market_data.fetchers import akshare_fetcher, gold_fetcher, yfinance_fetcher

    fetch_us = fetch_us or yfinance_fetcher.fetch_us_closes
    fetch_cn = fetch_cn or akshare_fetcher.fetch_nav_closes
    fetch_gold = fetch_gold or gold_fetcher.fetch_gold_closes
    started, out = time.monotonic(), Summary()
    run_day = today or date.today()
    confirmed = confirmed_dates(db)
    due = {code: market for code, (market, through) in sorted(needed_codes(db, run_day).items())
           if _due(confirmed.get(code), through, run_day)}
    out.asked = len(due)

    def start_of(code: str) -> date:
        if code in confirmed:
            return confirmed[code] - timedelta(days=OVERLAP_DAYS)
        row = db.execute("SELECT MIN(date) FROM market_daily WHERE code = ? AND close > 0", [code]).fetchone()
        return min(HISTORY_START, _as_date(row[0])) if row and row[0] else HISTORY_START

    def store(code: str, bars: List[DayClose]) -> None:
        market, start = due[code], start_of(code)
        try:
            res = store_closes(db, code, market, [b for b in bars if b.date >= start],
                               today=market_today(market, today), insert_from=max(start, HISTORY_START))
        except Exception as exc:  # rolled back: the code keeps its closes
            logger.warning("close history: %s not stored", code, exc_info=True)
            out.failed.append(f"{code} ({type(exc).__name__})")
            return
        if res.refused == "no closes":
            out.failed.append(f"{code} (no closes)")
        elif res.refused:
            out.refused.append(f"{code} ({res.refused})")
        else:
            out.stored += 1
            out.inserted += res.inserted
            out.changed += res.changed
            out.skipped.extend(f"{code} {d}" for d in res.skipped)

    us = [c for c, m in due.items() if m == "us"]
    if us:
        try:
            found = fetch_us(us, min(start_of(c) for c in us))
        except Exception as exc:
            logger.warning("close history: US download failed", exc_info=True)
            out.failed.extend(f"{c} ({type(exc).__name__})" for c in us)
        else:
            for code in us:
                store(code, found.get(code) or [])
    others = sorted((c for c, m in due.items() if m != "us"), key=lambda c: (due[c] != "gold", c))
    for code in others:
        if time.monotonic() - started > budget:
            out.unreached.append(code)
            continue
        try:
            bars = fetch_gold() if due[code] == "gold" else fetch_cn(code)
        except Exception as exc:
            logger.warning("close history: %s download failed: %s", code, exc)
            out.failed.append(f"{code} ({type(exc).__name__})")
            continue
        store(code, bars)
    return out
