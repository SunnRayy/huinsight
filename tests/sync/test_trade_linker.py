import pytest

pytestmark = pytest.mark.pipeline

from datetime import datetime, timedelta
from pathlib import Path

import duckdb


# Reader rows dated before IMPORTED_REVIEW_START stay 'verified' (KPI baseline);
# from it they enter the review lifecycle ('pending_window').
_BEFORE_REVIEW_START = datetime(2026, 1, 15, 10, 0)


def _new_conn():
    conn = duckdb.connect(":memory:")
    schema_sql = Path("src/database/schema.sql").read_text(encoding="utf-8")
    conn.execute(schema_sql)
    conn.execute(
        "ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS verification_status VARCHAR(20) DEFAULT 'pending'"
    )
    return conn


def test_link_trade_logs_to_transactions_matches_ambiguous_and_timeout():
    from src.sync.trade_linker import link_trade_logs_to_transactions
    import src.sync.trade_linker as trade_linker_mod

    conn = _new_conn()
    now = datetime.now()
    old_created_at = now - timedelta(days=20)

    # Backdate the feature gate so the timeout logic fires on our old test trade.
    original_feature_date = trade_linker_mod._VERIFICATION_FEATURE_DATE
    trade_linker_mod._VERIFICATION_FEATURE_DATE = datetime(2000, 1, 1)
    try:
        # Unique, clearly best match -> should verify.
        conn.execute(
            """
            INSERT INTO trade_logs (
                log_date, asset_id, action, quantity, price, amount,
                suggestion_source, verification_status, created_at
            ) VALUES (
                ?, 'US_STK_AAPL', 'Buy', 10, 100, 1000,
                'manual', 'pending', ?
            )
            """,
            [now.date(), now],
        )
        aapl_tx_id = conn.execute(
            """
            INSERT INTO transactions (
                transaction_date, asset_id, asset_name, transaction_type,
                quantity, price_unit, amount_gross, source_system
            ) VALUES (
                ?, 'US_STK_AAPL', 'AAPL', 'BUY',
                10, 100, 1000, 'Schwab_CSV'
            )
            RETURNING id
            """,
            [now.date()],
        ).fetchone()[0]

        # Ambiguous candidates -> should stay pending.
        conn.execute(
            """
            INSERT INTO trade_logs (
                log_date, asset_id, action, quantity, price, amount,
                suggestion_source, verification_status, created_at
            ) VALUES (
                ?, 'US_STK_AMBIG', 'Buy', 10, 100, 1000,
                'manual', 'pending', ?
            )
            """,
            [now.date(), now],
        )
        conn.execute(
            """
            INSERT INTO transactions (
                transaction_date, asset_id, asset_name, transaction_type,
                quantity, price_unit, amount_gross, source_system
            ) VALUES
                (?, 'US_STK_AMBIG', 'AMBIG', 'BUY', 10, 100, 1000, 'Schwab_CSV'),
                (?, 'US_STK_AMBIG', 'AMBIG', 'BUY', 10, 100, 1000, 'Schwab_CSV')
            """,
            [now.date(), now.date()],
        )

        # Old pending trade with no match -> should become unmatched after successful sync.
        conn.execute(
            """
            INSERT INTO trade_logs (
                log_date, asset_id, action, quantity, price, amount,
                suggestion_source, verification_status, created_at
            ) VALUES (
                ?, 'US_STK_TIMEOUT', 'Sell', 5, 50, 250,
                'manual', 'pending', ?
            )
            """,
            [(now - timedelta(days=20)).date(), old_created_at],
        )
        conn.execute(
            """
            INSERT INTO sync_audit_reports (
                id, created_at, report_type, integrity_passed, integrity_total,
                reader_counts, warnings, info_messages
            ) VALUES (
                'sync-1', ?, 'sync', 12, 12,
                '{"transactions_synced": 4, "holdings_synced": 10}',
                '[]',
                '["Trade log sync: parsed=1, inserted=1, updated=0, unchanged=0, skipped=0", "Verification sync: verifications=1, grades=1, scored=1"]'
            )
            """,
            [now],
        )

        summary = link_trade_logs_to_transactions(conn)

        rows = conn.execute(
            """
            SELECT asset_id, verification_status, linked_transaction_id
            FROM trade_logs
            ORDER BY asset_id
            """
        ).fetchall()
        by_asset = {row[0]: row[1:] for row in rows}

        # AAPL has suggestion_source='manual' (owner-recorded) → pending_window.
        assert by_asset["US_STK_AAPL"][0] == "pending_window"
        assert by_asset["US_STK_AAPL"][1] == aapl_tx_id
        assert by_asset["US_STK_AMBIG"][0] == "pending"
        assert by_asset["US_STK_AMBIG"][1] is None
        assert by_asset["US_STK_TIMEOUT"][0] == "unmatched"
        assert by_asset["US_STK_TIMEOUT"][1] is None

        assert summary["verified"] == 1
        assert summary["ambiguous"] == 1
        assert summary["unmatched"] == 1
    finally:
        trade_linker_mod._VERIFICATION_FEATURE_DATE = original_feature_date


