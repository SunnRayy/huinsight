// All shared TypeScript types and interfaces — extracted verbatim from api.ts
// Pure type declarations; no runtime code.

export interface MacroIndicator {
    value: number | null;
    display_value: string;
    zone: string;
    zone_color: string;
}

export interface MarketStatusComposite {
    verdict: string;
    verdict_color: string;
    score: number;
    red_count: number;
    total_count: number;
    sections: {
        equity_macro: number | null;
        gold: number | null;
        crypto: number | null;
    };
}

export interface KPI {
    net_worth: number;
    cash_available?: number;
    pnl_24h: number | null;
    market_pulse: number | null;
    market_pulse_source?: string;
    market_pulse_sentiment: string | null;
    vix?: MacroIndicator | null;
    brent_crude?: MacroIndicator | null;
    us10y?: MacroIndicator | null;
    /** How much of net_worth rests on live prices (null if it could not be computed). */
    price_freshness?: PriceFreshness | null;
    /** Latest holdings snapshot date (YYYY-MM-DD) used for net_worth (B68 #5). */
    snapshot_date?: string | null;
}

export interface PriceFreshness {
    /** fresh | stale (newest live price is old) | unpriced (refresh failed) | none */
    status: 'fresh' | 'stale' | 'unpriced' | 'none';
    unpriced_share: number;
    unpriced_count: number;
    holding_count: number;
    last_price_at: string | null;
}

export interface AuditLog {
    sync_timestamp: string;
    source_system: string;
    target_table: string;
    record_key: string;
    conflict_type: string;
    source_value: string;
    target_value: string;
    resolution: string;
}

export interface AuditSummary {
    total_logs: number;
    last_sync_timestamp: string | null;
    unresolved_conflicts: number;
}

export interface AllocationItem {
    name: string;
    value: number;
    color?: string;
}

export interface CompassSummary {
    /** null in the USD view when a holding has no native amount (`total_net_worth_reason`). */
    total_net_worth: number | null;
    /** null when the active profile sets no target above 0% (`has_targets` false, reason `no_targets`), or unknown in the USD view. */
    drift_index: number | null;
    drift_index_reason?: string;
    /** 0 when `has_targets` is false; null when unknown in the USD view. */
    classes_in_drift: number | null;
    /** B59: false when no class has a target above 0% (new install, empty or zeroed profile). */
    has_targets?: boolean;
    total_classes: number;
    last_sync_date: string;
    last_sync_source: string;
}

export interface AllocationRow {
    asset_class: string;
    current_value: number;
    /** The served reporting currency of `current_value` (field-renames-cny.md row 2). */
    currency: string;
    /** `null` when unknown (USD row without a native amount, or a missing rate); see `current_pct_reason`. */
    current_pct: number | null;
    /** Present only when `current_pct` is unknown: why (`missing_native` | `missing_rate`). */
    current_pct_reason?: string;
    target_pct: number;
    /** `null` when `current_pct` is unknown. */
    drift_pct: number | null;
    tolerance_pct: number;
    status: "within_range" | "over" | "under" | "no_target" | "unknown";  // unknown: the share is unknown in this currency
    /** False when no risk-profile target exists for this class. `target_pct`
     *  and `drift_pct` are then placeholders, not measurements — render "—".
     *  "No target set" and "target is 0%" are different facts; conflating them
     *  is what made a fresh install flag every class as over target. */
    has_target: boolean;
    is_top_level: boolean;
    parent_class: string | null;
    /** English class key, and its Chinese name from taxonomy_classes.name_cn
     *  (null when unset). `asset_class` stays the bilingual display label. */
    class_name?: string;
    class_name_cn?: string | null;
    // Provisional fields — only present when include_pending=true
    provisional_value?: number | null;
    provisional_pct?: number | null;
    /** Net pending-trade delta in the served reporting currency (+ = net Buy). */
    provisional_delta?: number | null;
}

export interface CompassAllocationMeta {
    pending_trade_count: number;
    is_provisional: true;
}

export interface CompassAllocationEnvelope {
    allocation: AllocationRow[];
    meta: CompassAllocationMeta;
}

export interface CompassMarkdown {
    top_level_table: string;
    sub_class_table: string;
    generated_at: string;
}

export interface WealthAsset extends PnlFxFields {
    name: string;
    code: string;
    type: string;
    /** Chinese companion for `type` (taxonomy_classes.name_cn), Program BIL / WS-9. */
    type_cn?: string | null;
    period: string;
    status: string;
    /**
     * invested / pl / pl_native / ret are null for balance-only assets — a reported
     * balance (e.g. a Financial-Summary bond column) whose cost basis is genuinely
     * unknown (no cost, no transactions). The UI renders these as "—" rather than a
     * fabricated ¥0 gain. See src/services/currency.py::is_balance_only_holding.
     */
    invested: number | null;
    cur: number;
    pl: number | null;
    pl_native?: number | null;
    pl_reason?: string | null;
    pnl_currency?: string;
    ret: number | null;
    /**
     * Current-lot unrealized return % — (current_price − avg_lot_cost) / avg_lot_cost × 100.
     * Computed from holdings.cost_price_unit (FIFO weighted avg cost per unit), which IS the
     * current-lot basis.  Same formula as scan_value_traps (Fix 1, 2026-07-10).
     * Null for closed assets, cash equivalents, or assets with no cost data.
     */
    unrealized_current_lots_pct?: number | null;
    /** True when this asset has an open value-trap review (F2.4 badge). */
    open_value_trap_review?: boolean;
    /**
     * True when this row's P&L comes from an owner-entered override rather than a
     * reader ledger (#7). Drives the "Logged" badge and edit-vs-log affordance.
     */
    has_manual_data?: boolean;
    /**
     * True when the owner may log P&L for this asset (#7) — no authoritative
     * reader ledger feeds it, so an override would be honoured rather than
     * superseded. Backend-resolved: do NOT infer it from `pl == null`, which
     * misses the assets that show a real-looking +¥0.00 (bank wealth, pension).
     */
    can_log_manual_pnl?: boolean;
}

export interface WealthOSSummary {
    account_returns?: PerformanceReturns;
    total_lifetime_gain: number | null;
    total_lifetime_gain_reason?: string | null;
    remaining_cost_basis: number | null;
    remaining_cost_basis_reason?: string | null;
    annualized_return: number | null;
    /** What `annualized_return` covers: the fixed assets come in with the toggle on (returns-in-usd.md A8). */
    annualized_return_scope?: 'investment_accounts' | 'investment_accounts_and_fixed_assets';
    annualized_return_reason?: string | null;
    active_asset_count: number;
    total_asset_count: number;
}

export interface HistoryItem {
    name: string;
    value: number;
}

export type RiskMetricBasis = 'measured' | 'model' | null;

export interface RiskMetrics {
    volatility: number | null;
    volatility_status?: string;
    sharpe: number | null;
    sharpe_status?: string;
    var_95: number | null;
    var_95_status?: string;
    beta: number | null;
    div_score: number | null;
    data_points?: number;
    /** Server ISO-8601 UTC computation timestamp (P10 F2). */
    computed_at?: string;
    /** Per-field provenance: 'measured' vs 'model' rule of thumb, or null if metric is null (P10 F2). */
    field_basis?: {
        volatility?: RiskMetricBasis;
        sharpe?: RiskMetricBasis;
        var_95?: RiskMetricBasis;
        beta?: RiskMetricBasis;
        div_score?: RiskMetricBasis;
    };
}

export interface CorrelationMatrixRow {
    asset: string;
    correlations: { [key: string]: CorrelationCell | null };
}

export interface CorrelationCell {
    value: number | null;
    overlap: number;
    low_confidence: boolean;
    /** Share of this pair's return periods whose earlier endpoint was a carried
     *  value rather than a second observation. */
    bridged_share?: number;
}

/** Per-class cadence and recency. window_end is the newest snapshot across ALL
 *  classes, so a slow class can be months stale while the footer reads current. */
export interface CorrelationClassEvidence {
    observations: number;
    median_gap_days: number | null;
    first_observed: string | null;
    last_observed: string | null;
}

export interface StaleClassReaderInfo {
    reader_key: string | null;
    reader_label: string | null;
    last_observed: string;
    age_days: number;
}

export interface RiskCorrelation {
    matrix: CorrelationMatrixRow[];
    assets: string[];
    method: string;
    effective_periods?: number;
    overlap_min?: number;
    overlap_median?: number;
    insufficient_pairs?: number;
    total_pairs?: number;
    /** Exact count of non-null finite off-diagonal pairs in matrix (P10 F2). */
    measured_pairs?: number;
    /** Canonical backend staleness threshold in days (P10 F2). */
    stale_threshold_days?: number;
    /** Stale asset classes mapped to their latest underlying reader (P10 F2). */
    stale_class_readers?: Record<string, StaleClassReaderInfo>;
    window_start?: string;
    window_end?: string;
    min_overlap_periods?: number;
    winsor_p_low?: number;
    winsor_p_high?: number;
    excluded_jump_dates?: string[];
    excluded_jump_points_count?: number;
    excluded_jump_points_by_class?: Record<string, number>;
    clipped_points_by_class?: Record<string, number>;
    clipped_pair_share?: number;
    /** Pandas frequency of the common period grid the returns were measured on
     *  ('D' | 'W-FRI' | 'ME'), chosen from the slowest class's own cadence. */
    grid_frequency?: string;
    grid_label?: string;
    /** Effective lookback. Scales with the grid: a monthly grid cannot produce
     *  8 return periods out of 180 days. */
    window_days?: number;
    bridged_return_share?: number;
    fabricated_returns_suppressed?: number;
    max_intra_period_lag_days?: number;
    mean_intra_period_lag_days?: number;
    class_evidence?: Record<string, CorrelationClassEvidence>;
    /** Correlations are measured on CNY-valued returns in every view ("in CNY terms"). */
    return_basis?: 'CNY';
}

/** total_unrealized_pl is price-based since Program DCY WS-3b (native gain × today's rate). */
export interface PerformanceSummaryResponse extends PnlFxFields {
    net_worth: number;
    total_cost_basis: number;
    total_unrealized_pl: number;
    unrealized_pl_pct: number;
    total_realized_pl: number;
    total_lifetime_pl: number;
    asset_count: number;
    snapshot_date: string;
}

// ── Currency effect (Program DCY; docs/api-specs/fx-effect.md A3–A5) ─────────

export type FxEffectReason =
    | 'missing_rate' | 'missing_native' | 'no_previous_sync_snapshot'
    | 'not_configured' | 'period_not_supported' | 'not_included'
    | 'start_before_history' | 'not_included_unseparable';   // fx-effect.md A10.8

/**
 * Currency effect beside the P&L (fx-effect.md A6): period all only. fx_effect is CNY, positive =
 * gain; null with fx_effect_reason when unknown (another period → period_not_supported; a QDII
 * fund → not_included). A CNY asset is 0. total_including_fx = the row's lifetime P&L + fx_effect.
 */
export interface PnlFxFields {
    fx_effect?: number | null;
    fx_effect_reason?: FxEffectReason | null;
    total_including_fx?: number | null;
}

export type FxEffectPeriod = 'this_month' | 'ytd' | '1y' | 'all' | 'since_last_sync' | 'custom';
export type FxEffectGroupBy = 'total' | 'account' | 'class' | 'asset';
export type FxEffectMethod = 'exact' | 'estimate' | 'mixed';
/**
 * Why price_effect / total_change are null while currency_effect may be known (fx-effect.md A9.16):
 * `balance_only` = monthly balances cannot separate a price move from money paid in or out;
 * `constant_value` = the latest value held constant over the period (insurance, fx-effect.md A10.14).
 */
export type FxPriceReason = 'balance_only' | 'constant_value' | FxEffectReason;

export interface FxRateRef {
    pair: 'USDCNY' | 'HKDCNY';
    /** YYYY-MM-DD of the rate row; null only for a configured fallback recorded by a sync. */
    date: string | null;
    rate: number;
    source: string;
}

export interface FxEffect {
    /** CNY, 2 dp; positive = gain in CNY. */
    currency_effect: number | null;
    /** (V1 − V0 − ΣF) · r1. Null on estimate rows (price_reason balance_only, A9.16). */
    price_effect: number | null;
    /** currency_effect + price_effect (the change in CNY). Null whenever price_effect is. */
    total_change: number | null;
    method: FxEffectMethod | null;
    /** Set when the effect is null. */
    reason: FxEffectReason | null;
    /** Set when price_effect / total_change are null for a reason of their own (estimate rows). */
    price_reason: FxPriceReason | null;
}

export interface FxEffectRow extends FxEffect {
    /** Group key, top class, or asset_id (the remainder row: the group's cash asset id). */
    key: string;
    label: string;
    label_cn: string | null;
    /** Owning group key. */
    group: string;
    /** The row's exposure currency (never the served reporting currency; fx-effect.md A10.1). */
    currency: 'CNY' | 'USD' | 'HKD';
    native_start: number | null;
    native_end: number | null;
    /** Σ F_i, native. */
    net_flows_native: number | null;
    /** V1 · r1, in the served reporting currency (was value_end_cny). */
    value_end: number | null;
    is_remainder: boolean;
}

/** CNY view, period all only (A4); null in the USD view (A10.6, reconciliation_cny_only). */
export interface FxReconciliation {
    /** usd_flow_fx_effect (src/services/pnl/bridge.py), the lifetime bridge's FX line. */
    bridge_fx: number;
    /** Σ exact USD groups' currency effect. */
    exact_groups_currency_effect: number;
    /** Σ F_i · (flow's recorded rate − fx_daily rate). */
    rate_source_difference: number;
    /** exact_groups_currency_effect + bridge_fx − rate_source_difference; |x| ≤ 1 expected. */
    difference: number;
}

/** Units of the served reporting currency per 1 unit of an exposure currency (A10.8). */
export interface FxExposureRate {
    start: number | null;
    end: number | null;
    /** The older leg's date for a cross rate. */
    start_date: string | null;
    end_date: string | null;
    change_pct: number | null;
    /** e.g. ["USDCNY"] or ["HKDCNY", "USDCNY"] */
    legs: string[];
}

export interface FxEffectPairRates {
    start: FxRateRef | null;
    end: FxRateRef | null;
    change_pct: number | null;
}

/** GET /performance/fx-effect */
export interface FxEffectResponse {
    period: FxEffectPeriod;
    from_date: string | null;
    to_date: string;
    reporting_currency: 'CNY' | 'USD';
    rates: Record<'USDCNY' | 'HKDCNY', FxEffectPairRates>;
    /** One entry per exposure currency listed (never the served one). */
    exposure_rates: Partial<Record<'CNY' | 'USD' | 'HKD', FxExposureRate>>;
    /**
     * currency_effect = Σ known groups (missing = group keys whose effect is null);
     * price_effect / total_change = Σ the exact groups only, listed in price_scope (A9.16).
     */
    total: FxEffect & { complete: boolean; missing: string[]; price_scope: string[] };
    /** Empty for group_by=total. */
    rows: FxEffectRow[];
    /** In the served reporting currency (null when the USD value is unknown). */
    not_included: { value: number | null; asset_count: number };
    /** period=all only. */
    reconciliation: FxReconciliation | null;
    /** Config problems, mixed_valuation_rates, reconciliation_gap, … */
    problems: string[];
    computed_at: string;
}

export interface FxEffectMonth {
    /** "2026-10" */
    month: string;
    usd_rate_start: FxRateRef | null;
    usd_rate_end: FxRateRef | null;
    /** Σ known groups, CNY; null when every group is unknown. */
    currency_effect: number | null;
    by_group: Record<string, number | null>;
    method: FxEffectMethod | null;
    /** The current month (to now). */
    partial: boolean;
    /** Workbook "USD Rate" for that month (reference only, D1). */
    workbook_usd_rate: number | null;
    /** (workbook / usd_rate_end − 1) × 100, 2 dp. */
    rate_diff_pct: number | null;
    /** |rate_diff_pct| > workbook_rate_tolerance_pct. */
    rate_diff_flag: boolean;
}

/** GET /performance/fx-effect/series?months=12 (1–60) */
export interface FxEffectSeriesResponse {
    months: number;
    reporting_currency: 'CNY' | 'USD';
    /** Oldest first; the current month last with partial: true. */
    items: FxEffectMonth[];
    problems: string[];
    computed_at: string;
}

export interface GainsAsset extends PnlFxFields {
    asset_id: string;
    name: string;
    top_class: string;
    top_class_cn?: string | null;
    currency: string;
    cost_basis: number;
    market_value: number;
    unrealized_pl: number;
    realized_pl: number;
    pnl_currency?: string;
    unrealized_pl_native?: number;
    realized_pl_native?: number;
    /** Legacy (P&L ÷ remaining cost) — retired from the UI 2026-11-08; use the fields below. */
    return_pct: number;
    /** Unrealized ÷ remaining cost (the loss-review governance definition). */
    unrealized_pct?: number | null;
    /** Lifetime P&L ÷ total invested; all-time view only. */
    lifetime_return_pct?: number | null;
    invested?: number | null;
    xirr_pct?: number | null;
    /** First money in is under a year before the valuation day: the XIRR is still annualized. */
    xirr_under_one_year?: boolean;
}

