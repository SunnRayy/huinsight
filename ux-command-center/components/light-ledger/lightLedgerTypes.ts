/** Shared TypeScript types for Phase 1D Light Web Ledger (docs/api-specs/light-web-ledger.md). */
import type { TypedNumber } from '../valuation/d1Types';

export type ManualFlowDirection = 'opening' | 'in' | 'out';
export type ManualFlowCurrency = 'CNY' | 'USD' | 'HKD';
export type LedgerSourceSystem = 'Gold_Excel' | 'RSU_Excel';
export type LedgerMode = 'excel' | 'web';
export type WebLedgerTxType = 'buy' | 'sell' | 'interest' | 'vest';
export type ArchiveScope = 'all' | 'gold' | 'rsu' | 'manual_flows';

export interface ManualFlowOpening {
  source: 'opening_flow' | 'logged_cost';
  flow_id: number | null;
  date: string;
  amount: number;
  currency: ManualFlowCurrency;
  realized_carried: number | null;
  realized_carried_currency: string;
}

export interface ManualFlowRow {
  id: number;
  asset_id: string;
  flow_date: string;
  direction: ManualFlowDirection;
  amount: number;
  currency: ManualFlowCurrency;
  memo: string | null;
  created_at: string;
  updated_at: string;
  pending: boolean;
  /** False when no P&L figure uses the row: the opening already covers it, or no balance follows the opening. */
  counted?: boolean;
  /** Is the row new money (or money withdrawn) in the contribution reports? Separate from `counted`: an internal
   *  transfer is part of the return and no contribution. */
  contribution_counted?: boolean;
  contribution_reason?: ManualFlowContributionReason | null;
  /** Where an internal-transfer tag on this row comes from ('flow' = this flow, 'month' = whole-month tag). */
  internal_tag_source?: 'flow' | 'month' | null;
}

export type ManualFlowContributionReason =
  | 'internal_transfer_tag' | 'opening_balance' | 'opening_required' | 'superseded_by_reader_ledger';

export interface ManualFlowPnl {
  currency: 'CNY' | 'USD';
  reason: string | null;
  market_value: number | null;
  opening_amount: number | null;
  total_in: number | null;
  total_out: number | null;
  net_in: number | null;
  cost_basis: number | null;
  unrealized: number | null;
  realized: number | null;
  lifetime_return: number | null;
}

export interface PendingFlowsSummary {
  pending_flow_count: number;
  currency: 'CNY' | 'USD';
  reason: string | null;
  pending_inflow: number | null;
  pending_outflow: number | null;
}

export interface ManualFlowAnomaly {
  month: string;
  kind: 'likely_unlogged_in' | 'likely_unlogged_out';
  currency: 'CNY' | 'USD';
  unexplained_amount: number | null;
  reason: string | null;
  share_of_opening_balance_pct: number;
}

export interface BeforeAfterImpact {
  currency: 'CNY' | 'USD';
  opening_month: string;
  historical_tags_preserved: number;
  replaced_months: string[];
  prior_contribution_total: number | null;
  projected_contribution_total: number | null;
  reason: string | null;
}

/** An asset the form can record a flow for. */
export interface EligibleFlowAsset {
  asset_id: string;
  asset_name: string | null;
  /** The asset's own currency; null when no source says, and the owner chooses. */
  currency: ManualFlowCurrency | null;
}

export interface ManualFlowsAsset {
  asset_id: string;
  asset_name: string | null;
  currency?: ManualFlowCurrency | null;
  can_log_flows: boolean;
  opening: ManualFlowOpening | null;
  flows: ManualFlowRow[];
  latest_balance_date: string | null;
  pnl: ManualFlowPnl;
  pending_flows: PendingFlowsSummary;
  anomalies: ManualFlowAnomaly[];
  before_after_impact: BeforeAfterImpact | null;
}

export interface ManualFlowsResponse {
  as_of: string;
  reporting_currency?: 'CNY' | 'USD';
  fx_rate?: number | null;
  fx_as_of?: string | null;
  currency_meta?: Record<string, unknown>;
  assets: ManualFlowsAsset[];
  /** Only in the list of all assets (no `asset_id` asked). */
  eligible_assets?: EligibleFlowAsset[];
}

export interface ManualFlowWritePayload {
  asset_id?: string;
  flow_date: string;
  direction: ManualFlowDirection;
  amount: TypedNumber;
  currency: ManualFlowCurrency;
  memo?: string | null;
}

export interface ManualFlowWriteResult {
  flow: Omit<ManualFlowRow, 'pending'>;
  before_after_impact: BeforeAfterImpact | null;
}

export interface ManualFlowDeleteResult {
  id: number;
  asset_id: string;
  deleted: boolean;
}

export interface AuthorityAssetParity {
  asset_id: string;
  ledger_qty: number;
  current_holding_qty: number;
  difference: number;
  qty_mismatch: boolean;
}

export interface SourceAuthorityStatus {
  source_system: LedgerSourceSystem;
  mode: LedgerMode;
  cutover_date: string | null;
  cutover_at: string | null;
  note: string | null;
  historical_tx_count: number;
  web_entry_count: number;
  latest_historical_tx_date: string | null;
  ledger_qty: number;
  current_holding_qty: number;
  qty_mismatch: boolean;
  unsynced_upload_exists: boolean;
  current_holding_asset_ids: string[];
  assets: AuthorityAssetParity[];
  archived_entry_count?: number;
}

export interface AuthorityStatusResponse {
  today: string;
  sources: SourceAuthorityStatus[];
}

export interface WebLedgerEntry {
  id: number;
  source_system: LedgerSourceSystem;
  asset_id: string;
  transaction_date: string;
  transaction_type: WebLedgerTxType;
  quantity: number;
  unit_price: number;
  gross_amount: number;
  commission_fee: number;
  currency: 'CNY' | 'USD';
  account: string | null;
  tax_withheld_shares: number | null;
  bank_receipt: number | null;
  memo: string | null;
  created_at: string;
  updated_at: string;
}

export interface WebLedgerPosition {
  asset_id: string;
  quantity: number;
  unit_cost: number | null;
  currency: 'CNY' | 'USD';
}

export interface WebLedgerEntryPayload {
  source_system?: LedgerSourceSystem;
  asset_id?: string;
  transaction_date: string;
  transaction_type: WebLedgerTxType;
  quantity: TypedNumber;
  unit_price: TypedNumber;
  gross_amount: TypedNumber;
  commission_fee?: TypedNumber;
  currency: 'CNY' | 'USD';
  account?: string | null;
  tax_withheld_shares?: TypedNumber;
  bank_receipt?: TypedNumber;
  memo?: string | null;
}

export interface WebLedgerEntryWriteResult {
  entry: WebLedgerEntry;
  position: WebLedgerPosition;
}

export interface WebLedgerEntryDeleteResult {
  id: number;
  source_system: LedgerSourceSystem;
  asset_id: string;
  deleted: boolean;
  position: WebLedgerPosition;
}

export interface LightLedgerErrorPayload {
  code?: string;
  message?: string;
  field?: string;
  [key: string]: unknown;
}

export class LightLedgerApiError extends Error {
  status: number;
  code: string | null;
  payload: LightLedgerErrorPayload | null;

  constructor(message: string, status: number, payload: LightLedgerErrorPayload | null = null) {
    super(message);
    this.name = 'LightLedgerApiError';
    this.status = status;
    this.code = payload?.code ?? null;
    this.payload = payload;
  }
}
