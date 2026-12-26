import React from 'react';
import { useTranslation } from 'react-i18next';
import { ChipBtn } from '../../components/operations';
import { FxAmount } from '../../components/performance/FxAmount';
import { useLanguage } from '../../src/context/useLanguage';
import type { GainsAsset, GainsResponse } from '../../src/services/api';
import { symbolFor } from '../../src/utils/formatMoney';
import { localizedClassName } from '../../src/utils/localizedClassName';
import type { Money } from '../../src/utils/useMoney';
import { RANK_CLASSES_BOTTOM, RANK_CLASSES_TOP, formatPercent, getColor, getTopBottomAssets, reasonOf } from './performanceShared';

interface PerformersTableProps {
   gains: GainsResponse;
   gainsMoney: Money;
   showFxColumns: boolean;
   setShowFxColumns: React.Dispatch<React.SetStateAction<boolean>>;
}

/** Top/Bottom Performers */
export const PerformersTable: React.FC<PerformersTableProps> = ({ gains, gainsMoney, showFxColumns, setShowFxColumns }) => {
   const { t } = useTranslation('performance');
   const { lang } = useLanguage();

   // `native`: the figure is the asset's own-currency P&L (it keeps its currency: CNY with a symbol, any
   // other with its code beside it). Otherwise it is served in the view currency and takes that symbol.
   const formatPnlAmount = (val: number, currency: string | undefined, native: boolean) => {
      const sign = val > 0 ? '+' : val < 0 ? '-' : '';
      const abs = Math.abs(val).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      if (native && currency && currency !== 'CNY') return `${sign}${abs}`;
      return `${sign}${native ? symbolFor('CNY') : gainsMoney.symbol}${abs}`;
   };

   return (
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
   );
};