/** Overview lifetime P&L ↔ Returns investment gain (audit 2026-11-08 issue 6). */
/** /performance/lifetime-bridge (returns-in-usd.md A7): money fields in the served currency R
 *  (`reporting_currency`); renamed from `*_cny` in WS-5c-3 (field-renames-cny.md rows 14-21). */
export interface LifetimeBridgeLine {
    key: 'returns_gain' | 'after_window' | 'to_today' | 'fx' | 'before_window' | 'scope' | 'remainder' | 'unknown_cost';
    label: string;
    amount: number;
}
export interface LifetimeBridgeItem {
    month: string | null;
    amount: number;
    kind: 'money_in_gap' | 'timing' | 'smaller_differences' | 'engine_income';
    net?: number;
    gross?: number;
}
export interface LifetimeBridgeSource {
    group: 'cn' | 'us' | 'rsu' | 'gold' | 'outside';
    label: string;
    overview_lifetime: number;
    returns_gain: number;
    after_window: number;
    to_today: number;
    /** Money in at its dated rates − the same at today's rate. */
    fx_flows: number;
    /** The opening value at its date's rate − at today's rate (0 when the source is in R). */
    fx_opening: number;
    before_window: number;
    remainder: number;
    outside_scope?: number;
    items: LifetimeBridgeItem[] | null;
}
export interface LifetimeBridgeResponse {
    available: boolean;
    reason?: string;
    period_start?: string;
    as_of?: string;
    last_month_end?: string;
    today?: string;
    overview_lifetime?: number;
    returns_gain?: number;
    lines?: LifetimeBridgeLine[];
    by_source?: LifetimeBridgeSource[];
    closing_error?: number;
    unexplained?: number;
    threshold?: number;
    within_threshold?: boolean;
}

export interface GainsResponse {
    total_unrealized_pl: number;
    total_realized_pl: number;
    total_lifetime_pl: number;
    total_cost_basis: number;
    total_market_value: number;
    unrealized_pl_pct: number;
    assets: GainsAsset[];
}

export interface ClassPerformance extends PnlFxFields {
    class_name: string;
    class_name_cn?: string | null;
    market_value: number;
    cost_basis: number;
    unrealized_pl: number;
    realized_pl: number;
    lifetime_pl: number;
    return_pct: number;
    weight_pct: number;
    asset_count: number;
    /** Value of positions with a known cost — the value cost_basis pairs with. */
    costed_market_value?: number;
    /** Value of positions with no cost basis (shown as their own row, P&L "—"). */
    uncosted_market_value?: number;
    uncosted_count?: number;
    uncosted_assets?: UncostedAsset[];
    unrealized_pct?: number | null;
    lifetime_return_pct?: number | null;
    invested?: number | null;
}

export interface UncostedAsset {
    asset_id: string;
    name?: string | null;
    market_value: number;
    reason: string;
}

export interface SubClassPerformance extends PnlFxFields {
    top_class: string;
    sub_class: string;
    top_class_cn?: string | null;
    sub_class_cn?: string | null;
    market_value: number;
    cost_basis: number;
    unrealized_pl: number;
    realized_pl: number;
    lifetime_pl: number;
    return_pct: number;
    weight_pct: number;
    asset_count: number;
    /** Value of positions with a known cost — the value cost_basis pairs with. */
    costed_market_value?: number;
    /** Value of positions with no cost basis (shown as their own row, P&L "—"). */
    uncosted_market_value?: number;
    uncosted_count?: number;
    uncosted_assets?: UncostedAsset[];
    unrealized_pct?: number | null;
    lifetime_return_pct?: number | null;
    invested?: number | null;
}

export interface PerformanceByClassResponse {
    total_market_value: number;
    total_cost_basis: number;
    top_classes: ClassPerformance[];
    sub_classes: SubClassPerformance[];
}

export interface DecisionItemMetadata {
    category?: string;
    tags?: string[];
    asset_class?: string;
    deviation_pct?: number;
    asset_id?: string;
    action?: string;
    amount?: number;
    /** The trade's own currency (`amount` is native); null when unknown. */
    currency?: string | null;
    linked_title?: string | null;
    linked_ref?: string | null;
    effective_source?: string | null;
    reason_excerpt?: string | null;
    [key: string]: unknown;
}

export interface DecisionItem {
    id: string;
    type: 'insight' | 'trade' | 'drift';
    date: string;
    title: string;
    content: string;
    source: string;
    status: string;
    subtype?: string | null;
    display_source?: string | null;
    display_status?: string | null;
    match_status?: string | null;
    verification_status?: 'pending' | 'verified' | 'unmatched' | null;
    origin_ref?: string | null;
    metadata: DecisionItemMetadata;
}

export interface DecisionTimeline {
    items: DecisionItem[];
    summary: {
        total: number;
        adopted: number;
        pending: number;
    };
}

export interface DecisionFunnel {
    total: number;
    adopted: number;
    rejected: number;
    pending: number;
    good_call: number;
    regret: number;
    missed_opportunity: number;
    bullet_dodged: number;
    linked_adopted_trades?: number;
}

export interface LeaderboardSource {
    source: string;
    total: number;
    scored: number;
    good_call: number;
    hit_rate: number;
    avg_outcome_pct: number | null;
}

export interface DecisionPatternSource {
    source: string;
    total: number;
    adopted: number;
    rejected: number;
    pending: number;
    linked_trades?: number;
}

export interface IntelligenceGrowthItem {
    id: string;
    date: string;
    title: string;
    content: string;
    source: string;
    origin_ref: string;
}

export interface IntelligenceRawSection {
    section: string;
    title: string;
    content: string;
    entry_count: number;
}

export interface DecisionIntelligence {
    decision_patterns: {
        funnel: DecisionFunnel;
        leaderboard: LeaderboardSource[];
        sources: DecisionPatternSource[];
    };
    growth_timeline: IntelligenceGrowthItem[];
    raw_sections: IntelligenceRawSection[];
}

export interface StrategyMemo {
    id: number;
    date: string;
    title: string;
    bias: 'defensive' | 'offensive' | 'neutral';
    directives: string[];
    source_file?: string | null;
    content?: string | null;
}

export interface ByDesignDeviation {
    asset_class: string;
    asset_class_cn: string | null;
    drift_pct: number;
    actual_pct: number;
    target_pct: number;
    exemption_id: number;
    reason_code: string;
    reason_note: string;
    expires_on: string | null;
}

export interface DecisionAlert {
    category:
        | 'drift'
        | 'strategy'
        | 'verification'
        | 'trading'
        | 'loss_review'
        | 'data'
        | 'obligation'
        | 'thesis_review'
        | 'exemption'
        | 'valuation_review';
    priority: 'high' | 'medium' | 'low';
    title: string;
    message: string;
    data: Record<string, unknown>;
}
export interface AssetSearchResult {
    asset_id: string;
    display_name: string;
    asset_class: string | null;
    base_currency: string | null;
}

export interface TradeLogEntry {
    id: number;
    log_date: string;
    asset_id: string;
    asset_name: string | null;
    action: 'Buy' | 'Sell';
    price: number | null;
    quantity: number | null;
    amount: number | null;
    currency: string;
    decision_reason: string | null;
    suggestion_source: string;
    linked_memo_id: number | null;
    verification_status: 'pending' | 'verified' | 'unmatched' | null;
    process_notes?: string | null;
}

export interface ProcessChecksResponse {
    id: number;
    process_notes: string | null;
    process_authorized?: boolean | null;
    process_params_ok?: boolean | null;
    process_data_verified?: boolean | null;
    process_checked_at?: string | null;
}

export interface UpdateProcessChecksRequest {
    authorized?: boolean | null;
    params_ok?: boolean | null;
    data_verified?: boolean | null;
    notes?: string | null;
}

export interface CreateTradeRequest {
    log_date: string;
    asset_id: string;
    asset_name?: string;
    action: 'Buy' | 'Sell';
    price?: number;
    quantity?: number;
    amount?: number;
    currency?: string;
    decision_reason?: string;
    memo_id?: number;
}

export interface ActionItem {
    type: 'drift_alert' | 'rsu_vest' | 'pending_decision' | 'verification_due';
    priority: 'high' | 'medium' | 'low';
    title: string;
    subtitle?: string;
    action_url: string;
}

export interface AssetAuditResponse {
    assets: Array<{
        asset_id: string;
        asset_name: string;
        asset_class: string | null;
        tier: string | null;
        source_system: string | null;
        class_name: string | null;
        class_name_cn: string | null;
        parent_class_name: string | null;
        parent_class_name_cn: string | null;
        market_value: number | null;
        market_value_reason?: string;
        market_price: number | null;
        price_currency: string | null;
        price_source: string | null;
        quantity: number | null;
        snapshot_date: string | null;
        is_rebalanceable: boolean;
    }>;
    total: number;
}

// --- Taxonomy Interfaces ---

export interface TaxonomyClass {
    id: number;
    name: string;
    name_cn?: string;
    parent_id?: number | null;
    level: number;
    sort_order: number;
    is_rebalanceable: boolean;
    description?: string;
    children?: TaxonomyClass[];
}

export interface TaxonomyRule {
    id: number;
    rule_type: string;
    pattern: string;
    class_id: number;
    class_name?: string;
    class_name_cn?: string | null;
    tier_id?: string | null;
    tier_name?: string | null;
    priority: number;
    source: string;
}

// --- Risk Profile Interfaces ---

export interface RiskProfile {
    id: number;
    name: string;
    name_en?: string;
    is_active: boolean;
    description?: string;
}

export interface RiskAllocation {
    class_id: number;
    class_name: string;
    class_name_cn?: string | null;
    target_pct: number;
}

// --- Management Interfaces ---

export interface Transaction {
    id: number;
    transaction_date: string;
    asset_id: string;
    asset_name?: string;
    transaction_type: string;
    quantity: number | null;
    price_unit: number | null;
    amount_net: number | null;
    commission_fee: number | null;
    currency: string;
    account: string | null;
    memo: string | null;
    source_system: string;
    verified: boolean;
}

export interface TransactionFilters {
    sources: string[];
    raw_types: string[];
    normalized_types: string[];
    accounts: string[];
}

// === Balance Sheet ===
export interface BalanceSheetSummary {
    latest_snapshot: string | null;
    snapshot_count: number;
    total_rows: number;
    rows: Array<Record<string, any>>;
    /** null in CNY; why the snapshot is unknown in the served currency (every money leaf is then null). */
    currency_reason?: 'missing_native' | 'missing_rate' | 'foreign_column_unpaired' | 'ledger_sibling_unpaired' | 'no_snapshot_date' | null;
    /** Excel aggregates and ratio columns served null in a USD view (names are structure). */
    columns_not_converted?: string[];
    reporting_currency?: 'CNY' | 'USD';
    fx_rate?: number | null;
    fx_as_of?: string | null;
    error?: string;
}

export interface BalanceSheetHistory {
    snapshots: Array<{ snapshot_date: string; items: Array<Record<string, any>>; currency_reason?: 'missing_native' | 'missing_rate' | 'foreign_column_unpaired' | 'ledger_sibling_unpaired' | 'no_snapshot_date' | null }>;
    columns_not_converted?: string[];
    reporting_currency?: 'CNY' | 'USD';
    fx_rate?: number | null;
    fx_as_of?: string | null;
    error?: string;
}

// === Income / Expense ===
export interface IncomeExpenseSummary {
    latest_month: string | null;
    month_count: number;
    total_rows: number;
    rows: Array<Record<string, any>>;
    currency_reason?: 'missing_native' | 'missing_rate' | 'foreign_column_unpaired' | 'ledger_sibling_unpaired' | 'no_snapshot_date' | null;
    columns_not_converted?: string[];
    reporting_currency?: 'CNY' | 'USD';
    fx_rate?: number | null;
    fx_as_of?: string | null;
    error?: string;
}

export interface IncomeExpenseHistory {
    months: Array<{ month: string; items: Array<Record<string, any>>; columns_not_converted?: string[]; currency_reason?: 'missing_native' | 'missing_rate' | 'foreign_column_unpaired' | 'ledger_sibling_unpaired' | 'no_snapshot_date' | null }>;
    columns_not_converted?: string[];
    reporting_currency?: 'CNY' | 'USD';
    fx_rate?: number | null;
    fx_as_of?: string | null;
    error?: string;
}

// === Monte Carlo Projection ===
export interface ProjectionDefaults {
    return_basis?: 'measured' | 'assumption';
    window_start?: string | null;
    window_end?: string | null;
    month_count?: number;
    suggested_return: number | null;
    suggested_volatility: number | null;
    avg_monthly_investment_12m: number;
    avg_monthly_investment_36m: number;
    /** Same run-rate North Star's glide path uses: (net_external_ttm + rsu_retained_ttm) / 12.
     * null when the glide-path run-rate is not "available" (see
     * src/services/north_star_glide.py::_contribution_run_rate). */
    suggested_contribution_run_rate: number | null;
}

export interface ProjectionResult {
    years: number[];
    initial_value?: number;
    percentiles: { p10: number[]; p25: number[]; p50: number[]; p75: number[]; p90: number[] };
    final_value_stats: { mean: number; median: number; std: number; min: number; max: number };
    assumptions: { annual_return: number; annual_volatility: number; annual_contribution: number; num_simulations: number };
    goal_probability?: number;
    goal_target?: number;
}

// === Cash Flow ===
export interface CashFlowAnalysis {
    /** A month unknown in the served currency has null money and a `reason`. */
    monthly: Array<{ month: string; total_income: number | null; total_expense: number | null; net: number | null; reason?: string }>;
    trends: {
        /** null (with `unavailable_reason`) while any month of the window is unknown in the served currency. */
        avg_income: number | null; avg_expense: number | null; avg_net: number | null;
        savings_rate: number | null; months_analyzed: number;
        latest_month?: string; latest_income?: number | null; latest_expense?: number | null;
        unavailable_reason?: string;
    };
    reporting_currency?: 'CNY' | 'USD';
    fx_rate?: number | null;
    fx_as_of?: string | null;
}

export interface CashFlowForecast {
    income_forecast: number[] | null;
    expense_forecast: number[] | null;
    net_forecast: number[] | null;
    months: number;
    historical_months?: number;
    methods?: { income: string | null; expense: string | null };
    /** null in CNY; why the three arrays are null in the served currency. */
    forecast_reason?: string | null;
    reporting_currency?: 'CNY' | 'USD';
    fx_rate?: number | null;
    fx_as_of?: string | null;
    error?: string;
}

// === Goals ===
// `current_amount` / `monthly_contribution` (top-level) are LEGACY — static
// columns written once at goal creation, kept for backward compatibility
// only. NOT authoritative. Use `live` for display/PROGRESS/probability —
// the single source of truth also used by the "Your Path" tab (fixes the
// owner-reported "Goals card disagrees with Your Path" defect, 2026-07-26).
export interface GoalLive {
    /** Liquid net worth in the SERVED currency; null (with `current_amount_reason`) when unknown in it. */
    current_amount: number | null;
    current_amount_reason?: string | null;
    monthly_contribution: number | null; // null when run-rate unavailable — never fabricated as 0
    run_rate_status: string;
}

/** The goal's own currency (G); HKD goals are not allowed (goals-target-currency.md G1). */
export type GoalCurrency = 'CNY' | 'USD';

export interface Goal {
    id: number;
    name: string;
    target_amount: number;
    target_date: string;
    current_amount: number;
    monthly_contribution: number;
    goal_type: string;
    status: string;
    notes: string | null;
    created_at: string | null;
    months_remaining: number;
    live: GoalLive;
    /** G: `target_amount` is in this currency, as typed (G2). */
    target_currency: GoalCurrency;
    /** `target_amount` at today's rate in the served currency; identity when G = R. null with `target_in_view_reason`. */
    target_in_view: number | null;
    target_in_view_reason?: string | null;
    /** 100 x liquid net worth in G / `target_amount`, computed by the backend (G3). Not clamped. */
    progress_pct: number | null;
    progress_reason?: string | null;
    evaluation_currency?: GoalCurrency;
    amounts_rate_basis?: 'today';
    return_currency?: GoalCurrency;
}

export interface GoalCreate {
    name: string;
    target_amount: number;
    target_date: string;
    current_amount?: number;
    monthly_contribution?: number;
    goal_type?: string;
    notes?: string;
    /** G2: the currency `target_amount` is typed in (the form defaults it to the view currency). */
    target_currency?: GoalCurrency;
}

// PUT /analytics/goals/{id} — deliberately excludes current_amount /
// monthly_contribution (live-derived, not editable; see Goal docstring
// in src/financial_analysis/goals.py).
export interface GoalUpdate {
    name?: string;
    target_amount?: number;
    target_date?: string;
    goal_type?: string;
    status?: string;
    notes?: string;
    /** G2: changing it needs the new `target_amount` in the same request. */
    target_currency?: GoalCurrency;
}

// === Performance Returns ===
export interface FlowCoverageStatus {
    in_progress?: boolean;
    frozen_end: string | null;
    coverage_end: string | null;
    next_month: string | null;
    blockers: Array<{ code: 'fs_month_missing' | 'source_data_behind' | 'cn_web_list_missing' |
        'ibkr_cash_transactions_missing' | 'fx_unavailable' | 'fs_value_check' | 'open_reviews';
        source?: string; latest_date?: string | null; count?: number; action_hint?: string }>;
    /** TTFund activity known through this day; records say whether it is sourced (CLI pull) or attested. */
    cn_coverage?: { through: string | null; records: TtfundCoverageRecord[] };
    /** P10 Month-end data (returns-owner-actions.md "Month-end data"). Null without a Returns source row. */
    month_end?: MonthEndData | null;
}

