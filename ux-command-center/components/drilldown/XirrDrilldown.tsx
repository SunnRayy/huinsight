import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { XirrDrilldown as XirrDrilldownData } from '../../src/services/api';
import { useLanguage } from '../../src/context/useLanguage';
import { useNativeMoney, type Money } from '../../src/utils/useMoney';
import { localizedClassName } from '../../src/utils/localizedClassName';
import { EMPTY_VALUE } from '../../src/utils/formatMoney';
import { Notice, Pill } from '../operations';
import { fmtPct, toneClass, translateFlowKind, translateReason } from './drilldownFormat';

interface Props {
  data: XirrDrilldownData;
  money: Money;
}

type TabKey = 'periods' | 'flows' | 'accounts';

export const XirrDrilldown: React.FC<Props> = ({ data, money }) => {
  const { t } = useTranslation('performance');
  const { lang } = useLanguage();
  const fmtNative = useNativeMoney();
  const [tab, setTab] = useState<TabKey>('periods');
  const [expandedYears, setExpandedYears] = useState<Record<number, boolean>>({});

  const toggleYear = (yr: number) => {
    setExpandedYears((prev) => ({ ...prev, [yr]: !prev[yr] }));
  };

  const scopeRec = data.scope.scope_reconciliation;
  const tabItems: Array<{ key: TabKey; label: string }> = [
    { key: 'periods', label: t('drilldown.tabs.byPeriod') },
    { key: 'flows', label: t('drilldown.tabs.externalFlows') },
    { key: 'accounts', label: t('drilldown.tabs.byAccountXirr') },
  ];

  return (
    <div data-testid="drilldown-xirr" className="space-y-4">
      {/* Scope Reconciliation Card */}
      <div data-testid="xirr-scope-reconciliation" className="p-4 rounded-lg border border-slate-200 dark:border-border-dark bg-slate-50/50 dark:bg-surface-dark/40 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200">{t('drilldown.xirr.scopeCardTitle')}</h4>
          <Pill tone="primary">{t(`drilldown.scope.${data.scope.key}`)}</Pill>
        </div>

        {scopeRec && (
          <div className="space-y-2">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
              <div className="p-2.5 rounded bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark">
                <div className="text-slate-500">{t('drilldown.xirr.investmentAccounts')}</div>
                <div className="font-mono font-bold text-sm mt-0.5">{money.node(scopeRec.investment_accounts, scopeRec.investment_accounts_reason, { decimals: 2 })}</div>
              </div>
              <div className="p-2.5 rounded bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark">
                <div className="text-slate-500">{t('drilldown.xirr.outsideAccounts')}</div>
                <div className="font-mono font-bold text-sm mt-0.5">{money.node(scopeRec.outside_total, scopeRec.outside_total_reason, { decimals: 2 })}</div>
              </div>
              <div className="p-2.5 rounded bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark">
                <div className="text-slate-500">{t('drilldown.xirr.netWorth')}</div>
                <div className="font-mono font-bold text-sm mt-0.5">{money.node(scopeRec.net_worth, scopeRec.net_worth_reason, { decimals: 2 })}</div>
              </div>
            </div>
            {((scopeRec.excluded_from_net_worth != null && Math.abs(scopeRec.excluded_from_net_worth) > 0.01) ||
              scopeRec.excluded_from_net_worth_reason) && (
              <div data-testid="xirr-excluded-in-returns" className="text-xs text-slate-500 dark:text-slate-400 flex items-center gap-2">
                <span>{t('drilldown.xirr.excludedFromNetWorth')}:</span>
                <span className="font-mono font-semibold">{money.node(scopeRec.excluded_from_net_worth, scopeRec.excluded_from_net_worth_reason, { decimals: 2 })}</span>
              </div>
            )}
            {scopeRec.outside.length > 0 && (
              <div className="flex flex-wrap gap-1.5 text-xs">
                {scopeRec.outside.map((item) => (
                  <span key={item.asset_class} className="px-2 py-0.5 rounded bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark text-slate-600 dark:text-slate-300 font-mono">
                    {localizedClassName(item.asset_class, item.asset_class_cn, lang)}{' '}
                    {money.node(item.value, item.value_reason, { compact: true })}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}

        {!data.scope.toggle_applies && (
          <p className="text-xs text-slate-500 dark:text-slate-400">{t('drilldown.xirr.toggleIgnoredNote')}</p>
        )}
        {data.fixed_asset_adjustment && (
          <div className="space-y-2">
            <Notice tone="info">
              {t('drilldown.xirr.toggleAppliedNote', {
                count: data.fixed_asset_adjustment.fixed_assets_count,
                accountsPct: fmtPct(data.fixed_asset_adjustment.accounts_only_xirr_pct),
                withFixedPct: fmtPct(data.fixed_asset_adjustment.with_fixed_xirr_pct),
              })}
            </Notice>
            <p className="text-xs text-slate-500 dark:text-slate-400">{t('drilldown.xirr.fixedScopeBridgeNote')}</p>
          </div>
        )}
      </div>

      {/* Investment Bridge strip */}
      <div className="p-3 rounded-lg border border-slate-200 dark:border-border-dark grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
        <div>
          <div className="text-slate-500">{t('drilldown.columns.opening')}</div>
          <div className="font-mono font-bold mt-0.5">{money.node(data.headline.opening_value, data.periods_unavailable_reason, { decimals: 2 })}</div>
        </div>
        <div>
          <div className="text-slate-500">{t('drilldown.columns.netFlow')}</div>
          <div className="font-mono font-bold mt-0.5">{money.node(data.headline.net_external_flow, data.periods_unavailable_reason, { decimals: 2, signed: true })}</div>
        </div>
        <div>
          <div className="text-slate-500">{t('drilldown.columns.gain')}</div>
          <div className={`font-mono font-bold mt-0.5 ${toneClass(data.headline.investment_gain)}`}>
            {money.node(data.headline.investment_gain, data.periods_unavailable_reason, { decimals: 2, signed: true })}
          </div>
        </div>
        <div>
          <div className="text-slate-500">{t('drilldown.columns.closing')}</div>
          <div className="font-mono font-bold mt-0.5">{money.node(data.headline.closing_value, data.periods_unavailable_reason, { decimals: 2 })}</div>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex items-center gap-2 border-b border-slate-200 dark:border-border-dark pb-2">
        {tabItems.map((item) => (
          <button
            key={item.key}
            type="button"
            onClick={() => setTab(item.key)}
            className={`px-3 py-1.5 rounded-md text-xs font-semibold transition-colors ${
              tab === item.key
                ? 'bg-primary text-white'
                : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-surface-dark'
            }`}
          >
            {item.label}
          </button>
        ))}
      </div>

      {tab === 'periods' && (
        <div className="border border-slate-200 dark:border-border-dark rounded-lg overflow-x-auto">
          {data.periods.length === 0 ? (
            <div className="p-3">
              {data.periods_unavailable_reason ? (
                <Notice tone={data.periods_unavailable_reason === 'computation_failed' ? 'danger' : 'warning'}>
                  {t('drilldown.periods.unavailable', { reason: translateReason(t, data.periods_unavailable_reason) })}
                </Notice>
              ) : (
                <div className="text-xs text-slate-400">{t('drilldown.xirr.noPeriods')}</div>
              )}
            </div>
          ) : (
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 dark:bg-surface-dark/50 border-b border-slate-200 dark:border-border-dark text-slate-500">
                  <th className="px-3 py-2">{t('drilldown.columns.year')}</th>
                  <th className="px-3 py-2 text-right">{t('drilldown.columns.opening')}</th>
                  <th className="px-3 py-2 text-right">{t('drilldown.columns.netFlow')}</th>
                  <th className="px-3 py-2 text-right">{t('drilldown.columns.gain')}</th>
                  <th className="px-3 py-2 text-right">{t('drilldown.columns.closing')}</th>
                  <th className="px-3 py-2 text-right">{t('drilldown.columns.twrPct')}</th>
                  <th className="px-3 py-2 text-right">{t('drilldown.columns.xirrPct')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
                {data.periods.map((yr) => {
                  const open = !!expandedYears[yr.year];
                  return (
                    <React.Fragment key={yr.year}>
                      <tr className="hover:bg-slate-50/70 dark:hover:bg-surface-dark/30">
                        <td className="px-3 py-2 font-mono font-semibold">
                          <button
                            type="button"
                            onClick={() => toggleYear(yr.year)}
                            aria-expanded={open}
                            aria-label={t('drilldown.xirr.expandMonths', { year: yr.year })}
                            className="inline-flex items-center gap-1 hover:text-primary"
                          >
                            <span>{open ? '▾' : '▸'}</span>
                            <span>{yr.year}</span>
                          </button>
                        </td>
                        <td className="px-3 py-2 text-right font-mono">{money.node(yr.opening_value, null, { decimals: 2 })}</td>
                        <td className="px-3 py-2 text-right font-mono">{money.node(yr.net_external_flow, null, { decimals: 2, signed: true })}</td>
                        <td className={`px-3 py-2 text-right font-mono font-bold ${toneClass(yr.investment_gain)}`}>
                          {money.node(yr.investment_gain, null, { decimals: 2, signed: true })}
                        </td>
                        <td className="px-3 py-2 text-right font-mono">{money.node(yr.closing_value, null, { decimals: 2 })}</td>
                        <td className={`px-3 py-2 text-right font-mono ${toneClass(yr.twr_pct)}`}>{fmtPct(yr.twr_pct)}</td>
                        <td className={`px-3 py-2 text-right font-mono ${toneClass(yr.xirr_pct)}`}>{fmtPct(yr.xirr_pct)}</td>
                      </tr>
                      {open &&
                        yr.months.map((m) => (
                          <tr key={m.month} className="bg-slate-50/40 dark:bg-surface-dark/20 text-slate-500">
                            <td className="px-3 py-1.5 pl-7 font-mono">{m.month}</td>
                            <td className="px-3 py-1.5 text-right font-mono">{money.node(m.opening_value, null, { decimals: 2 })}</td>
                            <td className="px-3 py-1.5 text-right font-mono">{money.node(m.net_external_flow, null, { decimals: 2, signed: true })}</td>
                            <td className={`px-3 py-1.5 text-right font-mono ${toneClass(m.investment_gain)}`}>
                              {money.node(m.investment_gain, null, { decimals: 2, signed: true })}
                            </td>
                            <td className="px-3 py-1.5 text-right font-mono">{money.node(m.closing_value, null, { decimals: 2 })}</td>
                            <td className={`px-3 py-1.5 text-right font-mono ${toneClass(m.twr_pct)}`}>{fmtPct(m.twr_pct)}</td>
                            <td className="px-3 py-1.5 text-right font-mono">{EMPTY_VALUE}</td>
                          </tr>
                        ))}
                    </React.Fragment>
                  );
                })}
              </tbody>
              <tfoot>
                <tr className="bg-slate-50 dark:bg-surface-dark/60 border-t border-slate-200 dark:border-border-dark font-semibold">
                  <td colSpan={2} className="px-3 py-2">{t('drilldown.reconciliation.periodsSum')}</td>
                  <td className="px-3 py-2 text-right font-mono">
                    {money.node(data.reconciliation.periods_flow_sum, data.periods_unavailable_reason, { decimals: 2, signed: true })}
                  </td>
                  <td className={`px-3 py-2 text-right font-mono font-bold ${toneClass(data.reconciliation.periods_gain_sum)}`}>
                    {money.node(data.reconciliation.periods_gain_sum, data.periods_unavailable_reason, { decimals: 2, signed: true })}
                  </td>
                  <td colSpan={3} className="px-3 py-2 text-right text-slate-500">
                    {data.reconciliation.gain_difference == null || data.reconciliation.flow_difference == null
                      ? t('drilldown.couldNotVerify')
                      : data.reconciliation.reconciled
                        ? t('drilldown.xirrReconciled')
                        : t('drilldown.xirrUnreconciled')}
                  </td>
                </tr>
              </tfoot>
            </table>
          )}
        </div>
      )}

      {tab === 'flows' && (
        <div className="space-y-4">
          {data.flows_by_source.length === 0 ? (
            data.periods_unavailable_reason || !data.start_date || !data.end_date ? (
              <Notice tone={data.periods_unavailable_reason === 'computation_failed' ? 'danger' : 'warning'}>
                {t('drilldown.xirr.flowsUnavailable', {
                  reason: translateReason(t, data.periods_unavailable_reason || 'coverage_or_endpoint_unavailable'),
                })}
              </Notice>
            ) : (
              <div className="p-4 text-xs text-slate-400 border border-slate-200 dark:border-border-dark rounded-lg">{t('drilldown.xirr.noFlows')}</div>
            )
          ) : (
            <>
              <div className="border border-slate-200 dark:border-border-dark rounded-lg overflow-x-auto">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="bg-slate-50 dark:bg-surface-dark/50 border-b border-slate-200 dark:border-border-dark text-slate-500">
                      <th className="px-3 py-2">{t('drilldown.columns.source')}</th>
                      <th className="px-3 py-2 text-right">{t('drilldown.columns.inflows')}</th>
                      <th className="px-3 py-2 text-right">{t('drilldown.columns.outflows')}</th>
                      <th className="px-3 py-2 text-right">{t('drilldown.columns.netFlow')}</th>
                      <th className="px-3 py-2 text-right">{t('drilldown.columns.count')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
                    {data.flows_by_source.map((s) => (
                      <tr key={s.source}>
                        <td className="px-3 py-2 font-semibold">{s.source}</td>
                        <td className="px-3 py-2 text-right font-mono text-emerald-600 dark:text-emerald-400">{money.node(s.inflows, s.inflows_reason, { decimals: 2 })}</td>
                        <td className="px-3 py-2 text-right font-mono text-rose-600 dark:text-rose-400">{money.node(s.outflows, s.outflows_reason, { decimals: 2 })}</td>
                        <td className="px-3 py-2 text-right font-mono font-bold">{money.node(s.net_flow, s.net_flow_reason, { decimals: 2, signed: true })}</td>
                        <td className="px-3 py-2 text-right font-mono text-slate-500">{s.count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="border border-slate-200 dark:border-border-dark rounded-lg overflow-x-auto">
                <div className="px-3 py-2 bg-slate-50 dark:bg-surface-dark/50 border-b border-slate-200 dark:border-border-dark text-xs font-bold">
                  {t('drilldown.xirr.topFlowsTitle')}
                </div>
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 dark:border-border-dark text-slate-500">
                      <th className="px-3 py-2">{t('drilldown.columns.date')}</th>
                      <th className="px-3 py-2">{t('drilldown.columns.source')}</th>
                      <th className="px-3 py-2">{t('drilldown.columns.kind')}</th>
                      <th className="px-3 py-2 text-right">{t('drilldown.columns.amount')}</th>
                      <th className="px-3 py-2 text-right">{t('drilldown.columns.original')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
                    {data.top_flows.map((f, idx) => (
                      <tr key={`${f.event_date}-${f.source}-${idx}`}>
                        <td className="px-3 py-1.5 font-mono">{f.event_date}</td>
                        <td className="px-3 py-1.5 font-medium">{f.source}</td>
                        <td className="px-3 py-1.5 text-slate-500">{translateFlowKind(t, f.kind)}</td>
                        <td className={`px-3 py-1.5 text-right font-mono font-semibold ${toneClass(f.amount)}`}>
                          {money.node(f.amount, f.amount_reason, { decimals: 2, signed: true })}
                        </td>
                        <td className="px-3 py-1.5 text-right font-mono text-slate-500">
                          {f.original_amount != null
                            ? <span className="money-value">{fmtNative(f.original_amount, f.original_currency, { decimals: 2, signed: true })}</span>
                            : EMPTY_VALUE}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}

      {tab === 'accounts' && (
        <div className="space-y-4">
          {!data.by_account_xirr ? (
            data.by_account_xirr_unavailable_reason ? (
              <Notice tone={data.by_account_xirr_unavailable_reason === 'computation_failed' ? 'danger' : 'warning'}>
                {t('drilldown.xirr.accountXirrUnavailable', {
                  reason: translateReason(t, data.by_account_xirr_unavailable_reason),
                })}
              </Notice>
            ) : (
              <div className="p-4 text-xs text-slate-400 border border-slate-200 dark:border-border-dark rounded-lg">
                {t('drilldown.xirr.noAccountXirr')}
              </div>
            )
          ) : (
            <>
              <Notice tone="info">
                {t('drilldown.xirr.txBasisNote', {
                  covered: data.by_account_xirr.covered_pct != null ? `${data.by_account_xirr.covered_pct.toFixed(1)}%` : EMPTY_VALUE,
                })}
              </Notice>
              <div className="border border-slate-200 dark:border-border-dark rounded-lg overflow-x-auto">
                <div className="px-3 py-2 bg-slate-50 dark:bg-surface-dark/50 border-b border-slate-200 dark:border-border-dark text-xs font-bold">
                  {t('drilldown.xirr.accountsHeading')}
                </div>
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 dark:border-border-dark text-slate-500">
                      <th className="px-3 py-2">{t('drilldown.columns.account')}</th>
                      <th className="px-3 py-2 text-right">{t('drilldown.columns.xirrPct')}</th>
                      <th className="px-3 py-2 text-right">{t('drilldown.columns.coveredPct')}</th>
                      <th className="px-3 py-2 text-right">{t('drilldown.columns.count')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
                    {data.by_account_xirr.accounts.map((acct) => (
                      <tr key={acct.name}>
                        <td className="px-3 py-2 font-semibold">{acct.name}</td>
                        <td className={`px-3 py-2 text-right font-mono font-bold ${toneClass(acct.xirr_pct)}`}>
                          {fmtPct(acct.xirr_pct)}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-slate-500">
                          {acct.covered_pct != null ? `${acct.covered_pct.toFixed(1)}%` : EMPTY_VALUE}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-slate-500">{acct.asset_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="border border-slate-200 dark:border-border-dark rounded-lg overflow-x-auto">
                <div className="px-3 py-2 bg-slate-50 dark:bg-surface-dark/50 border-b border-slate-200 dark:border-border-dark text-xs font-bold">
                  {t('drilldown.xirr.assetsHeading')}
                </div>
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 dark:border-border-dark text-slate-500">
                      <th className="px-3 py-2">{t('drilldown.columns.asset')}</th>
                      <th className="px-3 py-2">{t('drilldown.columns.class')}</th>
                      <th className="px-3 py-2 text-right">{t('drilldown.columns.marketValue')}</th>
                      <th className="px-3 py-2 text-right">{t('drilldown.columns.xirrPct')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
                    {data.by_account_xirr.assets.map((a) => (
                      <tr key={a.asset_id}>
                        <td className="px-3 py-1.5 font-semibold">{a.name}</td>
                        <td className="px-3 py-1.5 text-slate-500">{localizedClassName(a.top_class, a.top_class_cn, lang)}</td>
                        <td className="px-3 py-1.5 text-right font-mono">{money.node(a.market_value, a.market_value_reason, { decimals: 2 })}</td>
                        <td className={`px-3 py-1.5 text-right font-mono font-bold ${toneClass(a.xirr_pct)}`}>
                          {fmtPct(a.xirr_pct)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
};
