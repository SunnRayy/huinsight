/** Extracted Allocation Report tab for Compass (mounted only when tab === 'allocation'). */
import React, { useEffect, useState } from 'react';
import { useTranslation, Trans } from 'react-i18next';
import { usePortfolioFilter } from '../src/context/usePortfolioFilter';
import { UnknownPct } from '../components/UnknownPct';
import { api, CompassSummary, AllocationRow, CompassAllocationMeta } from '../src/services/api';
import { APP_VERSION_DISPLAY } from '../src/version';
import { CNY_UNKNOWN, servedOf } from '../src/services/servedCurrency';
import { useMoney, useNativeMoney } from '../src/utils/useMoney';
import { ServedCnyNote } from '../components/ServedCnyNote';
import { useLanguage } from '../src/context/useLanguage';
import { localizedBilingualLabel } from '../src/utils/localizedClassName';
import { RatioManagementBar } from '../components/ratio/RatioManagementBar';
import { CompassAllocationLens, DriftBar, buildAllocationMarkdown } from '../components/compass/CompassAllocationLens';

/** Hoisted out of JSX child expressions so bracketed Tailwind classes aren't flagged by i18n-ratchet. */
const SOURCE_BADGE_CLASS = 'px-1.5 py-0.5 rounded-[3px] bg-slate-100 dark:bg-surface-dark text-slate-500';
const EST_BADGE_CLASS = 'text-[9px] font-mono text-amber-500 bg-amber-100 dark:bg-amber-900/40 px-1 rounded';
const DRIFT_MIN_W_CLASS = 'min-w-[48px] text-right font-medium';
const STATUS_ICON_BASE = 'material-symbols-outlined !text-[16px] inline-flex items-center justify-center size-[22px]';

function getAllocationRowStyle(row: AllocationRow) {
  const isOver = row.status === 'over';
  const isUnder = row.status === 'under';
  const noTarget = row.status === 'no_target' || row.status === 'unknown';
  if (noTarget) {
    return {
      isOver: false,
      isUnder: false,
      driftValColor: 'text-slate-400',
      statusIcon: 'remove',
      statusColor: 'text-slate-400',
      bgRow: row.is_top_level ? 'bg-slate-50/50 dark:bg-surface-dark/10' : '',
    };
  }
  return {
    isOver,
    isUnder,
    driftValColor: isOver ? 'text-amber-500 font-semibold' : isUnder ? 'text-red-500 font-semibold' : 'text-green-600 dark:text-green-500',
    statusIcon: isOver ? 'warning' : isUnder ? 'arrow_downward' : 'radio_button_unchecked',
    statusColor: isOver ? 'text-amber-500' : isUnder ? 'text-red-500' : 'text-slate-400',
    bgRow: row.is_top_level ? 'bg-slate-50/50 dark:bg-surface-dark/10' : '',
  };
}

function getDeltaColor(delta: number | null): string {
  if (delta != null && delta > 0) return 'text-green-600 dark:text-green-400';
  if (delta != null && delta < 0) return 'text-red-500';
  return 'text-slate-500';
}

