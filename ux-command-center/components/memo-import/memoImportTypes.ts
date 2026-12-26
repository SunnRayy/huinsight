/** Shared types, field specs, synthetic JSON template & helpers for Phase 3B Strategy Import Desk. */
import * as apiBarrel from '../../src/services/api';
import {
  memoImportApi,
  type ProposalEntityType,
  type ProposalFieldDiff,
  type ProposalItemDetail,
} from '../../src/services/api/memoImport';

export {
  buildAssetSelectOptions,
  collectItemWarnings,
  formatImportWarning,
  localizeValidationError,
} from './memoImportWarnings';

export const MAX_MEMO_FILES = 10;
export const MAX_MEMO_FILE_BYTES = 150_000;
export const MAX_MEMO_TOTAL_BYTES = 512_000;

export const ENTITY_TYPE_ORDER: readonly ProposalEntityType[] = [
  'emergency_fund',
  'ratio_group',
  'valuation_anchor',
  'obligation',
  'cash_earmark',
  'asset_thesis',
  'deviation_exemption',
];

export const JSON_PROPOSAL_TEMPLATE = JSON.stringify(
  {
    source_label: 'External AI Strategy Session',
    summary: 'Proposed band update, annual review reminder, and deployment earmark',
    items: [
      {
        entity_type: 'ratio_group',
        payload: {
          group_key: 'metal_basket',
          name: 'Metal Basket',
          target_pct: 7.0,
          buy_below_pct: 5.0,
          sell_above_pct: 9.0,
          match_asset_ids: ['DEMO_METAL_A'],
          match_classes: [],
        },
        source_excerpt: 'Raise Metal Basket target to 7% (buy below 5%, trim above 9%).',
      },
      {
        entity_type: 'obligation',
        payload: {
          title: 'Annual standing-order review',
          category: 'review_calendar',
          due_date: '2027-01-28',
          remind_days_before: 14,
          recurrence_months: 12,
        },
        source_excerpt: 'Complete annual standing-order review by 2027-01-28.',
      },
      {
        entity_type: 'cash_earmark',
        payload: {
          name: 'Q1 Equity Deployment Pool',
          purpose: 'Staged deployment on valuation gate triggers',
          category: 'deployment_pool',
          allocation_mode: 'fixed_amount',
          amount: 100000,
          currency: 'CNY',
          deadline_date: '2027-04-06',
        },
      },
    ],
  },
  null,
  2,
);

export type EditFieldKind = 'text' | 'textarea' | 'number' | 'int' | 'date' | 'csv' | 'boolean' | 'select' | 'asset_select';

export interface FieldSpec {
  key: string;
  kind: EditFieldKind;
  options?: readonly string[];
}