def test_link_manual_source_fuzzy_match_becomes_pending_window():
    """Manual-source pending row matched by fuzzy pass → pending_window + linked id."""
    from src.sync.trade_linker import link_trade_logs_to_transactions

    conn = _new_conn()
    now = datetime.now()
    conn.execute(
        """
        INSERT INTO trade_logs (
            log_date, asset_id, action, quantity, price, amount,
            suggestion_source, verification_status
        ) VALUES (?, 'US_STK_NVDA', 'Buy', 5, 200, 1000, 'manual', 'pending')
        """,
        [now.date()],
    )
    tx_id = conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, source_system
        ) VALUES (?, 'US_STK_NVDA', 'NVDA', 'BUY', 5, 200, 1000, 'Schwab_CSV')
        RETURNING id
        """,
        [now.date()],
    ).fetchone()[0]

    summary = link_trade_logs_to_transactions(conn)

    row = conn.execute(
        "SELECT verification_status, linked_transaction_id FROM trade_logs WHERE asset_id = 'US_STK_NVDA'"
    ).fetchone()
    assert row[0] == "pending_window", f"manual-source should be pending_window, got {row[0]}"
    assert row[1] == tx_id
    assert summary["verified"] == 1  # counts all promotions regardless of target status


def test_link_imported_source_fuzzy_match_becomes_verified():
    """Imported-source pending row dated before IMPORTED_REVIEW_START → verified + linked id."""
    from src.sync.trade_linker import link_trade_logs_to_transactions

    conn = _new_conn()
    now = _BEFORE_REVIEW_START
    conn.execute(
        """
        INSERT INTO trade_logs (
            log_date, asset_id, action, quantity, price, amount,
            suggestion_source, verification_status
        ) VALUES (?, 'US_STK_AMD', 'Buy', 3, 150, 450, 'imported', 'pending')
        """,
        [now.date()],
    )
    tx_id = conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, source_system
        ) VALUES (?, 'US_STK_AMD', 'AMD', 'BUY', 3, 150, 450, 'Schwab_CSV')
        RETURNING id
        """,
        [now.date()],
    ).fetchone()[0]

    link_trade_logs_to_transactions(conn)

    row = conn.execute(
        "SELECT verification_status, linked_transaction_id FROM trade_logs WHERE asset_id = 'US_STK_AMD'"
    ).fetchone()
    assert row[0] == "verified", f"imported-source should be verified, got {row[0]}"
    assert row[1] == tx_id


def test_link_null_source_pre_linked_first_pass_becomes_verified():
    """NULL-source pre-linked pending row (first pass) dated before IMPORTED_REVIEW_START → verified."""
    from src.sync.trade_linker import link_trade_logs_to_transactions

    conn = _new_conn()
    now = _BEFORE_REVIEW_START
    tx_id = conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, source_system
        ) VALUES (?, 'US_STK_SPY', 'SPY', 'BUY', 10, 500, 5000, 'Schwab_CSV')
        RETURNING id
        """,
        [now.date()],
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO trade_logs (
            log_date, asset_id, action, quantity, price, amount,
            suggestion_source, verification_status, linked_transaction_id
        ) VALUES (?, 'US_STK_SPY', 'Buy', 10, 500, 5000, NULL, 'pending', ?)
        """,
        [now.date(), tx_id],
    )

    link_trade_logs_to_transactions(conn)

    row = conn.execute(
        "SELECT verification_status FROM trade_logs WHERE asset_id = 'US_STK_SPY'"
    ).fetchone()
    assert row[0] == "verified", f"NULL-source pre-linked should be verified, got {row[0]}"


