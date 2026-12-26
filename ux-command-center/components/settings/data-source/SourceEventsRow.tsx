import React from 'react';
import { useTranslation } from 'react-i18next';
import type { SourceEvent } from '../../../src/services/api';
import { relativeTime } from './dataSourceShared';

interface SourceEventsRowProps {
  eventsInfo: { loading: boolean; events: SourceEvent[]; error: string | null } | undefined;
}

/** Expandable events feed row (upload / fetch / intake history of one source). */
export const SourceEventsRow: React.FC<SourceEventsRowProps> = ({ eventsInfo }) => {
  const { t } = useTranslation('system');
  return (
    <tr className="bg-slate-50/50 dark:bg-slate-800/10">
      <td colSpan={9} className="px-5 py-3">
        {eventsInfo?.loading && (
          <div className="flex items-center gap-2 text-slate-400 text-[12px]">
            <span className="material-symbols-outlined !text-[15px] animate-spin">progress_activity</span>
            {t('dataSourceManager.loadingUpdateHistory')}
          </div>
        )}
        {eventsInfo?.error && (
          <span className="text-[12px] text-red-500 dark:text-red-400">{eventsInfo.error}</span>
        )}
        {eventsInfo && !eventsInfo.loading && !eventsInfo.error && eventsInfo.events.length === 0 && (
          <span className="text-[12px] text-slate-400 italic">{t('dataSourceManager.noUpdateHistory')}</span>
        )}
        {eventsInfo && !eventsInfo.loading && eventsInfo.events.length > 0 && (
          <div className="flex flex-col gap-1.5">
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1">{t('dataSourceManager.updateHistoryHeading')}</div>
            {eventsInfo.events.map((ev: SourceEvent) => {
              const { rel: evRel, abs: evAbs } = relativeTime(t, ev.occurred_at);
              const isFetch = ev.origin === 'fetch';
              const isIntake = ev.origin === 'intake_batch';
              return (
                <div key={ev.id} className="flex items-start gap-2.5 text-[12px]">
                  <span
                    className={`material-symbols-outlined !text-[15px] mt-0.5 shrink-0 ${isFetch ? 'text-emerald-500' : 'text-primary'}`}
                    title={isFetch ? t('dataSourceManager.autoFetch') : isIntake ? t('dataSourceManager.intakeBatchTitle') : t('dataSourceManager.uploadTitle')}
                  >
                    {isFetch ? 'cloud_download' : isIntake ? 'inventory_2' : 'upload_file'}
                  </span>
                  <div className="flex flex-col gap-0.5 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-mono text-slate-700 dark:text-slate-200 truncate max-w-[260px]" title={ev.filename}>
                        {ev.filename}
                      </span>
                      <span
                        className="text-slate-400 dark:text-slate-500 shrink-0"
                        title={evAbs}
                      >
                        {evRel}
                      </span>
                      {ev.is_valid === true && (
                        <span className="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-bold uppercase text-emerald-700 bg-emerald-50 dark:bg-emerald-900/20 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-700/40">
                          {t('dataSourceManager.valid')}
                        </span>
                      )}
                      {ev.is_valid === false && (
                        <span className="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-bold uppercase text-red-700 bg-red-50 dark:bg-red-900/20 dark:text-red-400 border border-red-200 dark:border-red-700/40">
                          {t('dataSourceManager.invalid')}
                        </span>
                      )}
                    </div>
                    {ev.warnings.length > 0 && (
                      <ul className="list-none pl-0 mt-0.5">
                        {ev.warnings.map((w, wi) => (
                          <li key={wi} className="text-[11px] text-amber-600 dark:text-amber-400">⚠ {w}</li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </td>
    </tr>
  );
};
