import React from 'react';
import { useTranslation } from 'react-i18next';
import type { SourceConfig, SourceHealthEntry, SourceStaleStatus } from '../../../src/services/api';
import { IconBtn, Pill } from '../../operations';
import { ReaderMappingsPanel } from '../ReaderMappingsPanel';
import {
  AUTHORITY_CHIP, FRESHNESS_PILL_TONE, MAPPING_MANAGED_SOURCE_KEYS, authorityLabel, relativeTime, shortenPath,
} from './dataSourceShared';
import { SourceConfigRow } from './SourceConfigRow';
import { SourceEventsRow } from './SourceEventsRow';
import { SourceRowActions } from './SourceRowActions';
import type { SourceActivity } from './useSourceActivity';
import type { SourceConfigEditor } from './useSourceConfigEditor';

interface SourceRowProps {
  source: SourceConfig;
  h: SourceHealthEntry | undefined;
  fallbackDir: string | null | undefined;
  activity: SourceActivity;
  editor: SourceConfigEditor;
  reload: () => void;
  mappingsExpanded: boolean;
  onOpenMappings: () => void;
  onToggleMappings: () => void;
  onEditFreshness: (source: SourceConfig) => void;
  onToggleSource: (key: string, enabled: boolean) => void;
}

/** One source: its table row, plus the update-history, config and reader-mappings rows below it. */
export const SourceRow: React.FC<SourceRowProps> = ({
  source, h, fallbackDir, activity, editor, reload, mappingsExpanded, onOpenMappings, onToggleMappings,
  onEditFreshness, onToggleSource,
}) => {
  const { t } = useTranslation('system');
  // Display name comes from the payload label field (registry-driven)
  const displayName = source.label || source.key;
  const shortPath = shortenPath(source.file_path, fallbackDir ?? null);
  const rowCount = h?.row_count ?? 0;
  const staleStatus: SourceStaleStatus = source.stale_status
    ?? h?.stale_status
    ?? (!source.enabled ? 'disabled' : (source.file_stale ?? h?.file_stale) ? 'stale' : source.data_through ? 'fresh' : 'unknown');
  const isStale = staleStatus === 'stale';
  const ageDays = source.age_days ?? h?.age_days ?? null;
  const thresholdDays = source.threshold_days ?? h?.threshold_days ?? source.default_threshold_days ?? null;
  const { rel: syncRel, abs: syncAbs } = relativeTime(t, h?.last_sync_at ?? null);
  const { rel: modRel, abs: modAbs } = relativeTime(t, source.file_modified);

  const { rel: lastUpdateRel, abs: lastUpdateAbs } = relativeTime(t, source.last_update?.at ?? null);
  const lastUpdateOriginLabel = source.last_update?.origin === 'fetch'
    ? t('dataSourceManager.viaAutoFetch')
    : source.last_update?.origin === 'intake_batch'
      ? t('dataSourceManager.viaIntakeBatch')
      : source.last_update?.origin === 'upload'
        ? t('dataSourceManager.viaUpload')
        : null;
  const isEventsExpanded = activity.eventsExpanded[source.key] ?? false;

  return (
    <>
      <tr className="hover:bg-slate-50/60 dark:hover:bg-slate-800/20 transition-colors group">
        <td className="pl-5 pr-2 py-3">
          <div className="flex flex-col gap-1">
            <span className="text-[13px] font-bold text-slate-800 dark:text-slate-100 leading-tight">{displayName}</span>
            <div className="flex items-center gap-1.5 flex-wrap">
              <span
                className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-semibold tracking-wide uppercase ${AUTHORITY_CHIP[source.authority] ?? AUTHORITY_CHIP['non-authoritative']}`}
                title={source.authority_note ?? undefined}
              >
                {authorityLabel(t, source.authority)}
              </span>
              <span className="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-semibold tracking-wide uppercase bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400 border border-slate-200 dark:border-slate-700">
                {source.format.toUpperCase()}
              </span>
              {source.web_managed && (
                <span data-testid={`web-managed-pill-${source.key}`}>
                  <Pill tone="primary">{t('dataSourceManager.webManaged')}</Pill>
                </span>
              )}
              {MAPPING_MANAGED_SOURCE_KEYS.has(source.key) && (source.unmapped_count ?? 0) > 0 && (
                <button
                  onClick={onOpenMappings}
                  title={t('dataSourceManager.openAssetMappings')}
                  className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-semibold tracking-wide uppercase bg-amber-100 dark:bg-amber-900/30 text-amber-700 dark:text-amber-400 border border-amber-300 dark:border-amber-600 hover:bg-amber-200 dark:hover:bg-amber-900/50 transition-colors"
                >
                  <span className="w-1.5 h-1.5 rounded-full bg-amber-500"></span>
                  {t('dataSourceManager.unmappedCount', { count: source.unmapped_count })}
                </button>
              )}
            </div>
            {lastUpdateOriginLabel && (
              <span
                className="text-[11px] text-slate-400 dark:text-slate-500"
                title={lastUpdateAbs}
              >
                {lastUpdateOriginLabel} · {lastUpdateRel}
              </span>
            )}
          </div>
        </td>
        <td className="px-2 py-3">
          <span className="font-mono text-[11px] text-slate-400 dark:text-slate-500 truncate block max-w-[210px]" title={source.file_path ?? ''}>
            {shortPath}
          </span>
        </td>
        <td className="px-2 py-3" data-testid={`freshness-status-${source.key}`}>
          <Pill tone={FRESHNESS_PILL_TONE[staleStatus]}>
            {t(`freshness.status.${staleStatus}`)}
          </Pill>
        </td>
        <td className="px-2 py-3" data-testid={`data-through-${source.key}`}>
          <div className="flex items-center gap-1.5">
            <div className="flex flex-col">
              <span className="font-mono text-[11px] text-slate-600 dark:text-slate-300 whitespace-nowrap">
                {source.data_through ?? '—'}
              </span>
              {thresholdDays != null && (
                <span className="font-mono text-[10px] text-slate-400 dark:text-slate-500 whitespace-nowrap">
                  {staleStatus === 'exempt'
                    ? t('freshness.exemptShort')
                    : ageDays != null
                      ? t('freshness.ageOverThreshold', { age: ageDays, threshold: thresholdDays })
                      : t('freshness.thresholdOnly', { threshold: thresholdDays })}
                </span>
              )}
            </div>
            <IconBtn
              icon="tune"
              ariaLabel={t('freshness.editAria', { source: displayName })}
              title={t('freshness.editTooltip')}
              onClick={() => onEditFreshness(source)}
            />
          </div>
        </td>
        <td className="px-2 py-3 text-right">
          <span className="text-[13px] font-semibold text-slate-700 dark:text-slate-200 tabular-nums">{rowCount}</span>
        </td>
        <td className="px-4 py-3">
          <div className="text-[12px] font-medium text-slate-700 dark:text-slate-200">{syncRel}</div>
          <div className="text-[11px] text-slate-400 font-mono">{syncAbs.split(',')[1]?.trim() ?? ''}</div>
        </td>
        <td className="px-4 py-3">
          <div className={`text-[12px] font-medium ${isStale ? 'text-amber-600 dark:text-amber-400' : 'text-slate-700 dark:text-slate-200'}`}>{modRel}</div>
          <div className="text-[11px] text-slate-400 font-mono">{modAbs.split(',')[0]}</div>
        </td>
        <td className="px-2 py-3 text-center">
          <button
            onClick={() => onToggleSource(source.key, !source.enabled)}
            className={`relative inline-flex h-5 w-9 items-center rounded-full transition-colors focus:outline-none ${source.enabled ? 'bg-primary' : 'bg-slate-300 dark:bg-slate-600'}`}
          >
            <span className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow-sm transition-transform ${source.enabled ? 'translate-x-[18px]' : 'translate-x-[2px]'}`} />
          </button>
        </td>
        <td className="px-4 py-3 text-right">
          <SourceRowActions
            source={source}
            activity={activity}
            configExpanded={editor.configExpanded[source.key]}
            onToggleConfig={() => editor.handleToggleConfig(source.key)}
            mappingsExpanded={mappingsExpanded}
            onToggleMappings={onToggleMappings}
          />
        </td>
      </tr>
      {isEventsExpanded && <SourceEventsRow eventsInfo={activity.eventsData[source.key]} />}
      {editor.configExpanded[source.key] && (
        <SourceConfigRow source={source} fallbackDir={fallbackDir} editor={editor} reload={reload} />
      )}
      {/* ADR-023 / WS-A — Expandable reader-mappings panel row */}
      {MAPPING_MANAGED_SOURCE_KEYS.has(source.key) && mappingsExpanded && (
        <tr className="bg-slate-50/50 dark:bg-slate-800/10">
          <td colSpan={9} className="px-5 py-4">
            <div className="rounded-xl border border-slate-200 dark:border-border-dark bg-white dark:bg-card-dark shadow-sm p-3">
              <ReaderMappingsPanel reader={source.key} />
            </div>
          </td>
        </tr>
      )}
    </>
  );
};
