/** Mapping kinds, add/edit form state and its save rules (moved out of ReaderMappingsPanel.tsx). */
import { ALLOWED_TRANSACTION_TYPES } from '../../../src/services/api/types';

export interface ActionState { loading: boolean; message: string; ok: boolean }

export type ModalMode = 'add' | 'edit' | null;

export type Tx = (key: string, opts?: Record<string, unknown>) => string;

// reader -> ordered list of (kind, tab label). Single-entry readers render no
// tab bar at all — the one kind is used directly.
export function readerKinds(t: Tx): Record<string, { value: string; label: string }[]> {
  return {
    financial_summary: [{ value: 'fs_column', label: t('readerMappingsPanel.kindLabel.fsColumns') }],
    gold: [{ value: 'id_field_map', label: t('readerMappingsPanel.kindLabel.fieldMap') }],
    insurance: [{ value: 'id_field_map', label: t('readerMappingsPanel.kindLabel.fieldMap') }],
    rsu: [{ value: 'id_field_map', label: t('readerMappingsPanel.kindLabel.fieldMap') }],
    schwab: [
      { value: 'known_etf', label: t('readerMappingsPanel.kindLabel.knownEtfs') },
      { value: 'symbol_norm', label: t('readerMappingsPanel.kindLabel.symbolNormalization') },
      { value: 'action_map', label: t('readerMappingsPanel.kindLabel.actionMap') },
    ],
    cn_fund: [{ value: 'type_map', label: t('readerMappingsPanel.kindLabel.typeMap') }],
  };
}

// Fallback id_template field options per WS-B reader (docs/api-specs/reader-mappings.md
// Section C2's table) — used to seed the Field select when the current mapping
// list is empty (insurance's fresh-DB defaults_only=true case) or to widen the
// options beyond whatever fields happen to already have rows.
export const FALLBACK_ID_TEMPLATE_FIELDS: Record<string, string[]> = {
  gold: ['asset_name', 'account'],
  insurance: ['product_name', 'policy_name'],
  rsu: ['asset_name'],
};

// 'transfer' (Attribution & Flows WS-3.1, V79) is a Schwab-only pseudo-type:
// resolved to transfer_out/transfer_in by quantity sign in the Schwab
// transactions hook. Only action_map may target it — no other reader hook
// resolves it, so a literal 'transfer' would persist on (e.g.) CN-fund rows.
// The backend enforces the same kind-scoped rule (422 in _validate_vocab_value);
// this filter keeps the type_map dropdown from offering an option the API
// would reject.
export const ACTION_MAP_TYPE_OPTIONS = ALLOWED_TRANSACTION_TYPES.map(t => ({ value: t, label: t }));
export const TYPE_MAP_TYPE_OPTIONS = ALLOWED_TRANSACTION_TYPES
  .filter(t => t !== 'transfer')
  .map(t => ({ value: t, label: t }));

export interface MappingFormState {
  map_key: string;   // fs_column: Excel column. known_etf/symbol_norm/action_map/type_map: raw label.
  field: string;     // id_field_map only
  label: string;      // id_field_map only — the label half of "field:label"
  asset_id: string;
  asset_name: string;
  currency: string;
  code: string;       // id_field_map
  to: string;         // symbol_norm
  type: string;       // action_map / type_map
}
export const EMPTY_FORM: MappingFormState = {
  map_key: '', field: '', label: '', asset_id: '', asset_name: '', currency: 'CNY',
  code: '', to: '', type: 'other',
};

/** Validation-gate pattern (components/value-trap/rulingForm.ts getSaveExplain). */
export function getSaveGate(kind: string, mode: ModalMode, form: MappingFormState, t: Tx): { text: string; blocked: boolean } {
  if (kind === 'fs_column') {
    if (mode === 'add' && !form.map_key.trim()) return { text: t('readerMappingsPanel.saveGate.excelColumnRequired'), blocked: true };
    if (!form.asset_id.trim()) return { text: t('readerMappingsPanel.saveGate.assetIdRequired'), blocked: true };
    if (!form.asset_name.trim()) return { text: t('readerMappingsPanel.saveGate.displayNameRequired'), blocked: true };
    if (form.currency !== 'CNY') return { text: t('readerMappingsPanel.saveGate.currencyMustBeCny'), blocked: true };
    return { text: '', blocked: false };
  }
  if (kind === 'id_field_map') {
    if (mode === 'add' && !form.field.trim()) return { text: t('readerMappingsPanel.saveGate.fieldRequired'), blocked: true };
    if (mode === 'add' && !form.label.trim()) return { text: t('readerMappingsPanel.saveGate.sourceLabelRequired'), blocked: true };
    if (!form.code.trim()) return { text: t('readerMappingsPanel.saveGate.codeRequired'), blocked: true };
    if (!form.code.trim().match(/^\S+$/) || !/^[\x00-\x7F]+$/.test(form.code.trim())) {
      return { text: t('readerMappingsPanel.saveGate.codeAsciiSafe'), blocked: true };
    }
    return { text: '', blocked: false };
  }
  if (kind === 'known_etf') {
    if (mode === 'add' && !form.map_key.trim()) return { text: t('readerMappingsPanel.saveGate.tickerRequired'), blocked: true };
    return { text: '', blocked: false };
  }
  if (kind === 'symbol_norm') {
    if (mode === 'add' && !form.map_key.trim()) return { text: t('readerMappingsPanel.saveGate.rawSymbolRequired'), blocked: true };
    if (!form.to.trim()) return { text: t('readerMappingsPanel.saveGate.normalizedToRequired'), blocked: true };
    return { text: '', blocked: false };
  }
  if (kind === 'action_map' || kind === 'type_map') {
    if (mode === 'add' && !form.map_key.trim()) return { text: t('readerMappingsPanel.saveGate.rawLabelRequired'), blocked: true };
    if (!form.type.trim()) return { text: t('readerMappingsPanel.saveGate.transactionTypeRequired'), blocked: true };
    return { text: '', blocked: false };
  }
  return { text: '', blocked: false };
}

export function buildMapKey(kind: string, form: MappingFormState): string {
  if (kind === 'id_field_map') return `${form.field.trim()}:${form.label.trim()}`;
  return form.map_key.trim();
}

export function buildCreateValue(kind: string, form: MappingFormState): Record<string, any> {
  switch (kind) {
    case 'fs_column':
      return { asset_id: form.asset_id.trim(), asset_name: form.asset_name.trim(), currency: form.currency };
    case 'id_field_map':
      return { code: form.code.trim() };
    case 'known_etf':
      return { etf: true };
    case 'symbol_norm':
      return { to: form.to.trim() };
    case 'action_map':
    case 'type_map':
      return { type: form.type.trim() };
    default:
      return {};
  }
}

export function modalTitle(kind: string, t: Tx): string {
  switch (kind) {
    case 'id_field_map': return t('readerMappingsPanel.modalTitle.fieldMap');
    case 'known_etf': return t('readerMappingsPanel.modalTitle.etf');
    case 'symbol_norm': return t('readerMappingsPanel.modalTitle.symbolNormalization');
    case 'action_map': return t('readerMappingsPanel.modalTitle.actionMapping');
    case 'type_map': return t('readerMappingsPanel.modalTitle.typeMapping');
    default: return t('readerMappingsPanel.modalTitle.mapping');
  }
}
