"""Fixture helpers for the loss-review loop tests (docs/api-specs/loss-review-loop.md).

Synthetic persona funds only (tools/demo_data/persona.yaml: 110020, 9000xx); every price,
quantity and return here is invented. Databases are in-memory, built from schema.sql.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Optional

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.services.verification_config import VerificationConfig
from tests.services.money._fx_helpers import pinned_today_rate

FUND_A = "CN_FUND_110020"
FUND_B = "CN_FUND_900001"
FUND_C = "CN_FUND_900002"
FUND_D = "CN_FUND_900003"

# Pinned config (dataclass defaults): -25 first rung, 10 pp step, 14-day overdue,
# 60-day re-check, 3-day fast staleness — tests never depend on the local YAML.
CFG = VerificationConfig()


def make_db() -> DatabaseConnector:
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    return conn


def patch_fx(monkeypatch) -> None:
    """No network: the scan and the rows read today's rate from the context (pinned 7.2)."""
    pinned_today_rate(monkeypatch, 7.2)


def days_ago(n: int) -> date:
    return date.today() - timedelta(days=n)


def insert_holding(conn, asset_id: str, return_pct: float, *, quantity: float = 1000.0,
                   cost: float = 2.0, snapshot: Optional[date] = None) -> None:
    """One non-shadow CNY holding whose unrealized return is ``return_pct``."""
    snapshot = snapshot or days_ago(1)
    value = round(quantity * cost * (1 + return_pct / 100.0), 2)
    conn.execute(
        """
        INSERT INTO holdings
            (snapshot_date, asset_id, asset_name, quantity, cost_price_unit,
             market_price_unit, market_value, currency, source_system, is_shadow)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'CNY', 'test', FALSE)
        """,
        [snapshot, asset_id, f"Fund {asset_id[-6:]}", quantity, cost,
         value / quantity if quantity else 0.0, value],
    )


def set_return(conn, asset_id: str, return_pct: float, *, quantity: float = 1000.0,
               cost: float = 2.0) -> None:
    value = round(quantity * cost * (1 + return_pct / 100.0), 2)
    conn.execute(
        "UPDATE holdings SET market_value = ?, market_price_unit = ? WHERE asset_id = ?",
        [value, value / quantity, asset_id],
    )


def insert_review(conn, asset_id: str, *, status: str = "open", threshold: float = -25.0,
                  return_pct: float = -30.0, opened_at: Optional[datetime] = None,
                  ruling: Optional[str] = None, ruled_at: Optional[datetime] = None,
                  next_review_date: Optional[date] = None,
                  next_trigger: Optional[float] = None,
                  answers: tuple = (None, None, None)) -> int:
    opened_at = opened_at or datetime.now() - timedelta(days=3)
    if ruling is not None:
        status = "ruled"
        ruled_at = ruled_at or opened_at + timedelta(days=1)
    return int(conn.execute(
        """
        INSERT INTO value_trap_reviews
            (asset_id, asset_name, status, trigger_threshold_pct, unrealized_return_pct,
             opened_at, thesis_restated, falsification_check, would_buy_today, ruling,
             adversarial_ack, next_review_date, last_reviewed_at, last_ruling,
             next_trigger_threshold_pct)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        RETURNING id
        """,
        [asset_id, f"Fund {asset_id[-6:]}", status, threshold, return_pct, opened_at,
         answers[0], answers[1], answers[2], ruling, ruling == "liquidate",
         next_review_date, ruled_at, ruling, next_trigger],
    ).fetchone()[0])


def insert_tx(conn, asset_id: str, on: date, tx_type: str, quantity: float,
              price: float = 2.0) -> None:
    conn.execute(
        """
        INSERT INTO transactions
            (transaction_date, asset_id, asset_name, transaction_type, quantity, price_unit,
             amount_gross, amount_net, currency, source_system)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'CNY', 'test')
        """,
        [on, asset_id, asset_id, tx_type, quantity, price, quantity * price, quantity * price],
    )


def reviews(conn, asset_id: str) -> list[tuple]:
    """(status, trigger_threshold_pct) per review row for an asset, oldest first."""
    return [
        (r[0], float(r[1]))
        for r in conn.execute(
            "SELECT status, trigger_threshold_pct FROM value_trap_reviews "
            "WHERE asset_id = ? ORDER BY id",
            [asset_id],
        ).fetchall()
    ]


def full_row(conn, review_id: int) -> tuple:
    return conn.execute("SELECT * FROM value_trap_reviews WHERE id = ?", [review_id]).fetchone()