export const CompassAllocationTab: React.FC = () => {
  const { t } = useTranslation('reports');
  const { lang } = useLanguage();
  const className = (row: AllocationRow) => (lang === 'zh-CN'
    ? (row.class_name_cn || localizedBilingualLabel(row.asset_class, 'zh-CN'))
    : localizedBilingualLabel(row.asset_class, 'en'));
  const { includeNonRebalanceable } = usePortfolioFilter();
  const [summary, setSummary] = useState<CompassSummary | null>(null);
  const [allocation, setAllocation] = useState<AllocationRow[]>([]);
  const [allocationMeta, setAllocationMeta] = useState<CompassAllocationMeta | null>(null);
  const [includePending, setIncludePending] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const summaryMoney = useMoney(servedOf(summary));
  const [allocServed, setAllocServed] = useState(CNY_UNKNOWN);
  const allocMoney = useMoney(allocServed);
  const nativeMoney = useNativeMoney();

  useEffect(() => {
    const fetchData = async () => {
      setError(null);
      try {
        const [summaryData, allocationResult] = await Promise.all([
          api.getCompassSummary(includeNonRebalanceable),
          api.getCompassAllocation(includeNonRebalanceable, includePending),
        ]);
        setSummary(summaryData);
        setAllocation(allocationResult.rows);
        setAllocServed(servedOf(allocationResult));
        setAllocationMeta(allocationResult.meta);
      } catch (err) {
        console.error('Failed to fetch Compass data:', err);
        setError(t('compass.errors.load'));
      } finally {
        setLoading(false);
      }
    };
    fetchData();
  }, [includeNonRebalanceable, includePending, t]);

  const formatCurrency = (value: number | null | undefined, rowCurrency: string) => (
    rowCurrency === allocMoney.currency
      ? allocMoney.str(value, { decimals: 2 })
      : nativeMoney(value, rowCurrency, { decimals: 2 })
  );

  const formatPercent = (value: number | null, signed = false) => {
    if (value == null) return '—';
    const sign = signed && value > 0 ? '+' : '';
    return `${sign}${value.toFixed(2)}%`;
  };

  if (loading) return <div className="p-8 text-slate-500">{t('compass.loading')}</div>;
  if (error) return <div className="p-8 text-red-500">{error}</div>;
  if (!summary) return <div className="p-8 text-slate-500">{t('compass.noData')}</div>;

  const noTargets = summary.has_targets === false;
  const driftBreached = summary.drift_index != null && summary.drift_index > 5;
  const driftIcon = driftBreached ? 'warning' : 'check_circle';
  const driftColor = driftBreached ? 'text-amber-500' : 'text-slate-900 dark:text-white';
  const driftIconColor = driftBreached ? 'text-amber-500' : 'text-green-500';
  const sources = summary.last_sync_source ? summary.last_sync_source.split(', ') : [];

  const topLevelAlloc = allocation.filter((r) => r.is_top_level).map((r) => ({ ...r, label: className(r) }));
  const driftingClassNames = topLevelAlloc
    .filter((r) => r.status === 'over' || r.status === 'under')
    .map((r) => r.label)
    .join(' · ');

  const markdownText = buildAllocationMarkdown(
    allocation,
    summary,
    includeNonRebalanceable,
    summaryMoney.symbol,
    summaryMoney.currency,
    noTargets,
  );

  const handleCopyMarkdown = () => {
    navigator.clipboard.writeText(markdownText).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  };

  return (
    <div data-testid="compass-page" className="min-h-screen pb-16 bg-gray-50 dark:bg-background-dark">
      {/* HEADER */}
      <header className="bg-gray-50/85 dark:bg-background-dark/85 border-b border-slate-200 dark:border-border-dark px-8 py-4 flex items-end justify-between gap-5">
        <div>
          <div className="text-[10px] text-slate-500 uppercase tracking-widest mb-1 font-semibold">{t('compass.breadcrumb')}</div>
          <h1 className="text-[22px] font-bold tracking-tight leading-tight">{t('compass.pageTitle')}</h1>
          <div className="text-xs text-slate-500 mt-1 font-mono">{t('compass.portfolioLine', { time: new Date().toLocaleTimeString() })}</div>
        </div>
        <div className="flex items-center gap-2.5">
          <button disabled title={t('compass.comingSoon')} className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-semibold border border-slate-200 dark:border-border-dark bg-white dark:bg-card-dark text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-surface-dark transition-colors shadow-sm disabled:opacity-50 disabled:cursor-not-allowed">
            <span className="material-symbols-outlined !text-[16px]">download</span>{t('compass.export')}
          </button>
          <a href="/advisor/brief" className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-semibold bg-primary hover:bg-primary-hover text-white shadow-[0_4px_12px_-2px_rgba(59,130,246,0.4)] transition-colors border border-transparent">
            <span className="material-symbols-outlined !text-[16px]">auto_awesome</span>{t('compass.sendToAiAdvisor')}
          </a>
        </div>
      </header>

      <div className="p-5 md:px-8 md:py-5 flex flex-col gap-4">
        <ServedCnyNote served={allocMoney.served.known ? allocMoney.served : summaryMoney.served} />

        {/* KPI ROW */}
        <div className="grid grid-cols-1 md:grid-cols-[1.4fr_1fr_1fr_1.6fr] gap-4">
          <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark rounded-xl shadow-sm p-3.5 px-4.5 flex flex-col gap-1">
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">{t('compass.totalNetWorth')}</div>
            <div className="font-mono font-bold text-[22px] text-slate-900 dark:text-white tabular-nums tracking-tight flex items-center gap-2">
              {summaryMoney.node(summary.total_net_worth, null, { decimals: 2 })}
            </div>
            <div className="text-[11px] text-slate-500 font-mono">—</div>
          </div>

          <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark rounded-xl shadow-sm p-3.5 px-4.5 flex flex-col gap-1">
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">{t('compass.currentDriftIndex')}</div>
            {noTargets ? (
              <>
                <div data-testid="compass-drift-no-targets" className="font-mono font-bold text-[22px] tabular-nums tracking-tight text-slate-400">—</div>
                <a href="/risk-profiles" className="text-[11px] text-primary font-semibold no-underline hover:underline">{t('compass.setTargetsLink')}</a>
              </>
            ) : (
              <>
                <div className={`font-mono font-bold text-[22px] tabular-nums tracking-tight flex items-center gap-2 ${driftColor}`}>
                  {formatPercent(summary.drift_index)} {summary.drift_index != null && <span className={`material-symbols-outlined !text-[18px] ${driftIconColor}`}>{driftIcon}</span>}
                </div>
                <div className="text-[11px] text-slate-500 font-mono">{summary.drift_index == null ? '—' : t('compass.thresholdLine', { status: driftBreached ? t('compass.breached') : t('compass.ok') })}</div>
              </>
            )}
          </div>

          <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark rounded-xl shadow-sm p-3.5 px-4.5 flex flex-col gap-1">
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">{t('compass.classesInDrift')}</div>
            <div className="font-mono font-bold text-[22px] text-slate-900 dark:text-white tabular-nums tracking-tight flex items-center gap-1.5">
              {noTargets
                ? <span className="text-slate-400">—</span>
                : <span className={summary.classes_in_drift != null && summary.classes_in_drift > 0 ? 'text-red-500' : 'text-green-500'}>{summary.classes_in_drift ?? '—'}</span>}
              <span className="text-slate-400 font-medium mx-0.5">/</span>
              <span className="text-slate-500 font-medium">{summary.total_classes}</span>
            </div>
            <div className="text-[11px] text-slate-500 font-mono truncate">{noTargets ? t('compass.noTargetsShort') : driftingClassNames || t('compass.allWithinRange')}</div>
          </div>

          <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark rounded-xl shadow-sm p-3.5 px-4.5 flex flex-col gap-1 justify-center">
            <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">{t('compass.lastSync')}</div>
            <div className="font-mono font-semibold text-[16px] text-slate-900 dark:text-white tabular-nums tracking-tight mb-1">
              {summary.last_sync_date}
            </div>
            <div className="flex flex-wrap gap-1 mt-0.5 font-mono text-[10px]">
              {sources.map((src) => (
                <span key={src} className={SOURCE_BADGE_CLASS}>{src}</span>
              ))}
            </div>
          </div>
        </div>

        <RatioManagementBar />

        {noTargets && (
          <div data-testid="compass-no-targets-guide" className="flex items-center gap-3 px-5 py-3 rounded-xl border border-blue-200 dark:border-blue-800 bg-blue-50/60 dark:bg-blue-900/20 text-[12px] text-slate-700 dark:text-slate-300">
            <span className="material-symbols-outlined !text-[18px] text-primary">flag</span>
            <div className="flex-1">
              <div className="font-semibold text-slate-900 dark:text-white">{t('compass.noTargetsTitle')}</div>
              <div className="text-slate-500">{t('compass.noTargetsBody')}</div>
            </div>
            <a href="/risk-profiles" className="text-primary font-semibold no-underline hover:underline inline-flex items-center gap-1 whitespace-nowrap">
              {t('compass.setTargetsLink')}<span className="material-symbols-outlined !text-[14px]">arrow_forward</span>
            </a>
          </div>
        )}

        {/* HIERARCHICAL ASSET CLASS TABLE */}
        <section className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark rounded-xl shadow-sm overflow-hidden">
          <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 dark:border-border-dark bg-slate-50/50 dark:bg-surface-dark/30">
            <div className="text-[13px] font-bold text-slate-900 dark:text-white flex items-center gap-2">
              <span className="material-symbols-outlined !text-[16px] text-primary">grid_view</span>
              {t('compass.assetClassAllocation')}
            </div>
            <div className="flex items-center gap-3.5">
              <div className="flex items-center gap-3.5 text-[10px] text-slate-500 font-mono uppercase tracking-widest font-medium">
                <span className="inline-flex items-center gap-1.5"><span className="w-1.5 h-1.5 rounded-full bg-red-500"></span>{t('compass.driftOverTolerance')}</span>
                <span className="inline-flex items-center gap-1.5"><span className="w-1.5 h-1.5 rounded-full bg-green-500"></span>{t('compass.withinRange')}</span>
              </div>
              <label className="inline-flex items-center gap-2 cursor-pointer select-none" title={t('compass.pendingTradesTitle')}>
                <input
                  type="checkbox"
                  checked={includePending}
                  onChange={(e) => setIncludePending(e.target.checked)}
                  className="sr-only"
                />
                <span
                  data-testid="pending-toggle"
                  aria-checked={includePending}
                  role="switch"
                  className={`relative inline-flex w-8 h-4 rounded-full transition-colors ${includePending ? 'bg-amber-500' : 'bg-slate-300 dark:bg-slate-600'}`}
                >
                  <span className={`absolute top-0.5 left-0.5 w-3 h-3 rounded-full bg-white shadow transition-transform ${includePending ? 'translate-x-4' : 'translate-x-0'}`} />
                </span>
                <span className="text-[11px] font-medium text-slate-600 dark:text-slate-300 whitespace-nowrap">
                  {t('compass.includePendingTrades')} <span className="text-[10px] font-mono text-slate-400">{t('compass.includePendingTradesCn')}</span>
                </span>
              </label>
            </div>
          </div>

          {includePending && allocationMeta && (
            <div data-testid="provisional-banner" className="flex items-center gap-2.5 px-5 py-2.5 bg-amber-50 dark:bg-amber-900/20 border-b border-amber-200 dark:border-amber-700 text-[11px] text-amber-800 dark:text-amber-300">
              <span className="material-symbols-outlined !text-[14px] text-amber-500">warning</span>
              <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-amber-600 dark:text-amber-400">{t('compass.provisional')}</span>
              <span className="text-amber-700 dark:text-amber-300">
                <Trans
                  t={t}
                  i18nKey={allocationMeta.pending_trade_count === 1 ? 'compass.provisionalBannerOne' : 'compass.provisionalBannerOther'}
                  values={{ count: allocationMeta.pending_trade_count }}
                  components={{ strong: <strong data-testid="pending-trade-count" /> }}
                />
              </span>
            </div>
          )}

          <div className="flex items-center gap-2.5 px-5 py-2.5 bg-blue-50/30 dark:bg-blue-900/10 border-b border-slate-200 dark:border-border-dark text-[11px] text-slate-700 dark:text-slate-300">
            <span className="material-symbols-outlined !text-[14px] text-primary">auto_awesome</span>
            <span className="font-mono text-[10px] font-bold uppercase tracking-widest text-primary">{t('compass.aiAdvisor')}</span>
            <span className="flex-1 text-slate-500 italic">
              {noTargets ? t('compass.noTargetsShort') : summary.classes_in_drift == null ? '—' : t(summary.classes_in_drift === 1 ? 'compass.classesOutsideToleranceOne' : 'compass.classesOutsideToleranceOther', { count: summary.classes_in_drift })}
            </span>
            <a href="/advisor/brief" className="text-primary font-semibold no-underline hover:underline inline-flex items-center gap-1 ml-auto">
              {t('compass.openInAiAdvisor')}<span className="material-symbols-outlined !text-[14px]">arrow_forward</span>
            </a>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full border-collapse">
              <thead>
                <tr>
                  <th className="text-left text-[10px] font-bold uppercase tracking-wider text-slate-500 px-5 py-2.5 border-b border-slate-200 dark:border-border-dark whitespace-nowrap">{t('compass.columns.assetClass')}</th>
                  <th className="text-right text-[10px] font-bold uppercase tracking-wider text-slate-500 px-5 py-2.5 border-b border-slate-200 dark:border-border-dark whitespace-nowrap">{t('compass.columns.currentValue')}</th>
                  <th className="text-right text-[10px] font-bold uppercase tracking-wider text-slate-500 px-5 py-2.5 border-b border-slate-200 dark:border-border-dark whitespace-nowrap">{t('compass.columns.currentPct')}</th>
                  {includePending && (
                    <th className="text-right text-[10px] font-bold uppercase tracking-wider text-amber-600 dark:text-amber-400 px-5 py-2.5 border-b border-slate-200 dark:border-border-dark whitespace-nowrap">
                      {t('compass.columns.provisionalPct')} <span className="text-[9px] text-amber-400">{t('compass.columns.pendingSuffix')}</span>
                    </th>
                  )}
                  {includePending && (
                    <th className="text-right text-[10px] font-bold uppercase tracking-wider text-amber-600 dark:text-amber-400 px-5 py-2.5 border-b border-slate-200 dark:border-border-dark whitespace-nowrap">
                      {t('compass.columns.deltaCny', { currency: allocMoney.currency })}
                    </th>
                  )}
                  <th className="text-right text-[10px] font-bold uppercase tracking-wider text-slate-500 px-5 py-2.5 border-b border-slate-200 dark:border-border-dark whitespace-nowrap">{t('compass.columns.targetPct')}</th>
                  <th className="text-right text-[10px] font-bold uppercase tracking-wider text-slate-500 px-5 py-2.5 border-b border-slate-200 dark:border-border-dark whitespace-nowrap min-w-[170px]">{t('compass.columns.drift')}</th>
                  <th className="text-center text-[10px] font-bold uppercase tracking-wider text-slate-500 px-5 py-2.5 border-b border-slate-200 dark:border-border-dark whitespace-nowrap w-16">{t('compass.columns.status')}</th>
                </tr>
              </thead>
              <tbody>
                {allocation.map((row, i) => {
                  const isTop = row.is_top_level;
                  const { statusIcon, statusColor, driftValColor, bgRow } = getAllocationRowStyle(row);
                  const hasProvisional = includePending && row.provisional_pct != null;
                  const delta = row.provisional_delta ?? null;
                  const deltaColor = getDeltaColor(delta);

                  return (
                    <tr key={i} className={`border-b border-slate-200/60 dark:border-border-dark last:border-0 hover:bg-slate-50 dark:hover:bg-surface-dark transition-colors ${bgRow}`}>
                      <td className={`px-5 py-2 text-xs ${isTop ? 'font-bold text-slate-900 dark:text-white' : 'text-slate-700 dark:text-slate-300 pl-11'}`}>
                        {!isTop && <span className="font-mono text-slate-400 mr-1.5">└─</span>}
                        {className(row)}
                      </td>
                      <td className={`px-5 py-2 text-right font-mono text-xs tabular-nums ${isTop ? 'font-semibold text-slate-900 dark:text-white' : 'text-slate-700 dark:text-slate-300'}`}>
                        <span className="money-value">{formatCurrency(row.current_value, row.currency)}</span>
                      </td>
                      <td className={`px-5 py-2 text-right font-mono text-xs tabular-nums ${isTop ? 'font-semibold text-slate-900 dark:text-white' : 'text-slate-700 dark:text-slate-300'}`}>
                        <UnknownPct value={row.current_pct} reason={row.current_pct_reason} digits={2} />
                      </td>
                      {includePending && (
                        <td className="px-5 py-2 text-right font-mono text-xs tabular-nums">
                          {hasProvisional ? (
                            <span data-testid={`provisional-pct-${row.asset_class}`} className="inline-flex items-center gap-1 text-amber-700 dark:text-amber-400 font-semibold">
                              {row.provisional_pct!.toFixed(2)}%
                              <span className={EST_BADGE_CLASS}>{t('compass.est')}</span>
                            </span>
                          ) : (
                            <span className="text-slate-400">—</span>
                          )}
                        </td>
                      )}
                      {includePending && (
                        <td className="px-5 py-2 text-right font-mono text-xs tabular-nums">
                          {delta != null ? (
                            <span className={`font-medium ${deltaColor}`}>
                              {delta > 0 ? '+' : ''}{formatCurrency(delta, allocMoney.currency)}
                            </span>
                          ) : (
                            <span className="text-slate-400">—</span>
                          )}
                        </td>
                      )}
                      <td className={`px-5 py-2 text-right font-mono text-xs tabular-nums ${isTop ? 'font-semibold text-slate-900 dark:text-white' : 'text-slate-700 dark:text-slate-300'}`}>
                        {row.status === 'no_target' ? <span className="text-slate-400">—</span> : `${row.target_pct.toFixed(2)}%`}
                      </td>
                      <td className="px-5 py-2 text-right font-mono text-xs tabular-nums">
                        <div className="inline-flex items-center gap-2.5 justify-end w-full">
                          {row.status === 'no_target' ? (
                            <span className={`${DRIFT_MIN_W_CLASS} text-slate-400`}>—</span>
                          ) : row.drift_pct == null ? (
                            <span className={`${DRIFT_MIN_W_CLASS} text-slate-400`}><UnknownPct value={null} reason={row.current_pct_reason} /></span>
                          ) : (
                            <>
                              <DriftBar drift={row.drift_pct} tolerance={2.5} />
                              <span className={`${DRIFT_MIN_W_CLASS} ${driftValColor}`}>{formatPercent(row.drift_pct, true)}</span>
                            </>
                          )}
                        </div>
                      </td>
                      <td className="px-5 py-2 text-center">
                        <span className={`${STATUS_ICON_BASE} ${statusColor}`}>{statusIcon}</span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>

        <CompassAllocationLens
          topLevelAlloc={topLevelAlloc}
          className={className}
          markdownText={markdownText}
          copied={copied}
          onCopyMarkdown={handleCopyMarkdown}
        />

        {/* Footer stamp */}
        <div className="flex items-center gap-3.5 px-0.5 py-1.5 font-mono text-[10px] text-slate-400">
          <span>{t('compass.generated', { time: new Date().toISOString() })}</span>
          <span className="w-1 h-1 rounded-full bg-slate-300 dark:bg-slate-700"></span>
          <span>{t('compass.footerTolerance')}</span>
          <span className="w-1 h-1 rounded-full bg-slate-300 dark:bg-slate-700"></span>
          <span>{t('compass.footerVersion', { version: APP_VERSION_DISPLAY })}</span>
        </div>
      </div>
    </div>
  );
};
