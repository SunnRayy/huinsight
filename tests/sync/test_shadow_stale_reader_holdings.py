"""Tests for stale reader shadow logic."""

import pytest

pytestmark = pytest.mark.pipeline

from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema
from src.sync.orchestrator import _shadow_stale_reader_holdings


@pytest.fixture
def connector():
    conn = DatabaseConnector(":memory:")
    initialize_schema(conn)
    yield conn
    conn.close()


def test_does_not_shadow_recent_lagging_reader_asset_within_7_days(connector):
    """Lagging reader assets (e.g., QDII T+1/T+2) should stay active."""
    connector.execute(
        """
        INSERT INTO holdings (
            snapshot_date, asset_id, asset_name, asset_type,
            quantity, unit, cost_price_unit, market_price_unit, market_value,
            currency, account, source_system, is_shadow
        ) VALUES
        ('2026-02-27', 'CN_FUND_FRESH', 'Fresh Fund', 'Fund',
         10, 'share', 10, 10, 100, 'CNY', 'CN Fund', 'CN_Fund_Excel', FALSE),
        ('2026-02-26', 'CN_FUND_QDII_LAG', 'Lagging QDII', 'Fund',
         20, 'share', 10, 10, 200, 'CNY', 'CN Fund', 'CN_Fund_Excel', FALSE)
        """
    )
    connector.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, amount_net, commission_fee,
            currency, account, memo, source_system, is_provisional
        ) VALUES
        ('2026-02-20', 'CN_FUND_QDII_LAG', 'Lagging QDII', 'buy',
         20, 10, -200, -200, 0, 'CNY', 'CN Fund', NULL, 'CN_Fund_Excel', FALSE)
        """
    )

    _shadow_stale_reader_holdings(connector)

    qdii_shadow = connector.execute(
        """
        SELECT is_shadow
        FROM holdings
        WHERE asset_id='CN_FUND_QDII_LAG' AND snapshot_date='2026-02-26'
        """
    ).fetchone()[0]
    assert qdii_shadow is False


def test_shadows_fully_liquidated_reader_asset_older_than_7_days(connector):
    """Truly stale and fully liquidated reader asset should be shadowed."""
    connector.execute(
        """
        INSERT INTO holdings (
            snapshot_date, asset_id, asset_name, asset_type,
            quantity, unit, cost_price_unit, market_price_unit, market_value,
            currency, account, source_system, is_shadow
        ) VALUES
        ('2026-02-27', 'CN_FUND_FRESH', 'Fresh Fund', 'Fund',
         10, 'share', 10, 10, 100, 'CNY', 'CN Fund', 'CN_Fund_Excel', FALSE),
        ('2026-02-15', 'CN_FUND_OLD_CLOSED', 'Old Closed Fund', 'Fund',
         30, 'share', 10, 10, 300, 'CNY', 'CN Fund', 'CN_Fund_Excel', FALSE)
        """
    )
    connector.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, amount_net, commission_fee,
            currency, account, memo, source_system, is_provisional
        ) VALUES
        ('2026-02-10', 'CN_FUND_OLD_CLOSED', 'Old Closed Fund', 'buy',
         30, 10, -300, -300, 0, 'CNY', 'CN Fund', NULL, 'CN_Fund_Excel', FALSE),
        ('2026-02-16', 'CN_FUND_OLD_CLOSED', 'Old Closed Fund', 'sell',
         30, 10, 300, 300, 0, 'CNY', 'CN Fund', NULL, 'CN_Fund_Excel', FALSE)
        """
    )

    _shadow_stale_reader_holdings(connector)

    old_shadow = connector.execute(
        """
        SELECT is_shadow
        FROM holdings
        WHERE asset_id='CN_FUND_OLD_CLOSED' AND snapshot_date='2026-02-15'
        """
    ).fetchone()[0]
    assert old_shadow is True



# --- C9: the post-snapshot units out must use up the held quantity ------------------
# Source latest snapshot is 2026-03-01; the candidate row is 2026-02-01 (> 7 days older).

LATEST = "2026-03-01"
OLD = "2026-02-01"


def _holding(conn, asset_id, snapshot_date, qty, source="CN_Fund_Excel"):
    conn.execute(
        """
        INSERT INTO holdings (
            snapshot_date, asset_id, asset_name, asset_type,
            quantity, unit, cost_price_unit, market_price_unit, market_value,
            currency, account, source_system, is_shadow
        ) VALUES (?, ?, 'Placeholder', 'Fund', ?, 'share', 1, 1, ?, 'CNY', 'Acct', ?, FALSE)
        """,
        [snapshot_date, asset_id, qty, qty, source],
    )