def test_link_manual_source_pre_linked_first_pass_becomes_pending_window():
    """Manual-source pre-linked pending row (first pass) → pending_window."""
    from src.sync.trade_linker import link_trade_logs_to_transactions

    conn = _new_conn()
    now = datetime.now()
    tx_id = conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, source_system
        ) VALUES (?, 'US_STK_QQQ', 'QQQ', 'BUY', 2, 400, 800, 'Schwab_CSV')
        RETURNING id
        """,
        [now.date()],
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO trade_logs (
            log_date, asset_id, action, quantity, price, amount,
            suggestion_source, verification_status, linked_transaction_id
        ) VALUES (?, 'US_STK_QQQ', 'Buy', 2, 400, 800, 'manual', 'pending', ?)
        """,
        [now.date(), tx_id],
    )

    link_trade_logs_to_transactions(conn)

    row = conn.execute(
        "SELECT verification_status FROM trade_logs WHERE asset_id = 'US_STK_QQQ'"
    ).fetchone()
    assert row[0] == "pending_window", f"manual-source pre-linked should be pending_window, got {row[0]}"


def test_link_unmatched_manual_row_re_linked_on_retry():
    """Previously unmatched manual row + matching transaction now present → pending_window."""
    from src.sync.trade_linker import link_trade_logs_to_transactions

    conn = _new_conn()
    now = datetime.now()
    # Seed a row already in 'unmatched' state (linker timed it out previously).
    conn.execute(
        """
        INSERT INTO trade_logs (
            log_date, asset_id, action, quantity, price, amount,
            suggestion_source, verification_status
        ) VALUES (?, 'US_STK_META', 'Buy', 4, 300, 1200, 'manual', 'unmatched')
        """,
        [now.date()],
    )
    # Now a matching transaction is present.
    tx_id = conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, source_system
        ) VALUES (?, 'US_STK_META', 'META', 'BUY', 4, 300, 1200, 'Schwab_CSV')
        RETURNING id
        """,
        [now.date()],
    ).fetchone()[0]

    summary = link_trade_logs_to_transactions(conn)

    row = conn.execute(
        "SELECT verification_status, linked_transaction_id FROM trade_logs WHERE asset_id = 'US_STK_META'"
    ).fetchone()
    assert row[0] == "pending_window", f"re-linked unmatched manual row should be pending_window, got {row[0]}"
    assert row[1] == tx_id
    assert summary["verified"] == 1


def test_link_unmatched_row_stays_unmatched_when_no_candidate():
    """Previously unmatched row with no new candidates stays unmatched — no flip-flop, no error."""
    from src.sync.trade_linker import link_trade_logs_to_transactions

    conn = _new_conn()
    now = datetime.now()
    # Row already unmatched, no transactions available for it.
    conn.execute(
        """
        INSERT INTO trade_logs (
            log_date, asset_id, action, quantity, price, amount,
            suggestion_source, verification_status
        ) VALUES (?, 'US_STK_NOBODY', 'Sell', 1, 50, 50, 'manual', 'unmatched')
        """,
        [now.date()],
    )

    summary = link_trade_logs_to_transactions(conn)

    row = conn.execute(
        "SELECT verification_status, linked_transaction_id FROM trade_logs WHERE asset_id = 'US_STK_NOBODY'"
    ).fetchone()
    # Should remain unmatched — _mark_stale_pending_as_unmatched only targets 'pending',
    # and the fuzzy pass found no candidates.
    assert row[0] == "unmatched", f"should remain unmatched, got {row[0]}"
    assert row[1] is None
    assert summary["no_candidate"] == 1


def test_link_already_scored_row_after_full_replace_reset_becomes_verified():
    """Post-full-replace-reset shape: manual row with existing verdict + pending status
    + NULL linked_transaction_id must be promoted to 'verified' (not 'pending_window').

    _reset_trade_log_links resets verified rows to status='pending' WITHOUT clearing
    verdict/outcome_pct.  When the linker re-matches such a row, it must detect the
    non-NULL verdict and go straight back to 'verified' — not 'pending_window' which
    would leave the row stuck pending-visible forever (score_all_trades only processes
    rows with verdict IS NULL OR outcome_pct IS NULL).
    """
    from src.sync.trade_linker import link_trade_logs_to_transactions

    conn = _new_conn()
    now = datetime.now()

    # Seed the post-reset shape: owner-recorded, verdict already set, outcome_pct set,
    # status reset to 'pending', linked_transaction_id cleared (NULL).
    conn.execute(
        """
        INSERT INTO trade_logs (
            log_date, asset_id, action, quantity, price, amount,
            suggestion_source, verification_status, verdict, outcome_pct,
            linked_transaction_id
        ) VALUES (
            ?, 'US_STK_GOOG', 'Sell', 8, 175, 1400,
            'manual', 'pending', 'good_call', 12.5,
            NULL
        )
        """,
        [now.date()],
    )
    # Matching transaction (re-imported after full replace).
    tx_id = conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, source_system
        ) VALUES (?, 'US_STK_GOOG', 'GOOG', 'SELL', 8, 175, 1400, 'Schwab_CSV')
        RETURNING id
        """,
        [now.date()],
    ).fetchone()[0]

    summary = link_trade_logs_to_transactions(conn)

    row = conn.execute(
        "SELECT verification_status, linked_transaction_id, verdict FROM trade_logs WHERE asset_id = 'US_STK_GOOG'"
    ).fetchone()
    assert row[0] == "verified", (
        f"already-scored row after reset must promote to 'verified', got '{row[0]}'"
    )
    assert row[1] == tx_id, "linked_transaction_id must be set after re-link"
    assert row[2] == "good_call", "verdict must be preserved"
    assert summary["verified"] == 1


