import React from 'react';
import { useTranslation } from 'react-i18next';
import {
  Radar,
  RadarChart,
  PolarGrid,
  PolarAngleAxis,
  ResponsiveContainer,
} from 'recharts';
import type { BehavioralMetric } from '../../src/services/api';
import type { TFunction } from 'i18next';

interface BehavioralRadarProps {
  metrics: BehavioralMetric[];
  onCompute: () => void;
  computing: boolean;
  /** The stored metrics could not be loaded: shown in place of "nothing computed yet". */
  loadError?: string | null;
}

// The backend writes each metric's note in English (behavioral_metrics.py
// `label=`). Match its known formats and show them in the UI language; any
// other note is shown as sent.
const NOTE_FORMATS: [RegExp, string, string[]][] = [
  [/^N\/A$/, 'na', []],
  [/^Insufficient transaction data$/, 'insufficientTxns', []],
  [/^No data$/, 'noData', []],
  [/^No price data$/, 'noPriceData', []],
  [/^No target allocation data$/, 'noTargets', []],
  [/^No AI advisory data yet$/, 'noAdvisory', []],
  [/^No trades in AI-active window$/, 'noTradesAiWindow', []],
  [/^No holdings to compare$/, 'noHoldings', []],
  [/^([\d.]+)% contrarian buy rate$/, 'contrarianBuyRate', ['value']],
  [/^([\d.]+)% (\S+) contrarian rate \((\d+)\/(\d+)\)$/, 'contrarianRate', ['value', 'group', 'count', 'total']],
  [/^avg drift ([\d.]+)%$/, 'avgDrift', ['value']],
  [/^median (\d+) day decision cycle$/, 'decisionCycle', ['value']],
  [/^avg loss cut ([\d.]+)%$/, 'avgLossCut', ['value']],
  [/^(\d+)% trades within strategy \(since (.+)\)$/, 'withinStrategy', ['value', 'since']],
  [/^(\d+) class\(es\) drifted >5% \(after design-intent exclusions\)$/, 'classesDriftedExcl', ['count']],
  [/^(\d+) class\(es\) drifted >5%$/, 'classesDrifted', ['count']],
];

export function localizeMetricNote(note: string, t: TFunction<'aiAdvisor'>): string {
  for (const [re, key, names] of NOTE_FORMATS) {
    const m = re.exec(note);
    if (!m) continue;
    const params: Record<string, string> = {};
    names.forEach((n, i) => { params[n] = m[i + 1]; });
    return t(`behavioralRadar.notes.${key}`, params) as string;
  }
  return note;
}

function dimensionLabels(t: TFunction<'aiAdvisor'>): Record<string, string> {
  return {
    contrarian_tendency: t('behavioralRadar.dimensions.contrarianTendency'),
    position_sizing_discipline: t('behavioralRadar.dimensions.positionSizingDiscipline'),
    decision_speed: t('behavioralRadar.dimensions.decisionSpeed'),
    loss_tolerance: t('behavioralRadar.dimensions.lossTolerance'),
    strategy_compliance: t('behavioralRadar.dimensions.strategyCompliance'),
    rebalance_discipline: t('behavioralRadar.dimensions.rebalanceDiscipline'),
    // F5 (PRD 2026-07-07): contrarian decomposition by order origin. Systematic
    // is discipline (higher = better); Manual is the watched behavioral-weakness
    // metric — deliberately unscored (null) by the backend so radar geometry
    // never rewards it; the alert lives in metadata, not the shape.
    systematic_contrarian: t('behavioralRadar.dimensions.systematicContrarian'),
    manual_contrarian: t('behavioralRadar.dimensions.manualContrarian'),
  };
}

