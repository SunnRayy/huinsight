/** Staged file list with reader/role override and remove controls for Month-End Intake Desk (P13). */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { FormSelect, IconBtn, Pill } from '../operations';
import type { StagedFile } from './intakeTypes';

export const INTAKE_ROLE_OPTIONS: Array<{
  value: string;
  reader_key: string;
  role: string;
  labelKey: string;
}> = [
  { value: 'financial_summary:workbook', reader_key: 'financial_summary', role: 'workbook', labelKey: 'intake.roles.financial_summary' },
  { value: 'cn_fund:workbook', reader_key: 'cn_fund', role: 'workbook', labelKey: 'intake.roles.cn_fund' },
  { value: 'gold:workbook', reader_key: 'gold', role: 'workbook', labelKey: 'intake.roles.gold' },
  { value: 'rsu:workbook', reader_key: 'rsu', role: 'workbook', labelKey: 'intake.roles.rsu' },
  { value: 'insurance:workbook', reader_key: 'insurance', role: 'workbook', labelKey: 'intake.roles.insurance' },
  { value: 'schwab:positions', reader_key: 'schwab', role: 'positions', labelKey: 'intake.roles.schwab_positions' },
  { value: 'schwab:transactions', reader_key: 'schwab', role: 'transactions', labelKey: 'intake.roles.schwab_transactions' },
  { value: 'ibkr:flex_csv', reader_key: 'ibkr', role: 'flex_csv', labelKey: 'intake.roles.ibkr' },
  { value: 'ttfund_cli_pull:ttfund_json', reader_key: 'ttfund_cli_pull', role: 'ttfund_json', labelKey: 'intake.roles.ttfund_cli_pull' },
  { value: 'fx_reference:fx_csv', reader_key: 'fx_reference', role: 'fx_csv', labelKey: 'intake.roles.fx_reference' },
  { value: 'unknown:unsupported', reader_key: 'unknown', role: 'unsupported', labelKey: 'intake.roles.unknown' },
];

const FILE_LIST_STYLE: React.CSSProperties = {
  listStyle: 'none',
  margin: 0,
  padding: 0,
  border: '1px solid var(--color-border)',
  borderRadius: 8,
  overflow: 'hidden',
};

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

interface Props {
  files: StagedFile[];
  idPrefix: string;
  disabled?: boolean;
  onOverride: (file: StagedFile, comboValue: string) => void;
  onRemove: (fileId: string) => void;
}

export function IntakeStagedList({ files, idPrefix, disabled, onOverride, onRemove }: Props) {
  const { t } = useTranslation('system');
  if (files.length === 0) return null;

  const validOptions = INTAKE_ROLE_OPTIONS
    .filter(o => o.reader_key !== 'unknown')
    .map(o => ({ value: o.value, label: t(o.labelKey) }));
  const unknownOption = { value: 'unknown:unsupported', label: t('intake.roles.unknown') };

  return (
    <ul data-testid="intake-staged-files" style={FILE_LIST_STYLE}>
      {files.map((f, idx) => {
        const combo = `${f.reader_key}:${f.role}`;
        const selectId = `${idPrefix}-file-${f.file_id}`;
        const renamed = f.commit_filename && f.commit_filename !== f.original_filename;
        const roleKey = f.reader_key === 'schwab' ? `schwab_${f.role}` : f.reader_key;
        const isUnknown = f.reader_key === 'unknown' || !validOptions.some(o => o.value === combo);
        const rowOptions = isUnknown ? [...validOptions, unknownOption] : validOptions;
        const methodLabel = t(`intake.detectedByMethod.${f.detected_by}`, { defaultValue: f.detected_by });
        const confLabel = t(`intake.confidenceLevel.${f.confidence}`, { defaultValue: f.confidence });

        return (
          <li
            key={f.file_id}
            data-testid={`staged-file-${f.file_id}`}
            style={{
              padding: '10px 12px',
              borderTop: idx === 0 ? 'none' : '1px solid var(--color-border-soft)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 10,
              flexWrap: 'wrap',
            }}
          >
            <div style={{ display: 'flex', flexDirection: 'column', gap: 3, minWidth: 200, flex: '1 1 240px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                <span className="uis-mono" style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-fg-1)' }}>
                  {f.original_filename}
                </span>
                <span className="uis-mono" style={{ fontSize: 10, color: 'var(--color-fg-4)' }}>
                  {formatBytes(f.size_bytes)}
                </span>
                <Pill tone={f.reader_key === 'unknown' ? 'danger' : 'primary'}>
                  {t(`intake.roles.${roleKey}`, { defaultValue: f.reader_key })}
                </Pill>
                {f.confidence && (
                  <span style={{ fontSize: 10, color: 'var(--color-fg-4)' }}>
                    {t('intake.detectedBy', { method: methodLabel, confidence: confLabel })}
                  </span>
                )}
              </div>
              {renamed && (
                <div className="uis-mono" style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>
                  {t('intake.renameNote', { original: f.original_filename, commit: f.commit_filename })}
                </div>
              )}
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <div style={{ width: 210 }}>
                <label htmlFor={selectId} className="sr-only">
                  {t('intake.roleSelectAria', { name: f.original_filename })}
                </label>
                <FormSelect
                  id={selectId}
                  value={isUnknown ? 'unknown:unsupported' : combo}
                  disabled={disabled}
                  onChange={v => { if (!disabled) onOverride(f, v); }}
                  options={rowOptions}
                />
              </div>
              <IconBtn
                icon="close"
                danger
                disabled={disabled}
                ariaLabel={t('intake.removeFile', { name: f.original_filename })}
                onClick={() => { if (!disabled) onRemove(f.file_id); }}
              />
            </div>
          </li>
        );
      })}
    </ul>
  );
}