def test_backfill_trade_logs_from_transactions_creates_buy_sell_and_skips_operational_types():
    from src.sync.trade_linker import backfill_trade_logs_from_transactions

    conn = _new_conn()
    trade_day = datetime.now().date()

    tx_buy = conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, source_system, is_provisional
        ) VALUES (
            ?, 'US_STK_AAPL', 'AAPL', 'BUY',
            10, 100, 1000, 'Schwab_CSV', FALSE
        )
        RETURNING id
        """,
        [trade_day],
    ).fetchone()[0]
    tx_sell = conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, source_system, is_provisional
        ) VALUES (
            ?, 'US_STK_MSFT', 'MSFT', 'SELL',
            2, 300, 600, 'Schwab_CSV', FALSE
        )
        RETURNING id
        """,
        [trade_day],
    ).fetchone()[0]
    conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, source_system, is_provisional
        ) VALUES
            (?, 'US_STK_TSLA', 'TSLA', 'buy', 1, 180, 180, 'Schwab_CSV', FALSE),
            (?, 'US_STK_SCHD', 'SCHD', 'DIVIDEND', NULL, NULL, 30, 'Schwab_CSV', FALSE),
            (?, 'US_STK_SCHD', 'SCHD', 'FEE', NULL, NULL, 3, 'Schwab_CSV', FALSE),
            (?, 'RSU_AMZN', 'AMZN RSU', 'VEST', 5, 0, 0, 'RSU_Excel', FALSE)
        """,
        [trade_day, trade_day, trade_day, trade_day],
    )

    # Existing decision record near TSLA transaction should block auto-backfill for that tx.
    conn.execute(
        """
        INSERT INTO trade_logs (
            log_date, asset_id, action, amount, suggestion_source, verification_status
        ) VALUES (
            ?, 'US_STK_TSLA', 'Buy', 180, 'manual', 'pending'
        )
        """,
        [trade_day],
    )

    summary = backfill_trade_logs_from_transactions(conn)

    created = conn.execute(
        """
        SELECT asset_id, action, suggestion_source, verification_status, linked_transaction_id
        FROM trade_logs
        WHERE linked_transaction_id IS NOT NULL
        ORDER BY linked_transaction_id
        """
    ).fetchall()

    # Recent imported trades enter the review lifecycle like owner-recorded ones.
    assert created == [
        ("US_STK_AAPL", "Buy", "imported", "pending_window", tx_buy),
        ("US_STK_MSFT", "Sell", "imported", "pending_window", tx_sell),
    ]
    assert summary["inserted"] == 2
    assert summary["skipped_existing"] >= 1
    # DIVIDEND/FEE/VEST are filtered by SQL WHERE clause before the loop,
    # so skipped_type counts only types that enter the loop but fail normalization
    assert summary["skipped_type"] == 0


# ---------------------------------------------------------------------------
# Imported trades from IMPORTED_REVIEW_START enter the review lifecycle (2026-11-08)
# ---------------------------------------------------------------------------

def _insert_tx(conn, day, asset_id, tx_type, source="Gold_Excel"):
    return conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, source_system, is_provisional
        ) VALUES (?, ?, ?, ?, 10, 100, 1000, ?, FALSE)
        RETURNING id
        """,
        [day, asset_id, asset_id, tx_type, source],
    ).fetchone()[0]