def _tx(conn, asset_id, tx_date, tx_type, qty, source="CN_Fund_Excel"):
    conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, amount_net, commission_fee,
            currency, account, memo, source_system, is_provisional
        ) VALUES (?, ?, 'Placeholder', ?, ?, 1, 0, 0, 0, 'CNY', 'Acct', NULL, ?, FALSE)
        """,
        [tx_date, asset_id, tx_type, qty, source],
    )


def _is_shadow(conn, asset_id, snapshot_date=OLD, source="CN_Fund_Excel"):
    return conn.execute(
        "SELECT is_shadow FROM holdings WHERE asset_id = ? AND snapshot_date = ? AND source_system = ?",
        [asset_id, snapshot_date, source],
    ).fetchone()[0]


def _with_fresh_row(conn, source="CN_Fund_Excel"):
    """Another asset at the source's latest date, so OLD is > 7 days behind it."""
    _holding(conn, "FUND_FRESH", LATEST, 10, source)


def test_partial_redemption_after_snapshot_stays_active(connector):
    _with_fresh_row(connector)
    _holding(connector, "FUND_PARTIAL", OLD, 1000)
    _tx(connector, "FUND_PARTIAL", "2026-02-10", "sell", 400)

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "FUND_PARTIAL") is False


def test_full_redemption_in_several_sells_is_shadowed(connector):
    _with_fresh_row(connector)
    _holding(connector, "FUND_FULL", OLD, 1000)
    _tx(connector, "FUND_FULL", "2026-02-05", "sell", 600)
    _tx(connector, "FUND_FULL", "2026-02-12", "sell", 400)

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "FUND_FULL") is True


def test_full_conversion_out_is_shadowed(connector):
    """A CN fund converted out (超级转换-转出 → transfer_out, positive quantity) is sold."""
    _with_fresh_row(connector)
    _holding(connector, "FUND_CONVERTED", OLD, 1000)
    _tx(connector, "FUND_CONVERTED", "2026-02-10", "transfer_out", 1000)
    _tx(connector, "FUND_TARGET", "2026-02-10", "transfer_in", 950)

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "FUND_CONVERTED") is True


def test_partial_conversion_out_stays_active(connector):
    _with_fresh_row(connector)
    _holding(connector, "FUND_HALF_CONVERTED", OLD, 1000)
    _tx(connector, "FUND_HALF_CONVERTED", "2026-02-10", "transfer_out", 500)

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "FUND_HALF_CONVERTED") is False


def test_conversion_out_then_rebuy_stays_active(connector):
    _with_fresh_row(connector)
    _holding(connector, "FUND_REBOUGHT", OLD, 1000)
    _tx(connector, "FUND_REBOUGHT", "2026-02-10", "transfer_out", 1000)
    _tx(connector, "FUND_REBOUGHT", "2026-02-20", "buy", 300)

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "FUND_REBOUGHT") is False


def test_negative_signed_transfer_out_counts_as_liquidation(connector):
    """Schwab stores a transfer_out leg with a negative quantity; the size still counts."""
    _with_fresh_row(connector, "Schwab_CSV")
    _holding(connector, "US_STK_PLACEHOLDER", OLD, 50, "Schwab_CSV")
    _tx(connector, "US_STK_PLACEHOLDER", "2026-02-10", "transfer_out", -50, "Schwab_CSV")

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "US_STK_PLACEHOLDER", source="Schwab_CSV") is True


def test_other_source_sell_does_not_liquidate_this_source_holding(connector):
    """Same asset_id at two brokers: one broker's full sale says nothing about the other."""
    _with_fresh_row(connector, "Schwab_CSV")
    _holding(connector, "US_STK_PLACEHOLDER", OLD, 50, "Schwab_CSV")
    _tx(connector, "US_STK_PLACEHOLDER", "2026-02-10", "sell", 50, "Broker_IBKR")

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "US_STK_PLACEHOLDER", source="Schwab_CSV") is False


@pytest.mark.parametrize(
    "sold, expected_shadow",
    [
        (999.99, True),   # 0.01 left: one rounding unit on the 0.01 share grid → liquidated
        (999.98, False),  # 0.02 left: still held
        (1000.5, True),   # ledger out slightly exceeds the snapshot balance → liquidated
    ],
)
def test_liquidation_tolerance_boundary(connector, sold, expected_shadow):
    _with_fresh_row(connector)
    _holding(connector, "FUND_TOL", OLD, 1000)
    _tx(connector, "FUND_TOL", "2026-02-10", "sell", sold)

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "FUND_TOL") is expected_shadow