export type MonthEndState = 'reviewed' | 'included' | 'waiting' | 'queued' | 'in_progress';

export interface MonthEndInput {
    code: 'fs_row' | 'ttfund' | 'source' | 'reviews' | 'fs_value_check' | 'ibkr_cash_transactions' | 'fx';
    done: boolean;
    /** Display name of a reader source (code `source`). */
    source?: string;
    source_system?: string;
    latest_date?: string | null;
    needed_through?: string;
    count?: number;
    /** `upload_reader:<key>` | `confirm_no_activity` | `confirm_reviews` (TTFund uses `upload_reader:cn_fund` since 12-04). */
    action: string;
    /** For `confirm_no_activity`: the flow-review key to confirm as `internal`. */
    event_key?: string;
    /** For `confirm_no_activity`: the upload reader key, the alternative to confirming. */
    upload?: string;
    /** `ttfund` only: what proved TTFund trades through the month end (null when not done). */
    evidence?: 'holdings_check' | 'web_list' | 'cli_pull' | 'owner_attestation' | null;
    /** `ttfund` only: the CN Funds workbook units check; null without two full holdings pastes. */
    units_check?: TtfundUnitsCheck | null;
}

/** returns-owner-actions.md "TTFund from the CN Funds workbook". */
export interface TtfundUnitsCheck {
    through: string;
    checked_from: string | null;
    ok: boolean;
    funds: number;
    mismatches: {
        fund_code: string; fund_name: string | null; since: string | null; units_before: number;
        units_after: number; recorded_change: number; gap: number; money_fund: boolean;
    }[];
}

export interface MonthEndMonth {
    month: string;
    end: string;
    state: MonthEndState;
    overdue?: boolean;
    overdue_after?: string;
    done?: number;
    total?: number;
    inputs?: MonthEndInput[];
}

export interface MonthEndData {
    reviewed_through: string | null;
    included_through: string;
    months: MonthEndMonth[];
}

export interface TtfundCoverageRecord {
    from: string;
    to: string;
    basis: 'cli_pull' | 'owner_attestation' | 'holdings_check';
    recorded_at: string | null;
}

export interface TwrRereviewChange {
    flow_id: string;
    change: 'added' | 'removed' | 'changed';
    fields?: string[];
    event_date: string;
    source: string;
    before_cny: number | null;
    after_cny: number | null;
    before_status?: string;
    after_status?: string;
}

export interface TwrRereviewPreview {
    available: boolean;
    reason?: string;
    frozen_end?: string;
    workbook?: string;
    changes?: TwrRereviewChange[];
    evidence_text_changes?: number;
    net_change_cny?: number;
    history_changed_since_review?: boolean;
    needs_review?: boolean;
}

export interface ReturnsInputsState {
    coverage?: FlowCoverageStatus;
    /** Locked-month records the uploaded funding workbook would change; null = unknown. */
    corrections: number | null;
    /** Financial Summary values in reviewed months changed after the review. */
    history_changed_since_review?: boolean;
    /** corrections > 0 or history_changed_since_review: the Reviewed history line asks for a look. */
    needs_review?: boolean;
}

export interface ReturnsOwnerResult {
    status?: string;
    coverage?: { coverage_end?: string | null };
    covered_from?: string;
    covered_to?: string;
    trades_in_range?: number;
    imported_events?: number;
    archived_rows?: number;
    sync_log_id?: number | null;
}

export interface FlowReviewItem {
    event_key: string;
    event_date: string;
    source: string;
    reason: string;
    amount?: number | null;
    currency?: string;
    latest_date?: string | null;   // source data end, for "upload a newer file" items
    column?: string;               // Financial Summary column, for fs_* checks
    estimate_cny?: number | null;  // reader-estimated month-end position, for fs_zero_with_position
    previous_value?: number | null;
}

export interface FlowReviewDecision {
    decision: 'external_in' | 'external_out' | 'internal' | 'manual';
    amount_cny?: number;
}

export interface PerformanceReturns {
    coverage_status?: FlowCoverageStatus;
    /** Locked-month records the uploaded funding workbook would change (confirmed in Data Sources). */
    locked_history_corrections?: number | null;
    account_series?: Array<{ date: string; value: number; invested: number }>;
    /** Today's investment-account value after the last confirmed month-end; drawn only, never in TWR/XIRR
     *  (docs/api-specs/returns-latest-point.md). Null when the readers are not newer than twr_as_of. */
    latest_point?: {
        date: string; value: number | null; value_reason?: string; invested: number | null; invested_reason?: string;
        source: 'readers';
    } | null;
    /** investment_accounts − excluded_from_net_worth + Σ outside = net_worth (the Dashboard figure, same switch). */
    scope_reconciliation?: {
        investment_accounts: number | null; investment_accounts_reason?: string;
        excluded_from_net_worth: number | null; excluded_from_net_worth_reason?: string;
        outside: Array<{ asset_class: string; asset_class_cn?: string | null; value: number | null; value_reason?: string }>;
        net_worth: number | null; net_worth_reason?: string;
        include_non_rebalanceable: boolean;
    } | null;
    twr_cumulative: number | null;
    twr_ytd: number | null;
    twr_1y: number | null;
    twr_quality?: 'estimated' | 'unavailable';
    twr_review_state?: 'candidate' | 'reviewed' | null;
    twr_unavailable_reason?: string | null;
    /** USD view only: the earliest date of the window with no stored rate (returns-in-usd.md A1.4). */
    missing_rate_from?: string | null;
    investment_bridge?: {
        period_start: string;
        period_end: string;
        opening_value: number;
        net_external_flow: number;
        investment_gain: number;
        closing_value: number;
    } | null;
    twr_scope?: 'investment_accounts' | null;
    twr_as_of?: string | null;
    twr_period_start?: string | null;
    twr_ytd_start?: string | null;
    twr_1y_start?: string | null;
    twr_method?: string | null;
    mwr_xirr: number | null;
    mwr_quality?: 'estimated' | 'unavailable';
    mwr_scope?: 'investment_accounts' | null;
    mwr_period_start?: string | null;
    mwr_as_of?: string | null;
    mwr_review_state?: 'candidate' | 'reviewed' | null;
    mwr_solver_status?: string | null;
    error?: string;
}

export type PerformancePeriod = 'all_time' | 'last_36m' | 'last_12m';

// === Attribution ===
export interface AttributionResult {
    portfolio_return: number;
    benchmark_return: number;
    excess_return: number;
    total_allocation_effect: number;
    total_selection_effect: number;
    total_interaction_effect: number;
    classes: Array<{
        class: string;
        portfolio_weight: number; benchmark_weight: number;
        portfolio_return: number; benchmark_return: number;
        allocation_effect: number; selection_effect: number;
        interaction_effect: number; total_effect: number;
    }>;
}

// === Risk Metrics (Performance) ===
export interface PerformanceRiskMetrics {
    max_drawdown: number | null;
    sharpe_ratio: number | null;
    sortino_ratio: number | null;
    calmar_ratio: number | null;
    volatility_annual: number | null;
    total_return: number | null;
    data_points: number;
    error?: string;
}

// === Market Regime ===
export interface MarketRegime {
    trend: string;
    volatility_level: string;
    volatility_30d: number | null;
    drawdown_pct: number | null;
    ma50: number | null;
    ma200: number | null;
    ma_signal: string;
    momentum_3m_pct?: number;
    score: number;
    data_points: number;
    benchmark_symbol: string;
    error?: string;
}

export interface SyncChangelogEvent {
    kind: 'warning' | 'case' | 'info';
    title: string;
    detail: string;
    date: string;
    ts: string;
}

export interface IntegrityGroupedItem {
    cat: string;
    pass: number;
    total: number;
    fails: Array<{ name: string; actual: string; thr: string; details: string }>;
}

export interface SourceReconciliationRow {
    source: string;
    db_count: number;
    db_value: number;
    prior_count: number | null;
    prior_value: number | null;
    count_delta: number | null;
    value_delta_pct: number | null;
    status: 'ok' | 'warning' | 'missing';
    last_sync: string;
}

export interface PortfolioAuditSummary extends AuditLiveEnvelope {
    last_sync_timestamp: string | null;
    integrity: { passed: number; total: number; all_passed: boolean } | null; // null: the checks could not run
    integrity_grouped: IntegrityGroupedItem[];
    open_anomalies: number | null;
    reader_warnings: number;
    legacy_influence_cases: number;
    global_health: Array<{ key: string; label: string; status: 'ok' | 'warning' | 'review' | 'unknown' }>;
    asset_classes: Array<{
        class_name: string;
        class_name_cn?: string | null;
        current_value: number | null;
        /** Present only when `current_value` is null: "missing_native" | "missing_rate". */
        current_value_reason?: string;
        status: 'healthy' | 'warning' | 'review';
        source_signal_summary: Array<{ source_system: string; asset_count: number }>;
        open_case_count: number;
    }>;
    source_strip: Array<{ source_system: string; flagged_asset_count: number }>;
    sync_changelog: SyncChangelogEvent[];
    source_reconciliation: SourceReconciliationRow[];
    /** Stored sync records, CNY in every view (T9.2). */
    cny_by_design_fields?: string[];
}

export interface SourceGroupAsset {
    asset_id: string;
    display_name?: string;
    status: string;
    last_activity?: string | null;
    primary_signal: string;
    market_value?: number | null;
    market_value_reason?: string;
    /** Currency of `market_value` (the served currency); `currency` stays the asset's own. */
    value_currency?: 'CNY' | 'USD';
    quantity?: number | null;
    currency?: string;
    legacy_influence?: boolean;
    value_issue?: boolean;
    open_case_url?: string;
    open_tx_url?: string;
    open_run_url?: string;
}

export interface SourceGroupSummary {
    group_type: 'reader_sources' | 'legacy_influence' | 'derived_secondary';
    source_system: string;
    status: string;
    asset_count: number;
    flagged_asset_count: number;
    latest_activity: string | null;
    assets: SourceGroupAsset[];
}

export interface AssetClassInvestigation extends AuditLiveEnvelope {
    class_name: string;
    class_name_cn?: string | null;
    total_value: number | null;
    total_value_reason?: string;
    active_assets: number;
    open_cases: number;
    groups: SourceGroupSummary[];
}

export interface SourceTraceEvent {
    timestamp: string | null;
    evidence_type: string;
    source_system: string;
    description: string;
    /** Currency of the amount the description quotes: a transaction's own, "CNY" for a snapshot, null for a run. */
    currency?: string | null;
}

export interface AssetCaseFile extends AuditLiveEnvelope {
    asset_id: string;
    display_name: string;
    breadcrumb: { portfolio: string; asset_class: string; asset: string };
    severity: string;
    current_state: {
        active_source: string;
        active_shadow_status: boolean;
        current_quantity: number;
        current_market_value: number | null;
        current_market_value_reason?: string;
        value_currency?: 'CNY' | 'USD';
        last_snapshot_date: string | null;
    };
    authority_context: {
        expected_authority_source: string;
        competing_sources: string[];
        legacy_influence_flag: boolean;
        shadow_conflict_flag: boolean;
    };
    signals: string[];
    source_trace: SourceTraceEvent[];
    evidence_counts: { transactions: number; snapshots: number; sync_runs: number };
    quick_actions: { transactions: string; sync_history: string };
}

export interface SyncHistoryRun {
    id: string;
    timestamp: string | null;
    type: string;
    net_worth_delta: number;
    integrity_result: string;
    /** "ok" | "degraded" (advisory-only failures) | "failed" (≥1 blocking failure) */
    integrity_status: 'ok' | 'degraded' | 'failed';
    /** Number of blocking checks that failed (0 when status is ok or degraded). */
    blocking_failed: number;
    warning_count: number;
    sources_affected: string[];
    alert: boolean;
    is_no_change: boolean;
    /** Who started the sync (A8): from the run's sync_metrics_log trigger; "unknown" when it recorded none. */
    started_by?: 'owner' | 'agent' | 'unknown';
}

export interface SyncHistoryDetail {
    id: string;
    timestamp: string | null;
    type: string;
    net_worth_before: number;
    net_worth_after: number;
    net_worth_delta: number;
    integrity_result: string;
    /** "ok" | "degraded" (advisory-only failures) | "failed" (≥1 blocking failure) */
    integrity_status: 'ok' | 'degraded' | 'failed';
    /** Number of blocking checks that failed (0 when status is ok or degraded). */
    blocking_failed: number;
    by_source_before: Record<string, any>;
    by_source_after: Record<string, any>;
    reader_counts: Record<string, any>;
    warnings: string[];
    info_messages: string[];
    integrity_checks: any[];
    sources_affected?: string[];
    alert: boolean;
    is_no_change: boolean;
    /** Per-phase step results; null for runs persisted before step tracking (A3b). */
    steps?: PipelineStepResult[] | null;
}

// ── Pipeline status panel (A3b) — contract: docs/api-specs/operations-pipeline.md ──

export interface PipelinePhase {
    phase_id: string;            // "P0".."P8"
    name: string;
    description: string;
    tables_read: string[];
    tables_written: string[];
}

export interface PipelineStepResult {
    phase_id: string;            // "P0".."P8"
    name: string;
    status: 'ok' | 'failed';
    duration_ms: number;
    error: string | null;
}

export interface PipelineLastRun {
    id: string;
    timestamp: string;
    integrity_result: string;    // "13/14"
    integrity_status: 'ok' | 'degraded' | 'failed';
    net_worth_after: number | null;
    net_worth_change_pct: number | null;
    warning_count: number;
    alert: boolean;
    is_no_change: boolean;
    /** null for runs persisted before the steps column existed. */
    steps: PipelineStepResult[] | null;
}

export interface SourceFreshness {
    source_system: string;
    display_name: string;
    active_assets: number;
    latest_snapshot: string;     // "YYYY-MM-DD"
    snapshot_age_days: number;
    total_value: number | null;
    total_value_reason?: string;
    last_price_refresh: string | null;
    price_refreshed_assets: number;
    staleness: 'fresh' | 'aging' | 'stale';
}

export interface PipelineStatusResponse extends AuditLiveEnvelope {
    phases: PipelinePhase[];
    last_run: PipelineLastRun | null;
    sources: SourceFreshness[];
    generated_at: string;
    /** Stored sync record, CNY in every view (T9.2). */
    cny_by_design_fields?: string[];
}

export interface SentimentIndicator {
    indicator_key: string;
    section: string;
    indicator_name: string;
    value: number | null;
    display_value: string;
    zone: string;
    zone_color: string;
    description: string;
    /** ISO timestamp of when this value was last successfully fetched. */
    updated_at?: string | null;
    /** True when the displayed value is from a prior good fetch; live refresh failed. */
    is_stale?: boolean;
    /** ISO timestamp of the last refresh attempt (whether it succeeded or not). */
    last_refresh_attempt?: string | null;
    /** Human-readable error from the last failed fetch attempt. */
    error_detail?: string | null;
}

export interface SentimentResponse {
    last_updated: string | null;
    indicators: SentimentIndicator[];
}

// --- Audit & Sync (V2) Interfaces ---

export interface IntegrityCheck {
    name: string;
    passed: boolean;
    actual_value: string;
    threshold: string;
    details: string;
    category?: string;
    /** True if a failure of this check blocks sync success; false = advisory only. */
    blocking?: boolean;
}

export interface IntegrityStatus {
    all_passed: boolean;
    passed_count: number;
    total_count: number;
    run_at: string;
    checks: IntegrityCheck[];
}

export interface SyncAuditSummary {
    id: string;
    created_at: string;
    report_type: string;
    net_worth_before: number;
    net_worth_after: number;
    net_worth_change_pct: number;
    integrity_passed: number;
    integrity_total: number;
    alert: boolean;
}

export interface SyncAuditDetail extends SyncAuditSummary {
    asset_count_before: number;
    asset_count_after: number;
    by_source_before: Record<string, { count: number; value: number }>;
    by_source_after: Record<string, { count: number; value: number }>;
    integrity_checks: IntegrityCheck[];
    reader_counts: Record<string, { read: number; inserted: number }>;
    warnings: string[];
}

export interface AssetAuditDetail {
    asset_id: string;
    asset_name: string;
    status: string;
    reader_value: number;
    db_value: number;
    reader_qty: number;
    db_qty: number;
    original_currency: string;
    /** null: a USD reader value with no stored USD/CNY rate to convert it. */
    original_value: number | null;
    db_currency: string;
}

export interface SourceDiscrepancy {
    source_system: string;
    status: string;
    reader_asset_count: number;
    db_asset_count: number;
    reader_total_value: number;
    db_total_value: number;
    value_diff_pct: number;
    missing_in_db: string[];
    missing_in_reader: string[];
    value_mismatches: Array<{ asset_id: string; reader_value: number; db_value: number; diff_pct: number }>;
    assets: AssetAuditDetail[];
}

export interface OnDemandAuditResult {
    report_id: string;
    source_discrepancies: SourceDiscrepancy[];
    integrity: IntegrityStatus;
    overall_status: string;
}

// AI Advisor interfaces
export interface LLMSettings {
  primary_model: string;
  fallback_models: string[];
  temperature: number;
  max_output_tokens: number;
}

