/** Readings so close to a decision line that they must be checked before deciding (valuation-d1-engine.md D.3). */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import { ActionBtn, Notice } from '../operations';
import { timeText, useReadingName } from './d1Parts';
import type { D1Reading, D1RefreshTarget } from './d1Types';

interface Props {
  rows: D1Reading[];
  target: D1RefreshTarget;
  pp: number;
  disabled: boolean;
  onFetchAgain: (target: D1RefreshTarget) => void;
}

export function D1NearLines({ rows, target, pp, disabled, onFetchAgain }: Props) {
  const { t } = useTranslation('valuation');
  const { lang } = useLanguage();
  const nameOf = useReadingName();
  const near = rows.filter((row) => row.recheck_reasons.includes('near_line'));
  const auto = near.filter((row) => row.in_use === 'auto');
  const manual = near.filter((row) => row.in_use === 'manual');
  if (near.length === 0) return null;

  const names = (list: D1Reading[]) => list.map(nameOf).join(t('d1.listSeparator'));
  // The oldest fetch among them. When a repeat fetch confirms a reading the notice stays, and the new time is
  // the proof that it was checked, so it must not move while one of the readings is still from an older fetch.
  const fetched = auto.map((row) => row.auto?.fetched_at).filter((time): time is string => !!time).sort()[0];
  return (
    <div data-testid={`d1-near-${target}`} style={{ display: 'grid', gap: 8, padding: '0 20px' }}>
      {auto.length > 0 && (
        <Notice tone="warning" action={<ActionBtn disabled={disabled} onClick={() => onFetchAgain(target)}>{t('d1.fetchAgain')}</ActionBtn>}>
          {t('d1.nearLine', { names: names(auto), pp, time: timeText(fetched, lang) })}
        </Notice>
      )}
      {/* Fetching again does not check a figure the owner typed. */}
      {manual.length > 0 && <Notice tone="warning">{t('d1.nearLineManual', { names: names(manual), pp })}</Notice>}
    </div>
  );
}
