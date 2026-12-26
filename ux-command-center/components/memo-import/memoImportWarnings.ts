/** Warning/error formatting and held-first asset dropdown option builders for Memo Import Desk. */
import type { TFunction } from 'i18next';
import i18n from '../../src/i18n';
import type { ProposalCandidateAsset, ProposalItemDetail } from '../../src/services/api/memoImport';

export function buildAssetSelectOptions(
  candidateAssets: readonly ProposalCandidateAsset[],
  currentValue: string,
  t: TFunction<'aiAdvisor'>,
): { value: string; label: string }[] {
  const options: { value: string; label: string }[] = [
    { value: '', label: t('memoImport.item.selectAssetPlaceholder') },
  ];
  const seen = new Set<string>();
  for (const a of candidateAssets) {
    const id = a.asset_id.trim();
    if (!id || seen.has(id)) continue;
    seen.add(id);
    const namePart = a.asset_name && a.asset_name !== id ? ` · ${a.asset_name}` : '';
    const heldPart = a.is_held ? '' : ` (${t('memoImport.item.notHeldTag')})`;
    options.push({ value: id, label: `${id}${namePart}${heldPart}` });
  }
  const trimmed = currentValue.trim();
  if (trimmed && !seen.has(trimmed)) {
    options.push({
      value: trimmed,
      label: `${trimmed} (${t('memoImport.item.customAssetTag')})`,
    });
  }
  return options;
}

export function collectItemWarnings(item: ProposalItemDetail): string[] {
  const fromItem = Array.isArray(item.warnings) ? item.warnings : [];
  const metaWarns = Array.isArray(item.payload?._warnings)
    ? (item.payload._warnings as unknown[])
    : Array.isArray(item.payload?.warnings)
      ? (item.payload.warnings as unknown[])
      : [];
  const combined = [...fromItem, ...metaWarns].filter(
    (w): w is string => typeof w === 'string' && Boolean(w.trim()),
  );
  return Array.from(new Set(combined));
}

export function formatImportWarning(raw: string, t: TFunction<'aiAdvisor'>): string {
  const code = raw.trim();
  const fieldLabel = (f: string) => t(`memoImport.fields.${f}`, { defaultValue: f });

  if (code === 'ignored_unset_emergency_fund') {
    return t('memoImport.warnings.ignoredUnsetEmergencyFund');
  }
  if (code === 'downgrades_emergency_fund_to_unset') {
    return t('memoImport.warnings.downgradesEmergencyFundToUnset');
  }
  if (code === 'draft_fields_unrecorded') {
    return t('memoImport.warnings.draftFieldsUnrecorded');
  }
  if (code.startsWith('resolved_asset_id:')) {
    const body = code.slice('resolved_asset_id:'.length);
    const arrow = body.indexOf('->');
    const rawCode = arrow >= 0 ? body.slice(0, arrow) : body;
    const canonical = arrow >= 0 ? body.slice(arrow + 2) : body;
    return t('memoImport.warnings.resolvedAssetId', { raw: rawCode, canonical });
  }
  if (code.startsWith('clears_live_value:')) {
    const field = code.slice('clears_live_value:'.length);
    return t('memoImport.item.clearsLiveValue', { field: fieldLabel(field) });
  }
  if (code.startsWith('items_truncated_to_limit:')) {
    const [, original = '', limit = '50'] = code.split(':');
    return original
      ? t('memoImport.warnings.itemsTruncated', { original, limit })
      : t('memoImport.warnings.itemsTruncatedSimple', { limit });
  }
  if (code === 'items_truncated_at_50' || code.startsWith('items_truncated_at_')) {
    const limit = code.replace('items_truncated_at_', '') || '50';
    return t('memoImport.warnings.itemsTruncatedSimple', { limit });
  }
  if (code.startsWith('unknown_entity_type_dropped:') || code.startsWith('dropped_unknown_entity_type:')) {
    const rest = code.split(':').slice(1);
    return rest.length >= 2
      ? t('memoImport.warnings.unknownEntityDropped', { file: rest[0], type: rest.slice(1).join(':') })
      : t('memoImport.warnings.unknownEntityDroppedNoFile', { type: rest[0] ?? '' });
  }
  if (code === 'dropped_non_object_payload' || code.startsWith('dropped_non_object_payload:')) {
    return t('memoImport.warnings.nonObjectPayloadDropped');
  }
  if (code === 'memo_date_fallback_today' || code.startsWith('memo_date_fallback_today:')) {
    const file = code.includes(':') ? code.slice(code.indexOf(':') + 1) : '';
    return file
      ? t('memoImport.warnings.memoDateFallbackToday', { file })
      : t('memoImport.warnings.memoDateFallbackTodayNoFile');
  }
  if (code.startsWith('chunk_failed:')) {
    return t('memoImport.warnings.chunkFailed', { target: code.slice('chunk_failed:'.length) });
  }
  if (code.startsWith('chunk_timeout:')) {
    return t('memoImport.warnings.chunkTimeout', { target: code.slice('chunk_timeout:'.length) });
  }
  if (code.startsWith('chunk_malformed_json:')) {
    return t('memoImport.warnings.chunkMalformedJson', { target: code.slice('chunk_malformed_json:'.length) });
  }
  if (code === 'extracted_date_in_past' || code.startsWith('extracted_date_in_past:')) {
    const parts = code.split(':').slice(1);
    const dateVal = parts[parts.length - 1] ?? '';
    return dateVal
      ? t('memoImport.warnings.extractedDateInPast', { date: dateVal })
      : t('memoImport.warnings.extractedDateInPastNoDate');
  }
  if (code.startsWith('leap_day_clamped:')) {
    const [, field = '', dateVal = ''] = code.split(':');
    return t('memoImport.warnings.leapDayClamped', { field: fieldLabel(field), date: dateVal });
  }
  if (code.startsWith('stripped_unknown_reference:')) {
    const parts = code.split(':').slice(1);
    const field = fieldLabel(parts[0] ?? '');
    const value = parts[1] ?? '';
    return value
      ? t('memoImport.warnings.strippedUnknownRef', { field, value })
      : t('memoImport.warnings.strippedUnknownRefNoVal', { field });
  }
  if (code.startsWith('unrecognized_asset_id:')) {
    return t('memoImport.warnings.unrecognizedAssetId', { assetId: code.slice('unrecognized_asset_id:'.length) });
  }
  const [head, ...tail] = code.split(':');
  const humanHead = head.replace(/_/g, ' ');
  const titled = humanHead ? humanHead.charAt(0).toUpperCase() + humanHead.slice(1) : code;
  return tail.length > 0 ? `${titled}: ${tail.join(': ')}` : titled;
}

export function localizeValidationError(code: string): string {
  for (const ns of ['errors:watchers', 'errors:ratio', 'errors:valuation.d1', 'errors:memoImport.codes']) {
    const key = `${ns}.${code}`;
    if (i18n.exists(key)) return i18n.t(key);
  }
  return code;
}
