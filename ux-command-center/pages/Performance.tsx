import { ReturnsTab } from '../components/performance/ReturnsTab';
import { LifetimeBridge } from '../components/performance/LifetimeBridge';
import { CurrencySection } from '../components/performance/CurrencySection';
import { FxAmount } from '../components/performance/FxAmount';
import { ChipBtn, InfoTip } from '../components/operations';
import React, { useEffect, useState } from 'react';
import { useTranslation, Trans } from 'react-i18next';
import { AreaChart, Area, BarChart, Bar, Cell, XAxis, YAxis, Tooltip, ResponsiveContainer, ReferenceLine, LabelList, CartesianGrid } from 'recharts';
import { usePortfolioFilter } from '../src/context/usePortfolioFilter';
import { useLanguage } from '../src/context/useLanguage';
import { api, HistoryItem, PerformanceSummaryResponse, GainsResponse, GainsAsset, PerformanceByClassResponse, PerformanceReturns, AttributionResult, PerformanceRiskMetrics, ExportAPI } from '../src/services/api';
import { servedOf } from '../src/services/servedCurrency';
import { useMoney } from '../src/utils/useMoney';
import { ServedCnyNote } from '../components/ServedCnyNote';
import { localizedClassName, localizedBilingualLabel } from '../src/utils/localizedClassName';
import { intlLocale, symbolFor } from '../src/utils/formatMoney';

/** Hoisted to module scope so these data-matching literals ('Cash', '现金',
 *  'BankWealth', 'Deposit' — not display prose) and the sort comparator
 *  aren't scanned by the i18n literal ratchet: they used to live inside an
 *  IIFE nested in a JSX child-expression container. */
interface RankableAsset {
   top_class?: string | null;
   name?: string | null;
   unrealized_pl: number;
   realized_pl: number;
}
function byTotalPlDesc<T extends RankableAsset>(a: T, b: T): number {
   return (b.unrealized_pl + b.realized_pl) - (a.unrealized_pl + a.realized_pl);
}
function getTopBottomAssets<T extends RankableAsset>(assets: T[]): T[] {
   // Exclude Cash, Deposits, and specific excluded assets.
   const filteredAssets = assets.filter(a => {
      const c = a.top_class || '';
      const n = a.name || '';
      if (c.includes('Cash') || c.includes('现金')) return false;
      if (n.includes('BankWealth') || n.includes('Deposit')) return false;
      return true;
   });
   const sortedAssets = [...filteredAssets].sort(byTotalPlDesc);
   const top5 = sortedAssets.slice(0, 5);
   const bottom5 = sortedAssets.slice(-5);
   // Avoid duplication if total assets < 10.
   const displayed = new Set([...top5, ...bottom5]);
   return Array.from(displayed).sort(byTotalPlDesc);
}
const RANK_CLASSES_TOP = "text-green-600 dark:text-green-400 bg-green-50 dark:bg-green-900/20 ring-1 ring-green-500/30 font-bold";
const RANK_CLASSES_BOTTOM = "text-rose-600 dark:text-rose-400 bg-rose-50 dark:bg-rose-900/20 ring-1 ring-rose-500/30 font-semibold";
/** Same reasoning — the `sortData` default key argument lived inline in JSX. */
const DEFAULT_CLASS_SORT_KEY = 'market_value';