export interface ContextTierConfig {
    enabled: boolean;
    detail: 'summary' | 'detailed' | 'full';
    timeframe?: string; // for transactions and strategy tiers
}

export type TransactionTimeframe = '14d' | '30d' | '6m' | '1y' | 'all';

export interface ContextConfig {
  tiers: {
    identity: ContextTierConfig;
    portfolio: ContextTierConfig;
    market: ContextTierConfig;
    strategy: ContextTierConfig;
    transactions: ContextTierConfig & { timeframe: TransactionTimeframe };
  };
  include_realtime: boolean;
  include_non_rebalanceable?: boolean;
}

export interface ContextRenderResponse extends ContextRenderEnvelope {
  report_type: string;
  context_text: string;
  token_estimate: Record<string, TokenEstimate | number>;
  warnings: string[];
}

export interface BriefSection {
  narrative: string;
  [key: string]: unknown;
}

export interface AIRunUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
}

export interface AIRunMeta {
  model_used: string | null;
  primary_model: string | null;
  fallback_used: boolean | null;
  attempted_models: string[];
  context_sections: string[];
  duration_ms: number | null;
  usage: AIRunUsage | null;
  chunk_count?: number | null;
  failed_chunks?: number | null;
}

export interface BriefResponse {
  id: number | null;
  report_type: string;
  content_json: Record<string, BriefSection>;
  content_markdown: string;
  model_used: string;
  created_at: string;
  context_config: ContextConfig;
  usage: { prompt_tokens: number; completion_tokens: number; total_tokens: number };
  prompt_text?: string;
  raw_response_text?: string;
  run_meta?: AIRunMeta | null;
}

export interface BriefHistoryItem {
  id: number;
  title: string | null;
  model_used: string | null;
  created_at: string;
  primary_model?: string | null;
  fallback_used?: boolean | null;
  duration_ms?: number | null;
}

export interface TokenEstimate {
  enabled: boolean;
  detail: string;
  estimated_tokens: number;
}

// ── Review interfaces ──────────────────────────────────────────────────────

export interface ReviewQuestion {
  id: number;
  question: string;
  context: string;
}

export interface ReviewAnswer {
  question: string;
  answer: string;
}

export interface ReviewSection {
    narrative: string;
    [key: string]: unknown;
}

export interface ReviewDetailBase {
  id: number;
  content_json: Record<string, ReviewSection>;
  model_used: string;
  created_at: string;
  title: string | null;
  period_start: string | null;
  period_end: string | null;
  prompt_text: string | null;
  raw_response_text: string | null;
  run_meta?: AIRunMeta | null;
}

export interface ReviewResponse {
  id: number | null;
  report_type: string;
  content_json: Record<string, ReviewSection>;
  content_markdown: string;
  model_used: string;
  created_at: string;
  title?: string | null;
  period_start: string | null;
  period_end: string | null;
  usage: { prompt_tokens: number; completion_tokens: number; total_tokens: number };
  prompt_text?: string;
  raw_response_text?: string;
  run_meta?: AIRunMeta | null;
}

export interface ReviewLatestResponse extends ReviewDetailBase {}

export interface ReviewByIdResponse extends ReviewDetailBase {
  content_markdown: string;
}

export type ReviewDetailResponse = ReviewLatestResponse | ReviewByIdResponse;

export interface ReviewHistoryItem {
  id: number;
  title: string | null;
  model_used: string | null;
  created_at: string;
  period_start: string | null;
  period_end: string | null;
  primary_model?: string | null;
  fallback_used?: boolean | null;
  duration_ms?: number | null;
}

export interface ReviewUpdatePayload {
  title?: string;
  content_json?: Record<string, ReviewSection>;
}

// ── Behavioral Metrics interfaces ──────────────────────────────────────────

export interface BehavioralMetric {
  dimension: string;
  score: number | null;      // 0.0-1.0; null = not measured (never a placeholder number)
  raw_value: number | null;
  label: string;
  description: string;
  window_days?: number;
  computed_at?: string;
  // F5 contrarian decomposition (PRD 2026-07-07): systematic_contrarian /
  // manual_contrarian carry {untagged_count, excluded_no_price_count, alert?}.
  // Legacy contrarian_tendency carries {deprecated: true, replaced_by: [...]}.
  metadata?: Record<string, unknown> | null;
}

export interface BehavioralMetricsResponse {
  window_days: number;
  metrics: BehavioralMetric[];
}

// ── Insight interfaces ─────────────────────────────────────────────────────

export interface InsightItem {
  id: number;
  category: string;
  title: string;
  body: string;
  tags: string;
  confidence: number;
  status: string;
  recurrence_count: number;
  entity_refs: string;
  source_report_id: number | null;
  created_at: string;
  updated_at: string;
  // F6 Insight Library governance (PRD 2026-07-07) — additive fields.
  validated_cases: number;
  validated_case_links: string | Array<{ link: string; note: string | null; added_at: string }>;
  rule_layer: 'principle' | 'checklist_item' | null;
  promote_eligible: boolean;
  promote_blocked_reason: string | null;
  // What merge-group folded into this insight (JSON text from the API).
  merged_from?: string | Array<{ id: number; title: string; report_id: number | null; replaced_wording?: boolean }>;
}

// Insight reinforcement (docs/api-specs/insight-reinforcement.md A3/A4).
export interface SimilarInsightMember {
  id: number;
  title: string;
  status: 'raw' | 'recurring' | 'validated' | 'principle';
  category: string;
  source_report_id: number | null;
  report_date: string | null;
}

export interface SimilarInsightGroup {
  theme: string;
  merged_title: string;
  primary_id: number;
  members: SimilarInsightMember[];
  cases_after_merge: number;
  promotable_after_merge: boolean;
}

export interface SimilarInsightGroupsResponse {
  groups: SimilarInsightGroup[];
  considered: number;
  model_used: string;
}

export interface MergeInsightGroupResponse extends InsightItem {
  cases_added: number;
}

export interface ValidatedCaseResponse {
  insight_id: number;
  validated_cases: number;
  validated_case_links: Array<{ link: string; note: string | null; added_at: string }>;
}

export interface RuleCitation {
  id: number;
  insight_id: number;
  memo_id: string;
  cited_at: string;
  quarter: string;
  note: string | null;
}

export interface GovernanceReport {
  year: number;
  quarter: number;
  quarter_label: string;
  promoted_this_quarter: number;
  zero_citation_rules: Array<{ id: number; title: string }>;
  pairing_warning: boolean;
  basis: string;
}

// ---------------------------------------------------------------------------
// Settings API (V4.3.2)
// ---------------------------------------------------------------------------

export interface LLMChannel {
  name: string;
  provider: string;
  enabled: boolean;
  api_key_env: string;
  key_status: 'configured' | 'missing';
  models: string[];
}

export interface LLMChannelUpdate {
  name: string;
  provider: string;
  enabled: boolean;
  api_key_env: string;
  api_key_value?: string | null;
  models: string[];
}

export interface FullLLMSettings {
  channels: LLMChannel[];
  primary_model: string;
  fallback_models: string[];
  temperature: number;
  max_output_tokens: number;
  /** Where API keys are managed: local .env (savable here) or Secret Manager (cloud, read-only here). */
  key_source: 'env_file' | 'secret_manager';
  keys_editable: boolean;
}

export interface ChannelTestRequest {
  provider: string;
  model: string;
  /** Typed key. Omit to test the key the server uses for api_key_env. */
  api_key?: string;
  api_key_env?: string;
}

export interface FullLLMSettingsUpdate {
  channels: LLMChannelUpdate[];
  primary_model: string;
  fallback_models: string[];
  temperature: number;
  max_output_tokens: number;
}

export interface ChannelTestResult {
  success: boolean;
  model: string;
  latency_ms: number | null;
  error: string | null;
}

// --- Prompt Management ---
export interface PromptBlock {
  text: string;
  version: number;
  updated_at: string | null;
}

export interface PromptsData {
  shared_persona: PromptBlock;
  brief_instructions: PromptBlock;
  review_instructions: PromptBlock;
  review_questions: PromptBlock;
  using_defaults: boolean;
}

export interface PromptUpdatePayload {
  shared_persona?: string | null;
  brief_instructions?: string | null;
  review_instructions?: string | null;
  review_questions?: string | null;
}

export interface PromptPreviewResult {
  composed_prompt: string;
  current_prompt: string;
  prompt_hash: string;
}

// --- Data Sources ---
export interface SourceFilePatterns {
  workbook?: string;
  positions?: string;
  transactions?: string;
  [key: string]: string | undefined;
}

export interface SourceLastUpdate {
  origin: 'upload' | 'fetch' | 'intake_batch';
  at: string; // ISO-8601 UTC
}

export type SourceStaleStatus = 'disabled' | 'exempt' | 'unknown' | 'stale' | 'aging' | 'fresh';

export interface SourceConfig {
  key: string;
  enabled: boolean;
  reader: string;
  data_dir: string | null;
  file_patterns: SourceFilePatterns;
  asset_prefixes: string[];
  // Enriched:
  resolved_dir: string | null;
  fallback_active: boolean;
  file_found: boolean;
  file_path: string | null;
  file_size_bytes: number | null;
  file_modified: string | null;
  resolved_files?: Record<string, string>;
  // C5 additions:
  label: string;
  authority: 'authoritative' | 'co-authority' | 'non-authoritative' | 'historical-shadow';
  authority_note: string | null;
  format: 'csv' | 'xlsx' | 'flex_csv';
  can_fetch: boolean;
  last_update: SourceLastUpdate | null;
  // WS-A A3 (reader-mapping-management): cheap unmapped-column count, computed
  // ONLY for financial_summary. null for every other reader, and null whenever
  // the count can't be cheaply computed (file missing/unreadable).
  unmapped_count: number | null;
  /** P10 C4 + A4: newest day this source has data for and per-source freshness state. */
  data_through?: string | null;
  age_days?: number | null;
  threshold_days?: number;
  default_threshold_days?: number;
  custom_threshold_days?: number | null;
  freshness_exempt?: boolean;
  stale_status?: SourceStaleStatus;
  file_stale?: boolean;
  /** Phase 1D: true when Gold_Excel or RSU_Excel is in single-writer 'web' mode. */
  web_managed?: boolean;
}

export interface SourceRegistryResponse {
  sources: SourceConfig[];
  fallback_dir: string | null;
}

export interface SourceConfigUpdate {
  key: string;
  enabled?: boolean;
  data_dir?: string; // empty string = clear to null
  file_patterns?: Record<string, string>;
}

export interface SourceRegistryUpdateRequest {
  sources: SourceConfigUpdate[];
}

export interface SourceTestResult {
  reader: string;
  file_found: boolean;
  file_path: string | null;
  is_valid: boolean;
  warnings: string[];
  file_type: string | null;
  file_size_bytes: number | null;
  file_modified: string | null;
}

export interface UploadResult {
  reader: string;
  file_path: string;
  file_size_bytes: number;
  is_valid: boolean;
  warnings: string[];
  file_type: string | null;
}

export interface SourceEvent {
  id: number;
  reader: string;
  origin: 'upload' | 'fetch' | 'intake_batch';
  filename: string;
  file_size_bytes: number | null;
  occurred_at: string; // ISO-8601 UTC
  is_valid: boolean | null;
  warnings: string[];
  previous_filename: string | null;
}

export interface SourceEventsResponse {
  reader: string | null;
  events: SourceEvent[];
  total_count: number;
}

export interface FetchResult {
  reader: string;
  file_path: string;
  file_size_bytes: number;
  line_count: number;
  fetched_at: string; // ISO-8601 UTC
  pruned: string[]; // filenames removed by retention
}

export interface SourceFileEntry {
  filename: string;
  file_path: string;
  file_size_bytes: number;
  file_modified: string;
  is_active: boolean;
}

export interface SourceFilesResponse {
  reader: string;
  directory: string;
  files: SourceFileEntry[];
  total_count: number;
}

export interface SyncStatus {
  running: boolean;
  started_at: string | null;
}

export interface SourceHealthEntry {
  reader: string;
  last_sync_at: string | null;
  row_count: number | null;
  net_value_cny: number | null;
  file_path: string | null;
  file_modified: string | null;
  file_size_bytes: number | null;
  file_stale: boolean;
  data_through?: string | null;
  age_days?: number | null;
  threshold_days?: number;
  stale_status?: SourceStaleStatus;
  web_managed?: boolean;
  status: 'ok' | 'stale' | 'pending_sync' | 'missing' | 'never_synced' | 'unknown';
}

export interface SourceHealthResponse {
  sources: SourceHealthEntry[];
  last_sync_at: string | null;
  all_healthy: boolean;
  /** `net_value_cny` is the stored sync value: CNY in every view (`cny_by_design`). */
  reporting_currency?: CnyByDesignEnvelope['reporting_currency'];
  fx_rate?: number | null;
  fx_as_of?: string | null;
  currency_meta?: CnyByDesignEnvelope['currency_meta'];
}

export interface MarketDataProvider {
  market: 'us' | 'cn_fund' | string;
  fetcher: 'yfinance' | 'akshare' | string;
  asset_count: number;
  status: 'active' | string;
}

export interface MarketDataRefreshedAsset {
  asset_id: string;
  code: string;
  market: 'us' | 'cn_fund' | string;
  price: number;
  as_of_date: string;
  source: string;
}

export interface MarketDataSkippedAsset {
  asset_id: string;
  market: 'us' | 'cn_fund' | 'unknown' | string;
  reason: string;
}

export interface MarketDataFxUsed {
  rate: number;
  /** YYYY-MM-DD of the rate row; null for a configured fallback. */
  date: string | null;
  source: string;
  /** today | stale | config_fallback */
  basis: string;
}

export interface MarketDataErrorAsset {
  asset_id: string;
  market: 'us' | 'cn_fund' | 'unknown' | string;
  reason: string;
}

export interface MarketDataRefreshResult {
  refreshed: number;
  skipped: number;
  errors: number;
  holdings_updated: number;
  /** Run rates the refresh used, per pair (docs/api-specs/native-values.md A5); null when none. */
  fx_used?: Record<string, MarketDataFxUsed> | null;
  /** Foreign-currency holdings rows revalued at the run rates. */
  holdings_revalued?: number;
  refreshed_assets?: MarketDataRefreshedAsset[];
  skipped_assets?: MarketDataSkippedAsset[];
  error_assets?: MarketDataErrorAsset[];
  timestamp: string;
}

export interface MarketDataStatusResponse {
  last_refresh: MarketDataRefreshResult | null;
  providers: MarketDataProvider[];
  staleness: 'fresh' | 'aging' | 'stale' | 'never';
}

export interface UploadHistoryEntry {
  id: number;
  reader: string;
  filename: string;
  file_size_bytes: number | null;
  uploaded_at: string;
  is_valid: boolean | null;
  warnings: string[];
  previous_filename: string | null;
}

export interface UploadHistoryResponse {
  reader: string | null;
  entries: UploadHistoryEntry[];
  total_count: number;
}

// ---------------------------------------------------------------------------
// Asset Analysis (Phase 4 — DSA)
// ---------------------------------------------------------------------------

export interface AnalyzableAssetSearchResult {
  code: string;
  name?: string;
  in_portfolio: boolean;
  position_pct?: number;
}

export interface AnalysisResult {
  id: number;
  asset_code: string;
  asset_name?: string;
  technical_signals: Record<string, unknown>;
  llm_analysis: Record<string, unknown>;
  llm_analysis_markdown: string;
  portfolio_context: Record<string, unknown>;
  model_used: string;
  data_source: string;
  triggered_by: string;
  created_at: string;
}

export interface AnalysisHistoryItem {
  id: number;
  asset_code: string;
  asset_name?: string;
  timing_signal?: string;
  confidence?: number;
  created_at: string;
  model_used?: string;
  data_source?: string;
}

export interface ImportAdapterRun {
  run_id: number;
  headers: string[];
  inferred_mapping: Record<string, string>;
  preview_rows: Record<string, unknown>[];
  total_rows: number;
}

export interface ImportAdapterValidationResponse {
  valid: boolean;
  warnings: string[];
  errors: string[];
  row_counts: { total: number };
}

export interface ImportAdapterApprovalRequest {
  source_system: string;
  asset_prefixes: string[];
  authority_priority: number;
  approved_by?: string;
  generate_reader?: boolean;
  display_name?: string;
}

export interface ImportAdapterApprovalResponse {
  ok: boolean;
  generated_reader_key?: string;
  reader_warning?: string;
}

export interface ImportAdapterStagedRow {
  row_index: number;
  row_kind: string;
  payload: Record<string, unknown>;
  validation_status: string;
  messages: string[];
}

// ---------------------------------------------------------------------------
// Decision Intelligence Feedback Loop — Phase 1 types (Steps 10–12)
// ---------------------------------------------------------------------------