export const ENTITY_EDIT_FIELDS: Record<ProposalEntityType, readonly FieldSpec[]> = {
  emergency_fund: [
    { key: 'mode', kind: 'select', options: ['unset', 'fixed_amount', 'linked_assets'] },
    { key: 'fixed_amount', kind: 'number' },
    { key: 'fixed_currency', kind: 'select', options: ['CNY', 'USD'] },
    { key: 'linked_asset_ids', kind: 'csv' },
    { key: 'notes', kind: 'text' },
  ],
  ratio_group: [
    { key: 'group_key', kind: 'text' },
    { key: 'name', kind: 'text' },
    { key: 'name_cn', kind: 'text' },
    { key: 'target_pct', kind: 'number' },
    { key: 'buy_below_pct', kind: 'number' },
    { key: 'sell_above_pct', kind: 'number' },
    { key: 'exception_low_pct', kind: 'number' },
    { key: 'exception_high_pct', kind: 'number' },
    { key: 'rounding_step', kind: 'number' },
    { key: 'match_asset_ids', kind: 'csv' },
    { key: 'match_classes', kind: 'csv' },
    { key: 'funding_source_note', kind: 'text' },
    { key: 'notes', kind: 'text' },
  ],
  valuation_anchor: [
    { key: 'ticker', kind: 'text' },
    { key: 'metric', kind: 'select', options: ['pb_ratio'] },
    { key: 'invalidation_threshold', kind: 'number' },
    { key: 'recovery_threshold', kind: 'number' },
    { key: 'historical_median', kind: 'number' },
    { key: 'manual_denominator', kind: 'number' },
    { key: 'denominator_as_of', kind: 'date' },
    { key: 'notes', kind: 'text' },
  ],
  obligation: [
    { key: 'title', kind: 'text' },
    {
      key: 'category',
      kind: 'select',
      options: ['hard_deadline', 'review_calendar', 'standing_order', 'compliance_window', 'system_task'],
    },
    { key: 'due_date', kind: 'date' },
    { key: 'remind_days_before', kind: 'int' },
    { key: 'recurrence_months', kind: 'int' },
    { key: 'asset_id', kind: 'asset_select' },
    { key: 'group_key', kind: 'text' },
    { key: 'rule_bucket', kind: 'select', options: ['', 'compliance', 'value', 'ratio', 'liquidity'] },
    { key: 'target_quantity', kind: 'number' },
    { key: 'notes', kind: 'text' },
  ],
  cash_earmark: [
    { key: 'name', kind: 'text' },
    { key: 'purpose', kind: 'text' },
    {
      key: 'category',
      kind: 'select',
      options: ['deployment_pool', 'standing_order', 'tax_reserve', 'major_expense', 'staging_pool', 'other'],
    },
    {
      key: 'allocation_mode',
      kind: 'select',
      options: ['fixed_amount', 'linked_asset_amount', 'linked_asset_shares'],
    },
    { key: 'amount', kind: 'number' },
    { key: 'currency', kind: 'select', options: ['', 'CNY', 'USD', 'HKD'] },
    { key: 'asset_id', kind: 'asset_select' },
    { key: 'shares', kind: 'number' },
    { key: 'deadline_date', kind: 'date' },
    { key: 'status', kind: 'select', options: ['active', 'released', 'spent'] },
    { key: 'notes', kind: 'text' },
  ],
  asset_thesis: [
    { key: 'asset_id', kind: 'asset_select' },
    { key: 'thesis_summary', kind: 'textarea' },
    { key: 'invalidation_criteria', kind: 'textarea' },
    { key: 'exit_plan', kind: 'text' },
    { key: 'next_review_date', kind: 'date' },
    { key: 'review_cadence_days', kind: 'int' },
    { key: 'anchor_ticker', kind: 'text' },
    { key: 'rule_bucket', kind: 'select', options: ['', 'compliance', 'value', 'ratio', 'liquidity'] },
    { key: 'status', kind: 'select', options: ['active', 'archived'] },
  ],
  deviation_exemption: [
    { key: 'asset_class', kind: 'text' },
    { key: 'direction', kind: 'select', options: ['overweight', 'underweight', 'any'] },
    { key: 'max_exempt_drift_pp', kind: 'number' },
    { key: 'expires_on', kind: 'date' },
    {
      key: 'reason_code',
      kind: 'select',
      options: [
        'dry_powder_deployment',
        'emergency_fund_scope',
        'compliance_exit_gap',
        'earmarked_staging_pool',
        'strategic_transition',
        'other',
      ],
    },
    { key: 'reason_note', kind: 'text' },
    { key: 'is_active', kind: 'boolean' },
  ],
};

export function resolveMemoImportApi(): typeof memoImportApi {
  const b = apiBarrel as Partial<typeof memoImportApi> & { api?: Partial<typeof memoImportApi> };
  return {
    parseMemos: b.parseMemos ?? b.api?.parseMemos ?? memoImportApi.parseMemos,
    proposeJson: b.proposeJson ?? b.api?.proposeJson ?? memoImportApi.proposeJson,
    listProposalBatches: b.listProposalBatches ?? b.api?.listProposalBatches ?? memoImportApi.listProposalBatches,
    getProposalBatch: b.getProposalBatch ?? b.api?.getProposalBatch ?? memoImportApi.getProposalBatch,
    patchProposalItem: b.patchProposalItem ?? b.api?.patchProposalItem ?? memoImportApi.patchProposalItem,
    deleteProposalItem: b.deleteProposalItem ?? b.api?.deleteProposalItem ?? memoImportApi.deleteProposalItem,
    bulkSelectProposalItems: b.bulkSelectProposalItems ?? b.api?.bulkSelectProposalItems ?? memoImportApi.bulkSelectProposalItems,
    applyProposalBatch: b.applyProposalBatch ?? b.api?.applyProposalBatch ?? memoImportApi.applyProposalBatch,
    undoProposalBatch: b.undoProposalBatch ?? b.api?.undoProposalBatch ?? memoImportApi.undoProposalBatch,
    discardProposalBatch: b.discardProposalBatch ?? b.api?.discardProposalBatch ?? memoImportApi.discardProposalBatch,
    getLLMHealthCheck: b.getLLMHealthCheck ?? b.api?.getLLMHealthCheck ?? memoImportApi.getLLMHealthCheck,
    runLLMHealthCheck: b.runLLMHealthCheck ?? b.api?.runLLMHealthCheck ?? memoImportApi.runLLMHealthCheck,
  };
}