export const BehavioralRadar: React.FC<BehavioralRadarProps> = ({ metrics, onCompute, computing, loadError }) => {
  const { t } = useTranslation('aiAdvisor');
  const DIMENSION_LABELS = dimensionLabels(t);
  // Only measured dimensions go on the shape. A null score means "not
  // measured"; plotting it at any fixed value would present a guess as a
  // measurement, so it is left off rather than drawn at 0 or mid-scale.
  const scored = metrics.filter((m): m is BehavioralMetric & { score: number } => m.score != null);
  const radarData = scored.map((m) => ({
    subject: DIMENSION_LABELS[m.dimension] || m.dimension,
    score: Math.round(m.score * 100),
    fullMark: 100,
  }));
  // A radar needs at least three axes to form a polygon.
  const canDrawShape = scored.length >= 3;

  return (
    <div className="rounded-xl border border-slate-200 dark:border-border-dark bg-white dark:bg-card-dark p-5">
      {/* Header */}
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-sm font-semibold text-slate-800 dark:text-slate-100">{t('behavioralRadar.title')}</h3>
        <button
          type="button"
          onClick={onCompute}
          disabled={computing}
          className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg bg-primary text-white hover:bg-primary/90 disabled:opacity-50 transition-colors"
        >
          {computing ? (
            <>
              <svg className="animate-spin h-3 w-3" viewBox="0 0 24 24" fill="none">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8H4z" />
              </svg>
              {t('behavioralRadar.computing')}
            </>
          ) : (
            t('behavioralRadar.recompute')
          )}
        </button>
      </div>

      {metrics.length === 0 && loadError ? (
        <p role="alert" data-testid="behavior-metrics-load-error" className="py-12 text-center text-sm text-red-600 dark:text-red-400">{loadError}</p>
      ) : metrics.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-12 text-center">
          <span className="material-symbols-outlined !text-[36px] text-slate-300 dark:text-slate-600 mb-3">
            radar
          </span>
          <p className="text-sm text-slate-400">{t('behavioralRadar.emptyHint')}</p>
        </div>
      ) : (
        <>
          {/* Radar Chart */}
          {canDrawShape ? (
          <div className="h-64 w-full mb-2">
            <ResponsiveContainer width="100%" height="100%">
              <RadarChart data={radarData} margin={{ top: 10, right: 30, bottom: 10, left: 30 }}>
                <PolarGrid stroke="#e2e8f0" />
                <PolarAngleAxis
                  dataKey="subject"
                  tick={{ fontSize: 11, fill: '#94a3b8' }}
                />
                <Radar
                  name={t('behavioralRadar.score')}
                  dataKey="score"
                  stroke="#6366f1"
                  fill="#6366f1"
                  fillOpacity={0.25}
                  strokeWidth={2}
                />
              </RadarChart>
            </ResponsiveContainer>
          </div>
          ) : (
            <div className="flex flex-col items-center justify-center py-8 text-center" data-testid="radar-too-few">
              <span className="material-symbols-outlined !text-[32px] text-slate-300 dark:text-slate-600 mb-2">
                radar
              </span>
              <p className="text-xs text-slate-400 max-w-xs">
                {t('behavioralRadar.tooFewToDraw', { scored: scored.length, total: metrics.length })}
              </p>
            </div>
          )}
          {canDrawShape && scored.length < metrics.length && (
            <p className="text-[11px] text-slate-400 text-center mb-3" data-testid="radar-partial">
              {t('behavioralRadar.partialShape', { scored: scored.length, total: metrics.length })}
            </p>
          )}

          {/* Detail rows */}
          <div className="space-y-0.5">
            {metrics.map((m) => (
              <div key={m.dimension} className="flex items-center gap-3 py-1.5">
                <span className="text-xs text-slate-500 w-24 shrink-0">
                  {DIMENSION_LABELS[m.dimension] || m.dimension}
                </span>
                {m.score == null ? (
                  <div
                    className="flex-1 h-1.5 rounded-full border border-dashed border-slate-300 dark:border-slate-600"
                    title={t('behavioralRadar.notMeasured')}
                    aria-label={t('behavioralRadar.notMeasured')}
                    data-testid={`metric-unmeasured-${m.dimension}`}
                  />
                ) : (
                  <div className="flex-1 h-1.5 bg-slate-100 dark:bg-slate-800 rounded-full overflow-hidden">
                    <div
                      className={`h-full rounded-full ${
                        m.score >= 0.7
                          ? 'bg-emerald-400'
                          : m.score >= 0.4
                          ? 'bg-amber-400'
                          : 'bg-red-400'
                      }`}
                      style={{ width: `${m.score * 100}%` }}
                    />
                  </div>
                )}
                <span className="text-xs font-mono text-slate-600 dark:text-slate-400 w-28 shrink-0 text-right">
                  {localizeMetricNote(m.label, t)}
                </span>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
};