export interface PendingVerificationItem {
  id: number;
  log_date: string;
  asset_id: string;
  asset_name: string | null;
  action: string;
  price: number | null;
  quantity: number | null;
  amount: number | null;  // native: in `currency`, not converted (row 31)
  currency?: string | null;
  decision_reason: string | null;
  suggestion_source: string | null;
  verification_status: 'pending' | 'pending_window' | 'unmatched' | 'verified' | 'verification_blocked';
  linked_transaction_id?: number | null;
  is_matured: boolean;
  outcome_pct_preview: number | null;
  suggested_verdict: 'good_call' | 'regret' | 'bullet_dodged' | 'missed_opportunity' | 'neutral' | null;
  linked_insight_id: number | null;
  linked_insight_title: string | null;
  updated_at: string;
  verdict: 'good_call' | 'regret' | 'bullet_dodged' | 'missed_opportunity' | 'neutral' | null;
  outcome_pct: number | null;
  verification_result: string | null;
  verification_date: string | null;
  /** Interim price-change % from log_date to today's most recent close. Non-null only for
   *  non-matured rows where a baseline + a later price both exist. Sign-flipped for sells
   *  (same convention as outcome_pct_preview). */
  outcome_to_date_pct: number | null;
  /** ISO date (YYYY-MM-DD) of the most-recent close used in outcome_to_date_pct. */
  outcome_to_date_asof: string | null;
}

export interface MemoProposal {
  section: string;
  current_text: string;
  proposed_text: string;
  rationale: string;
}

export interface MemoProposalResult {
  proposals: MemoProposal[];
  report_id: number;
  model_used: string;
  memo_id: number;
  generated_at: string;
}

export interface InsightTradeLink {
  id: number;
  insight_id: number;
  trade_id: number;
  link_type: 'auto_source' | 'manual';
  confidence: number | null;
  rationale: string | null;
  created_at: string;
  trade_log_date: string | null;
  trade_asset_id: string | null;
  trade_action: string | null;
}

export interface VerifyTradeBody {
  verification_result: string;
  verification_date?: string;
  verdict?: 'good_call' | 'regret' | 'bullet_dodged' | 'missed_opportunity' | 'neutral';
  expected_updated_at?: string;
}

export interface MatchCandidate {
  id: number;
  transaction_date: string;
  transaction_type: string;
  quantity: number | null;
  price_unit: number | null;
  amount_gross: number | null;
  amount_net: number | null;
  currency: string | null;
  source_system: string | null;
  account: string | null;
  memo: string | null;
  direction_matches: boolean;
  day_diff: number;
  already_linked_trade_id: number | null;
  can_takeover_linked_trade?: boolean;
}

export interface MatchCandidatesResponse {
  trade_id: number;
  asset_id: string;
  asset_name: string | null;
  log_date: string;
  action: string;
  amount: number | null;
  currency: string | null;
  window_days: number;
  candidates: MatchCandidate[];
}

export interface MatchTradeResponse {
  id: number;
  asset_id: string;
  linked_transaction_id: number | null;
  verification_status: string | null;
  currency: string | null;
  updated_at: string | null;
  replaced_trade_id?: number | null;
}

export interface UpdateTradeCurrencyResponse {
  id: number;
  currency: string;
  updated_at: string | null;
}

export interface CrossCheckAuditResult {
  audit_markdown: string;
  summary: Record<string, unknown>;
  model_used: string;
  generated_at: string;
  report_id: number;
}

// ---------------------------------------------------------------------------
// LLM Usage (ADR-010 WS1)
// ---------------------------------------------------------------------------

export interface LLMUsageRow {
  model_used: string;
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  /** null when every call's cost is unknown (never 0 for unknown). */
  cost_usd: number | null;
  /** Calls whose cost is unknown; cost_usd is a partial sum when > 0. */
  unknown_cost_calls: number;
  success_calls: number;
  failure_calls: number;
  last_used: string | null;
}

export interface LLMUsageResponse {
  models: LLMUsageRow[];
  total_calls: number;
  total_tokens: number;
  /** Sum of known costs only. */
  total_cost_usd: number;
  total_unknown_cost_calls: number;
}

// ---------------------------------------------------------------------------
// Top Movers — GET /performance/movers (GitHub #27)
// ---------------------------------------------------------------------------

/** One row in the movers response — asset level or class level. */
export interface MoverRow {
    /** asset_id at asset level; sub_class or top_class name at class levels. */
    key: string;
    /** Registry display name (asset level) or class name (class levels). */
    name: string;
    /** Present at asset + sub_class levels. */
    top_class?: string;
    /** Present at asset + sub_class levels. */
    sub_class?: string;
    /** (p_now / p_then − 1) × 100, negative for a decline. */
    pct_change: number;
    /** P&L impact in the served reporting currency: mv_now × (1 − p_then/p_now). Negative = loss. */
    pl_impact: number;
    market_value: number;
    /** False when the asset has no close ≤ window_start (partial coverage). */
    window_covered: boolean;
    /** Always 1 at asset level; >1 at class levels. */
    asset_count: number;
}

export interface MoversResponse {
    window: string;          // "7d" | "30d" | "3m" | "6m" | "12m"
    window_start: string;    // ISO date
    level: string;           // "asset" | "sub_class" | "top_class"
    movers: MoverRow[];
    excluded_unpriced_count: number;
}

// ---------------------------------------------------------------------------
// Value-trap reviews — PRD 2026-07-07 F2 (loss-side mandatory review trigger)
// GET/PUT /reviews/value-trap, POST /reviews/value-trap/scan
// ---------------------------------------------------------------------------

export type ValueTrapRuling = 'hold_with_thesis' | 'trim' | 'liquidate';
/** Loss-review loop (docs/api-specs/loss-review-loop.md A3): reviews close themselves. */
export type ValueTrapStatus = 'open' | 'ruled' | 'resolved_sold' | 'resolved_recovered';
/** GET /reviews/value-trap?status= — `due` = open and overdue, plus ruled with recheck_due. */
export type ValueTrapStatusFilter = 'open' | 'ruled' | 'resolved' | 'due' | 'all';

/** A5: what happened after a ruling. Null on reviews without a ruling. */
export interface ValueTrapSinceRuling {
    return_at_ruling_pct: number | null;
    /** Null when the price is stale or the position is gone. */
    return_now_pct: number | null;
    position_change: 'unchanged' | 'reduced' | 'increased' | 'closed' | null;
    /** Buys and sells of this asset dated on or after the ruling day. */
    trades_since: number | null;
}

/** A2: one recorded scan run (GET /reviews/value-trap/scans/latest; null before the first). */
export interface ValueTrapScanRun {
    id: number;
    started_at: string;
    finished_at: string | null;
    trigger: 'sync' | 'manual';
    evaluated: number;
    opened: number;
    refreshed: number;
    resolved: number;
    deferred_stale: number;
    error: string | null;
}

export interface ValueTrapReview {
    id: number;
    asset_id: string;
    asset_name: string | null;
    status: ValueTrapStatus;
    trigger_threshold_pct: number;
    unrealized_return_pct: number | null;
    memo_id: string | null;
    opened_at: string | null;
    refreshed_at: string | null;
    thesis_restated: string | null;
    falsification_check: string | null;
    would_buy_today: string | null;
    ruling: ValueTrapRuling | null;
    adversarial_ack: boolean;
    next_review_date: string | null;
    last_reviewed_at: string | null;
    last_ruling: ValueTrapRuling | null;
    next_trigger_threshold_pct: number | null;
    /** Server-computed (F2.4). */
    days_open: number | null;
    overdue: boolean;
    /** A5: when the ruling was saved (last_reviewed_at of a ruled review). */
    ruled_at: string | null;
    /** A5: ruled, review date arrived, position still held, no newer review. */
    recheck_due: boolean;
    since_ruling: ValueTrapSinceRuling | null;
    resolved_at: string | null;
    resolved_return_pct: number | null;
    /** Rung spacing from config/verification.yaml (value_trap.escalation_step_pp). */
    escalation_step_pp: number;
}

/** R2-1: per-deferred-asset detail returned in the scan summary. */
export interface DeferredAssetEntry {
    asset_id: string;
    price_date: string | null;
    freshness_class: string;
    data_fix_id: number | null;
    /** ISO date YYYY-MM-DD; null when no data_fix (slow/none-class assets). */
    data_fix_due_at: string | null;
}

export interface ValueTrapScanSummary {
    scanned: number;
    hits: number;
    opened: number;
    refreshed: number;
    /** Open reviews that closed themselves this scan (recovered or sold). */
    resolved: number;
    /** The recorded value_trap_scans row. */
    scan_id: number;
    skipped_bucket: number;
    skipped_no_cost: number;
    /** Assets that passed all gates and had a return computed (cost > 0, not stale). */
    evaluated: number;
    /** Assets whose valuation freshness (max of snapshot_date, price_updated_at) is stale. */
    deferred_unreliable: number;
    /** R2-1: Cash-like assets exempt from the scan (deposits, money-market, bank wealth). */
    exempt_cash_like: number;
    /** R2-1: Per-deferred-asset detail for the frontend Deferred tab. */
    deferred_assets: DeferredAssetEntry[];
}

export interface ValueTrapPendingCount {
    open: number;
    overdue: number;
}

export interface ValueTrapRulingSubmission {
    thesis_restated?: string;
    falsification_check?: string;
    would_buy_today?: string;
    ruling: ValueTrapRuling;
    adversarial_ack?: boolean;
    next_review_date?: string;
    /** Fix 2: required true when asset has unresolved memo linkage. */
    linkage_ack?: boolean;
}

// WS2 — value-trap context panel + AI draft (F2.3 enrichment)

export interface ValueTrapDecisionHistoryEntry {
    log_date: string | null;
    action: string | null;
    quantity: number | null;
    price: number | null;
    rule_bucket: string | null;
    verification_status: string | null;
}

/** Fix 2: three-state memo linkage for the context panel. */
export type ValueTrapLinkageState = 'linked' | 'confirmed_none' | 'unresolved';

export interface ValueTrapMemoEntry {
    memo_id: string;
    title: string;
    falsification_summary: string | null;
}

/** R2-1: price freshness verdict embedded in the context position. */
export interface PositionFreshnessVerdict {
    price_date: string | null;
    price: number | null;
    freshness_class: string;
    fresh: boolean;
}

/** R2-3: one open FIFO lot. */
export interface LotEntry {
    date: string;
    quantity: number;
    price_unit: number;
}

/** R2-3: lot-granular cost basis detail for the context panel. */
export interface LotDetail {
    open_lot_count: number;
    open_qty: number;
    avg_cost: number;
    /** Capped at 200 entries; check `truncated` flag. */
    lots: LotEntry[];
    truncated: boolean;
}

export interface ValueTrapContext {
    review_id: number;
    asset_id: string;
    position: {
        qty: number;
        cost_price_unit: number;
        market_price_unit: number;
        price: number;              // R2-1: alias for market_price_unit
        /** In `value_currency` (the served R; text-outputs-currency.md T7); null = unknown, see `market_value_reason`. */
        market_value: number | null;
        value_currency?: 'CNY' | 'USD';
        /** Present only when `market_value` is null. */
        market_value_reason?: 'missing_native' | 'missing_rate' | 'missing_value';
        snapshot_date: string | null;
        currency: string;
        price_date: string | null;  // R2-1: GREATEST(snapshot_date, price_updated_at)
        freshness: PositionFreshnessVerdict | null; // R2-1: full freshness verdict
    } | null;
    loss: {
        unrealized_return_pct: number | null;
        trigger_threshold_pct: number;
        days_open: number | null;
    };
    /** Fix 2: replaces originating_memo — three-state linkage. */
    memo_linkage: {
        state: ValueTrapLinkageState;
        memos: ValueTrapMemoEntry[];
        /** Non-null for confirmed_none and unresolved states. */
        display_text: string | null;
    };
    decision_history: ValueTrapDecisionHistoryEntry[];
    /** R2-3: total trade_logs count for the asset (>= len(decision_history)). */
    decision_history_total: number;
    /** R2-3: FIFO open-lot breakdown; null when no transaction history. */
    lot_detail: LotDetail | null;
    case_file: {
        asset_id: string;
    };
}

export interface ValueTrapDraft {
    thesis_draft: string;
    falsification_draft: string;
    buy_today_draft: string;
    model: string;
}

// ─────────────────────────────────────────────────────────────────────────
// North Star panel (PRD 2026-07-07 F3, Batch B6)
// ─────────────────────────────────────────────────────────────────────────

export type CashFlowClassification = 'external_contribution' | 'internal_transfer' | 'income_reinvested';

export interface ContributionMonthlyPoint {
    month: string;
    amount: number;
}

export interface ContributionMetrics {
    ytd_sum: number;
    trailing_12m_sum: number;
    monthly_series: ContributionMonthlyPoint[];
    unclassified_count: number;
}

export interface UnclassifiedFlow {
    source_table: 'transactions' | 'income_expense_monthly' | 'fs_cash_delta';
    source_row_key: string;
    /** In the served reporting currency (field-renames-cny.md row 26; goals-target-currency.md G5.3). */
    amount: number | null;
    /** Why `amount` is null; absent otherwise. */
    amount_reason?: string | null;
    flow_date: string | null;
    transaction_type: string | null;
    asset_id: string | null;
}

export interface FlowTagRequest {
    source_table: 'transactions' | 'income_expense_monthly' | 'fs_cash_delta' | 'manual_asset_flows';
    source_row_key: string;
    classification: CashFlowClassification;
    note?: string;
}

export interface FlowTagResult {
    source_table: string;
    source_row_key: string;
    classification: CashFlowClassification;
    tagged_by: 'heuristic' | 'manual';
    /** The tagged amount (0 for internal_transfer) in the served reporting currency. */
    amount: number | null;
    flow_date: string | null;
    note: string | null;
}

export interface FlowClassifySummary {
    tagged: number;
    skipped_manual: number;
    unclassified_count: number;
    /** IDs of cash_flow_tags rows created/updated in this run (for Undo). */
    tagged_ids?: number[];
    /** true when dry_run=true was passed */
    dry_run?: boolean;
    /** How many rows would be tagged (only set when dry_run=true). */
    would_tag?: number | null;
}

/** One already-classified flow row — from GET /north-star/flows/classified */
export interface ClassifiedFlow {
    source_table: 'transactions' | 'income_expense_monthly' | 'fs_cash_delta' | 'manual_asset_flows';
    source_row_key: string;
    classification: CashFlowClassification;
    tagged_by: 'heuristic' | 'manual';
    /** In the served reporting currency (field-renames-cny.md row 26). */
    amount: number | null;
    /** Why `amount` is null on a row that is not orphaned; absent otherwise. */
    amount_reason?: string | null;
    flow_date: string | null;
    asset_id: string | null;
    asset_name?: string | null;
    transaction_type: string | null;
    rule_id: string | null;
    note: string | null;
    /** V81: true when the underlying transaction can no longer be resolved
     *  (re-imported with a different identity, or genuinely deleted) — the
     *  tag itself (classification/tagged_by/flow_date/note) is still shown,
     *  but amount/asset_id/transaction_type are null. Never true for the
     *  internal_transfer tag of a month that dated flows cover (B76): that tag
     *  is in force, whatever the month's net amount (0 included). */
    orphaned?: boolean;
}

/** Request body for PUT /north-star/flows/tag/bulk */
export interface BulkTagRequest {
    items: Array<{ source_table: 'transactions' | 'income_expense_monthly' | 'fs_cash_delta' | 'manual_asset_flows'; source_row_key: string }>;
    classification: CashFlowClassification;
}

/** Response from PUT /north-star/flows/tag/bulk */
export interface BulkTagResult {
    tagged: number;
    not_found: number;
}

/** Request body for DELETE /north-star/flows/tag */
export interface UntagRequest {
    items: Array<{ source_table: 'transactions' | 'income_expense_monthly' | 'fs_cash_delta' | 'manual_asset_flows'; source_row_key: string }>;
}

/** Response from DELETE /north-star/flows/tag */
export interface UntagResult {
    deleted: number;
}

/** Per-month entry in ContributionsSummary.investment.series (投资理财-derived).
 *
 * `by_destination`'s keys are NOT a fixed set — the backend derives them from
 * the `ie_column` mapping's destination buckets (`us_ibkr` was added
 * 2026-08-01), and every declared bucket is always present (0.0 when the month
 * has no money in it). Consumers must iterate the keys they receive; a
 * hardcoded key list silently drops a destination from any total it builds.
 */
export interface InvestmentContributionMonth {
    month: string;
    by_destination: Record<string, number | null>;
    /** Money fields are null (with `unavailable_reason`) for a month unknown in the served currency. */
    unavailable_reason?: string | null;
    gross_invested: number | null;
    redemptions: number | null;
    /** Σ role='income' over the ledger's LEAF income columns — the denominator
     * basis of both TTM rates. Excludes redemptions and the 报销 pass-through. */
    income_basis: number | null;
    /** Σ role='expense' (必要/非必要开支 leaves). Excludes role='invested'
     * (investing is not spending) and the 工作开支 pass-through. */
    expense_basis: number | null;
    /** 报销 in / 工作开支 out — two ends of the same money, excluded from both bases. */
    pass_through_in: number | null;
    pass_through_out: number | null;
    /** Excel-equivalent 总收入合计, DERIVED from the leaves — never a denominator. */
    income: number | null;
}

/**
 * Authoritative 月度收支-derived portfolio contribution/savings figure (plan
 * 2026-07-20-investment-contributions-savings.md §Reconciliation). This is a
 * DIFFERENT source than ytd_sum/trailing_12m_sum/by_classification above
 * (cash_flow_tags-derived per-row flow view) — never sum the two.
 */
