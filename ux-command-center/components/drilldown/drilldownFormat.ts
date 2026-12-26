import type { TFunction } from 'i18next';
import { EMPTY_VALUE } from '../../src/utils/formatMoney';

export const POSITIVE_CLS = 'text-emerald-600 dark:text-emerald-400';
export const NEGATIVE_CLS = 'text-rose-600 dark:text-rose-400';
export const MUTED_CLS = 'text-slate-400';

export function toneClass(v: number | null | undefined): string {
  if (v == null || v === 0) return MUTED_CLS;
  return v > 0 ? POSITIVE_CLS : NEGATIVE_CLS;
}

export function fmtPct(v: number | null | undefined, digits = 2): string {
  if (v == null || !Number.isFinite(v)) return EMPTY_VALUE;
  return `${v > 0 ? '+' : ''}${v.toFixed(digits)}%`;
}

const KNOWN_REASONS = new Set([
  'missing_rate',
  'missing_native',
  'computation_failed',
  'no_data',
  'no_monthly_inputs',
  'insufficient_snapshots',
  'insufficient_history',
  'coverage_or_endpoint_unavailable',
  'no_solution',
  'multiple_roots',
  'numerical_failure',
  'no_converged_root_in_solver_range',
  'residual_too_large',
  'fixed_asset_cost_unknown',
  'fixed_asset_value_unknown',
  'bridge_unavailable',
  'input_changed_or_incomplete',
]);

export function translateReason(t: TFunction, reason: string | null | undefined): string {
  if (!reason) return t('drilldown.reasons.default');
  return KNOWN_REASONS.has(reason)
    ? t(`drilldown.reasons.${reason}`)
    : t('drilldown.reasons.default');
}

const KNOWN_ASSET_REASONS = new Set([
  'balance_only',
  'non_rebalanceable',
  'no_cost_basis',
  'ledger_incomplete',
]);

export function translateAssetReason(t: TFunction, reason: string | null | undefined): string {
  if (!reason) return '';
  return KNOWN_ASSET_REASONS.has(reason)
    ? t(`drilldown.assetReasons.${reason}`)
    : t('drilldown.assetReasons.other');
}

const KNOWN_FLOW_KINDS = new Set([
  'external_contribution',
  'external_withdrawal',
  'deposit',
  'withdrawal',
  'external_inflow',
  'external_outflow',
  'transfer_in',
  'transfer_out',
  'rsu_vest',
  'schwab_moneylink',
  'ibkr_cash',
  'gold_buy',
  'gold_sell',
  'rsu_net_vest',
  'rsu_sale',
  'cn_bank_in',
  'cn_bank_out',
  'owner_decision',
]);

export function translateFlowKind(t: TFunction, kind: string | null | undefined): string {
  if (!kind) return EMPTY_VALUE;
  const key = kind.toLowerCase();
  return KNOWN_FLOW_KINDS.has(key)
    ? t(`drilldown.flowKinds.${key}`)
    : t('drilldown.flowKinds.other');
}
