/** Settings card for emergency fund denominator and ratio-managed asset groups (Phase 1B). */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { RatioEditorBody } from '../ratio/RatioEditorBody';

export function RatioRulesCard() {
  const { t } = useTranslation('reports');
  return (
    <div
      data-testid="ratio-rules-card"
      className="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-card-dark p-5"
    >
      <div className="mb-4">
        <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">{t('ratio.settingsCardTitle')}</h3>
        <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">{t('ratio.settingsCardDesc')}</p>
      </div>
      <RatioEditorBody />
    </div>
  );
}