export interface InvestmentContributionsSummary {
    series: InvestmentContributionMonth[];
    /** The TTM money fields are null (with `unavailable_reason`) while any month of the window is unknown
     * in the served currency (text-outputs-currency.md T5 / O4). */
    unavailable_reason?: string | null;
    gross_invested_ttm: number | null;
    redemptions_ttm: number | null;
    /** Excel-equivalent 总收入合计, DERIVED by Huinsight from the ledger's leaf columns
     * (owner ruling 2026-08-01: no Excel-computed aggregate is a calculation
     * input). It is NOT the denominator of either rate — `income_basis_ttm` is. */
    income_ttm: number | null;
    net_external_ttm: number | null;
    internal_realloc_ttm: number | null;
    /** Denominator of BOTH rates: Σ(role='income', CNY) over the window's leaf
     * columns. Excludes redemptions and both ends of the 报销/工作开支 round trip. */
    income_basis_ttm: number | null;
    /** Σ(role='expense', CNY) — 必要/非必要开支 leaves. Excludes role='invested'. */
    expense_basis_ttm: number | null;
    /** Vested in-window and still held (specific-lot), CNY. */
    rsu_retained_ttm: number | null;
    /** net_external_ttm + rsu_retained_ttm — the numerator of investment_rate_ttm. */
    investment_numerator_ttm: number | null;
    pass_through_in_ttm: number | null;
    pass_through_out_ttm: number | null;
    /**
     * TRUE savings rate — everything not spent:
     * `(income_basis_ttm − expense_basis_ttm) / income_basis_ttm` (60.25% live).
     *
     * Its meaning CHANGED on 2026-08-01 (ADR-025 Amendment, plan
     * 2026-08-01-ie-column-mapping-and-ibkr-amounts.md §WS-G). What this field
     * used to carry — net new money that reached an investment account ÷ income —
     * is now `investment_rate_ttm`. The two are ~19pp apart on live data, so
     * NEVER render one under the other's caption. `null` when the window has no
     * income basis (render an em-dash, never 0%).
     */
    savings_rate_ttm: number | null;
    /**
     * The share of income that reached an investment account:
     * `(net_external_ttm + rsu_retained_ttm) / income_basis_ttm` (41.56% live).
     * `null` when the window has no income basis.
     */
    investment_rate_ttm: number | null;
    /** Saved but not yet deployed, CNY: the two rates' difference expressed as
     * money (`income_basis − expense_basis − investment_numerator`). */
    undeployed_cash_ttm: number | null;
    /** Keys are the `ie_column` mapping's destination buckets, not a fixed set
     * (`us_ibkr` added 2026-08-01) — iterate what you receive. */
    by_destination_ttm: Record<string, number | null>;
    /** null (never a fabricated month) when the ledger window is empty. */
    window_start_month: string | null;
    window_end_month: string | null;
    /** W-5 (docs/design/2026-07-26-your-path.dc.html.md §3.1) — PARTICIPATION
     * signal, not a per-month amount: count of months in this same window
     * with any non-zero investment inflow, out of
     * months_with_contribution_window (the true number of months examined —
     * may be less than the requested window when less history exists; never
     * padded). Both null (never fabricated) when the window is empty. */
    months_with_contribution: number | null;
    months_with_contribution_window: number | null;
}

/** Query param accepted by GET /north-star/contributions — the Cash Flow tab's
 * Last 12m / 36m / All Time toggle. Only affects investment.* and rsu.* (see
 * ContributionsSummary docstring); ytd_sum/trailing_12m_sum/by_classification
 * are always trailing-12M/YTD (ADR-025 §4a legacy figures, retired from
 * display, never window-toggled). */
export type ContributionsWindow = '12' | '36' | 'all';

/**
 * RSU vested/retained portfolio-inflow figure (plan
 * 2026-07-25-cash-flow-classification-completion.md §3.3, §5.1 — owner
 * decision: "RSU gets its own line so it's clear to see both"). This is a
 * THIRD source, distinct from BOTH investment.* (月度收支 投资理财, above)
 * AND ytd_sum/trailing_12m_sum/by_classification (cash_flow_tags-derived).
 * `rsu.vest_gross_ttm` is gross RSU vested (before any sell); `retained_ttm`
 * is FIFO-derived — shares vested inside the window and still held today,
 * valued at their own vest price. NEVER sum any of these three sources —
 * the 月度收支 ledger already books RSU vests as income and any reinvested
 * sale proceeds as 投资理财, so summing rsu.* on top of investment.* or
 * trailing_12m_sum double-counts the same money.
 */
export interface RsuContributionsSummary {
    vest_gross_ttm: number | null;
    retained_ttm: number | null;
    retained_shares: number;
    /** Total FIFO over-sold quantity across all RSU_Excel history (data-health
     * signal, not window-scoped). 0 when clean. > 0 means a sell exceeded all
     * open lots for that asset — a data error (e.g. a mis-dated transaction)
     * — and retained_ttm/retained_shares may be understated by this amount. */
    oversold_shares: number;
    window_start_month: string | null;
    window_end_month: string | null;
}

/** Response from GET /north-star/contributions */
export interface ContributionsSummary {
    ytd_sum: number;
    trailing_12m_sum: number;
    unclassified_count: number;
    by_classification: {
        external_contribution: number;
        internal_transfer: number;
        income_reinvested: number;
    };
    investment?: InvestmentContributionsSummary;
    rsu?: RsuContributionsSummary;
}

export interface TimeInMarketWeight {
    month: string;
    weight_pct: number;
}

export interface TimeInMarket {
    insufficient_data: boolean;
    reason?: string;
    ratio?: number;
    in_market_months?: number;
    total_months?: number;
    target_pct?: number;
    band_floor_pct?: number;
    monthly_weights?: TimeInMarketWeight[];
}

export interface CostEditEntry {
    ts: string;
    old: number | null;
    new: number | null;
}

/** Where a mistakes-log entry came from (docs/api-specs/mistakes-log.md); null = typed by hand. */
export type MistakeSourceType = 'loss_review' | 'ai_review';

export interface UnforcedError {
    id: number;
    error_date: string | null;
    description: string;
    /** null = unknown; shown as "—", never 0. */
    est_cost_cny: number | null;
    root_cause: string | null;
    linked_rule: string | null;
    created_at: string | null;
    cost_edit_history?: CostEditEntry[];
    source_type: MistakeSourceType | null;
    /** value_trap_reviews.id (loss_review) or ai_reports.id (ai_review). */
    source_id: number | null;
    source_key: string | null;
    /** Always null in the list; set on a soft-deleted entry. */
    deleted_at: string | null;
    /** `est_cost_cny` (as typed) in the served currency at the mistake's date (T6); CNY view = `est_cost_cny`. */
    est_cost_in_view?: number | null;
    /** `missing_rate` when no stored rate is near `error_date`; null when known or no cost was entered. */
    est_cost_in_view_reason?: 'missing_rate' | null;
}

export interface UnforcedErrorCreate {
    error_date: string;
    description: string;
    est_cost_cny?: number | null;
    root_cause?: string | null;
    linked_rule?: string | null;
    source_type?: MistakeSourceType | null;
    source_id?: number | null;
    source_key?: string | null;
}

/** PATCH body: only the fields present are changed; null clears an optional field. */
export interface UnforcedErrorPatch {
    error_date?: string;
    description?: string;
    est_cost_cny?: number | null;
    root_cause?: string | null;
    linked_rule?: string | null;
}

export interface MistakeProposalLossReview {
    review_id: number;
    asset_id: string;
    asset_name: string | null;
    ruling: 'hold_with_thesis';
    ruled_at: string;
    return_at_ruling_pct: number;
    return_now_pct: number;
}

/** A candidate entry; nothing is logged until the owner accepts it (D7). */
export interface MistakeProposal {
    source_type: MistakeSourceType;
    source_id: number;
    source_key: string;
    suggested_date: string | null;
    rule: 'hold_then_deeper_loss' | 'review_mistake_item';
    /** Verbatim source text (ai_review); null for loss_review — the UI composes it. */
    text: string | null;
    loss_review: MistakeProposalLossReview | null;
    /** Set for a mistake an AI review named; null for loss_review. */
    ai_review?: { report_id: number; period_start: string | null; period_end: string | null; assets: string[] } | null;
}

/** A dismissed suggestion; undo with POST …/proposals/restore. */
export interface DismissedMistakeProposal {
    source_type: MistakeSourceType;
    /** The review id inside `source_key`; null when the key holds none. */
    source_id: number | null;
    source_key: string;
    dismissed_at: string;
    /** True when restoring it puts it back in `proposals`. */
    still_eligible: boolean;
    /** The hidden suggestion; null when the rules no longer produce it. */
    proposal: MistakeProposal | null;
}

export interface MistakeProposalsResponse {
    proposals: MistakeProposal[];
    /** Newest dismissal first. */
    dismissed: DismissedMistakeProposal[];
    sources: {
        loss_review: { rule: 'hold_then_deeper_loss'; min_further_drop_pp: number };
        ai_review: { rule: 'review_mistake_item'; reviews_read: number };
    };
}

/** Body of dismiss and restore. */
export interface MistakeProposalDismiss {
    source_type: MistakeSourceType;
    source_key: string;
}

export interface GlidePathAssumptions {
    current_nw: number;
    trailing_twr_pct: number | null;
    monthly_contribution: number;
    target: number;
    note: string;
    /** "annualized TWR, rebalanceable assets (Performance-page filter)" */
    twr_basis?: string;
    /**
     * "trailing-12M average of flows tagged external_contribution"
     * (Fix 5, 2026-07-10 — changed from income_expense_monthly 投资理财 source)
     */
    run_rate_basis?: string;
    /**
     * The actual monthly run-rate value (null when contaminated or implausible).
     * (Fix 5, 2026-07-10)
     */
    current_run_rate_monthly?: number | null;
    /**
     * Explains run-rate availability:
     *   "available" | "pending flow classification (N untagged)" |
     *   "run-rate implausible — check flow tagging"
     * (Fix 5, 2026-07-10)
     */
    run_rate_status?: string;
}

export interface RequiredCagrRow {
    horizon_years: number;
    required_cagr_pct: {
        zero: number | null;
        current_run_rate: number | null;
        scenario: number | null;
    };
}

/**
 * Headline binding (Fix 5, 2026-07-10): headline number and text must come
 * from the same scenario.
 */
export interface GlidePathHeadline {
    /** Years to target computed at headline_contribution_monthly. */
    years_to_target: number | null;
    /** The contribution level used for the headline (0 or run-rate). */
    contribution_monthly: number;
    /** Which scenario drives the headline: "zero" or "current_run_rate". */
    scenario_used: 'zero' | 'current_run_rate';
}

export interface GlidePath {
    reachable: boolean;
    insufficient_data?: boolean;
    /** Years to target at the *scenario* (monthly_contribution param) level. */
    years_to_target?: number | null;
    /**
     * R2-4: years to target at each contribution level (same deterministic engine).
     * scenario is null when monthly_contribution == 0 (same as zero).
     * run_rate is null when run-rate is unavailable.
     */
    years_to_target_by_scenario?: {
        zero: number | null;
        run_rate: number | null;
        scenario: number | null;
    };
    /**
     * Headline binding (Fix 5): use this sub-dict for the headline display.
     * headline.years_to_target == the named column's cell value.
     */
    headline?: GlidePathHeadline;
    /** Null when flow dataset is contaminated or run-rate is implausible. */
    run_rate_monthly?: number | null;
    /** Status string for the run-rate column header (Fix 5). */
    run_rate_status?: string;
    required_cagr_grid?: RequiredCagrRow[];
    assumptions: GlidePathAssumptions;
}

export interface NorthStarPanel {
    contributions: ContributionMetrics;
    time_in_market: TimeInMarket;
    unforced_errors: UnforcedError[];
    glide_path: GlidePath;
}

// ── Reader Mapping Management (ADR-023/ADR-023 — WS-A/WS-B/WS-C) ──────────
// docs/api-specs/reader-mappings.md. Managed today:
//   financial_summary / fs_column        (WS-A)
//   gold, insurance, rsu / id_field_map   (WS-B)
//   schwab / known_etf, symbol_norm, action_map   (WS-C)
//   cn_fund / type_map                            (WS-C)

export interface ReaderMappingValue {
    asset_id: string;
    asset_name: string;
    currency: string;   // fs_column: always "CNY"
}

/** WS-B (gold/insurance/rsu) — a "field:label" map_key's segment value, e.g.
 *  {"code": "CMB"}. See docs/api-specs/reader-mappings.md Section C2. */
export interface IdFieldMapValue {
    code: string;
}

/** WS-C (schwab/cn_fund) vocabulary map_value shapes — one per mapping_kind. */
export interface KnownEtfValue { etf: true }
export interface SymbolNormValue { to: string }
export interface TypeMapValue { type: string }

export type AnyMappingValue =
    | ReaderMappingValue | IdFieldMapValue | KnownEtfValue | SymbolNormValue | TypeMapValue;

export interface ReaderMapping {
    id: number;
    reader_key: string;
    mapping_kind: string;
    map_key: string;              // Excel column / "field:label" / ticker / raw action-or-type label
    /** Shape depends on mapping_kind — see AnyMappingValue's members. Loosely
     *  typed here (mirrors the backend's Dict[str, Any] MappingOut.map_value)
     *  since one panel component renders several kinds. */
    map_value: Record<string, any>;
    status: 'active' | 'archived';
    sort_order: number | null;
    updated_at: string | null;    // ISO-8601
}

/** ADR-023 A4.1 — classification precedence: ignored > native > computed >
 *  liability > candidate. Only 'candidate' is genuinely actionable / counted
 *  toward the amber-chip unmapped_count. */
export type UnmappedColumnCategory = 'ignored' | 'native' | 'computed' | 'liability' | 'candidate';

export interface UnmappedColumn {
    column: string;
    /** true = native-currency sibling column (_USD/_HKD suffix) — informational
     *  only, NOT counted toward the amber-chip unmapped_count. Kept for
     *  backward compat; equivalent to category === 'native'. */
    ignored_native: boolean;
    category: UnmappedColumnCategory;
    /** Only set when category === 'ignored' — the reader_mappings row id,
     *  needed to call readerMappingsApi.unignore(reader, mapping_id). */
    mapping_id: number | null;
}

export interface ReaderMappingListResponse {
    reader: string;
    mapping_kind: string;
    mappings: ReaderMapping[];
    /** true if reader_mappings has zero rows for this (reader, kind) — pre-seed
     *  / seed-failure edge case; sync path still falls back to code defaults. */
    defaults_only: boolean;
    unmapped_columns: UnmappedColumn[];
}

export interface ReaderMappingCreateRequest {
    kind: string;
    map_key: string;
    value: Record<string, any>;
}

export interface ReaderMappingPatchValue {
    asset_name?: string;
    /** Only accepted if the CURRENT asset_id has zero holdings rows — else 409. */
    asset_id?: string;
    /** WS-B (id_field_map) / WS-C (symbol_norm's `to`, action_map/type_map's
     *  `type`) — see the kind-specific value shapes above. */
    [key: string]: any;
}

export interface ReaderMappingPatchRequest {
    value?: ReaderMappingPatchValue;
    sort_order?: number;
}

export interface ReaderMappingDeactivateHint {
    asset_id: string;
    endpoint: string;   // "/taxonomy/assets/{asset_id}"
    method: 'DELETE';
    note: string;
}

export interface ReaderMappingArchiveResponse {
    mapping: ReaderMapping;
    asset_has_holdings: boolean;
    deactivate_hint: ReaderMappingDeactivateHint | null;
}

export interface ReaderMappingDeleteResponse {
    deleted: number;
    /** fs_column: the asset_id that was mapped. Null for id_field_map/vocab
     *  kinds (see `code`). */
    asset_id: string | null;
    /** id_field_map/vocab kinds only: the code/value segment that was mapped. */
    code?: string | null;
}

export interface ReaderMappingPreviewProposedItem {
    map_key: string;
    value: ReaderMappingValue;
}

export interface ReaderMappingPreviewRequest {
    proposed?: ReaderMappingPreviewProposedItem[];
}

export interface ReaderMappingPreviewColumnResult {
    map_key: string;
    column_found: boolean;     // is map_key actually a column header in the current file?
    nonzero_rows: number;      // holdings rows produced for this asset_id by the melt
    latest_value: number | null;
    latest_date: string | null;   // ISO date (YYYY-MM-DD)
}

export interface ReaderMappingPreviewResponse {
    reader: string;
    mapping_kind: string;
    file_path: string | null;   // null if no file is currently resolved/found
    results: ReaderMappingPreviewColumnResult[];
    unmapped_columns: UnmappedColumn[];
}

export interface ReaderMappingIgnoreColumnRequest {
    map_key: string;
}

export interface ReaderMappingUnignoreResponse {
    unignored: number;
    map_key: string;
}

/** WS-B (gold/insurance/rsu) id_field_map preview — docs/api-specs/reader-mappings.md
 *  Section C2. A different response shape than fs_column's (no `results`). */
export interface IdFieldMapPreviewItem {
    field: string;
    label: string;
    map_key: string;
    mapped: boolean;
    code: string | null;
}

export interface IdFieldMapPreviewResponse {
    reader: string;
    mapping_kind: string;
    file_path: string | null;
    items: IdFieldMapPreviewItem[];
    unmapped_columns: UnmappedColumn[];
}

/** WS-C (schwab known_etf/symbol_norm/action_map, cn_fund type_map) preview —
 *  scans the reader's current file for symbols/actions/types and reports
 *  mapped-vs-unmapped against the merged vocabulary. */