export function buildInitialEditValues(
  entityType: ProposalEntityType,
  payload: Record<string, unknown>,
): Record<string, string | boolean> {
  const out: Record<string, string | boolean> = {};
  for (const spec of ENTITY_EDIT_FIELDS[entityType]) {
    const raw = payload[spec.key];
    if (spec.kind === 'boolean') {
      out[spec.key] = raw === undefined ? true : Boolean(raw);
    } else if (spec.kind === 'csv') {
      out[spec.key] = Array.isArray(raw) ? raw.map(String).join(', ') : typeof raw === 'string' ? raw : '';
    } else {
      out[spec.key] = raw === null || raw === undefined ? '' : String(raw);
    }
  }
  return out;
}

export function buildEditedPayload(
  entityType: ProposalEntityType,
  basePayload: Record<string, unknown>,
  values: Record<string, string | boolean>,
): Record<string, unknown> {
  const next: Record<string, unknown> = { ...basePayload };
  for (const spec of ENTITY_EDIT_FIELDS[entityType]) {
    const val = values[spec.key];
    if (spec.kind === 'boolean') {
      next[spec.key] = Boolean(val);
      continue;
    }
    const str = typeof val === 'string' ? val.trim() : '';
    if (spec.kind === 'csv') {
      next[spec.key] = str ? str.split(',').map((s) => s.trim()).filter(Boolean) : [];
    } else if (spec.kind === 'number') {
      next[spec.key] = str === '' ? null : Number(str);
    } else if (spec.kind === 'int') {
      next[spec.key] = str === '' ? null : Number.parseInt(str, 10);
    } else {
      next[spec.key] = str === '' ? null : str;
    }
  }
  if (entityType === 'cash_earmark') {
    const mode = next.allocation_mode;
    if (mode === 'fixed_amount') {
      next.asset_id = null;
      next.shares = null;
    } else if (mode === 'linked_asset_amount') {
      next.shares = null;
    } else if (mode === 'linked_asset_shares') {
      next.amount = null;
      next.currency = null;
    }
  }
  return next;
}

/** Fields the user changed in the editor. An empty input for a field that had no value is not a change. */
export function changedPayloadFields(base: Record<string, unknown>, next: Record<string, unknown>): string[] {
  const normalize = (v: unknown) => (v === undefined || v === '' || (Array.isArray(v) && v.length === 0) ? null : v);
  return Object.keys(next).filter((k) => JSON.stringify(normalize(base[k])) !== JSON.stringify(normalize(next[k])));
}

export function formatDiffValue(val: unknown): string {
  if (val === null || val === undefined || val === '') return '—';
  if (Array.isArray(val)) return val.length === 0 ? '—' : val.map(String).join(', ');
  if (typeof val === 'object') return JSON.stringify(val);
  return String(val);
}

export function computeFieldDiffs(item: ProposalItemDetail): ProposalFieldDiff[] {
  if (Array.isArray(item.field_diffs) && item.field_diffs.length > 0) {
    return item.field_diffs;
  }
  if (item.diff_action !== 'update' || !item.existing_snapshot) return [];
  const diffs: ProposalFieldDiff[] = [];
  for (const [k, after] of Object.entries(item.payload)) {
    const before = item.existing_snapshot[k];
    if (JSON.stringify(before ?? null) !== JSON.stringify(after ?? null)) {
      diffs.push({ field: k, before, after });
    }
  }
  return diffs;
}

export function summarizeProposalPayload(entityType: ProposalEntityType, p: Record<string, unknown>): string {
  switch (entityType) {
    case 'emergency_fund':
      return p.mode === 'fixed_amount'
        ? `${String(p.mode)} · ${formatDiffValue(p.fixed_amount)} ${formatDiffValue(p.fixed_currency)}`
        : String(p.mode ?? 'unset');
    case 'ratio_group':
      return `${formatDiffValue(p.name)} (${formatDiffValue(p.group_key)}) · ${formatDiffValue(p.buy_below_pct)}% / ${formatDiffValue(p.target_pct)}% / ${formatDiffValue(p.sell_above_pct)}%`;
    case 'valuation_anchor':
      return `${formatDiffValue(p.ticker)} · ${formatDiffValue(p.metric)} (${formatDiffValue(p.recovery_threshold)} – ${formatDiffValue(p.invalidation_threshold)})`;
    case 'obligation':
      return `${formatDiffValue(p.title)} · ${formatDiffValue(p.due_date)}`;
    case 'cash_earmark':
      return p.allocation_mode === 'linked_asset_shares'
        ? `${formatDiffValue(p.name)} · ${formatDiffValue(p.shares)} (${formatDiffValue(p.asset_id)})`
        : `${formatDiffValue(p.name)} · ${formatDiffValue(p.amount)} ${formatDiffValue(p.currency)}`;
    case 'asset_thesis':
      return `${formatDiffValue(p.asset_id)} · ${formatDiffValue(p.thesis_summary)}`;
    case 'deviation_exemption':
      return `${formatDiffValue(p.asset_class)} (${formatDiffValue(p.direction)}) · ${formatDiffValue(p.reason_code)}`;
  }
}