def test_link_recent_imported_row_becomes_pending_window():
    """Imported row from IMPORTED_REVIEW_START, relinked after a full-replace reset → pending_window."""
    from src.sync.trade_linker import IMPORTED_REVIEW_START, link_trade_logs_to_transactions

    conn = _new_conn()
    day = IMPORTED_REVIEW_START
    tx_id = _insert_tx(conn, day, "ALTS_Paper_Gold", "BUY")
    conn.execute(
        """
        INSERT INTO trade_logs (log_date, asset_id, action, quantity, price, amount,
                                suggestion_source, verification_status, linked_transaction_id)
        VALUES (?, 'ALTS_Paper_Gold', 'Buy', 10, 100, 1000, 'imported', 'pending', ?)
        """,
        [day, tx_id],
    )

    link_trade_logs_to_transactions(conn)

    status = conn.execute(
        "SELECT verification_status FROM trade_logs WHERE asset_id = 'ALTS_Paper_Gold'"
    ).fetchone()[0]
    assert status == "pending_window"


def test_backfill_old_imported_transaction_stays_verified():
    """A reader trade dated before IMPORTED_REVIEW_START is inserted as 'verified' (KPI baseline)."""
    from src.sync.trade_linker import backfill_trade_logs_from_transactions

    conn = _new_conn()
    _insert_tx(conn, _BEFORE_REVIEW_START.date(), "CN_FUND_900003", "SELL", source="CN_Fund_Excel")

    backfill_trade_logs_from_transactions(conn)

    status = conn.execute(
        "SELECT verification_status FROM trade_logs WHERE asset_id = 'CN_FUND_900003'"
    ).fetchone()[0]
    assert status == "verified"


def test_backfill_reopens_recent_imported_rows_parked_at_verified():
    """Self-heal: recent reader rows stuck verified-without-verdict reopen; old and scored rows don't."""
    from datetime import date as _date
    from src.sync.trade_linker import backfill_trade_logs_from_transactions

    conn = _new_conn()
    recent = _date(2026, 8, 21)
    old = _BEFORE_REVIEW_START.date()
    tx_recent = _insert_tx(conn, recent, "CN_FUND_900004", "BUY", source="CN_Fund_Excel")
    tx_old = _insert_tx(conn, old, "CN_FUND_900008", "SELL", source="CN_Fund_Excel")
    tx_scored = _insert_tx(conn, recent, "CN_FUND_000198", "BUY", source="CN_Fund_Excel")
    conn.execute(
        """
        INSERT INTO trade_logs (log_date, asset_id, action, suggestion_source,
                                verification_status, linked_transaction_id, verdict, verification_result)
        VALUES
            (?, 'CN_FUND_900004', 'Buy',  'imported', 'verified', ?, NULL, NULL),
            (?, 'CN_FUND_900008', 'Sell', 'imported', 'verified', ?, NULL, NULL),
            (?, 'CN_FUND_000198', 'Buy',  'imported', 'verified', ?, 'neutral',
             'auto: price-based verdict at +30d')
        """,
        [recent, tx_recent, old, tx_old, recent, tx_scored],
    )

    summary = backfill_trade_logs_from_transactions(conn)

    rows = dict(conn.execute("SELECT asset_id, verification_status FROM trade_logs").fetchall())
    assert rows == {
        "CN_FUND_900004": "pending_window",
        "CN_FUND_900008": "verified",
        "CN_FUND_000198": "verified",
    }
    assert summary["reader_reopened"] == 1
    assert summary["inserted"] == 0

    # Idempotent: a second run reopens nothing.
    assert backfill_trade_logs_from_transactions(conn)["reader_reopened"] == 0