export interface VocabPreviewItem {
    value: string;
    mapped: boolean;
    mapped_value: Record<string, any> | null;
}

export interface VocabPreviewResponse {
    reader: string;
    mapping_kind: string;
    file_path: string | null;
    items: VocabPreviewItem[];
    unmapped_columns: UnmappedColumn[];
}

/** Discriminate on `mapping_kind` (or presence of `results` vs `items`). */
export type AnyPreviewResponse =
    | ReaderMappingPreviewResponse | IdFieldMapPreviewResponse | VocabPreviewResponse;

/** WS-C — the fixed transaction_type enum action_map/type_map values must
 *  belong to (mirrors src.services.reader_mappings.ALLOWED_TRANSACTION_TYPES).
 *  'transfer' (WS-3.1, V79) is a pseudo-type: Schwab's 'Security Transfer'
 *  action is directionally ambiguous, so it resolves to transfer_out/
 *  transfer_in by quantity sign at the reader hook and is never persisted on
 *  a transactions row — still a valid action_map dropdown target. */
export const ALLOWED_TRANSACTION_TYPES = [
    'buy', 'sell', 'dividend', 'dividend_cash', 'dividend_reinvest', 'reinvest_dividend',
    'tax_adjustment', 'stock_split', 'transfer_in', 'transfer_out', 'transfer', 'vest', 'rsu_vest',
    'premium_payment', 'adjustment_buy', 'interest', 'other',
] as const;

// ── Attribution & Flows Program (WS-1) — docs/api-specs/attribution.md ────────

/** Roll-up granularity for GET /attribution/monthly. Drill-down floor = 'asset'. */
export type AttributionLevel = 'asset' | 'sub_class' | 'top_class' | 'total';

/** `dq_detail.kind` — see docs/api-specs/attribution.md → dq_reason / dq_detail. */
export type AttributionDqKind =
    | 'source_transition'
    | 'snapshot_lag'
    | 'first_seen'
    | 'stale_end_snapshot'
    | 'fx_rate_missing'
    | 'policy_value_updated'
    | 'money_move_unrecorded'
    | 'unexplained';

/** Machine-readable DQ detail — shape varies by `kind` (see spec examples),
 *  so extra fields are typed loosely via the index signature. */
export interface AttributionDqDetail {
    kind: AttributionDqKind;
    [key: string]: unknown;
}

/** One roll-up row (top_class / sub_class / asset / total) for a single month.
 *  `sub_class` is not documented in the spec's example payload but is included
 *  defensively (mirrors `top_class`) so the frontend can filter asset-level
 *  rows by their parent sub-class during drill-down without a server round trip. */
export interface AttributionRow {
    key: string;
    top_class?: string | null;
    sub_class?: string | null;
    /** Chinese companion for `key` — only populated when `key` is a class/sub-class
     *  name (top_class/sub_class rollup levels), not for level=asset (key=asset_id)
     *  or level=total (key='Total', a literal). Program BIL / WS-9. */
    key_cn?: string | null;
    top_class_cn?: string | null;
    sub_class_cn?: string | null;
    asset_id?: string;
    asset_name?: string;
    /** Money fields are in the served reporting currency (`reporting_currency` of the body) and
     *  `null` when the row is unknown in it (`unknown_reason`; never in the CNY view, attribution.md AM.5). */
    mv_start: number | null;
    mv_end: number | null;
    delta: number | null;
    price_effect: number | null;
    /** Currency effect (Program DCY, fx-effect.md A7). `null` = not separated:
     *  `price_effect` then holds the combined price and currency term (rate unknown,
     *  valuation-source change, or any member/month of a group unknown). 0 on assets in the
     *  served currency. In the USD view a not-included (QDII) asset is `null` too, counted in
     *  `fx_not_included`; it does not null its group (attribution.md AM.3). */
    fx_effect: number | null;
    trade_effect: number | null;
    transfer_effect: number | null;
    income_effect: number | null;
    residual: number | null;
    /** Not-included (QDII) member assets, whose whole move is in `price_effect` (AM.3); 0 in CNY. */
    fx_not_included: number;
    /** Set when a member is unknown in the served currency: every money field is then null (AM.5). */
    unknown_reason: AttributionUnknownReason | null;
    unknown_assets: number;
    dq_flag: boolean;
    /** Populated (non-null) only for `level=asset` rows with `dq_flag=true`.
     *  Rollup rows and non-flagged asset rows carry `null` (present key). */
    dq_reason?: string | null;
    dq_detail?: AttributionDqDetail | null;
    asset_count?: number;
}

/** Why a row is unknown in the served currency (attribution.md AM.2). */
export type AttributionUnknownReason = 'missing_rate' | 'missing_native';

export interface AttributionTotals {
    delta: number | null;
    price_effect: number | null;
    /** See `AttributionRow.fx_effect`; null when any row of the range is null (not-included rows excepted). */
    fx_effect: number | null;
    trade_effect: number | null;
    transfer_effect: number | null;
    income_effect: number | null;
    residual: number | null;
    fx_not_included: number;
    unknown_reason: AttributionUnknownReason | null;
    unknown_assets: number;
}

export interface AttributionMonthlyResponse {
    month: string;
    level: AttributionLevel;
    rows: AttributionRow[];
    /** null when `available` is false. */
    totals: AttributionTotals | null;
    dq_flagged_assets: string[];
    computed_at: string | null;
    /** false when the month is not yet computed in the served currency (computed at the next sync). */
    available: boolean;
    unavailable_reason: 'not_computed' | null;
}

/** A transaction of the expanded month, native in every view (attribution.md AM.7). */
export interface AttributionAssetEvent {
    date: string;
    type: string;
    qty: number;
    /** The transaction's magnitude in its own `currency`; the direction is `type`. */
    amount_native: number;
    currency: string;
    price: number;
}

/** One month of an asset's attribution history. `events` is populated for the
 *  expanded/most-recent month per the spec. */
export interface AttributionAssetMonthRow extends AttributionRow {
    month: string;
    events?: AttributionAssetEvent[];
}

export interface AttributionAssetHistoryResponse {
    asset_id: string;
    months: AttributionAssetMonthRow[];
    available: boolean;
    unavailable_reason: 'not_computed' | null;
}

export interface AttributionFlows {
    external_in: number;
    external_out: number;
    net_external: number;
}

export interface AttributionSummaryMonth {
    month: string;
    delta: number | null;
    price_effect: number | null;
    /** See `AttributionRow.fx_effect`; null when any asset of the month is null (not-included excepted). */
    fx_effect: number | null;
    trade_effect: number | null;
    transfer_effect: number | null;
    income_effect: number | null;
    residual: number | null;
    fx_not_included: number;
    unknown_reason: AttributionUnknownReason | null;
    unknown_assets: number;
    /** null = month has no classified cash_flow_tags at all (render "—"), distinct from a true 0;
     *  also null when a tag is unknown in the served currency (`flows_reason`). */
    flows: AttributionFlows | null;
    flows_reason: AttributionUnknownReason | null;
    savings_rate: number | null;
    invest_ratio: number | null;
    dq_count: number;
}

export interface AttributionSummaryResponse {
    /** [] with `available` false when a month of the window is not yet computed in the served currency. */
    months: AttributionSummaryMonth[];
    available: boolean;
    unavailable_reason: 'not_computed' | null;
    /** Set (USD view only) when a ledger month of the window is unknown in the served currency;
     *  the `*_ttm` money fields are then null (goals-target-currency.md G5.2). */
    ttm_unavailable_reason?: string;
    /**
     * Trailing-12-DATA-month contribution/savings authority, sourced from
     * investment_contributions.contributions_summary_v2 (月度收支-derived) —
     * NOT from the per-month `flows`/`invest_ratio` above (cash_flow_tags-
     * derived). Never sum the two (plan 2026-07-20-investment-contributions-
     * savings.md §Reconciliation). Optional: absent on responses from a
     * backend that predates these fields.
     *
     * TWO DIFFERENT RATES since 2026-08-01 (docs/api-specs/attribution.md,
     * plan 2026-08-01-ie-column-mapping-and-ibkr-amounts.md §WS-G) — ~19pp
     * apart on live data, so never render one under the other's caption:
     *   savings_rate_ttm    = (income_basis − expense_basis) / income_basis
     *                         — everything not spent (60.25% live)
     *   investment_rate_ttm = (net_external + rsu_retained) / income_basis
     *                         — the share that reached an investment account
     *                           (41.56% live)
     *   undeployed_cash_ttm = their difference in CNY (e.g. ¥42,000)
     * Both rates are null when the window has no income basis — render "—".
     */
    savings_rate_ttm?: number | null;
    investment_rate_ttm?: number | null;
    undeployed_cash_ttm?: number;
    income_basis_ttm?: number;
    expense_basis_ttm?: number;
    net_external_ttm?: number;
    rsu_retained_ttm?: number;
    internal_realloc_ttm?: number;
    gross_invested_ttm?: number;
    /** Excel-equivalent 总收入合计, DERIVED from leaf columns — not a denominator. */
    income_ttm?: number;
    window_start_month?: string | null;
    window_end_month?: string | null;
}

export interface AttributionRecomputeRequest {
    months: number;
}

export interface AttributionRecomputeMonthResult {
    month: string;
    row_count: number;
    dq_count: number;
}

export interface AttributionRecomputeResponse {
    months: AttributionRecomputeMonthResult[];
}

// === Forecast levers (GET /forecast/levers — R-2, docs/plans/2026-07-25-forecast-planning-redesign.md) ===
// Base case + sensitivity grid over savings/return/volatility, evaluated at the
// volatility-drag-adjusted median_return (src/services/forecast_levers.py::compute_levers).
// EVERY numeric field can be null when an input is unavailable — render an
// em-dash, never 0, never NaN (see src/services/forecast_levers.py module docstring).

/** W-3: analytic crossing-TIME percentiles — the year at which there is a
 * p% probability the portfolio's VALUE AT THAT TIME is >= target (NOT
 * first-passage time; see src/financial_analysis/projection_defaults.py::
 * crossing_time_percentiles docstring for the exact definition). p25 <
 * p50 < p75 always holds by construction — no frontend inversion needed,
 * unlike the retired percentile-of-VALUE-path approximation this replaces
 * (docs/decisions/ADR-026-median-basis-forecast-engine.md). null (never a
 * fabricated year) when unavailable or unreachable within the 60y horizon. */
export interface ForecastCrossingYears {
    p25: number | null;
    p50: number | null;
    p75: number | null;
}

/** The live, derived inputs + headline years_to_target. Never re-derive these
 * client-side — render exactly what the backend computed. */
export interface ForecastLeversBase {
    current_nw: number | null;
    expected_return: number | null;
    volatility: number | null;
    /** Volatility-drag-adjusted median return: exp(ln(1+r) - sigma^2/2) - 1 (R-1). */
    median_return: number | null;
    monthly_contribution: number | null;
    target: number | null;
    years_to_target: number | null;
    crossing_years: ForecastCrossingYears;
    /** Both inputs use qualified account history at 36+ monthly returns,
     * otherwise the labelled configured long-run assumption. */
    return_basis?: 'measured' | 'assumption';
    window_start?: string | null;
    window_end?: string | null;
    month_count?: number;
}

/** Round 7 #2 — present (non-null) only when base.return_basis is 'assumption'. */
export interface ForecastAssumption {
    expected_return: number;
    volatility: number;
    reason: string;
    min_history_days: number;
    max_history_days: number;
    config_keys: string[];
}

/** One row of the "Save more" lever — monthly_contribution is a lever-specific
 * step (fraction of the CURRENT run-rate), not the base contribution. */
export interface ForecastSavingsLeverRow {
    label: string;
    monthly_contribution: number | null;
    years_to_target: number | null;
    delta_years: number | null;
}

/** One row of the "Earn more" lever. */
export interface ForecastReturnLeverRow {
    label: string;
    expected_return: number | null;
    years_to_target: number | null;
    delta_years: number | null;
}

/** One row of the "Take less risk" lever. */
export interface ForecastVolatilityLeverRow {
    label: string;
    volatility: number | null;
    years_to_target: number | null;
    delta_years: number | null;
}

/** First step of all three levers applied together. */
export interface ForecastCombinedLever {
    label: string;
    years_to_target: number | null;
    delta_years: number | null;
}

/** W-2: echoes the (clamped) slider params actually used — present ONLY
 * when at least one of savings_pct/return_pp/volatility_pp was supplied on
 * the request; absent entirely on the plain (no query params) call. */
export interface ForecastLeversApplied {
    savings_pct: number | null;
    return_pp: number | null;
    volatility_pp: number | null;
}

/** W-1 (docs/plans/2026-07-26-your-path-design-implementation.md §3) — the
 * single resolved North Star target, from src.services.goal_resolver.
 * `source: "config_fallback"` means no active retirement goal exists in the
 * Goals table; the UI MUST surface a prompt to create one (never present the
 * fallback figure as the owner's own goal). */
export interface ForecastGoal {
    target_amount: number;
    source: 'goals' | 'config_fallback';
    goal_id: number | null;
    name: string | null;
    target_date: string | null;
    fallback_reason: string | null;
}

/** Response from GET /forecast/levers. */
export interface ForecastLevers {
    base: ForecastLeversBase;
    levers: {
        savings: ForecastSavingsLeverRow[];
        return: ForecastReturnLeverRow[];
        volatility: ForecastVolatilityLeverRow[];
    };
    combined: ForecastCombinedLever;
    /** W-2 — only present when the request supplied at least one slider param. */
    applied?: ForecastLeversApplied;
    goal: ForecastGoal;
    assumption?: ForecastAssumption | null;
}

// ── Reporting-currency types (Program DCY WS-5e, WS-6; use-money.md) ────────────────────────────
// Several interfaces below are declaration-merged onto the interfaces defined earlier in this file, so those
// keep their original shape and the new optional keys live together here.
/** Envelope of a stored-audit-record route (text-outputs-currency.md T2, T9.3): served CNY in every
 *  view; a USD request gets `reason: "cny_by_design"` (WS-6 shows the note and formats in CNY). */
export interface CnyByDesignEnvelope {
  reporting_currency: 'CNY' | 'USD';
  fx_rate: number | null;
  fx_as_of: string | null;
  currency_meta: {
    requested: 'CNY' | 'USD';
    requested_from: 'query' | 'profile' | 'default';
    fx_pair: string;
    fx_source: string | null;
    fx_basis: string;
    reason: null | 'endpoint_not_converted' | 'rate_unavailable' | 'cny_by_design';
  };
}
/** Envelope of the audit routes served in R (text-outputs-currency.md T9.1): live holdings sums in the
 *  served currency; stored sync records stay CNY (`cny_by_design_fields`). The pages format in CNY until WS-6. */
export interface AuditLiveEnvelope {
  reporting_currency?: CnyByDesignEnvelope['reporting_currency'];
  fx_rate?: number | null;
  fx_as_of?: string | null;
  currency_meta?: CnyByDesignEnvelope['currency_meta'];
}
// The 5e-3 additions are on the interfaces it names: `UnforcedError` (est_cost_in_view, est_cost_in_view_reason)
// and `ValueTrapContext.position` (market_value in R, value_currency, market_value_reason).
/** Envelope keys of `POST /ai-advisor/context/render` (text-outputs-currency.md T10, T16): the rendered text's
 *  amounts are in `reporting_currency`; its first line states it. Optional until WS-6 reads them. */
export interface ContextRenderEnvelope {
  reporting_currency?: 'CNY' | 'USD';
  fx_rate?: number | null;
  fx_as_of?: string | null;
  currency_meta?: CnyByDesignEnvelope['currency_meta'];
}
/** GET/PUT /settings/reporting-currency (reporting-currency.md A2). */
export interface ReportingCurrencySetting {
  reporting_currency: 'CNY' | 'USD';
  stored: 'CNY' | 'USD' | null;
  requested_from: 'profile' | 'default';
  supported: Array<'CNY' | 'USD'>;
  usd_rate_available: boolean;
}

/** The four envelope keys of a response served in the reporting currency (all optional: array bodies and
 *  non-envelope routes carry none; `servedOf` reads the headers first). */
