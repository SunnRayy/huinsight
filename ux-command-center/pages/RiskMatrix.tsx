import React, { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { usePortfolioFilter } from '../src/context/usePortfolioFilter';
import { useLanguage } from '../src/context/useLanguage';
import { api, RiskMetrics, RiskCorrelation, RiskMetricBasis, CorrelationCell } from '../src/services/api';
import { ScenarioPackExportModal } from '../components/export/ScenarioPackExportModal';
import { servedOf, STORED_CNY } from '../src/services/servedCurrency';
import { useMoney } from '../src/utils/useMoney';
import { formatDate, formatTime } from '../src/utils/formatMoney';
import { Disclosure, Icon, InfoTip, Pill } from '../components/operations';

const CALC_DATE_OPTS: Intl.DateTimeFormatOptions = { year: 'numeric', month: 'short', day: 'numeric' };
const CALC_TIME_OPTS: Intl.DateTimeFormatOptions = { hour: '2-digit', minute: '2-digit', hour12: false };

function BasisPill({ basis }: { basis: RiskMetricBasis | undefined }) {
  const { t } = useTranslation('reports');
  if (basis === 'measured') {
    return <Pill tone="success">{t('riskMatrix.basis.measured')}</Pill>;
  }
  if (basis === 'model') {
    return <Pill tone="neutral">{t('riskMatrix.basis.model')}</Pill>;
  }
  return null;
}

export const RiskMatrix: React.FC = () => {
  const { t } = useTranslation('reports');
  const { lang } = useLanguage();
  const { includeNonRebalanceable } = usePortfolioFilter();
  const [metrics, setMetrics] = useState<RiskMetrics | null>(null);
  const [correlation, setCorrelation] = useState<RiskCorrelation | null>(null);
  const [howOpen, setHowOpen] = useState(false);
  const [exportModalOpen, setExportModalOpen] = useState(false);
  // Risk metrics are computed on the served currency's returns ("in USD terms" in the USD view); the
  // correlation matrix is built on CNY returns in both views (returns-in-usd.md A4.3, L4: the body has
  // no `return_basis`, so the card is labelled statically).
  const metricsMoney = useMoney(servedOf(metrics));
  const cnyMoney = useMoney(STORED_CNY);
  const correlationInTerms = metricsMoney.currency === 'USD' || servedOf(correlation).currency === 'USD'
    ? t('money.inTerms', { ns: 'common', currency: cnyMoney.currencyName })
    : null;
  const [corrLevel, setCorrLevel] = useState<'top' | 'sub'>('top');
  const [error, setError] = useState<string | null>(null);
  // Three states, not two. "Still fetching", "fetched and there is nothing to
  // show" and "the fetch failed" used to collapse into one spinner that never
  // stopped, because the only test was `correlation.assets.length > 0`.
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    loadData();
  }, [corrLevel, includeNonRebalanceable]);

  const loadData = async () => {
    setError(null);
    setLoading(true);
    try {
      const [metricsData, correlationData] = await Promise.all([
        api.getRiskMetrics(includeNonRebalanceable),
        api.getRiskCorrelation(corrLevel, includeNonRebalanceable)
      ]);
      setMetrics(metricsData);
      setCorrelation(correlationData);
    } catch (e) {
      console.error(e);
      // Leave metrics/correlation null. Every tile renders "--" when it has no
      // data; that is the honest reading and the banner below says why.
      setMetrics(null);
      setCorrelation(null);
      setError(t('riskMatrix.errors.load'));
    } finally {
      setLoading(false);
    }
  };

  const getStatusStyle = (status: string | undefined) => {
    switch (status?.toUpperCase()) {
      case 'LOW':
        return 'bg-green-100 text-green-600';
      case 'MED':
        return 'bg-amber-100 text-amber-600';
      case 'HIGH':
        return 'bg-rose-100 text-rose-600';
      case 'GOOD':
      case 'EXCELLENT':
        return 'bg-purple-100 text-purple-600';
      case 'AVG':
        return 'bg-slate-100 text-slate-500';
      case 'POOR':
        return 'bg-rose-100 text-rose-600';
      default:
        return 'bg-slate-100 text-slate-500';
    }
  };

  const getCellStyle = (value: number | null) => {
    if (value === null) return 'bg-slate-50 text-slate-300 dark:bg-slate-800 dark:text-slate-500';
    if (value === 1) return 'bg-slate-100 dark:bg-surface-dark';
    if (value > 0.5) return 'bg-rose-50 text-rose-600';
    if (value < -0.2) return 'bg-green-50 text-green-600';
    return 'bg-blue-50 text-blue-600';
  };

  const totalPairs = correlation?.total_pairs ?? 0;
  const minOverlapPeriods = correlation?.min_overlap_periods ?? 8;
  const jumpExclusions = correlation?.excluded_jump_points_count ?? 0;
  const winsorLow = correlation?.winsor_p_low ?? 0.05;
  const winsorHigh = correlation?.winsor_p_high ?? 0.95;
  const gridFrequency = correlation?.grid_frequency ?? '';
  const gridLabel = gridFrequency
    ? t(`riskMatrix.grid.${gridFrequency === 'W-FRI' ? 'weekly' : gridFrequency === 'ME' ? 'monthly' : 'daily'}`)
    : t('riskMatrix.grid.weekly');
  const windowDays = correlation?.window_days ?? 0;

  // Prefer backend measured_pairs (P10 F2); fall back to exact finite off-diagonal pair count.
  const measuredPairs = useMemo(() => {
    if (typeof correlation?.measured_pairs === 'number') return correlation.measured_pairs;
    if (!correlation?.matrix?.length) return 0;
    const seen = new Set<string>();
    for (const row of correlation.matrix) {
      for (const [col, cell] of Object.entries(row.correlations ?? {}) as Array<[string, CorrelationCell | null]>) {
        if (col === row.asset || cell?.value == null || !Number.isFinite(cell.value)) continue;
        const pairKey = row.asset < col ? `${row.asset}::${col}` : `${col}::${row.asset}`;
        seen.add(pairKey);
      }
    }
    return seen.size;
  }, [correlation]);

  // Set of classes that have at least 1 finite off-diagonal measured cell.
  const measuredAssets = useMemo(() => {
    const out = new Set<string>();
    if (!correlation?.matrix?.length) return out;
    for (const row of correlation.matrix) {
      for (const [col, cell] of Object.entries(row.correlations ?? {}) as Array<[string, CorrelationCell | null]>) {
        if (col !== row.asset && cell?.value != null && Number.isFinite(cell.value)) {
          out.add(row.asset);
          break;
        }
      }
    }
    return out;
  }, [correlation]);

  const staleReaders = correlation?.stale_class_readers ?? {};
  const computedAtDisplay = metrics?.computed_at
    ? `${formatDate(metrics.computed_at, lang, CALC_DATE_OPTS)} ${formatTime(metrics.computed_at, lang, CALC_TIME_OPTS)}`
    : null;

  return (
    <div data-testid="risk-page" className="p-8 space-y-8 bg-gray-50 dark:bg-background-dark min-h-screen">
      {error && (
        <div className="bg-red-50 border border-red-200 rounded-lg p-4 mb-4">
          <p className="text-red-700 text-sm">{error}</p>
        </div>
      )}
      <div className="space-y-4">
        <div className="flex items-center gap-2 text-sm text-slate-400">
          <span className="hover:text-primary transition-colors cursor-pointer">{t('riskMatrix.breadcrumbDashboard')}</span>
          <span className="material-symbols-outlined !text-xs">chevron_right</span>
          <span className="text-slate-600 dark:text-slate-300 font-medium">{t('riskMatrix.breadcrumbRiskMatrix')}</span>
        </div>
        <div className="flex flex-wrap justify-between items-end gap-4">
          <div className="space-y-1">
            <h1 className="text-3xl lg:text-4xl font-black tracking-tight text-slate-900 dark:text-white">{t('riskMatrix.title')}</h1>
            <p className="text-slate-500 dark:text-slate-400 text-sm flex items-center gap-2 flex-wrap">
              {computedAtDisplay && (
                <span data-testid="risk-computed-at" className="text-xs font-mono text-slate-500 dark:text-slate-400">
                  {t('riskMatrix.lastCalculation', { time: computedAtDisplay })}
                </span>
              )}
              {correlation?.method && <span className="text-xs bg-slate-100 dark:bg-surface-dark px-2 py-0.5 rounded">{t('riskMatrix.method', { method: correlation.method })}</span>}
            </p>
          </div>
          <div className="flex gap-3">
            <button disabled title={t('riskMatrix.comingSoon')} className="flex items-center gap-2 px-4 py-2 bg-white dark:bg-surface-dark border border-slate-200 dark:border-border-dark rounded-lg text-sm font-bold text-slate-400 opacity-50 cursor-not-allowed">
              <span className="material-symbols-outlined !text-[18px]">share</span>
              {t('riskMatrix.share')}
            </button>
            <button data-testid="riskmatrix-export-ai-context" onClick={() => setExportModalOpen(true)} className="flex items-center gap-2 px-4 py-2 bg-primary text-white rounded-lg text-sm font-bold shadow-lg shadow-primary/20 hover:bg-blue-600 transition-colors">
              <span className="material-symbols-outlined !text-[18px]">file_download</span>
              {t('riskMatrix.exportAiContext')}
            </button>
          </div>
        </div>
      </div>

      {/* Stats Overview */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
        <div className="bg-white dark:bg-card-dark p-6 rounded-2xl border border-slate-200 dark:border-border-dark shadow-sm">
          <div className="flex justify-between items-start mb-4">
            <div className="bg-blue-50 dark:bg-blue-900/20 p-3 rounded-xl">
              <span className="material-symbols-outlined text-blue-500">show_chart</span>
            </div>
            <div className="flex items-center gap-1.5">
              <BasisPill basis={metrics?.field_basis?.volatility} />
              <span className={`text-xs font-bold px-2 py-1 rounded ${getStatusStyle(metrics?.volatility_status)}`}>
                {metrics?.volatility_status || t('riskMatrix.notAvailable')}
              </span>
            </div>
          </div>
          <p className="text-slate-500 dark:text-slate-400 text-xs font-bold uppercase tracking-widest">{t('riskMatrix.portfolioVolatility')}</p>
          <h3 className="text-3xl font-black text-slate-900 dark:text-white mt-1">{metrics?.volatility != null ? `${metrics.volatility}%` : '--'}</h3>
          <p className="text-xs text-slate-400 mt-2">{t('riskMatrix.annualizedStdDev')}{metricsMoney.inTerms && <span data-testid="risk-in-terms"> · {metricsMoney.inTerms}</span>}</p>
        </div>

        <div className="bg-white dark:bg-card-dark p-6 rounded-2xl border border-slate-200 dark:border-border-dark shadow-sm">
          <div className="flex justify-between items-start mb-4">
            <div className="bg-amber-50 dark:bg-amber-900/20 p-3 rounded-xl">
              <span className="material-symbols-outlined text-amber-500">balance</span>
            </div>
            <div className="flex items-center gap-1.5">
              <BasisPill basis={metrics?.field_basis?.div_score} />
              <span className="text-xs font-bold bg-slate-100 text-slate-500 px-2 py-1 rounded">
                {metrics?.div_score != null && metrics.div_score >= 7 ? t('riskMatrix.diversification.good') : metrics?.div_score != null && metrics.div_score >= 4 ? t('riskMatrix.diversification.avg') : t('riskMatrix.diversification.low')}
              </span>
            </div>
          </div>
          <p className="text-slate-500 dark:text-slate-400 text-xs font-bold uppercase tracking-widest">{t('riskMatrix.diversificationScore')}</p>
          <h3 className="text-3xl font-black text-slate-900 dark:text-white mt-1">{metrics?.div_score != null ? `${metrics.div_score}/10` : '--'}</h3>
          <p className="text-xs text-slate-400 mt-2">{t('riskMatrix.basedOnCorrelation')}</p>
        </div>

        <div className="bg-white dark:bg-card-dark p-6 rounded-2xl border border-slate-200 dark:border-border-dark shadow-sm relative overflow-hidden">
          <div className="absolute top-0 right-0 w-24 h-24 bg-gradient-to-br from-purple-500/10 to-transparent rounded-bl-full"></div>
          <div className="flex justify-between items-start mb-4">
            <div className="bg-purple-50 dark:bg-purple-900/20 p-3 rounded-xl">
              <span className="material-symbols-outlined text-purple-500">trending_up</span>
            </div>
            <div className="flex items-center gap-1.5">
              <BasisPill basis={metrics?.field_basis?.sharpe} />
              <span className={`text-xs font-bold px-2 py-1 rounded ${getStatusStyle(metrics?.sharpe_status)}`}>
                {metrics?.sharpe_status || t('riskMatrix.notAvailable')}
              </span>
            </div>
          </div>
          <p className="text-slate-500 dark:text-slate-400 text-xs font-bold uppercase tracking-widest">{t('riskMatrix.sharpeRatio')}</p>
          <h3 className="text-3xl font-black text-slate-900 dark:text-white mt-1">{metrics?.sharpe != null ? metrics.sharpe : '--'}</h3>
          <p className="text-xs text-slate-400 mt-2">{t('riskMatrix.riskAdjustedReturn')}{metricsMoney.inTerms && <span data-testid="risk-in-terms"> · {metricsMoney.inTerms}</span>}</p>
        </div>

        <div className="bg-white dark:bg-card-dark p-6 rounded-2xl border border-slate-200 dark:border-border-dark shadow-sm">
          <div className="flex justify-between items-start mb-4">
            <div className="bg-rose-50 dark:bg-rose-900/20 p-3 rounded-xl">
              <span className="material-symbols-outlined text-rose-500">warning</span>
            </div>
            <div className="flex items-center gap-1.5">
              <BasisPill basis={metrics?.field_basis?.var_95} />
              <span className={`text-xs font-bold px-2 py-1 rounded ${getStatusStyle(metrics?.var_95_status)}`}>
                {metrics?.var_95_status || t('riskMatrix.risk')}
              </span>
            </div>
          </div>
          <p className="text-slate-500 dark:text-slate-400 text-xs font-bold uppercase tracking-widest">{t('riskMatrix.valueAtRisk')}</p>
          <h3 className="text-3xl font-black text-slate-900 dark:text-white mt-1">{metrics?.var_95 != null ? `${metrics.var_95}%` : '--'}</h3>
          <p className="text-xs text-slate-400 mt-2">{t('riskMatrix.dailyLossEstimate')}{metricsMoney.inTerms && <span data-testid="risk-in-terms"> · {metricsMoney.inTerms}</span>}</p>
        </div>
      </div>

      {/* Correlation Matrix & Beta */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-white dark:bg-card-dark p-8 rounded-2xl border border-slate-200 dark:border-border-dark shadow-sm">
          <div className="flex justify-between items-center mb-6">
            <h3 className="font-bold text-lg flex items-center gap-2">
              <span className="material-symbols-outlined text-slate-400">grid_on</span>
              {t('riskMatrix.correlationMatrix')}
              {correlation?.method && <span className="text-xs bg-slate-100 dark:bg-surface-dark px-2 py-0.5 rounded ml-2">{correlation.method}</span>}
              {correlationInTerms && <span data-testid="correlation-in-terms" className="text-xs font-normal text-slate-400 ml-1">· {correlationInTerms}</span>}
            </h3>
            <div className="flex bg-slate-100 dark:bg-surface-dark p-1 rounded-lg">
              <button
                onClick={() => setCorrLevel('top')}
                className={`px-3 py-1.5 text-xs font-bold rounded-md transition-all ${corrLevel === 'top' ? 'bg-white shadow-sm text-primary dark:bg-card-dark' : 'text-slate-500 hover:text-slate-700'}`}
              >
                {t('riskMatrix.topClass')}
              </button>
              <button
                onClick={() => setCorrLevel('sub')}
                className={`px-3 py-1.5 text-xs font-bold rounded-md transition-all ${corrLevel === 'sub' ? 'bg-white shadow-sm text-primary dark:bg-card-dark' : 'text-slate-500 hover:text-slate-700'}`}
              >
                {t('riskMatrix.subClass')}
              </button>
            </div>
          </div>

          {correlation && correlation.assets.length > 0 ? (
            <div>
              <div className="overflow-x-auto">
                <div className={`grid gap-2 text-xs font-mono`} style={{ gridTemplateColumns: `1fr repeat(${correlation.assets.length}, 1fr)` }}>
                  {/* Header row */}
                  <div className="col-span-1"></div>
                  {correlation.assets.map(asset => (
                    <div key={asset} className="text-center font-bold text-slate-500 truncate px-1" title={asset}>
                      {asset.length > 10 ? asset.substring(0, 10) + '...' : asset}
                    </div>
                  ))}

                  {/* Data rows */}
                  {correlation.matrix.map(row => {
                    const staleInfo = staleReaders[row.asset];
                    const showClock = Boolean(staleInfo && measuredAssets.has(row.asset));
                    return (
                    <React.Fragment key={row.asset}>
                      <div className="font-bold text-slate-500 flex items-center justify-end gap-1.5 pr-4 min-w-0" title={row.asset}>
                        <span className="truncate">{row.asset}</span>
                        {showClock && (
                          <span data-testid={`stale-clock-${row.asset}`} className="inline-flex shrink-0" aria-hidden="true">
                            <Icon name="schedule" size={14} color="var(--color-warning)" />
                          </span>
                        )}
                        {staleInfo && (
                          <span data-testid={`stale-tip-${row.asset}`} className="inline-flex shrink-0">
                            <InfoTip label={t('riskMatrix.staleClassAria', { name: row.asset })}>
                              <div className="space-y-1">
                                <div>
                                  {t('riskMatrix.staleClassTooltip', {
                                    date: staleInfo.last_observed,
                                    reader: staleInfo.reader_label || t('riskMatrix.unknownReader'),
                                  })}
                                </div>
                                <Link to="/data-sources#sources-table" className="text-primary font-semibold hover:underline inline-block">
                                  {t('riskMatrix.updateDataSources')}
                                </Link>
                              </div>
                            </InfoTip>
                          </span>
                        )}
                      </div>
                      {correlation.assets.map(colAsset => {
                        const cell = row.correlations[colAsset] ?? null;
                        const value = cell?.value ?? null;
                        const isLowConfidence = Boolean(cell?.low_confidence && value !== null);
                        const bridgedPct = Math.round((cell?.bridged_share ?? 0) * 100);
                        const cellTitle = cell
                          ? t('riskMatrix.cellDetail', {
                              overlap: cell.overlap,
                              gridLabel,
                              bridged: bridgedPct,
                            })
                          : undefined;
                        return (
                          <div
                            key={colAsset}
                            title={cellTitle}
                            className={`p-3 rounded flex items-center justify-center gap-1 font-bold ${getCellStyle(value)}`}
                          >
                            <span>{value === null ? '–' : value.toFixed(2)}</span>
                            {isLowConfidence && (
                              <span data-testid="low-confidence-indicator" className="inline-flex items-center gap-0.5">
                                <span
                                  aria-hidden="true"
                                  style={{ width: 6, height: 6, borderRadius: '50%', background: 'var(--color-warning)', display: 'inline-block' }}
                                />
                                <InfoTip label={t('riskMatrix.lowConfidence')}>
                                  {t('riskMatrix.lowConfidence')}
                                </InfoTip>
                              </span>
                            )}
                          </div>
                        );
                      })}
                    </React.Fragment>
                    );
                  })}
                </div>
              </div>

              {/* 1. Plain summary sentence */}
              <p data-testid="risk-matrix-summary" className="mt-4 text-xs text-slate-600 dark:text-slate-300">
                {t('riskMatrix.summary', {
                  gridLabel,
                  start: correlation.window_start || t('riskMatrix.notAvailable'),
                  end: correlation.window_end || t('riskMatrix.notAvailable'),
                  measured: measuredPairs,
                  total: totalPairs,
                })}
              </p>

              {/* 2. Color legend row */}
              <div data-testid="risk-matrix-legend" className="mt-2 flex items-center gap-3 flex-wrap text-xs text-slate-500 dark:text-slate-400">
                <span className="inline-flex items-center gap-1">
                  <span aria-hidden="true" className="w-2.5 h-2.5 rounded-sm bg-rose-200 border border-rose-400 inline-block" />
                  {t('riskMatrix.legendRed')}
                </span>
                <span className="inline-flex items-center gap-1">
                  <span aria-hidden="true" className="w-2.5 h-2.5 rounded-sm bg-blue-200 border border-blue-400 inline-block" />
                  {t('riskMatrix.legendBlue')}
                </span>
                <span className="inline-flex items-center gap-1">
                  <span aria-hidden="true" className="w-2.5 h-2.5 rounded-sm bg-green-200 border border-green-400 inline-block" />
                  {t('riskMatrix.legendGreen')}
                </span>
                <span>{t('riskMatrix.legendDash')}</span>
              </div>

              {/* 3. Closed Disclosure for methodology details (never pass children to Disclosure!) */}
              <div className="mt-3 border-t border-slate-100 dark:border-slate-800/60 pt-2">
                <Disclosure
                  open={howOpen}
                  onToggle={() => setHowOpen(v => !v)}
                  label={t('riskMatrix.howMeasuredTitle')}
                  testId="risk-how-measured-toggle"
                  style={{ padding: '4px 0' }}
                />
                {howOpen && (
                  <p data-testid="risk-how-measured-body" className="mt-2 text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
                    {t('riskMatrix.howMeasuredBody', {
                      minOverlap: minOverlapPeriods,
                      jumps: jumpExclusions,
                      lo: (winsorLow * 100).toFixed(0),
                      hi: (winsorHigh * 100).toFixed(0),
                      bridged: Math.round((correlation.bridged_return_share ?? 0) * 100),
                      suppressed: correlation.fabricated_returns_suppressed ?? 0,
                      periods: correlation.effective_periods ?? 0,
                      windowDays,
                    })}
                  </p>
                )}
              </div>
            </div>
          ) : loading ? (
            <div className="text-center text-slate-400 py-8">
              {t('riskMatrix.loadingMatrix')}
            </div>
          ) : error ? (
            <div className="text-center text-slate-400 py-8">
              {t('riskMatrix.matrixUnavailable')}
            </div>
          ) : (
            <div className="text-center text-slate-400 py-8 space-y-1">
              <p>{t('riskMatrix.matrixInsufficientHistory')}</p>
              <p className="text-xs text-slate-400">
                {t('riskMatrix.matrixInsufficientHistoryHint', { minOverlap: minOverlapPeriods })}
              </p>
            </div>
          )}
        </div>

        <div className="space-y-6">
          <div className="bg-white dark:bg-card-dark p-6 rounded-2xl border border-slate-200 dark:border-border-dark shadow-sm">
            <div className="flex items-center justify-between mb-1">
              <p className="text-xs font-bold text-slate-500 uppercase tracking-widest">{t('riskMatrix.portfolioBeta')}</p>
              <BasisPill basis={metrics?.field_basis?.beta} />
            </div>
            <div className="flex items-end gap-3">
              <h2 className="text-4xl font-black text-slate-900 dark:text-white">{metrics?.beta != null ? metrics.beta : '--'}</h2>
              <span className="text-xs font-bold text-slate-400 mb-1">{t('riskMatrix.vsSp500')}</span>
            </div>
            <div className="mt-4 w-full bg-slate-100 dark:bg-surface-dark h-2 rounded-full overflow-hidden">
              <div
                className="h-full bg-primary rounded-full relative"
                style={{ width: `${Math.min(100, (metrics?.beta || 0) * 50)}%` }}
              ></div>
            </div>
            <p className="text-xs text-slate-500 mt-2">
              {metrics?.beta && metrics.beta < 0.8 ? t('riskMatrix.betaLower') :
                metrics?.beta && metrics.beta > 1.2 ? t('riskMatrix.betaHigher') :
                  t('riskMatrix.betaModerate')}
            </p>
          </div>
        </div>
      </div>
      <ScenarioPackExportModal open={exportModalOpen} onClose={() => setExportModalOpen(false)} defaultPack="risk_verification" />
    </div>
  );
};
