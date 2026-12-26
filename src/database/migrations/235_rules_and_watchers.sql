-- V235: Rules, obligations, cash earmarks, asset theses, deviation exemptions, and valuation reviews
-- Retention (AGENTS.md Rule 25): human-entered bounded records only. No per-sync growth.
-- Reversal: drop the five tables, one index, and four sequences, remove V235 from connector.py, schema.sql and schema_version 235.

CREATE SEQUENCE IF NOT EXISTS seq_obligations_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_cash_earmarks_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_deviation_exemptions_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_valuation_reviews_id START 1;

CREATE TABLE IF NOT EXISTS obligations (
    id                    INTEGER PRIMARY KEY DEFAULT nextval('seq_obligations_id'),
    title                 VARCHAR NOT NULL,
    category              VARCHAR NOT NULL CHECK (category IN ('hard_deadline', 'review_calendar', 'standing_order', 'compliance_window', 'system_task')),
    due_date              DATE NOT NULL,
    remind_days_before    INTEGER NOT NULL DEFAULT 14 CHECK (remind_days_before >= 0 AND remind_days_before <= 365),
    status                VARCHAR NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'completed', 'snoozed', 'cancelled')),
    snoozed_until         DATE,
    recurrence_months     INTEGER CHECK (recurrence_months IS NULL OR (recurrence_months >= 1 AND recurrence_months <= 60)),
    recurrence_anchor_day INTEGER CHECK (recurrence_anchor_day IS NULL OR (recurrence_anchor_day >= 1 AND recurrence_anchor_day <= 31)),
    parent_obligation_id  INTEGER,
    asset_id              VARCHAR,
    group_key             VARCHAR,
    rule_bucket           VARCHAR CHECK (rule_bucket IS NULL OR rule_bucket IN ('compliance', 'value', 'ratio', 'liquidity')),
    target_quantity       DECIMAL(20, 8) CHECK (target_quantity IS NULL OR target_quantity >= 0),
    notes                 VARCHAR,
    completed_at          TIMESTAMP,
    created_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (status != 'snoozed' OR snoozed_until IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS cash_earmarks (
    id                 INTEGER PRIMARY KEY DEFAULT nextval('seq_cash_earmarks_id'),
    name               VARCHAR NOT NULL,
    purpose            VARCHAR NOT NULL,
    category           VARCHAR NOT NULL DEFAULT 'deployment_pool' CHECK (category IN ('deployment_pool', 'standing_order', 'tax_reserve', 'major_expense', 'staging_pool', 'other')),
    allocation_mode    VARCHAR NOT NULL CHECK (allocation_mode IN ('fixed_amount', 'linked_asset_amount', 'linked_asset_shares')),
    asset_id           VARCHAR,
    account_label      VARCHAR,
    amount             DECIMAL(20, 2) CHECK (amount IS NULL OR amount > 0),
    currency           VARCHAR CHECK (currency IS NULL OR currency IN ('CNY', 'USD', 'HKD')),
    shares             DECIMAL(20, 8) CHECK (shares IS NULL OR shares > 0),
    status             VARCHAR NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'released', 'spent')),
    deadline_date      DATE,
    obligation_id      INTEGER,
    notes              VARCHAR,
    created_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (
        (allocation_mode = 'fixed_amount' AND asset_id IS NULL AND amount IS NOT NULL AND currency IS NOT NULL AND shares IS NULL)
        OR (allocation_mode = 'linked_asset_amount' AND asset_id IS NOT NULL AND amount IS NOT NULL AND currency IS NOT NULL AND shares IS NULL)
        OR (allocation_mode = 'linked_asset_shares' AND asset_id IS NOT NULL AND shares IS NOT NULL AND amount IS NULL AND currency IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS asset_theses (
    asset_id              VARCHAR PRIMARY KEY,
    thesis_summary        VARCHAR NOT NULL,
    invalidation_criteria VARCHAR NOT NULL,
    exit_plan             VARCHAR,
    rule_bucket           VARCHAR CHECK (rule_bucket IS NULL OR rule_bucket IN ('compliance', 'value', 'ratio', 'liquidity')),
    next_review_date      DATE,
    review_cadence_days   INTEGER CHECK (review_cadence_days IS NULL OR (review_cadence_days >= 7 AND review_cadence_days <= 730)),
    anchor_ticker         VARCHAR,
    source_memo_id        INTEGER,
    status                VARCHAR NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    last_reviewed_at      TIMESTAMP,
    created_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS deviation_exemptions (
    id                  INTEGER PRIMARY KEY DEFAULT nextval('seq_deviation_exemptions_id'),
    asset_class         VARCHAR NOT NULL,
    direction           VARCHAR NOT NULL DEFAULT 'any' CHECK (direction IN ('overweight', 'underweight', 'any')),
    max_exempt_drift_pp DECIMAL(6, 2) CHECK (max_exempt_drift_pp IS NULL OR (max_exempt_drift_pp > 0 AND max_exempt_drift_pp <= 100)),
    reason_code         VARCHAR NOT NULL CHECK (reason_code IN ('dry_powder_deployment', 'emergency_fund_scope', 'compliance_exit_gap', 'earmarked_staging_pool', 'strategic_transition', 'other')),
    reason_note         VARCHAR NOT NULL,
    expires_on          DATE,
    earmark_id          INTEGER,
    obligation_id       INTEGER,
    is_active           BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (max_exempt_drift_pp IS NOT NULL OR expires_on IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS valuation_reviews (
    id                      INTEGER PRIMARY KEY DEFAULT nextval('seq_valuation_reviews_id'),
    asset_id                VARCHAR NOT NULL,
    asset_name              VARCHAR,
    trigger_source          VARCHAR NOT NULL CHECK (trigger_source IN ('valuation_high', 'anchor_invalidated')),
    trigger_metric          VARCHAR,
    trigger_value           DECIMAL(12, 4),
    trigger_percentile      DECIMAL(6, 2),
    ruled_metric            VARCHAR,
    ruled_value             DECIMAL(12, 4),
    ruled_percentile        DECIMAL(6, 2),
    status                  VARCHAR NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'ruled', 'resolved_sold', 'resolved_cooled')),
    ruling                  VARCHAR CHECK (ruling IS NULL OR ruling IN ('hold_overvalued', 'pause_buying', 'start_trim_review')),
    rationale               VARCHAR,
    next_review_date        DATE,
    recheck_percentile_step DECIMAL(5, 2) NOT NULL DEFAULT 5.00 CHECK (recheck_percentile_step >= 1.00 AND recheck_percentile_step <= 30.00),
    opened_at               TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    refreshed_at            TIMESTAMP,
    last_reviewed_at        TIMESTAMP,
    resolved_at             TIMESTAMP,
    CHECK (status != 'ruled' OR (ruling IS NOT NULL AND rationale IS NOT NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_valuation_reviews_one_open
    ON valuation_reviews ((CASE WHEN status = 'open' THEN asset_id END));