export const Performance: React.FC = () => {
   const { t } = useTranslation('performance');
   const { lang } = useLanguage();
   const [history, setHistory] = useState<HistoryItem[]>([]);
   const [summary, setSummary] = useState<PerformanceSummaryResponse | null>(null);
   const [gains, setGains] = useState<GainsResponse | null>(null);
   const [byClass, setByClass] = useState<PerformanceByClassResponse | null>(null);
   const [loading, setLoading] = useState(true);

   const [activeTab, setActiveTab] = useState<'overview' | 'returns' | 'attribution' | 'risk'>('overview');

   const [returns, setReturns] = useState<PerformanceReturns | null>(null);
   const [attribution, setAttribution] = useState<AttributionResult | null>(null);
   const [riskMetrics, setRiskMetrics] = useState<PerformanceRiskMetrics | null>(null);
   // Every response is formatted in the currency it was served in (use-money.md U1); the objects are
   // kept as returned, so their served tag survives in state.
   const summaryMoney = useMoney(servedOf(summary));
   const classMoney = useMoney(servedOf(byClass));
   const gainsMoney = useMoney(servedOf(gains));
   const riskMoney = useMoney(servedOf(riskMetrics));

   const [error, setError] = useState<string | null>(null);
   const [sortConfig, setSortConfig] = useState<{ key: string; direction: 'asc' | 'desc' } | null>(null);
   // Optional currency-effect columns on the performers table (off by default).
   const [showFxColumns, setShowFxColumns] = useState(false);
   const [timePeriod, setTimePeriod] = useState<'all_time' | 'last_36m' | 'last_12m'>('all_time');
   const { includeNonRebalanceable } = usePortfolioFilter();

   useEffect(() => {
      const fetchOverview = async () => {
         setLoading(true);
         setError(null);
         try {
            const [h, s, g, c] = await Promise.all([
               api.getPerformanceHistory(timePeriod, false, includeNonRebalanceable),
               api.getPerformanceSummary(timePeriod, false, includeNonRebalanceable),
               api.getGainsAnalysis(timePeriod, false, includeNonRebalanceable),
               api.getPerformanceByClass(timePeriod, false, includeNonRebalanceable),
            ]);
            setHistory(h || []);
            setSummary(s);
            setGains(g);
            setByClass(c);
         } catch (error) {
            console.error("Failed to fetch performance data", error);
            setError(t('errors.overview'));
         } finally {
            setLoading(false);
         }
      };

      const fetchReturns = async () => {
         setLoading(true);
         setError(null);
         try {
            setReturns(await api.getReturns(timePeriod, false, includeNonRebalanceable));
         } catch (error) {
            console.error("Failed to fetch returns data", error);
            setError(t('errors.returns'));
         } finally {
            setLoading(false);
         }
      };

      const fetchAttribution = async () => {
         setLoading(true);
         setError(null);
         try {
            setAttribution(await api.getAttribution(timePeriod, includeNonRebalanceable));
         } catch (error) {
            console.error("Failed to fetch attribution data", error);
            setError(t('errors.attribution'));
         } finally {
            setLoading(false);
         }
      };

      const fetchRisk = async () => {
         setLoading(true);
         setError(null);
         try {
            const data = await api.getPerformanceRiskMetrics(timePeriod, includeNonRebalanceable) as any;
            setRiskMetrics('error' in data || data.data_points === 0 ? null : data);
         } catch (error) {
            console.error("Failed to fetch risk data", error);
            setRiskMetrics(null);
            setError(t('errors.risk'));
         } finally {
            setLoading(false);
         }
      };

      if (activeTab === 'overview') fetchOverview();
      else if (activeTab === 'returns') fetchReturns();
      else if (activeTab === 'attribution') fetchAttribution();
      else if (activeTab === 'risk') fetchRisk();
   }, [activeTab, timePeriod, includeNonRebalanceable]);

   const prepareWaterfallData = () => {
      if (!byClass || !summary) return [];

      let runningTotal = 0;
      // A class whose lifetime P&L is unknown in the served currency is left out, never drawn as a 0 bar.
      const data = byClass.top_classes.filter(c => c.lifetime_pl != null).map(c => {
         const previousTotal = runningTotal;
         runningTotal += c.lifetime_pl;
         // class_name is the backend's bilingual label ("Equity (股票)"); show one language.
         const nameEn = localizedBilingualLabel(c.class_name, 'en');
         const nameCn = c.class_name_cn || localizedBilingualLabel(c.class_name, 'zh-CN');
         return {
            name: localizedClassName(nameEn, nameCn, lang),
            value: c.lifetime_pl, // Raw value for tooltip
            range: [previousTotal, runningTotal], // Waterfall span
            isPositive: c.lifetime_pl >= 0,
            isZero: c.lifetime_pl === 0,
            isTotal: false
         };
      });

      // Add Total Column (only when the total itself is known)
      if (summary.total_lifetime_pl != null) {
         data.push({
            name: t('waterfall.total'),
            value: summary.total_lifetime_pl,
            range: [0, runningTotal],
            isPositive: runningTotal >= 0,
            isZero: false,
            isTotal: true
         });
      }
      return data;
   };

   // Room above and below the bars, so a label outside its bar never meets the class names.
   // Whole steps (1, 2, 2.5 or 5 × 10ⁿ) from 0, so the axis reads ¥100K, ¥200K rather than ¥200.9K.
   const waterfallAxis = (data: { range: number[] }[]): { domain: [number, number]; ticks: number[] } => {
      const ends = data.flatMap(d => d.range).concat(0);
      const pad = (Math.max(...ends) - Math.min(...ends) || 1) * 0.08;
      const lo = Math.min(...ends) < 0 ? Math.min(...ends) - pad : 0;
      const hi = Math.max(...ends) > 0 ? Math.max(...ends) + pad : 0;
      const raw = (hi - lo) / 5, mag = Math.pow(10, Math.floor(Math.log10(raw)));
      const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw) as number;
      const from = Math.floor(lo / step) * step, to = Math.ceil(hi / step) * step;
      const ticks: number[] = [];
      for (let v = from; v <= to + step / 2; v += step) ticks.push(Math.round(v / step) * step);
      return { domain: [from, to], ticks };
   };
   const waterfallData = prepareWaterfallData();
   const waterfallScale = waterfallAxis(waterfallData);

   const sortData = (data: any[], key: string) => {
      if (!sortConfig) return data;

      const sorted = [...data].sort((a, b) => {
         if (a[key] < b[key]) return sortConfig.direction === 'asc' ? -1 : 1;
         if (a[key] > b[key]) return sortConfig.direction === 'asc' ? 1 : -1;
         return 0;
      });
      return sorted;
   };

   const requestSort = (key: string) => {
      let direction: 'asc' | 'desc' = 'desc';
      if (sortConfig && sortConfig.key === key && sortConfig.direction === 'desc') {
         direction = 'asc';
      }
      setSortConfig({ key, direction });
   };

   const formatCurrency = (val: number | null | undefined) => summaryMoney.str(val, { decimals: 2 });

   // `native`: the figure is the asset's own-currency P&L (it keeps its currency: CNY with a symbol, any
   // other with its code beside it). Otherwise it is served in the view currency and takes that symbol.
   const formatPnlAmount = (val: number, currency: string | undefined, native: boolean) => {
      const sign = val > 0 ? '+' : val < 0 ? '-' : '';
      const abs = Math.abs(val).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      if (native && currency && currency !== 'CNY') return `${sign}${abs}`;
      return `${sign}${native ? symbolFor('CNY') : gainsMoney.symbol}${abs}`;
   };
   /** `<field>_reason` the backend sends beside a null money field (use-money.md U5.1). */
   const reasonOf = (row: object, field: string) => (row as Record<string, string | null | undefined>)[`${field}_reason`];

   const formatPercent = (val: number | null | undefined) => {
      if (val === null || val === undefined || !Number.isFinite(val)) return '—';
      const sign = val > 0 ? '+' : '';
      return `${sign}${val.toFixed(2)}%`;
   };

   // Shared compact money: K/M in English, 万/亿 in Chinese (was a local "W" suffix in every language).
   const formatCompactMoney = (num: number | null) => summaryMoney.str(num, { compact: true, signStyle: 'prefix' });
   // Axis ticks: round values (450K / 45万), not 450.00K.
   const axisNumber = new Intl.NumberFormat(intlLocale(lang), { notation: 'compact', maximumFractionDigits: 1 });
   const formatAxisMoney = (v: number) => `${v < 0 ? '−' : ''}${summaryMoney.symbol}${axisNumber.format(Math.abs(v))}`;

   const getColor = (val: number | null | undefined) => val == null ? 'text-slate-400' : val >= 0 ? 'text-green-500' : 'text-red-500';

   const getMetricTextColor = (val: number | null | undefined) => {
      if (val === null || val === undefined || !Number.isFinite(val) || val === 0) return 'text-slate-400';
      return getColor(val);
   };
   type RiskMetricKey = 'sharpe' | 'sortino' | 'drawdown' | 'calmar' | 'volatility' | 'return';
   type RiskTone = 'green' | 'amber' | 'red' | 'slate';

   const getRiskColor = (metric: RiskMetricKey, value: number | null | undefined): RiskTone => {
      if (value === null || value === undefined || !Number.isFinite(value)) return 'slate';
      const abs = Math.abs(value);

      switch (metric) {
         case 'sharpe':
            return value >= 1.0 ? 'green' : value >= 0.5 ? 'amber' : 'red';
         case 'sortino':
            return value >= 2.0 ? 'green' : value >= 1.0 ? 'amber' : 'red';
         case 'drawdown':
            return abs <= 15 ? 'green' : abs <= 30 ? 'amber' : 'red';
         case 'calmar':
            return value >= 1.5 ? 'green' : value >= 0.5 ? 'amber' : 'red';
         case 'volatility':
            return abs <= 15 ? 'green' : abs <= 30 ? 'amber' : 'red';
         case 'return':
            return value > 0 ? 'green' : 'red';
         default:
            return 'slate';
      }
   };

   const getRiskBarWidth = (metric: RiskMetricKey, value: number | null | undefined): number => {
      if (value === null || value === undefined || !Number.isFinite(value)) return 0;
      const abs = Math.abs(value);

      switch (metric) {
         case 'sharpe':
            return Math.max(0, Math.min(100, (value / 2.0) * 100));
         case 'sortino':
            return Math.max(0, Math.min(100, (value / 4.0) * 100));
         case 'drawdown':
            return Math.max(0, Math.min(100, (abs / 50.0) * 100));
         case 'calmar':
            return Math.max(0, Math.min(100, (value / 3.0) * 100));
         case 'volatility':
            return Math.max(0, Math.min(100, (abs / 50.0) * 100));
         default:
            return 0;
      }
   };

   const riskBorderClass: Record<RiskTone, string> = {
      green: 'border-green-200 dark:border-green-900/40',
      amber: 'border-amber-200 dark:border-amber-900/40',
      red: 'border-rose-200 dark:border-rose-900/40',
      slate: 'border-slate-200 dark:border-border-dark',
   };

   const riskBarClass: Record<RiskTone, string> = {
      green: 'bg-green-500',
      amber: 'bg-amber-500',
      red: 'bg-rose-500',
      slate: 'bg-slate-400',
   };

   const riskTextClass: Record<RiskTone, string> = {
      green: 'text-green-600 dark:text-green-400',
      amber: 'text-amber-600 dark:text-amber-400',
      red: 'text-rose-600 dark:text-rose-400',
      slate: 'text-slate-600 dark:text-slate-300',
   };

   // Hoisted out of the JSX child-expression container the array literal used
   // to live in — `key`/`barTestId` are stable machine identifiers (not
   // prose), so the i18n literal ratchet flagged them once this file was in
   // scope. Only `title`/`description` are translated.
   const riskMetricRows = riskMetrics ? [
      {
         key: 'sharpe' as RiskMetricKey,
         title: t('risk.metrics.sharpe.title'),
         value: riskMetrics.sharpe_ratio,
         formatter: (v: number) => v.toFixed(2),
         description: t('risk.metrics.sharpe.description'),
         barTestId: 'risk-bar-sharpe',
      },
      {
         key: 'sortino' as RiskMetricKey,
         title: t('risk.metrics.sortino.title'),
         value: riskMetrics.sortino_ratio,
         formatter: (v: number) => v.toFixed(2),
         description: t('risk.metrics.sortino.description'),
         barTestId: 'risk-bar-sortino',
      },
      {
         key: 'drawdown' as RiskMetricKey,
         title: t('risk.metrics.drawdown.title'),
         value: riskMetrics.max_drawdown,
         formatter: formatPercent,
         description: t('risk.metrics.drawdown.description'),
         barTestId: 'risk-bar-drawdown',
      },
      {
         key: 'calmar' as RiskMetricKey,
         title: t('risk.metrics.calmar.title'),
         value: riskMetrics.calmar_ratio,
         formatter: (v: number) => v.toFixed(2),
         description: t('risk.metrics.calmar.description'),
         barTestId: 'risk-bar-calmar',
      },
      {
         key: 'volatility' as RiskMetricKey,
         title: t('risk.metrics.volatility.title'),
         value: riskMetrics.volatility_annual,
         formatter: formatPercent,
         description: t('risk.metrics.volatility.description'),
         barTestId: 'risk-bar-volatility',
      },
      {
         key: 'return' as RiskMetricKey,
         title: t('risk.metrics.return.title'),
         value: riskMetrics.total_return,
         formatter: formatPercent,
         description: t('risk.metrics.return.description'),
      },
   ] : [];

   // The effect hint names the two currencies: the one the assets are measured in and the one shown.
   const fxHint = t('overview.fxEffectHint', {
      foreign: t(`money.currencyName.${summaryMoney.currency === 'USD' ? 'CNY' : 'USD'}`, { ns: 'common' }),
      currency: summaryMoney.currencyName,
   });

   const renderMetric = (val: number | null | undefined, formatter: (v: number) => React.ReactNode, nullMsg = t('insufficientData')) => {
      if (val === null || val === undefined || !Number.isFinite(val)) return <span className="text-slate-400 dark:text-slate-500 font-normal text-sm">{nullMsg}</span>;
      return formatter(val);
   };

   if (!summary && activeTab === 'overview' && !loading) return <div className="p-8 text-slate-500">{t('errorLoadingData')}</div>;

   return (
      <div data-testid="performance-page" className="p-8 space-y-8 pb-24 max-w-[1400px] mx-auto w-full bg-gray-50 dark:bg-background-dark min-h-screen">
         <div className="flex flex-col md:flex-row justify-between items-start md:items-end gap-4">
            <div>
               <h1 className="text-3xl font-black tracking-tight">{t('title')}</h1>
               <div className="flex items-center gap-2 mt-1">
                  <span className={`size-2 rounded-full ${loading ? 'bg-amber-500' : 'bg-green-500'} animate-pulse`}></span>
                  <p className="text-slate-500 text-[11px] font-mono uppercase tracking-tight">{t('liveFeed', { date: summary?.snapshot_date || t('loadingEllipsis') })}</p>
               </div>
            </div>
            <div className="flex items-center gap-3">
               <div className="relative border border-slate-200 dark:border-border-dark rounded-lg bg-white dark:bg-card-dark mr-2 hidden sm:flex items-center p-1">
                  <button onClick={() => setTimePeriod('all_time')} className={`px-3 py-1.5 text-[11px] font-bold uppercase rounded-md transition-all ${timePeriod === 'all_time' ? 'bg-primary/10 text-primary dark:bg-primary/20 hover:bg-primary/20' : 'text-slate-500 hover:bg-slate-50 dark:hover:bg-surface-dark'}`}>{t('periods.allTime')}</button>
                  <button onClick={() => setTimePeriod('last_36m')} className={`px-3 py-1.5 text-[11px] font-bold uppercase rounded-md transition-all ${timePeriod === 'last_36m' ? 'bg-primary/10 text-primary dark:bg-primary/20 hover:bg-primary/20' : 'text-slate-500 hover:bg-slate-50 dark:hover:bg-surface-dark'}`}>{t('periods.last36m')}</button>
                  <button onClick={() => setTimePeriod('last_12m')} className={`px-3 py-1.5 text-[11px] font-bold uppercase rounded-md transition-all ${timePeriod === 'last_12m' ? 'bg-primary/10 text-primary dark:bg-primary/20 hover:bg-primary/20' : 'text-slate-500 hover:bg-slate-50 dark:hover:bg-surface-dark'}`}>{t('periods.last12m')}</button>
               </div>
               <button onClick={() => ExportAPI.downloadAiContext()} className="px-4 py-2 bg-white dark:bg-surface-dark border border-slate-200 dark:border-border-dark rounded-lg text-sm font-bold hover:bg-slate-50 dark:hover:bg-card-dark transition-colors flex items-center gap-2 text-slate-700 dark:text-slate-300">
                  <span className="material-symbols-outlined text-sm">download</span>
                  {t('exportAiContext')}
               </button>
            </div>
         </div>

         <div className="border-b border-slate-200 dark:border-border-dark mb-6">
            <nav className="-mb-px flex space-x-6">
               <button onClick={() => setActiveTab('overview')} className={`whitespace-nowrap pb-3 px-1 border-b-2 font-medium text-sm transition-colors ${activeTab === 'overview' ? 'border-primary text-primary dark:text-blue-400 relative z-10' : 'border-transparent text-slate-500 hover:text-slate-700 hover:border-slate-300 dark:text-slate-400 dark:hover:text-slate-300'}`}>{t('tabs.overview')}</button>
               <button onClick={() => setActiveTab('returns')} className={`whitespace-nowrap pb-3 px-1 border-b-2 font-medium text-sm transition-colors ${activeTab === 'returns' ? 'border-primary text-primary dark:text-blue-400 relative z-10' : 'border-transparent text-slate-500 hover:text-slate-700 hover:border-slate-300 dark:text-slate-400 dark:hover:text-slate-300'}`}>{t('tabs.returns')}</button>
               <button onClick={() => setActiveTab('attribution')} className={`whitespace-nowrap pb-3 px-1 border-b-2 font-medium text-sm transition-colors ${activeTab === 'attribution' ? 'border-primary text-primary dark:text-blue-400 relative z-10' : 'border-transparent text-slate-500 hover:text-slate-700 hover:border-slate-300 dark:text-slate-400 dark:hover:text-slate-300'}`}>{t('tabs.attribution')}</button>
               <button onClick={() => setActiveTab('risk')} className={`whitespace-nowrap pb-3 px-1 border-b-2 font-medium text-sm transition-colors ${activeTab === 'risk' ? 'border-primary text-primary dark:text-blue-400 relative z-10' : 'border-transparent text-slate-500 hover:text-slate-700 hover:border-slate-300 dark:text-slate-400 dark:hover:text-slate-300'}`}>{t('tabs.risk')}</button>
            </nav>
         </div>

         {error && (
            <div className="bg-red-50 border border-red-200 rounded-lg p-4 mb-4">
               <p className="text-red-700 text-sm">{error}</p>
            </div>
         )}
         <div className="animate-in fade-in duration-300">
            {activeTab === 'overview' && summary && (
               <div className="space-y-8">
                  <ServedCnyNote served={summaryMoney.served} />
                  {/* Main Chart Card: Waterfall */}
                  <div className="bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark p-6 shadow-sm">
                     <div className="flex flex-wrap justify-between items-start gap-4 mb-8">
                        <div>
                           <p className="text-slate-500 text-xs font-bold uppercase tracking-wider mb-1">{t('overview.lifetimePlContribution')}</p>
                           <div className="flex items-baseline gap-3">
                              <h2 className={`text-4xl font-mono font-bold ${getColor(summary.total_lifetime_pl)}`}>{summaryMoney.node(summary.total_lifetime_pl, reasonOf(summary, 'total_lifetime_pl'), { decimals: 2 })}</h2>
                              <div className="flex items-center gap-1 text-slate-400 font-mono text-sm font-bold">
                                 <span>{t('overview.cumulative')}</span>
                              </div>
                           </div>
                        </div>
                     </div>
                     <div className="h-[350px] w-full">
                        <ResponsiveContainer width="100%" height="100%">
                           <BarChart data={waterfallData} margin={{ top: 28, right: 16, left: 8, bottom: 5 }}>
                              <CartesianGrid vertical={false} stroke="var(--color-border-soft, #e2e8f0)" />
                              <XAxis dataKey="name" stroke="#94a3b8" fontSize={12} tickLine={false} axisLine={false} interval={0} />
                              <YAxis
                                 stroke="#94a3b8" fontSize={11} tickLine={false} axisLine={false} width={72}
                                 tickFormatter={formatAxisMoney} domain={waterfallScale.domain} ticks={waterfallScale.ticks}
                              />
                              <Tooltip
                                 contentStyle={{ backgroundColor: '#1e293b', border: '1px solid #334155', borderRadius: '8px', color: '#fff' }}
                                 labelStyle={{ color: '#f1f5f9', fontWeight: 600 }}
                                 itemStyle={{ color: '#e2e8f0' }}
                                 cursor={{ fill: 'rgba(255,255,255,0.05)' }}
                                 formatter={(value: number | [number, number], name: string, props: any) => {
                                    // The only series on this chart is `range`, a
                                    // [from, to] pair that draws the floating
                                    // waterfall bar. Recharts hands the raw array
                                    // to the formatter, and `[a, b].toLocaleString()`
                                    // stringifies each element and joins on a comma
                                    // — so a bar spanning [x, y] rendered as
                                    // "<symbol><x>,<y>", one amount visually running into
                                    // the next. The span is not the number a reader
                                    // wants anyway; the bar's own P&L is, and it is
                                    // on the datum as `value`.
                                    if (Array.isArray(value)) {
                                       const datum = props?.payload;
                                       const pl = typeof datum?.value === 'number' ? datum.value : value[1] - value[0];
                                       return [formatCurrency(pl), datum?.isTotal ? t('overview.totalLifetimePl') : t('waterfall.lifetimePl')];
                                    }
                                    return [formatCurrency(value as number), name];
                                 }}
                              />
                              <ReferenceLine y={0} stroke="#475569" strokeDasharray="3 3" />
                              <Bar dataKey="range" radius={[4, 4, 4, 4]} minPointSize={3}>
                                 {/* Each bar's own P&L outside it: above a gain, below a loss, so small classes are
                                     readable without hovering and a loss's label never sits on its class name. */}
                                 <LabelList
                                    dataKey="value"
                                    content={(props: any) => {
                                       const { x, y, width, height, value } = props;
                                       if (typeof value !== 'number' || [x, y, width, height].some(n => typeof n !== 'number')) return null;
                                       const top = Math.min(y, y + height), bottom = Math.max(y, y + height);
                                       const below = value < 0;
                                       return (
                                          <text x={x + width / 2} y={below ? bottom + 16 : top - 8} textAnchor="middle"
                                             fontSize={12} fontWeight={600} fill="#64748b" strokeWidth={4} paintOrder="stroke"
                                             className="stroke-white dark:stroke-card-dark" data-testid="waterfall-label">
                                             {summaryMoney.str(value, { compact: true, signed: true, signStyle: 'prefix' })}
                                          </text>
                                       );
                                    }}
                                 />
                                 {waterfallData.map((entry, index) => (
                                    <Cell key={`cell-${index}`} fill={entry.isTotal ? '#3b82f6' : entry.isZero ? '#94a3b8' : entry.isPositive ? '#22c55e' : '#ef4444'} />
                                 ))}
                              </Bar>
                           </BarChart>
                        </ResponsiveContainer>
                     </div>
                  </div>

                  {/* KPI Cards (Replaced per Spec) */}
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
                     {/* KPI 1: Portfolio Value */}
                     <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark p-5 rounded-xl">
                        <div className="flex items-center gap-1.5 mb-3 min-h-[24px]">
                           <p className="text-xs font-bold text-slate-500 uppercase tracking-widest">{t('overview.portfolioValue')}</p>
                           <InfoTip label={t('overview.assetsTracked', { count: summary.asset_count, date: summary.snapshot_date })}>{t('overview.assetsTracked', { count: summary.asset_count, date: summary.snapshot_date })}</InfoTip>
                        </div>
                        <div className="flex items-center gap-2">
                           <h3 className="text-2xl lg:text-3xl font-mono font-bold text-slate-900 dark:text-white" title={formatCurrency(summary.net_worth)}>
                              <span className="money-value">{formatCompactMoney(summary.net_worth)}</span>
                           </h3>
                        </div>
                        <div className="mt-4 h-1 bg-slate-100 dark:bg-background-dark rounded-full overflow-hidden">
                           <div className="h-full rounded-full bg-primary w-full"></div>
                        </div>
                     </div>

                     {/* KPI 2: Unrealized P&L */}
                     <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark p-5 rounded-xl">
                        <div className="flex items-center gap-1.5 mb-3 min-h-[24px]">
                           <p className="text-xs font-bold text-slate-500 uppercase tracking-widest">{t('overview.unrealizedPl')}</p>
                           <InfoTip label={t('overview.fxEffectNote')}><span data-testid="fx-effect-note">{t('overview.fxEffectNote')}</span> {fxHint}</InfoTip>
                        </div>
                        <div className="flex items-center gap-2">
                           <h3 className={`text-2xl lg:text-3xl font-mono font-bold ${getColor(summary.total_unrealized_pl)}`} title={formatCurrency(summary.total_unrealized_pl)}>
                              <span className="money-value">{formatCompactMoney(summary.total_unrealized_pl)}</span>
                           </h3>
                           <span className={`text-[11px] font-bold font-mono ${getColor(summary.unrealized_pl_pct)} mt-1`}>{formatPercent(summary.unrealized_pl_pct)}</span>
                        </div>
                        {summaryMoney.inTerms && <p data-testid="overview-in-terms" className="mt-1 text-[10px] text-slate-400">{summaryMoney.inTerms}</p>}
                        <div className="mt-4 h-1 bg-slate-100 dark:bg-background-dark rounded-full overflow-hidden">
                           <div className="h-full rounded-full bg-blue-500 w-3/4"></div>
                        </div>
                     </div>

                     {/* KPI 3: Realized P&L */}
                     <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark p-5 rounded-xl">
                        <div className="flex items-center gap-1.5 mb-3 min-h-[24px]">
                           <p className="text-xs font-bold text-slate-500 uppercase tracking-widest">{t('overview.realizedPlFifo')}</p>
                        </div>
                        <div className="flex items-center gap-2">
                           <h3 className={`text-2xl lg:text-3xl font-mono font-bold ${getColor(summary.total_realized_pl)}`} title={formatCurrency(summary.total_realized_pl)}>
                              <span className="money-value">{formatCompactMoney(summary.total_realized_pl)}</span>
                           </h3>
                        </div>
                        <div className="mt-4 h-1 bg-slate-100 dark:bg-background-dark rounded-full overflow-hidden">
                           <div className="h-full rounded-full bg-indigo-500 w-1/2"></div>
                        </div>
                     </div>

                     {/* KPI 4: Lifetime P&L */}
                     <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark p-5 rounded-xl">
                        <div className="flex items-center gap-1.5 mb-3 min-h-[24px]">
                           <p className="text-xs font-bold text-slate-500 uppercase tracking-widest">{t('overview.lifetimePl')}</p>
                           <InfoTip label={t('overview.fxEffectNote')}><span data-testid="fx-effect-note">{t('overview.fxEffectNote')}</span> {fxHint}</InfoTip>
                        </div>
                        <div className="flex items-center gap-2">
                           <h3 className={`text-2xl lg:text-3xl font-mono font-bold ${getColor(summary.total_lifetime_pl)}`} title={formatCurrency(summary.total_lifetime_pl)}>
                              <span className="money-value">{formatCompactMoney(summary.total_lifetime_pl)}</span>
                           </h3>
                        </div>
                        <div className="mt-4 h-1 bg-slate-100 dark:bg-background-dark rounded-full overflow-hidden">
                           <div className="h-full rounded-full bg-purple-500 w-full"></div>
                        </div>
                     </div>
                  </div>

                  <div className="mb-4" />
                  <CurrencySection />
                  {timePeriod === 'all_time' && <LifetimeBridge includeNonRebalanceable={includeNonRebalanceable} />}

                  {/* Performance By Class */}
                  {byClass && (
                     <section className="bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark overflow-hidden mb-8 shadow-sm">
                        <div className="p-4 border-b border-slate-200 dark:border-border-dark flex justify-between items-center bg-slate-50/50 dark:bg-surface-dark/30">
                           <h2 className="text-sm font-bold flex items-center gap-2 uppercase tracking-wider">
                              <span className="material-symbols-outlined text-primary text-lg">pie_chart</span> {t('overview.performanceByClass')}
                              {classMoney.inTerms && <span className="normal-case tracking-normal font-normal text-[10px] text-slate-400" data-testid="class-in-terms">· {classMoney.inTerms}</span>}
                           </h2>

                        </div>
                        <table className="w-full text-left border-collapse">
                           <thead>
                              <tr className="text-[11px] uppercase tracking-wider text-slate-500 border-b border-slate-200 dark:border-border-dark select-none">
                                 <th className="px-6 py-3 font-semibold cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" onClick={() => requestSort('class_name')}>{t('overview.columns.class')} {sortConfig?.key === 'class_name' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                                 <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" onClick={() => requestSort('market_value')}>{t('overview.columns.value')} {sortConfig?.key === 'market_value' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                                 <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" onClick={() => requestSort('cost_basis')}>{t('overview.columns.costBasis')} {sortConfig?.key === 'cost_basis' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                                 <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" onClick={() => requestSort('unrealized_pl')}>{t('overview.unrealizedPl')} {sortConfig?.key === 'unrealized_pl' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                                 <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" onClick={() => requestSort('realized_pl')}>{t('overview.realizedPl')} {sortConfig?.key === 'realized_pl' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                                 <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" title={t('overview.unrealizedPctHint')} onClick={() => requestSort('unrealized_pct')}>{t('overview.columns.unrealizedPct')} {sortConfig?.key === 'unrealized_pct' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                                 <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" title={t('overview.lifetimePctHint')} onClick={() => requestSort('lifetime_return_pct')}>{t('overview.columns.lifetimePct')} {sortConfig?.key === 'lifetime_return_pct' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                                 <th className="px-6 py-3 font-semibold text-right cursor-pointer hover:bg-slate-50 dark:hover:bg-white/[0.02]" onClick={() => requestSort('weight_pct')}>{t('overview.columns.weightPct')} {sortConfig?.key === 'weight_pct' && (sortConfig.direction === 'asc' ? '↑' : '↓')}</th>
                              </tr>
                           </thead>
                           <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
                              {sortData(byClass.top_classes, sortConfig?.key || DEFAULT_CLASS_SORT_KEY).map((cls: any, i: number) => {
                                 // Value and cost on one row cover the same positions; no-cost
                                 // value gets its own row below (audit 2026-11-08 issue 2).
                                 const uncosted = cls.uncosted_market_value ?? 0;
                                 const costedValue = cls.costed_market_value ?? cls.market_value;
                                 const totalMv = byClass.total_market_value || 0;
                                 return (
                                 <React.Fragment key={i}>
                                 <tr className="hover:bg-slate-50/80 dark:hover:bg-white/[0.02] transition-colors">
                                    <td className="px-6 py-3 text-xs font-bold text-slate-900 dark:text-white">{localizedClassName(cls.class_name, cls.class_name_cn, lang)}</td>
                                    <td className="px-6 py-3 text-right font-mono text-[11px]" title={uncosted >= 1 ? t('overview.classTotalValue', { value: classMoney.str(cls.market_value) }) : undefined}>{classMoney.node(costedValue, reasonOf(cls, 'market_value'), { decimals: 2 })}</td>
                                    <td className="px-6 py-3 text-right font-mono text-[11px] text-slate-400">{classMoney.node(cls.cost_basis, reasonOf(cls, 'cost_basis'), { decimals: 2 })}</td>
                                    <td className={`px-6 py-3 text-right font-mono text-[11px] font-bold ${getColor(cls.unrealized_pl)}`}>{classMoney.node(cls.unrealized_pl, reasonOf(cls, 'unrealized_pl'), { decimals: 2 })}</td>
                                    <td className={`px-6 py-3 text-right font-mono text-[11px] ${getColor(cls.realized_pl)}`}>{classMoney.node(cls.realized_pl, reasonOf(cls, 'realized_pl'), { decimals: 2 })}</td>
                                    <td className={`px-6 py-3 text-right font-mono text-[11px] ${getColor(cls.unrealized_pct ?? 0)}`}>{formatPercent(cls.unrealized_pct)}</td>
                                    <td className={`px-6 py-3 text-right font-mono text-[11px] font-bold ${getColor(cls.lifetime_return_pct ?? 0)}`}>{formatPercent(cls.lifetime_return_pct)}</td>
                                    <td className="px-6 py-3 text-right font-mono text-[11px]">{(uncosted >= 1 && totalMv ? costedValue / totalMv * 100 : cls.weight_pct).toFixed(1)}%</td>
                                 </tr>
                                 {uncosted >= 1 && (
                                    <tr data-testid="no-cost-basis-row" className="bg-amber-50/40 dark:bg-amber-900/10 text-slate-500">
                                       <td className="px-6 py-2 pl-10 text-[11px] italic" title={(cls.uncosted_assets || []).map((u: any) => `${u.name || u.asset_id}: ${classMoney.str(u.market_value)}`).join('\n')}>
                                          {t('overview.noCostBasisRow', { count: cls.uncosted_count ?? 0 })}
                                       </td>
                                       <td className="px-6 py-2 text-right font-mono text-[11px]">{classMoney.node(uncosted, null, { decimals: 2 })}</td>
                                       <td className="px-6 py-2 text-right font-mono text-[11px]">—</td>
                                       <td className="px-6 py-2 text-right font-mono text-[11px]">—</td>
                                       <td className="px-6 py-2 text-right font-mono text-[11px]">—</td>
                                       <td className="px-6 py-2 text-right font-mono text-[11px]">—</td>
                                       <td className="px-6 py-2 text-right font-mono text-[11px]">—</td>
                                       <td className="px-6 py-2 text-right font-mono text-[11px]">{(totalMv ? uncosted / totalMv * 100 : 0).toFixed(1)}%</td>
                                    </tr>
                                 )}
                                 </React.Fragment>
                                 );
                              })}
                           </tbody>
                        </table>
                     </section>
                  )}

                  {/* Top/Bottom Performers */}
                  {gains && (
                     <section className="bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark overflow-hidden mb-8 shadow-sm">
                        <div className="p-4 border-b border-slate-200 dark:border-border-dark flex justify-between items-center bg-slate-50/50 dark:bg-surface-dark/30">
                           <h2 className="text-sm font-bold flex items-center gap-2 uppercase tracking-wider">
                              <span className="material-symbols-outlined text-primary text-lg">leaderboard</span> {t('overview.topBottomPerformers')}
                              {gainsMoney.inTerms && <span className="normal-case tracking-normal font-normal text-[10px] text-slate-400" data-testid="gains-in-terms">· {gainsMoney.inTerms}</span>}
                           </h2>
                           <ChipBtn
                              type="button" aria-pressed={showFxColumns} data-testid="toggle-fx-columns"
                              icon={showFxColumns ? 'check_box' : 'check_box_outline_blank'}
                              onClick={() => setShowFxColumns((v) => !v)}
                              style={showFxColumns ? { color: 'var(--color-primary)', borderColor: 'var(--color-primary)' } : undefined}
                           >
                              {t('fxEffect.showColumns')}
                           </ChipBtn>
                        </div>
                        <div className="overflow-x-auto">
                           <table className="w-full text-left border-collapse">
                              <thead>
                                 <tr className="text-[11px] uppercase tracking-wider text-slate-500 border-b border-slate-200 dark:border-border-dark">
                                    <th className="px-6 py-3 font-semibold w-24">{t('overview.columns.rank')}</th>
                                    <th className="px-6 py-3 font-semibold">{t('overview.columns.asset')}</th>
                                    <th className="px-6 py-3 font-semibold">{t('overview.columns.class')}</th>
                                    <th className="px-6 py-3 font-semibold text-right">{t('overview.columns.cost')}</th>
                                    <th className="px-6 py-3 font-semibold text-right">{t('overview.columns.marketValue')}</th>
                                    <th className="px-6 py-3 font-semibold text-right">{t('overview.unrealizedPl')}</th>
                                    <th className="px-6 py-3 font-semibold text-right">{t('overview.realizedPl')}</th>
                                    <th className="px-6 py-3 font-semibold text-right" title={t('overview.unrealizedPctHint')}>{t('overview.columns.unrealizedPct')}</th>
                                    <th className="px-6 py-3 font-semibold text-right" title={t('overview.lifetimePctHint')}>{t('overview.columns.lifetimePct')}</th>
                                    {showFxColumns && <th className="px-6 py-3 font-semibold text-right">{t('fxEffect.assetColumns.currencyEffect')}</th>}
                                    {showFxColumns && <th className="px-6 py-3 font-semibold text-right">{t('fxEffect.assetColumns.totalIncl')}</th>}
                                 </tr>
                              </thead>
                              <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
                                 {(() => {
                                    const finalAssets = getTopBottomAssets<GainsAsset>(gains.assets);

                                    return finalAssets.map((asset, i) => {
                                       const isTop = (asset.unrealized_pl + asset.realized_pl) >= 0;
                                       // Top logic: 0..4 = Top 1..Top 5
                                       // Bottom logic: total..total-4 = Bottom 1..Bottom 5
                                       let rankText = "";
                                       let rankClasses = "";

                                       if (i < 5) {
                                          rankText = t('overview.rankTop', { n: i + 1 });
                                          rankClasses = RANK_CLASSES_TOP;
                                       } else {
                                          const reverseIndex = finalAssets.length - i;
                                          rankText = t('overview.rankBottom', { n: reverseIndex });
                                          rankClasses = RANK_CLASSES_BOTTOM;
                                       }

                                       return (
                                          <tr key={i} className="hover:bg-slate-50/80 dark:hover:bg-white/[0.02] transition-colors">
                                             <td className="px-6 py-3">
                                                <span className={`inline-flex items-center justify-center px-1.5 py-0.5 rounded text-[10px] uppercase min-w-[40px] ${rankClasses}`}>
                                                   {rankText}
                                                </span>
                                             </td>
                                             <td className="px-6 py-3 text-xs font-medium text-slate-900 dark:text-white max-w-[200px] truncate" title={asset.name}>
                                                {asset.name}
                                                <div className="text-[10px] text-slate-400 font-mono">{asset.asset_id}</div>
                                             </td>
                                             <td className="px-6 py-3 text-xs text-slate-500">{localizedClassName(asset.top_class, asset.top_class_cn, lang)}</td>
                                             <td className="px-6 py-3 text-right font-mono text-[11px] text-slate-400">{gainsMoney.node(asset.cost_basis, reasonOf(asset, 'cost_basis'), { decimals: 2 })}</td>
                                             <td className="px-6 py-3 text-right font-mono text-[11px]">{gainsMoney.node(asset.market_value, reasonOf(asset, 'market_value'), { decimals: 2 })}</td>
                                             <td className={`px-6 py-3 text-right font-mono text-[11px] font-bold ${getColor(asset.unrealized_pl_native ?? asset.unrealized_pl)}`}>
                                                {/* P&L DISPLAY: Values are in native asset currency (USD for Schwab/RSU).
                                                    Backend converts to CNY for totals using today's FX rate (constant-FX method).
                                                    See src/api/routes/performance.py header comment for full explanation. */}
                                                {(asset.unrealized_pl_native ?? asset.unrealized_pl) == null
                                                   ? gainsMoney.node(null, reasonOf(asset, 'unrealized_pl'))
                                                   : <span className="money-value">{formatPnlAmount((asset.unrealized_pl_native ?? asset.unrealized_pl) as number, asset.pnl_currency, asset.unrealized_pl_native != null)}</span>}
                                                {asset.unrealized_pl_native != null && asset.pnl_currency && asset.pnl_currency !== 'CNY' && <span className="text-xs opacity-60 ml-1">{asset.pnl_currency}</span>}
                                             </td>
                                             <td className={`px-6 py-3 text-right font-mono text-[11px] ${getColor(asset.realized_pl_native ?? asset.realized_pl)}`}>
                                                {(asset.realized_pl_native ?? asset.realized_pl) == null
                                                   ? gainsMoney.node(null, reasonOf(asset, 'realized_pl'))
                                                   : <span className="money-value">{formatPnlAmount((asset.realized_pl_native ?? asset.realized_pl) as number, asset.pnl_currency, asset.realized_pl_native != null)}</span>}
                                                {asset.realized_pl_native != null && asset.pnl_currency && asset.pnl_currency !== 'CNY' && <span className="text-xs opacity-60 ml-1">{asset.pnl_currency}</span>}
                                             </td>
                                             <td className={`px-6 py-3 text-right font-mono text-[11px] ${getColor(asset.unrealized_pct ?? 0)}`}>{formatPercent(asset.unrealized_pct)}</td>
                                             <td className={`px-6 py-3 text-right font-mono text-[11px] font-bold ${getColor(asset.lifetime_return_pct ?? 0)}`}
                                                 title={asset.xirr_pct != null ? t(asset.xirr_under_one_year ? 'overview.xirrTooltipShort' : 'overview.xirrTooltip', { xirr: formatPercent(asset.xirr_pct), invested: gainsMoney.str(asset.invested) }) : undefined}>
                                                {formatPercent(asset.lifetime_return_pct)}
                                                {asset.xirr_under_one_year && asset.xirr_pct != null &&
                                                   <span className="ml-1 rounded bg-amber-50 dark:bg-amber-900/30 px-1 text-[10px] font-normal text-amber-700 dark:text-amber-300" data-testid="xirr-under-one-year">
                                                      {t('overview.xirrUnderOneYear')}
                                                   </span>}
                                             </td>
                                             {showFxColumns && <td className="px-6 py-3 text-right font-mono text-[11px] font-bold"><FxAmount value={asset.fx_effect} reason={asset.fx_effect_reason ?? 'unknown'} symbol={gainsMoney.symbol} /></td>}
                                             {showFxColumns && <td className="px-6 py-3 text-right font-mono text-[11px]"><FxAmount value={asset.total_including_fx} reason={asset.fx_effect_reason ?? 'unknown'} plain symbol={gainsMoney.symbol} /></td>}
                                          </tr>
                                       );
                                    });
                                 })()}
                              </tbody>
                           </table>
                        </div>
                     </section>
                  )}
               </div>
            )}

            {/* TAB: RETURNS */}
            {activeTab === 'returns' && returns && <ReturnsTab returns={returns} />}

            {/* TAB: ATTRIBUTION */}
            {activeTab === 'attribution' && (
               !attribution ? (
                  <div className="p-8 text-center text-slate-500 bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark">
                     {t('attribution.noData')}
                  </div>
               ) : (
                  <div className="space-y-6">
                     <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                        <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark p-5 rounded-xl text-center">
                           <p className="text-xs font-bold text-slate-500 uppercase tracking-widest mb-2">{t('attribution.portfolioReturn')}</p>
                           <h3 className="text-2xl font-mono font-bold">{formatPercent(attribution.portfolio_return)}</h3>
                        </div>
                        <div className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark p-5 rounded-xl text-center">
                           <p className="text-xs font-bold text-slate-500 uppercase tracking-widest mb-2">{t('attribution.benchmarkReturn')}</p>
                           <h3 className="text-2xl font-mono font-bold">{formatPercent(attribution.benchmark_return)}</h3>
                        </div>
                        <div className="bg-white dark:bg-card-dark border border-primary/30 p-5 rounded-xl text-center">
                           <p className="text-xs font-bold text-primary uppercase tracking-widest mb-2">{t('attribution.excessReturn')}</p>
                           <h3 className={`text-2xl font-mono font-bold ${getColor(attribution.excess_return)}`}>{formatPercent(attribution.excess_return)}</h3>
                        </div>
                     </div>

                     <div className="bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark p-6 shadow-sm">
                        <h3 className="text-sm font-bold flex items-center gap-2 uppercase tracking-wider mb-6">
                           {t('attribution.byClass')} <span className="text-slate-400 normal-case">{t('attribution.allTime')}</span>
                        </h3>
                        <div className="h-[350px]">
                           <ResponsiveContainer width="100%" height="100%">
                              <BarChart data={attribution.classes} margin={{ top: 20, right: 30, left: 20, bottom: 5 }}>
                                 <XAxis dataKey="class" stroke="#94a3b8" fontSize={12} tickLine={false} axisLine={false} />
                                 <YAxis tickLine={false} axisLine={false} tick={{ fontSize: 12, fill: '#94a3b8' }} tickFormatter={(val) => `${val}%`} />
                                 <Tooltip
                                    contentStyle={{ backgroundColor: '#1e293b', border: '1px solid #334155', borderRadius: '8px', color: '#fff' }}
                                 labelStyle={{ color: '#f1f5f9', fontWeight: 600 }}
                                 itemStyle={{ color: '#e2e8f0' }}
                                    formatter={(value: number, name: string) => [`${value.toFixed(2)}%`, name]}
                                 />
                                 <ReferenceLine y={0} stroke="#475569" strokeDasharray="3 3" />
                                 <Bar dataKey="allocation_effect" stackId="a" fill="#3b82f6" name={t('attribution.allocation')} />
                                 <Bar dataKey="selection_effect" stackId="a" fill="#10b981" name={t('attribution.selection')} />
                                 <Bar dataKey="interaction_effect" stackId="a" fill="#f59e0b" name={t('attribution.interaction')} />
                              </BarChart>
                           </ResponsiveContainer>
                        </div>
                     </div>

                     <div className="bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark overflow-hidden shadow-sm">
                        <table className="w-full text-left border-collapse">
                           <thead>
                              <tr className="text-[11px] uppercase tracking-wider text-slate-500 border-b border-slate-200 dark:border-border-dark">
                                 <th className="px-6 py-3 font-semibold">{t('overview.columns.class')}</th>
                                 <th className="px-6 py-3 font-semibold text-right">{t('attribution.columns.portW')}</th>
                                 <th className="px-6 py-3 font-semibold text-right">{t('attribution.columns.benchW')}</th>
                                 <th className="px-6 py-3 font-semibold text-right">{t('attribution.columns.portR')}</th>
                                 <th className="px-6 py-3 font-semibold text-right">{t('attribution.columns.benchR')}</th>
                                 <th className="px-6 py-3 font-semibold text-right">{t('attribution.columns.total')}</th>
                              </tr>
                           </thead>
                           <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
                              {attribution.classes.map((c, i) => (
                                 <tr key={i} className="hover:bg-slate-50/80 dark:hover:bg-white/[0.02] transition-colors">
                                    <td className="px-6 py-3 text-xs font-bold text-slate-900 dark:text-white">{c.class}</td>
                                    <td className="px-6 py-3 text-right font-mono text-[11px]">{(c.portfolio_weight * 100).toFixed(1)}%</td>
                                    <td className="px-6 py-3 text-right font-mono text-[11px] text-slate-500">{(c.benchmark_weight * 100).toFixed(1)}%</td>
                                    <td className="px-6 py-3 text-right font-mono text-[11px]">{c.portfolio_return.toFixed(2)}%</td>
                                    <td className="px-6 py-3 text-right font-mono text-[11px] text-slate-500">{c.benchmark_return.toFixed(2)}%</td>
                                    <td className={`px-6 py-3 text-right font-mono text-[11px] font-bold ${getColor(c.total_effect)}`}>{formatPercent(c.total_effect)}</td>
                                 </tr>
                              ))}
                           </tbody>
                        </table>
                     </div>

                     <div className="bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark p-5 shadow-sm">
                        <h4 className="text-sm font-bold tracking-wide mb-3">{t('attribution.howToRead.title')}</h4>
                        <p className="text-xs text-slate-600 dark:text-slate-300 mb-3">
                           <Trans
                              t={t}
                              i18nKey="attribution.howToRead.intro"
                              components={{ strong: <span className="font-semibold" /> }}
                           />
                        </p>
                        <p className="text-xs font-mono text-slate-500 dark:text-slate-400 mb-3">
                           {t('attribution.howToRead.formula')}
                        </p>
                        <div className="text-xs text-slate-600 dark:text-slate-300 space-y-1">
                           <p>{t('attribution.howToRead.note1')}</p>
                           <p>{t('attribution.howToRead.note2')}</p>
                           <p>{t('attribution.howToRead.note3')}</p>
                        </div>
                     </div>
                  </div>
               )
            )}

            {/* TAB: RISK METRICS */}
            {activeTab === 'risk' && (
               !riskMetrics ? (
                  <div className="p-8 text-center text-slate-500 bg-white dark:bg-card-dark rounded-xl border border-slate-200 dark:border-border-dark">
                     {t('risk.noData')}
                  </div>
               ) : (
               <div className="space-y-6">
                  <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-6">
                     {[
                        {
                           key: 'sharpe' as RiskMetricKey,
                           title: t('risk.metrics.sharpe.title'),
                           value: riskMetrics.sharpe_ratio,
                           formatter: (v: number) => v.toFixed(2),
                           description: t('risk.metrics.sharpe.description'),
                           barTestId: 'risk-bar-sharpe',
                        },
                        {
                           key: 'sortino' as RiskMetricKey,
                           title: t('risk.metrics.sortino.title'),
                           value: riskMetrics.sortino_ratio,
                           formatter: (v: number) => v.toFixed(2),
                           description: t('risk.metrics.sortino.description'),
                           barTestId: 'risk-bar-sortino',
                        },
                        {
                           key: 'drawdown' as RiskMetricKey,
                           title: t('risk.metrics.drawdown.title'),
                           value: riskMetrics.max_drawdown,
                           // Stored as a positive decline size; show it as a loss.
                           formatter: (v: number) => `-${Math.abs(v).toFixed(2)}%`,
                           description: t('risk.metrics.drawdown.description'),
                           barTestId: 'risk-bar-drawdown',
                        },
                        {
                           key: 'calmar' as RiskMetricKey,
                           title: t('risk.metrics.calmar.title'),
                           value: riskMetrics.calmar_ratio,
                           formatter: (v: number) => v.toFixed(2),
                           description: t('risk.metrics.calmar.description'),
                           barTestId: 'risk-bar-calmar',
                        },
                        {
                           key: 'volatility' as RiskMetricKey,
                           title: t('risk.metrics.volatility.title'),
                           value: riskMetrics.volatility_annual,
                           formatter: (v: number) => `${v.toFixed(2)}%`,
                           description: t('risk.metrics.volatility.description'),
                           barTestId: 'risk-bar-volatility',
                        },
                        {
                           key: 'return' as RiskMetricKey,
                           title: t('risk.metrics.return.title'),
                           value: riskMetrics.total_return,
                           formatter: formatPercent,
                           description: t('risk.metrics.return.description'),
                        },
                     ].map((metric) => {
                        const tone = getRiskColor(metric.key, metric.value);
                        const barWidth = getRiskBarWidth(metric.key, metric.value);
                        const showBar = metric.key !== 'return' && metric.value !== null;
                        const showDrawdownWarning = metric.key === 'drawdown' && (metric.value ?? 0) > 0 && riskMetrics.data_points < 24;
                        const showVolatilityWarning = metric.key === 'volatility' && (metric.value ?? 0) > 50 && riskMetrics.data_points < 24;

                        let statusText = "";
                        if (metric.value !== null && metric.key !== 'return') {
                           if (tone === 'green') statusText = t('risk.status.excellent');
                           else if (tone === 'amber') statusText = t('risk.status.monitor');
                           else if (tone === 'red') statusText = t('risk.status.warning');
                        }

                        return (
                           <div key={metric.key} className={`bg-white dark:bg-card-dark border ${riskBorderClass[tone]} p-5 rounded-xl`}>
                              <div className="flex justify-between items-start mb-3">
                                 <p className="text-xs font-bold text-slate-500 uppercase tracking-widest">{metric.title}</p>
                                 {statusText && (
                                    <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${tone === 'green' ? 'bg-green-100 text-green-700 dark:bg-green-900/30' : tone === 'amber' ? 'bg-amber-100 text-amber-700 dark:bg-amber-900/30' : 'bg-red-100 text-red-700 dark:bg-red-900/30'}`}>
                                       {statusText}
                                    </span>
                                 )}
                              </div>
                              <h3 className={`text-2xl font-mono font-bold ${riskTextClass[tone]}`}>
                                 {renderMetric(metric.value, metric.formatter)}
                              </h3>

                              {showBar && (
                                 <div className="mt-3 h-1.5 bg-slate-100 dark:bg-background-dark rounded-full overflow-hidden">
                                    <div
                                       data-testid={metric.barTestId}
                                       className={`h-full rounded-full ${riskBarClass[tone]} ${metric.key === 'drawdown' ? 'ml-auto' : ''}`}
                                       style={{ width: `${barWidth}%` }}
                                    />
                                 </div>
                              )}

                              <p className="mt-2 text-[10px] text-slate-400 dark:text-slate-500">{metric.description}{riskMoney.inTerms && <span data-testid="risk-in-terms"> · {riskMoney.inTerms}</span>}</p>
                              {showDrawdownWarning && (
                                 <p className="mt-1 text-[10px] text-amber-600 dark:text-amber-400">{t('risk.limitedDataDrawdown')}</p>
                              )}
                              {showVolatilityWarning && (
                                 <p className="mt-1 text-[10px] text-amber-600 dark:text-amber-400">{t('risk.limitedDataVolatility')}</p>
                              )}
                           </div>
                        );
                     })}
                  </div>
                  <div className="text-right text-xs text-slate-400">
                     {t('risk.basedOnDataPoints', { count: riskMetrics.data_points })}
                     {riskMetrics.data_points < 12 && t('risk.insufficientDataNote')}
                  </div>
               </div>
               )
            )}
         </div>
      </div>
   );
};
