"""An invented gold account and two invented RSU tickers, as their workbook readers store them.

Gold: 100 g bought at 500, 2 g of interest, 30 g sold: 72 g. RSU_DEMO: 40 vested at 100, 15 sold: 25 shares.
RSU_GONE: 10 vested and sold. The newest workbook rows are dated 2026-06-10; the ledgers end on 2026-05-20.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from src.services.light_ledger import cutover, web_ledger
from tests.services.light_ledger._fixture import RATE

GOLD, RSU = "Gold_Excel", "RSU_Excel"
PAPER, DEMO, GONE = "ALTS_Paper_Gold", "RSU_DEMO", "RSU_GONE"
CUTOVER = date(2026, 5, 31)
READER_DAY = date(2026, 6, 10)

_TRADES = [
    # source, asset, day, type, qty, price, gross, net, fee: signs as the readers store them (AGENTS.md Rule 26)
    (GOLD, PAPER, "2026-02-02", "buy", 100, 500, 50000, 50000, 0),
    (GOLD, PAPER, "2026-03-20", "interest", 2, 0, 0, 0, 0),
    (GOLD, PAPER, "2026-04-15", "sell", 30, 600, 18000, 17990, 10),
    (RSU, DEMO, "2026-02-20", "vest", 40, 100, 4000, 4000, 0),
    (RSU, DEMO, "2026-05-20", "sell", -15, 120, -1800, -1795, 5),
    (RSU, GONE, "2026-02-20", "vest", 10, 50, 500, 500, 0),
    (RSU, GONE, "2026-03-20", "sell", -10, 60, -600, -600, 0),
]


def never_syncing() -> bool:
    return False


def trade(db, source, asset, day, kind, qty, price, gross, net, fee, key: Optional[str] = None) -> int:
    return db.execute(
        "INSERT INTO transactions (asset_id, asset_name, transaction_date, transaction_type, quantity, price_unit, "
        "amount_gross, amount_net, commission_fee, currency, account, source_system, source_event_key) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Sample account', ?, ?) RETURNING id",
        [asset, asset, day, kind, qty, price, gross, net, fee, "CNY" if source == GOLD else "USD", source, key]
    ).fetchone()[0]


def holding(db, source, asset, day, qty, price, cost, *, shadow=False) -> None:
    native, rate = qty * price, 1 if source == GOLD else RATE
    db.execute(
        "INSERT INTO holdings (snapshot_date, asset_id, asset_name, asset_type, quantity, unit, cost_price_unit, "
        "market_price_unit, market_value, market_value_native, fx_rate, fx_date, currency, account, source_system, "
        "price_source, is_shadow) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Sample account', ?, 'file', ?)",
        [day, asset, "Paper Gold" if source == GOLD else asset,
         "Alternative" if source == GOLD else "Equity Compensation", qty, "克" if source == GOLD else "share", cost,
         price, native * rate, native, rate, None if source == GOLD else day,
         "CNY" if source == GOLD else "USD", source, shadow])


def seed_ledgers(db) -> None:
    for row in _TRADES:
        trade(db, *row)
    for day, shadow in (("2026-06-09", True), (str(READER_DAY), False)):
        holding(db, GOLD, PAPER, day, 72, 610, 500, shadow=shadow)
        holding(db, RSU, DEMO, day, 25, 125, 100, shadow=shadow)
    holding(db, RSU, GONE, "2026-03-01", 10, 55, 50)
    holding(db, RSU, GONE, str(READER_DAY), 0, 55, 50)
    for asset, name in ((PAPER, "Paper Gold"), (DEMO, DEMO), (GONE, GONE)):
        db.execute("INSERT INTO asset_registry (canonical_id, display_name, asset_class) VALUES (?, ?, 'Sample') "
                   "ON CONFLICT DO NOTHING", [asset, name])


def close(db, code: str, day: str, price: float) -> None:
    db.execute("INSERT INTO market_daily (code, date, close, data_source) VALUES (?, ?, ?, 'test')", [code, day, price])


def to_web(db, *sources, day=CUTOVER) -> None:
    for source in sources:
        cutover.cut_over(db, source, {"cutover_date": day.isoformat()}, never_syncing)


def gold(day: str, kind: str = "buy", qty=10, price=600, **extra) -> dict:
    interest = kind == "interest"
    return {"source_system": GOLD, "asset_id": PAPER, "transaction_date": day, "transaction_type": kind,
            "quantity": qty, "unit_price": 0 if interest else price, "gross_amount": 0 if interest else qty * price,
            **extra}


def rsu(day: str, kind: str = "vest", qty=10, price=130, asset=DEMO, **extra) -> dict:
    return {"source_system": RSU, "asset_id": asset, "transaction_date": day, "transaction_type": kind,
            "quantity": qty, "unit_price": price, "gross_amount": qty * price, **extra}


def post(db, body: dict) -> dict:
    return web_ledger.create_entry(db, body, never_syncing)


def put(db, entry_id: int, body: dict) -> dict:
    return web_ledger.update_entry(db, entry_id, body, never_syncing)


def remove(db, entry_id: int) -> dict:
    return web_ledger.delete_entry(db, entry_id, never_syncing)


def tx(db, entry_id: int):
    """(id, day, type, qty, price, gross, net, fee) of the entry's ledger row, or None."""
    row = db.execute(
        "SELECT id, transaction_date, transaction_type, quantity, price_unit, amount_gross, amount_net, "
        "commission_fee FROM transactions WHERE source_event_key = ?", [f"web:{entry_id}"]).fetchone()
    return row and (row[0], row[1], row[2], *(float(v) for v in row[3:]))


def rows(db, source: str, asset: str) -> list:
    """(day, qty, value, shadow) of the asset's holdings rows, newest first."""
    return [(r[0], float(r[1]), None if r[2] is None else float(r[2]), r[3]) for r in db.execute(
        "SELECT snapshot_date, quantity, market_value, is_shadow FROM holdings WHERE source_system = ? "
        "AND asset_id = ? ORDER BY snapshot_date DESC", [source, asset]).fetchall()]


def log(db, tx_id: Optional[int], *, source: Optional[str] = "imported", day="2026-06-05", asset=PAPER, **columns) -> int:
    fields = {"log_date": day, "asset_id": asset, "action": "Buy", "price": 600, "quantity": 10, "amount": 6000,
              "suggestion_source": source, "linked_transaction_id": tx_id, "verification_status": "verified", **columns}
    return db.execute(f"INSERT INTO trade_logs ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)}) "
                      "RETURNING id", list(fields.values())).fetchone()[0]


def one_log(db, log_id: int):
    return db.execute("SELECT linked_transaction_id, log_date, verification_status, CAST(quantity AS DOUBLE), action "
                      "FROM trade_logs WHERE id = ?", [log_id]).fetchone()
