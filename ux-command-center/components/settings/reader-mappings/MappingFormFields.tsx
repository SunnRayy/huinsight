import React from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { FieldLabel, FormInput, FormSelect } from '../../operations';
import { ACTION_MAP_TYPE_OPTIONS, FALLBACK_ID_TEMPLATE_FIELDS, TYPE_MAP_TYPE_OPTIONS } from './mappingForm';
import type { ReaderMappingsState } from './useReaderMappings';

/** Fields of the add / edit form; each mapping kind has its own set. */
export const MappingFormFields: React.FC<{ reader: string; state: ReaderMappingsState }> = ({ reader, state }) => {
  const { t } = useTranslation('system');
  const { data, kind, modalMode, form, setForm } = state;

  // id_field_map "Field" select options: union of fields already present in
  // the current mapping list, plus the spec's documented fallback fields for
  // this reader (covers insurance's zero-rows fresh-DB case) — the list
  // endpoint doesn't expose a distinct valid-fields array, so this is derived
  // rather than server-provided (see docs/api-specs/reader-mappings.md C2).
  const idFieldOptions = (() => {
    if (kind !== 'id_field_map') return [];
    const fromRows = (data?.mappings ?? []).map(m => m.map_key.split(':')[0]);
    const fallback = FALLBACK_ID_TEMPLATE_FIELDS[reader] ?? [];
    return Array.from(new Set([...fallback, ...fromRows]));
  })();

  return (
    <>
      {kind === 'fs_column' && (
        <>
          <div>
            <FieldLabel>{t('readerMappingsPanel.col.excelColumn')}</FieldLabel>
            {modalMode === 'add' ? (
              <FormInput
                value={form.map_key}
                onChange={(v) => setForm((f) => ({ ...f, map_key: v }))}
                placeholder={t('readerMappingsPanel.placeholder.excelColumn')}
                mono
              />
            ) : (
              <div style={{
                fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--color-fg-2)',
                padding: '8px 10px', background: 'var(--color-border-soft)', borderRadius: 6,
              }}>
                {form.map_key}
                <span style={{ marginLeft: 8, fontSize: 10, color: 'var(--color-fg-4)' }}>
                  {t('readerMappingsPanel.notEditableRenameColumn')}
                </span>
              </div>
            )}
          </div>
          <div>
            <FieldLabel>{t('readerMappingsPanel.col.assetId')}</FieldLabel>
            <FormInput
              value={form.asset_id}
              onChange={(v) => setForm((f) => ({ ...f, asset_id: v }))}
              placeholder={t('readerMappingsPanel.placeholder.assetId')}
              mono
            />
            <div style={{ marginTop: 4, fontSize: 10, color: 'var(--color-fg-4)' }}>
              <Trans t={t} i18nKey="readerMappingsPanel.fsColumn.prefixConventions" components={{ code: <code /> }} />
              {modalMode === 'edit' && <>{' '}{t('readerMappingsPanel.fsColumn.assetIdEditOnly')}</>}
            </div>
          </div>
          <div>
            <FieldLabel>{t('readerMappingsPanel.col.displayName')}</FieldLabel>
            <FormInput
              value={form.asset_name}
              onChange={(v) => setForm((f) => ({ ...f, asset_name: v }))}
              placeholder={t('readerMappingsPanel.placeholder.displayName')}
            />
          </div>
          <div>
            <FieldLabel>{t('readerMappingsPanel.fieldLabel.currency')}</FieldLabel>
            <FormSelect
              value={form.currency}
              onChange={() => { /* locked — fs_column is always CNY */ }}
              options={[{ value: 'CNY', label: 'CNY' }]}
            />
            <div style={{ marginTop: 4, fontSize: 10, color: 'var(--color-fg-4)' }}>
              {t('readerMappingsPanel.fsColumn.currencyLockedNote')}
            </div>
          </div>
        </>
      )}

      {kind === 'id_field_map' && (
        <>
          <div>
            <FieldLabel>{t('readerMappingsPanel.col.field')}</FieldLabel>
            {modalMode === 'add' ? (
              idFieldOptions.length > 0 ? (
                <FormSelect
                  value={form.field}
                  onChange={(v) => setForm((f) => ({ ...f, field: v }))}
                  options={idFieldOptions.map(f => ({ value: f, label: f }))}
                />
              ) : (
                <FormInput
                  value={form.field}
                  onChange={(v) => setForm((f) => ({ ...f, field: v }))}
                  placeholder={t('readerMappingsPanel.placeholder.field')}
                  mono
                />
              )
            ) : (
              <div style={{
                fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--color-fg-2)',
                padding: '8px 10px', background: 'var(--color-border-soft)', borderRadius: 6,
              }}>
                {form.field}
              </div>
            )}
            <div style={{ marginTop: 4, fontSize: 10, color: 'var(--color-fg-4)' }}>
              {t('readerMappingsPanel.idFieldMap.fieldHelperNote', { reader })}
            </div>
          </div>
          <div>
            <FieldLabel>{t('readerMappingsPanel.col.sourceLabel')}</FieldLabel>
            {modalMode === 'add' ? (
              <FormInput
                value={form.label}
                onChange={(v) => setForm((f) => ({ ...f, label: v }))}
                placeholder={t('readerMappingsPanel.placeholder.sourceLabelIdField')}
                mono
              />
            ) : (
              <div style={{
                fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--color-fg-2)',
                padding: '8px 10px', background: 'var(--color-border-soft)', borderRadius: 6,
              }}>
                {form.label}
                <span style={{ marginLeft: 8, fontSize: 10, color: 'var(--color-fg-4)' }}>
                  {t('readerMappingsPanel.notEditableRename')}
                </span>
              </div>
            )}
          </div>
          <div>
            <FieldLabel>{t('readerMappingsPanel.col.code')}</FieldLabel>
            <FormInput
              value={form.code}
              onChange={(v) => setForm((f) => ({ ...f, code: v }))}
              placeholder={t('readerMappingsPanel.placeholder.code')}
              mono
            />
            <div style={{ marginTop: 4, fontSize: 10, color: 'var(--color-fg-4)' }}>
              {t('readerMappingsPanel.idFieldMap.codeHelperNote')}
            </div>
          </div>
        </>
      )}

      {kind === 'known_etf' && (
        <div>
          <FieldLabel>{t('readerMappingsPanel.col.ticker')}</FieldLabel>
          {modalMode === 'add' ? (
            <FormInput
              value={form.map_key}
              onChange={(v) => setForm((f) => ({ ...f, map_key: v.toUpperCase() }))}
              placeholder={t('readerMappingsPanel.placeholder.tickerExample')}
              mono
            />
          ) : (
            <div style={{
              fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--color-fg-2)',
              padding: '8px 10px', background: 'var(--color-border-soft)', borderRadius: 6,
            }}>
              {form.map_key}
            </div>
          )}
          <div style={{ marginTop: 4, fontSize: 10, color: 'var(--color-fg-4)' }}>
            {t('readerMappingsPanel.knownEtf.helperNote')}
          </div>
        </div>
      )}

      {kind === 'symbol_norm' && (
        <>
          <div>
            <FieldLabel>{t('readerMappingsPanel.col.rawSymbol')}</FieldLabel>
            {modalMode === 'add' ? (
              <FormInput
                value={form.map_key}
                onChange={(v) => setForm((f) => ({ ...f, map_key: v.toUpperCase() }))}
                placeholder={t('readerMappingsPanel.placeholder.rawSymbolExample')}
                mono
              />
            ) : (
              <div style={{
                fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--color-fg-2)',
                padding: '8px 10px', background: 'var(--color-border-soft)', borderRadius: 6,
              }}>
                {form.map_key}
              </div>
            )}
          </div>
          <div>
            <FieldLabel>{t('readerMappingsPanel.col.normalizesTo')}</FieldLabel>
            <FormInput
              value={form.to}
              onChange={(v) => setForm((f) => ({ ...f, to: v.toUpperCase() }))}
              placeholder={t('readerMappingsPanel.placeholder.normalizesToExample')}
              mono
            />
          </div>
        </>
      )}

      {(kind === 'action_map' || kind === 'type_map') && (
        <>
          <div>
            <FieldLabel>{kind === 'action_map' ? t('readerMappingsPanel.fieldLabel.rawAction') : t('readerMappingsPanel.fieldLabel.rawType')}</FieldLabel>
            {modalMode === 'add' ? (
              <FormInput
                value={form.map_key}
                onChange={(v) => setForm((f) => ({ ...f, map_key: v }))}
                placeholder={kind === 'action_map' ? t('readerMappingsPanel.placeholder.rawActionExample') : t('readerMappingsPanel.placeholder.rawTypeExample')}
                mono
              />
            ) : (
              <div style={{
                fontFamily: 'var(--font-mono)', fontSize: 12, color: 'var(--color-fg-2)',
                padding: '8px 10px', background: 'var(--color-border-soft)', borderRadius: 6,
              }}>
                {form.map_key}
              </div>
            )}
          </div>
          <div>
            <FieldLabel>{t('readerMappingsPanel.col.transactionType')}</FieldLabel>
            <FormSelect
              value={form.type}
              onChange={(v) => setForm((f) => ({ ...f, type: v }))}
              options={kind === 'action_map' ? ACTION_MAP_TYPE_OPTIONS : TYPE_MAP_TYPE_OPTIONS}
            />
          </div>
        </>
      )}
    </>
  );
};