@pytest.mark.parametrize(
    "snapshot_date, expected_shadow",
    [
        ("2026-02-22", False),  # exactly 7 days behind the source's latest: not stale yet
        ("2026-02-21", True),   # 8 days behind: stale, and fully sold
    ],
)
def test_staleness_threshold_is_seven_days(connector, snapshot_date, expected_shadow):
    _with_fresh_row(connector)
    _holding(connector, "FUND_AGE", snapshot_date, 100)
    _tx(connector, "FUND_AGE", "2026-02-25", "sell", 100)

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "FUND_AGE", snapshot_date) is expected_shadow


# --- U1: every unit-moving type counts, direction from the type or the sign ---------


@pytest.mark.parametrize("in_type", ["dividend_reinvest", "reinvest_dividend", "interest"])
def test_units_added_after_snapshot_keep_a_partial_holding_active(connector, in_type):
    """1000 held, 50 reinvested after the snapshot, then 1000 redeemed: 50 are still held."""
    _with_fresh_row(connector)
    _holding(connector, "FUND_REINVEST", OLD, 1000)
    _tx(connector, "FUND_REINVEST", "2026-02-05", in_type, 50)
    _tx(connector, "FUND_REINVEST", "2026-02-10", "sell", 1000)

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "FUND_REINVEST") is False


def test_reinvested_units_redeemed_too_is_shadowed(connector):
    _with_fresh_row(connector)
    _holding(connector, "FUND_REINVEST_ALL", OLD, 1000)
    _tx(connector, "FUND_REINVEST_ALL", "2026-02-05", "dividend_reinvest", 50)
    _tx(connector, "FUND_REINVEST_ALL", "2026-02-10", "sell", 1050)

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "FUND_REINVEST_ALL") is True


def test_stock_split_after_snapshot_keeps_a_partial_holding_active(connector):
    """50 held, a 2:1 split adds 50, then 50 sold: 50 are still held."""
    _with_fresh_row(connector, "Schwab_CSV")
    _holding(connector, "US_STK_PLACEHOLDER", OLD, 50, "Schwab_CSV")
    _tx(connector, "US_STK_PLACEHOLDER", "2026-02-05", "stock_split", 50, "Schwab_CSV")
    _tx(connector, "US_STK_PLACEHOLDER", "2026-02-10", "sell", 50, "Schwab_CSV")

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "US_STK_PLACEHOLDER", source="Schwab_CSV") is False


def test_partial_sell_then_rest_converted_out_by_negative_other_is_shadowed(connector):
    """A partial sell, then the rest leaves by a signed `other` row (CN 转换, Schwab Journal)."""
    _with_fresh_row(connector)
    _holding(connector, "FUND_SELL_THEN_CONVERT", OLD, 1000)
    _tx(connector, "FUND_SELL_THEN_CONVERT", "2026-02-05", "sell", 400)
    _tx(connector, "FUND_SELL_THEN_CONVERT", "2026-02-10", "other", -600)

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "FUND_SELL_THEN_CONVERT") is True


def test_journal_out_alone_is_a_liquidation_signal(connector):
    _with_fresh_row(connector, "Schwab_CSV")
    _holding(connector, "US_STK_PLACEHOLDER", OLD, 50, "Schwab_CSV")
    _tx(connector, "US_STK_PLACEHOLDER", "2026-02-10", "other", -50, "Schwab_CSV")

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "US_STK_PLACEHOLDER", source="Schwab_CSV") is True


def test_positive_other_counts_as_units_in(connector):
    """An unsigned `other` row cannot be read as units out: it keeps the row active."""
    _with_fresh_row(connector)
    _holding(connector, "FUND_OTHER_IN", OLD, 1000)
    _tx(connector, "FUND_OTHER_IN", "2026-02-05", "sell", 400)
    _tx(connector, "FUND_OTHER_IN", "2026-02-10", "other", 600)

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "FUND_OTHER_IN") is False


def test_quantityless_other_rows_move_nothing(connector):
    """Cash journals and wires are `other` with no quantity; a full sell still liquidates."""
    _with_fresh_row(connector, "Schwab_CSV")
    _holding(connector, "US_STK_PLACEHOLDER", OLD, 50, "Schwab_CSV")
    _tx(connector, "US_STK_PLACEHOLDER", "2026-02-10", "sell", 50, "Schwab_CSV")
    _tx(connector, "US_STK_PLACEHOLDER", "2026-02-12", "other", 0, "Schwab_CSV")

    _shadow_stale_reader_holdings(connector)

    assert _is_shadow(connector, "US_STK_PLACEHOLDER", source="Schwab_CSV") is True