def test_backfill_trade_logs_copies_currency_from_transaction():
    """Backfilled trade_logs rows must carry normalized currency from transactions."""
    from src.sync.trade_linker import backfill_trade_logs_from_transactions

    conn = _new_conn()
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS currency VARCHAR(10)")
    day = datetime.now().date()
    conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, currency, source_system, is_provisional
        ) VALUES
            (?, 'US_STK_ACME', 'ACME', 'BUY', 10, 50, 500, ' usd ', 'Schwab_CSV', FALSE),
            (?, 'CN_FUND_ACME', 'ACME Fund', 'BUY', 100, 1.5, 150, 'CNY', 'CN_Fund_Excel', FALSE)
        """,
        [day, day],
    )

    summary = backfill_trade_logs_from_transactions(conn)
    assert summary["inserted"] == 2
    rows = dict(conn.execute("SELECT asset_id, currency FROM trade_logs").fetchall())
    assert rows == {"US_STK_ACME": "USD", "CN_FUND_ACME": "CNY"}


def test_link_trade_logs_backfills_null_currency_from_matched_transaction():
    """Linking fills NULL/blank currency from the matched tx without overwriting explicit currency."""
    from src.sync.trade_linker import link_trade_logs_to_transactions

    conn = _new_conn()
    conn.execute("ALTER TABLE trade_logs ADD COLUMN IF NOT EXISTS currency VARCHAR(10)")
    day = datetime.now().date()
    conn.execute(
        """
        INSERT INTO trade_logs (
            log_date, asset_id, action, quantity, price, amount, currency,
            suggestion_source, verification_status
        ) VALUES
            (?, 'HK_STK_ACME', 'Buy', 10, 20, 200, NULL, 'manual', 'pending'),
            (?, 'US_STK_KEEP', 'Buy', 5, 100, 500, 'EUR', 'manual', 'pending')
        """,
        [day, day],
    )
    conn.execute(
        """
        INSERT INTO transactions (
            transaction_date, asset_id, asset_name, transaction_type,
            quantity, price_unit, amount_gross, currency, source_system, is_provisional
        ) VALUES
            (?, 'HK_STK_ACME', 'ACME HK', 'BUY', 10, 20, 200, 'hkd', 'Broker_IBKR', FALSE),
            (?, 'US_STK_KEEP', 'KEEP US', 'BUY', 5, 100, 500, 'USD', 'Broker_IBKR', FALSE)
        """,
        [day, day],
    )

    summary = link_trade_logs_to_transactions(conn)
    assert summary["verified"] == 2
    rows = dict(conn.execute("SELECT asset_id, currency FROM trade_logs").fetchall())
    assert rows == {"HK_STK_ACME": "HKD", "US_STK_KEEP": "EUR"}


def test_link_trade_logs_promotes_judged_unmatched_and_pending_rows_to_verified():
    """B3: any row stuck in pending/unmatched with verdict IS NOT NULL is normalized to verified."""
    from src.sync.trade_linker import link_trade_logs_to_transactions

    conn = _new_conn()
    day = datetime.now().date()
    conn.execute(
        """
        INSERT INTO trade_logs (
            log_date, asset_id, action, suggestion_source, verification_status, verdict
        ) VALUES
            (?, 'US_STK_J1', 'Buy', 'manual', 'unmatched', 'good_call'),
            (?, 'US_STK_J2', 'Sell', 'manual', 'pending', 'regret'),
            (?, 'US_STK_OPEN', 'Buy', 'manual', 'unmatched', NULL)
        """,
        [day, day, day],
    )

    summary = link_trade_logs_to_transactions(conn)
    rows = dict(conn.execute("SELECT asset_id, verification_status FROM trade_logs").fetchall())
    assert rows == {
        "US_STK_J1": "verified",
        "US_STK_J2": "verified",
        "US_STK_OPEN": "unmatched",
    }
    assert summary["verified"] == 2
