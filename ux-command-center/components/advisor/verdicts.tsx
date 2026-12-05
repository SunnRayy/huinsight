import React from 'react';
import { useTranslation } from 'react-i18next';
import { Pill } from '../operations';
import type { HitRate, VerdictLabel } from '../../src/services/api/advisor';
import { formatPercent } from '../../src/utils/formatMoney';

// One verdict chip for the Decisions log and the Reviews scoreboard.
// Labels: the awaiting-verdict list's keys (`pendingVerification.verdict.*`, all five verdicts).
// Colours: the old Decision Hub's hue per verdict (good call green, regret red, missed
// opportunity yellow, bullet dodged blue) and the awaiting-verdict list's slate chip for
// neutral — expressed as the operations Pill tones so they follow the theme tokens.
const VERDICT_TONE: Record<VerdictLabel, 'success' | 'danger' | 'warning' | 'primary' | 'neutral'> = {
  good_call: 'success',
  regret: 'danger',
  missed_opportunity: 'warning',
  bullet_dodged: 'primary',
  neutral: 'neutral',
};

const VERDICT_KEY: Record<VerdictLabel, string> = {
  good_call: 'pendingVerification.verdict.goodCall',
  regret: 'pendingVerification.verdict.regret',
  missed_opportunity: 'pendingVerification.verdict.missedOpportunity',
  bullet_dodged: 'pendingVerification.verdict.bulletDodged',
  neutral: 'pendingVerification.verdict.neutral',
};

export function useVerdictLabel(): (label: VerdictLabel) => string {
  const { t } = useTranslation('aiAdvisor');
  return (label) => t(VERDICT_KEY[label]);
}

export function VerdictPill({ label }: { label: VerdictLabel }) {
  const verdictLabel = useVerdictLabel();
  return <Pill tone={VERDICT_TONE[label] ?? 'neutral'}>{verdictLabel(label)}</Pill>;
}

/** The hit rate as a percent string, or "—" when there is no decisive verdict (never 0%). */
export function formatHitRate(hitRate: HitRate): string {
  return formatPercent(hitRate.rate, { signed: false, digits: 1 });
}