export interface MoneyEnvelope<M = CnyByDesignEnvelope['currency_meta']> {
  reporting_currency?: 'CNY' | 'USD';
  fx_rate?: number | null;
  fx_as_of?: string | null;
  currency_meta?: M;
}
// Stored brief, review and analysis rows keep the currency they were written in (text-outputs-currency.md T11).
// Nothing is served in R: no envelope. A row written before WS-5e reads written_currency 'CNY', rate and date null.
// The keys are added to the interfaces by declaration merging, so the interfaces above stay as they were.
export interface WrittenCurrency {
  written_currency: GoalCurrency;
  written_fx_rate: number | null;
  written_fx_as_of: string | null;
}
export interface BriefResponse extends Partial<WrittenCurrency> {}
export interface BriefHistoryItem extends Partial<WrittenCurrency> {}
export interface ReviewDetailBase extends Partial<WrittenCurrency> {}
export interface ReviewHistoryItem extends Partial<WrittenCurrency> {}
export interface AnalysisResult extends Partial<WrittenCurrency> {}
export interface AnalysisHistoryItem extends Partial<WrittenCurrency> {}
// The stored config of a new row (a generation response's context_config), beside language.
export interface WrittenConfigKeys {
  reporting_currency?: GoalCurrency;
  fx_rate?: number | null;
  fx_as_of?: string | null;
}
export interface ContextConfig extends WrittenConfigKeys {}
// Row 32: the asset analysis' position holds market_value in value_currency (R); old rows hold market_value_cny.
export interface AnalysisPosition {
  quantity: number;
  cost_price_unit: number;
  market_value: number | null;
  value_currency: GoalCurrency;
  market_value_reason?: string;
  market_value_note?: string;
  market_price_unit: number;
  currency: string | null;
}
// Goal-bound keys of goals-target-currency.md G4/G6/G7. The interfaces below are merged (declaration
// merging), so the 5d-era interfaces above stay untouched. The Goal, GoalLive, GoalCreate and GoalUpdate keys
// (G2) are on those interfaces.
/** The keys a goal-bound block states: evaluated in G, amounts in R at today's rate (G4, G7). */
export interface GoalStatedKeys {
  target_currency?: GoalCurrency;
  evaluation_currency?: GoalCurrency;
  amounts_rate_basis?: 'today';
  return_currency?: GoalCurrency;
}
/** `GET /forecast/levers` base: the figures are G figures shown in R at today's rate. */
export interface ForecastLeversBase extends GoalStatedKeys {
  current_nw_reason?: string | null;
  /** "available", or why the run-rate is unknown; then `monthly_contribution` is the scenario's assumed 0 (B20). */
  run_rate_status?: string;
}
export interface ForecastGoal {
  target_currency?: GoalCurrency;
}
/** `GET /analytics/projection`: bands in R; `return_currency` names the currency of the default return/volatility. */
export interface ProjectionResult {
  return_currency?: GoalCurrency;
  return_unknown_reason?: string | null;
}
export interface ProjectionDefaults {
  return_currency?: GoalCurrency;
  return_unknown_reason?: string | null;
  avg_monthly_investment_12m_reason?: string | null;
  avg_monthly_investment_36m_reason?: string | null;
}
export interface GlidePathAssumptions extends GoalStatedKeys {
  current_nw_reason?: string | null;
}
/** What `writtenCurrencyOf` reads: a stored row's `written_currency`, or the keys a fresh generation stores
 *  in its config (`WrittenConfigKeys`) or portfolio context. A row with none of them was written in CNY. */
/** A fresh generation response, carrying the written keys when the server read the row back (6-4b). */
export interface ReviewResponse extends Partial<WrittenCurrency> {}
/** The cross-check generate response names no currency today (reported to the lead); strict label until it does. */
export interface CrossCheckAuditResult extends Partial<WrittenCurrency> {}
export interface WrittenSource extends Partial<WrittenCurrency> {
  context_config?: { reporting_currency?: unknown } | null;
  portfolio_context?: { reporting_currency?: unknown } | null;
}

export interface CnLedgerChange { field: string; before: string | number | null; after: string | number | null }

/** A row that may have replaced an unclear correction (B32): what differs from the old row. */
export interface CnLedgerCandidate {
    transaction_id: number;
    transaction_date: string;
    transaction_type: string;
    account: string | null;
    quantity: number | null;
    amount: number | null;
    changed: CnLedgerChange[];
}

/** A CN Funds ledger row the workbook corrected (BACKLOG D1, docs/api-specs/cn-ledger-corrections.md).
 *  `needs_choice` (B32): the replacement is unclear; the owner picks one of `candidates` to archive it. */
export interface CnLedgerCorrection {
    transaction_id: number;
    replacement_id: number | null;
    status?: 'ready' | 'needs_choice';
    reason?: 'no_fit' | 'several_fits' | 'later_other_kind';
    candidates?: CnLedgerCandidate[];
    detected_at: string | null;
    transaction_date: string;
    fund_code: string;
    fund_name: string | null;
    transaction_type: string;
    quantity: number | null;
    changed: CnLedgerChange[];
}

// ── What changed since the last sync (docs/api-specs/since-last-sync.md A2) ──────────────────
export type SinceLastSyncReason =
    | 'no_previous_sync_snapshot' | 'forecast_not_recorded' | 'evaluation_currency_changed' | 'stored_cny_only';
export type SinceLastSyncCauseKey = 'market' | 'currency' | 'trades' | 'balances' | 'constant_value';

export interface SinceLastSyncPoint {
    sync_id: number;
    recorded_at: string | null;
    as_of: string;
    snapshot_date: string | null;
    started_by: 'owner' | 'agent' | 'unknown';
    sync_audit_id: string | null;
    usd_cny: number | null;
}

export interface SinceLastSyncCause {
    key: SinceLastSyncCauseKey;
    amount: number;
    asset_count: number;
    reason: 'not_recorded' | null;
}

export interface SinceLastSyncAsset {
    asset_id: string;
    name: string;
    name_cn: string | null;   // the remainder row's Chinese label
    top_class: string | null;
    status: 'continuing' | 'new' | 'removed' | 'traded';
    method: 'exact' | 'estimate' | 'constant' | 'not_included';
    value_before: number;
    value_after: number;
    change: number;
    market: number | null;
    currency: number;
    trades: number | null;
    balances: number | null;
    constant_value: number | null;
}

export interface SinceLastSyncNetWorth {
    before: number;
    after: number;
    change: number;
    change_pct: number | null;
    causes: SinceLastSyncCause[];
    not_attributed: number;
    recorded_before: number | null;
    recorded_after: number | null;
    valuation_basis_before: number | null;
    valuation_basis_after: number | null;
    external_money_in: number | null;
    assets: SinceLastSyncAsset[];
    new_assets: string[];
    removed_assets: string[];
    unknown_assets: string[];
    reclassified: { asset_id: string; name: string; from_class: string; to_class: string; value: number | null; moves_scope: boolean }[] | null;
    reclassified_reason: 'classes_not_recorded' | null;
    not_included_note: { count: number; value_after: number } | null;
}

export interface SinceLastSyncPnlLine { before: number; after: number; change: number }

export interface SinceLastSyncForecastInputs {
    current_nw: number | null;
    monthly_contribution: number;
    contribution_status: 'available' | 'assumed' | 'unavailable';
    expected_return: number | null;
    volatility: number | null;
    return_basis: 'measured' | 'assumption' | 'unavailable';
    target: number | null;
}

export interface SinceLastSyncForecast {
    evaluation_currency: 'CNY' | 'USD';
    years_before: number | null;
    years_after: number | null;
    change: number | null;
    crossing_year_before: number | null;
    crossing_year_after: number | null;
    steps: { key: 'net_worth' | 'contribution' | 'return' | 'target'; change: number | null; reason: 'unreachable' | null }[];
    inputs_before: SinceLastSyncForecastInputs;
    inputs_after: SinceLastSyncForecastInputs;
}

export interface SinceLastSyncResponse {
    start: SinceLastSyncPoint | null;
    end: SinceLastSyncPoint | null;
    start_rule: 'previous_day' | 'previous_run' | null;
    scope: 'rebalanceable' | 'all_assets';
    net_worth: SinceLastSyncNetWorth | null;
    net_worth_reason: SinceLastSyncReason | null;
    pnl: { lifetime: SinceLastSyncPnlLine; unrealized: SinceLastSyncPnlLine; realized: SinceLastSyncPnlLine } | null;
    pnl_reason: SinceLastSyncReason | null;
    forecast: SinceLastSyncForecast | null;
    forecast_reason: SinceLastSyncReason | null;
    problems: string[];
    computed_at: string;
    reporting_currency?: 'CNY' | 'USD';
}

// === Headline Figure Drill-Down (P2) ===
export type DrilldownMetric = 'lifetime_gain' | 'unrealized_pnl' | 'xirr';
export type DrilldownSurface = 'returns' | 'dashboard' | 'wealthos';

export interface DrilldownExcludedAsset {
    asset_id: string;
    name: string;
    top_class: string;
    top_class_cn?: string | null;
    market_value: number | null;
    market_value_reason?: string | null;
    realized: number | null;
    realized_reason?: string | null;
    reason: string | null;
}

export interface LifetimeGainDrilldownAsset {
    asset_id: string;
    name: string;
    top_class: string;
    top_class_cn?: string | null;
    sub_class: string;
    status: 'ACTIVE' | 'CLOSED';
    treatment: string;
    market_value: number | null;
    market_value_reason?: string | null;
    cost_basis: number | null;
    cost_basis_reason?: string | null;
    unrealized: number | null;
    unrealized_reason?: string | null;
    realized: number | null;
    realized_reason?: string | null;
    lifetime: number | null;
    lifetime_reason?: string | null;
    native_currency: string | null;
    realized_currency?: string | null;
    unrealized_native: number | null;
    realized_native: number | null;
    share_of_lifetime_pct: number | null;
    first_acquired: string | null;
    has_manual_data: boolean;
}

export interface LifetimeGainDrilldown {
    metric: 'lifetime_gain';
    period: PerformancePeriod;
    start_date: string | null;
    snapshot_date: string | null;
    headline: {
        lifetime_pl: number | null;
        lifetime_pl_reason: string | null;
        unrealized_pl: number | null;
        unrealized_pl_reason: string | null;
        realized_pl: number | null;
        realized_pl_reason: string | null;
        cost_basis: number | null;
        cost_basis_reason: string | null;
        net_worth: number | null;
        net_worth_reason: string | null;
    };
    scope: {
        key: 'rebalanceable_portfolio' | 'full_portfolio';
        include_non_rebalanceable: boolean;
        included_groups: string[];
        excluded_groups: string[];
        fx_basis: 'constant_fx_price_only';
        period_note: 'all_time_cumulative' | 'period_realized_plus_open_unrealized';
    };
    by_status: {
        active_costed: { count: number; unrealized: number | null; unrealized_reason?: string | null; realized: number | null; realized_reason?: string | null; lifetime: number | null; lifetime_reason?: string | null };
        closed: { count: number; realized: number | null; realized_reason?: string | null; lifetime: number | null; lifetime_reason?: string | null };
        cash_flat: { count: number; market_value: number | null; market_value_reason?: string | null; realized: number | null; realized_reason?: string | null };
        uncosted: { count: number; market_value: number | null; market_value_reason?: string | null; realized: number | null; realized_reason?: string | null };
        excluded_by_toggle: { count: number; market_value: number | null; market_value_reason?: string | null; realized: number | null; realized_reason?: string | null };
    };
    assets: LifetimeGainDrilldownAsset[];
    uncosted_assets: DrilldownExcludedAsset[];
    excluded_assets: DrilldownExcludedAsset[];
    periods: {
        basis: 'investment_accounts_monthly';
        years: Array<{
            year: number;
            start_date: string;
            end_date: string;
            opening_value: number | null;
            net_external_flow: number | null;
            investment_gain: number | null;
            closing_value: number | null;
            month_count: number;
        }>;
        unavailable_reason?: string | null;
        bridge_to_headline: {
            period_start?: string | null;
            as_of?: string | null;
            last_month_end?: string | null;
            today?: string | null;
            returns_investment_gain: number | null;
            overview_lifetime_pl: number | null;
            lines: Array<{ key: string; label?: string; amount: number | null }>;
        } | null;
        bridge_unavailable_reason?: string | null;
    };
    reconciliation: {
        assets_sum: number | null;
        headline_amount: number | null;
        difference: number | null;
        reconciled: boolean;
    };
    reporting_currency?: 'CNY' | 'USD';
}

export interface UnrealizedBucketAsset {
    asset_id: string;
    name: string;
    top_class: string;
    top_class_cn?: string | null;
    sub_class: string;
    treatment: string;
    cost_basis: number | null;
    cost_basis_reason?: string | null;
    market_value: number | null;
    market_value_reason?: string | null;
    unrealized: number | null;
    unrealized_reason?: string | null;
    unrealized_pct: number | null;
    native_currency: string | null;
    unrealized_native: number | null;
    first_acquired: string | null;
}

export interface UnrealizedBucket {
    count: number;
    total_unrealized: number | null;
    total_unrealized_reason?: string | null;
    cost_basis: number | null;
    cost_basis_reason?: string | null;
    market_value: number | null;
    market_value_reason?: string | null;
    assets: UnrealizedBucketAsset[];
}

export interface UnrealizedPnlDrilldown {
    metric: 'unrealized_pnl';
    period: PerformancePeriod;
    snapshot_date: string | null;
    headline: {
        unrealized_pl: number | null;
        unrealized_pl_reason: string | null;
        unrealized_pct: number | null;
        non_cash_unrealized_pct: number | null;
        cost_basis: number | null;
        cost_basis_reason?: string | null;
        non_cash_cost_basis: number | null;
        non_cash_cost_basis_reason?: string | null;
        measurable_value: number | null;
        measurable_value_reason?: string | null;
        net_worth: number | null;
        net_worth_reason?: string | null;
    };
    scope: {
        key: 'rebalanceable_portfolio' | 'full_portfolio';
        include_non_rebalanceable: boolean;
        included_groups: string[];
        excluded_groups: string[];
        fx_basis: 'constant_fx_price_only';
        denominator_includes_cash: boolean;
    };
    buckets: {
        losses: UnrealizedBucket;
        gains: UnrealizedBucket;
        flat_cash: UnrealizedBucket;
        unknown?: UnrealizedBucket;
    };
    uncosted_assets: DrilldownExcludedAsset[];
    excluded_assets: DrilldownExcludedAsset[];
    by_class: Array<{
        top_class: string;
        top_class_cn?: string | null;
        cost_basis: number | null;
        cost_basis_reason?: string | null;
        market_value: number | null;
        market_value_reason?: string | null;
        unrealized: number | null;
        unrealized_reason?: string | null;
        unrealized_pct: number | null;
        loss_count: number;
        gain_count: number;
    }>;
    by_vintage: Array<{
        year: string;
        count: number;
        cost_basis: number | null;
        cost_basis_reason?: string | null;
        market_value: number | null;
        market_value_reason?: string | null;
        unrealized: number | null;
        unrealized_reason?: string | null;
        unrealized_pct: number | null;
    }>;
    reconciliation: {
        gains_plus_losses: number | null;
        headline_amount: number | null;
        difference: number | null;
        reconciled: boolean;
    };
    reporting_currency?: 'CNY' | 'USD';
}

export interface XirrDrilldown {
    metric: 'xirr';
    surface: DrilldownSurface;
    period: string;
    start_date: string | null;
    end_date: string | null;
    headline: {
        xirr_pct: number | null;
        xirr_reason: string | null;
        twr_pct: number | null;
        accounts_only_xirr_pct: number | null;
        opening_value: number | null;
        net_external_flow: number | null;
        investment_gain: number | null;
        closing_value: number | null;
        flow_count: number;
    };
    scope: {
        key: 'investment_accounts' | 'investment_accounts_and_fixed_assets';
        include_non_rebalanceable: boolean;
        toggle_applies: boolean;
        included_accounts: string[];
        excluded_groups: string[];
        scope_reconciliation: {
            investment_accounts: number | null;
            investment_accounts_reason?: string | null;
            net_worth: number | null;
            net_worth_reason?: string | null;
            outside_total: number | null;
            outside_total_reason?: string | null;
            outside: Array<{
                asset_class: string;
                asset_class_cn?: string | null;
                value: number | null;
                value_reason?: string | null;
            }>;
            excluded_from_net_worth: number | null;
            excluded_from_net_worth_reason?: string | null;
        } | null;
    };
    periods: Array<{
        year: number;
        start_date: string;
        end_date: string;
        opening_value: number | null;
        net_external_flow: number | null;
        investment_gain: number | null;
        closing_value: number | null;
        twr_pct: number | null;
        xirr_pct: number | null;
        flow_count: number;
        month_count?: number;
        months: Array<{
            month: string;
            opening_value: number | null;
            net_external_flow: number | null;
            investment_gain: number | null;
            closing_value: number | null;
            twr_pct: number | null;
        }>;
    }>;
    periods_unavailable_reason?: string | null;
    flows_by_source: Array<{
        source: string;
        inflows: number | null;
        inflows_reason?: string | null;
        outflows: number | null;
        outflows_reason?: string | null;
        net_flow: number | null;
        net_flow_reason?: string | null;
        count: number;
    }>;
    top_flows: Array<{
        event_date: string;
        source: string;
        kind: string;
        amount: number | null;
        amount_reason?: string | null;
        original_amount: number | null;
        original_currency: string | null;
        evidence_status: string | null;
    }>;
    by_account_xirr: {
        basis: 'transaction_constant_fx';
        portfolio_xirr_pct: number | null;
        covered_pct: number | null;
        accounts: Array<{ name: string; xirr_pct: number | null; covered_pct: number | null; asset_count: number }>;
        classes: Array<{ name: string; xirr_pct: number | null; covered_pct: number | null; asset_count: number }>;
        assets: Array<{ asset_id: string; name: string; top_class: string; top_class_cn?: string | null; xirr_pct: number | null; market_value: number | null; market_value_reason?: string | null }>;
    } | null;
    by_account_xirr_unavailable_reason?: string | null;
    fixed_asset_adjustment: {
        accounts_only_xirr_pct: number | null;
        with_fixed_xirr_pct: number | null;
        fixed_assets_count: number;
    } | null;
    reconciliation: {
        periods_gain_sum: number | null;
        bridge_gain: number | null;
        gain_difference: number | null;
        periods_flow_sum: number | null;
        bridge_flow: number | null;
        flow_difference: number | null;
        reconciled: boolean;
    };
    reporting_currency?: 'CNY' | 'USD';
}
