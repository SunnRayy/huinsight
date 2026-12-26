-- V231: Authoritative valuation engine (docs/api-specs/valuation-d1-engine.md). Four new tables.
-- Retention (AGENTS.md Rule 25): history grows by about 1,500 rows a year and is the method's input.
-- Snapshots and anchors hold one row each per series or anchor, overrides one per value typed in.
-- Reversal: remove the four tables, the V231 line in connector.py, their DDL in schema.sql and the
-- schema_version row 231. No other table refers to them.
CREATE TABLE IF NOT EXISTS valuation_d1_history (
    series_key    VARCHAR NOT NULL,          -- csi_000300 … csi_000510, hsi_eniu, hsi_official_month_end, hsi_danjuan
    observed_date DATE NOT NULL,             -- after cleaning and the calendar, never the raw response
    pe_ttm        DECIMAL(10,2) NOT NULL,    -- times
    fetched_at    TIMESTAMP NOT NULL,        -- UTC
    PRIMARY KEY (series_key, observed_date)
);
CREATE TABLE IF NOT EXISTS valuation_d1_snapshots (
    series_key                VARCHAR PRIMARY KEY,   -- a reading key, latest reading only
    as_of_date                DATE,
    window_start              DATE,
    window_end                DATE,
    pe_ttm                    DECIMAL(10,2),
    percentile                DECIMAL(5,2),
    count_le                  INTEGER,
    sample_count              INTEGER,
    actual_years              DECIMAL(4,1),
    first_date                DATE,
    near_decision_lines_json  VARCHAR,
    calendar_diagnostics_json VARCHAR,
    data_source               VARCHAR,
    latest_point_source       VARCHAR,
    gap_missing_days          INTEGER,               -- m of F3, 0 when nothing is missing
    unusable_reason           VARCHAR,               -- series_gap | official_mismatch, kept until a run clears it
    fetched_at                TIMESTAMP,             -- last success, UTC
    status                    VARCHAR NOT NULL,      -- last attempt: ok | partial | failed
    error_code                VARCHAR,
    attempted_at              TIMESTAMP NOT NULL
);
CREATE TABLE IF NOT EXISTS valuation_d1_manual_overrides (
    source_key   VARCHAR NOT NULL,
    as_of_date   DATE NOT NULL,              -- in the key: a new month's value never replaces last month's
    pe_ttm       DECIMAL(10,2) NOT NULL,
    percentile   DECIMAL(5,2) NOT NULL,
    source_label VARCHAR NOT NULL,
    notes        VARCHAR,
    created_at   TIMESTAMP NOT NULL,
    updated_at   TIMESTAMP NOT NULL,
    PRIMARY KEY (source_key, as_of_date)
);
CREATE TABLE IF NOT EXISTS valuation_anchors (
    ticker                 VARCHAR NOT NULL,
    metric                 VARCHAR NOT NULL,
    -- settings: written only by PUT /valuation/anchors
    invalidation_threshold DECIMAL(12,4),
    recovery_threshold     DECIMAL(12,4),
    historical_median      DECIMAL(12,4),
    manual_denominator     DECIMAL(18,4),
    denominator_as_of      DATE,
    notes                  VARCHAR,
    created_at             TIMESTAMP NOT NULL,
    updated_at             TIMESTAMP NOT NULL,
    -- observations: written only by the refresh
    auto_price             DECIMAL(18,4),
    auto_price_date        DATE,
    auto_currency          VARCHAR,
    auto_financial_currency VARCHAR,         -- differs from auto_currency: currency_mismatch
    auto_denominator       DECIMAL(18,4),
    auto_denominator_as_of DATE,
    auto_share_class_ratio INTEGER,
    auto_sec_check         VARCHAR,
    auto_fetched_at        TIMESTAMP,
    auto_status            VARCHAR,
    auto_error_code        VARCHAR,
    auto_attempted_at      TIMESTAMP,
    PRIMARY KEY (ticker, metric)
);
