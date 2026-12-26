import React, { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { LifetimeGainDrilldown as LifetimeGainDrilldownData } from '../../src/services/api';
import { useLanguage } from '../../src/context/useLanguage';
import { useNativeMoney, type Money } from '../../src/utils/useMoney';
import { localizedClassName } from '../../src/utils/localizedClassName';
import { Disclosure, Notice, Pill } from '../operations';
import { fmtPct, toneClass, translateAssetReason, translateReason } from './drilldownFormat';

interface Props {
  data: LifetimeGainDrilldownData;
  money: Money;
}

type TabKey = 'assets' | 'periods';
type StatusFilter = 'ALL' | 'ACTIVE' | 'CLOSED';
type SortKey = 'lifetime' | 'unrealized' | 'realized' | 'market_value';

export const LifetimeGainDrilldown: React.FC<Props> = ({ data, money }) => {
  const { t } = useTranslation('performance');
  const { lang } = useLanguage();
  const fmtNative = useNativeMoney();
  const [tab, setTab] = useState<TabKey>('assets');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('ALL');
  const [search, setSearch] = useState('');
  const [sortBy, setSortBy] = useState<SortKey>('lifetime');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');
  const [showOutside, setShowOutside] = useState(false);

  const toggleSort = (key: SortKey) => {
    if (sortBy === key) {
      setSortDir((d) => (d === 'desc' ? 'asc' : 'desc'));
    } else {
      setSortBy(key);
      setSortDir('desc');
    }
  };

  const filteredAssets = useMemo(() => {
    const q = search.trim().toLowerCase();
    const list = data.assets.filter((a) => {
      if (statusFilter !== 'ALL' && a.status !== statusFilter) return false;
      if (!q) return true;
      return a.name.toLowerCase().includes(q) || a.asset_id.toLowerCase().includes(q);
    });
    return [...list].sort((a, b) => {
      const av = a[sortBy];
      const bv = b[sortBy];
      if (av == null && bv == null) return 0;
      if (av == null) return 1;
      if (bv == null) return -1;
      return sortDir === 'desc' ? bv - av : av - bv;
    });
  }, [data.assets, statusFilter, search, sortBy, sortDir]);

  const statusCards = [
    {
      key: 'active',
      label: t('drilldown.status.activeCosted'),
      count: data.by_status.active_costed.count,
      value: data.by_status.active_costed.lifetime,
      reason: data.by_status.active_costed.lifetime_reason,
      signed: true,
    },
    {
      key: 'closed',
      label: t('drilldown.status.closed'),
      count: data.by_status.closed.count,
      value: data.by_status.closed.lifetime,
      reason: data.by_status.closed.lifetime_reason,
      signed: true,
    },
    {
      key: 'cash',
      label: t('drilldown.status.cashFlat'),
      count: data.by_status.cash_flat.count,
      value: data.by_status.cash_flat.market_value,
      reason: data.by_status.cash_flat.market_value_reason,
      signed: false,
    },
    {
      key: 'uncosted',
      label: t('drilldown.status.uncosted'),
      count: data.by_status.uncosted.count,
      value: data.by_status.uncosted.market_value,
      reason: data.by_status.uncosted.market_value_reason,
      signed: false,
    },
    {
      key: 'excluded',
      label: t('drilldown.status.excluded'),
      count: data.by_status.excluded_by_toggle.count,
      value: data.by_status.excluded_by_toggle.market_value,
      reason: data.by_status.excluded_by_toggle.market_value_reason,
      signed: false,
    },
  ];

  const filterChips: Array<{ key: StatusFilter; label: string }> = [
    { key: 'ALL', label: t('drilldown.filters.all') },
    { key: 'ACTIVE', label: t('drilldown.filters.active') },
    { key: 'CLOSED', label: t('drilldown.filters.closed') },
  ];

  const outsideCount = data.uncosted_assets.length + data.excluded_assets.length;

  return (
    <div data-testid="drilldown-lifetime-gain" className="space-y-4">
      {/* Status summary strip */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
        {statusCards.map((c) => (
          <div key={c.key} className="p-3 rounded-lg border border-slate-200 dark:border-border-dark bg-slate-50/50 dark:bg-surface-dark/40">
            <div className="text-xs text-slate-500 dark:text-slate-400 font-medium">{c.label}</div>
            <div className={`text-sm font-mono font-bold mt-1 ${c.signed ? toneClass(c.value) : 'text-slate-800 dark:text-slate-100'}`}>
              {money.node(c.value, c.reason, { compact: true, signed: c.signed })}
            </div>
            <div className="text-xs text-slate-400 mt-0.5">{t('drilldown.status.countItems', { count: c.count })}</div>
          </div>
        ))}
      </div>

      {/* Tabs */}
      <div className="flex items-center gap-2 border-b border-slate-200 dark:border-border-dark pb-2">
        <button
          type="button"
          onClick={() => setTab('assets')}
          className={`px-3 py-1.5 rounded-md text-xs font-semibold transition-colors ${tab === 'assets' ? 'bg-primary text-white' : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-surface-dark'}`}
        >
          {t('drilldown.tabs.byAsset')}
        </button>
        <button
          type="button"
          onClick={() => setTab('periods')}
          className={`px-3 py-1.5 rounded-md text-xs font-semibold transition-colors ${tab === 'periods' ? 'bg-primary text-white' : 'text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-surface-dark'}`}
        >
          {t('drilldown.tabs.byPeriodBridge')}
        </button>
      </div>

      {tab === 'assets' && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              {filterChips.map((chip) => (
                <button
                  key={chip.key}
                  type="button"
                  onClick={() => setStatusFilter(chip.key)}
                  className={`px-2.5 py-1 rounded-full text-xs font-medium border transition-colors ${
                    statusFilter === chip.key
                      ? 'border-primary bg-primary/10 text-primary'
                      : 'border-slate-200 dark:border-border-dark text-slate-500 dark:text-slate-400'
                  }`}
                >
                  {chip.label}
                </button>
              ))}
            </div>
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t('drilldown.filters.searchPlaceholder')}
              className="px-3 py-1.5 text-xs rounded-md border border-slate-200 dark:border-border-dark bg-white dark:bg-background-dark text-slate-800 dark:text-slate-100 w-56"
            />
          </div>

          <div className="overflow-x-auto border border-slate-200 dark:border-border-dark rounded-lg">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 dark:bg-surface-dark/50 border-b border-slate-200 dark:border-border-dark text-slate-500">
                  <th className="px-3 py-2 font-semibold">{t('drilldown.columns.asset')}</th>
                  <th className="px-3 py-2 font-semibold">{t('drilldown.columns.class')}</th>
                  <th className="px-3 py-2 font-semibold text-center">{t('drilldown.columns.status')}</th>
                  <th className="px-3 py-2 font-semibold text-right">
                    <button type="button" onClick={() => toggleSort('market_value')} className="hover:underline font-semibold">
                      {t('drilldown.columns.marketValue')}
                    </button>
                  </th>
                  <th className="px-3 py-2 font-semibold text-right">
                    <button type="button" onClick={() => toggleSort('unrealized')} className="hover:underline font-semibold">
                      {t('drilldown.columns.unrealized')}
                    </button>
                  </th>
                  <th className="px-3 py-2 font-semibold text-right">
                    <button type="button" onClick={() => toggleSort('realized')} className="hover:underline font-semibold">
                      {t('drilldown.columns.realized')}
                    </button>
                  </th>
                  <th className="px-3 py-2 font-semibold text-right">
                    <button type="button" onClick={() => toggleSort('lifetime')} className="hover:underline font-semibold">
                      {t('drilldown.columns.lifetime')}
                    </button>
                  </th>
                  <th className="px-3 py-2 font-semibold text-right">{t('drilldown.columns.sharePct')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
                {filteredAssets.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="px-3 py-6 text-center text-slate-400">
                      {t('drilldown.empty.assets')}
                    </td>
                  </tr>
                ) : (
                  filteredAssets.map((a) => {
                    const showUnrealizedNative = a.native_currency && a.native_currency !== money.currency;
                    const realizedCur = a.realized_currency || a.native_currency;
                    const showRealizedNative = realizedCur && realizedCur !== money.currency;
                    return (
                      <tr key={`${a.asset_id}-${a.status}`} className="hover:bg-slate-50/70 dark:hover:bg-surface-dark/30">
                        <td className="px-3 py-2">
                          <div className="font-semibold text-slate-800 dark:text-slate-100">{a.name}</div>
                          <div className="font-mono text-slate-400">{a.asset_id}</div>
                        </td>
                        <td className="px-3 py-2 text-slate-600 dark:text-slate-300">
                          {localizedClassName(a.top_class, a.top_class_cn, lang)}
                        </td>
                        <td className="px-3 py-2 text-center">
                          <Pill tone={a.status === 'ACTIVE' ? 'success' : 'neutral'}>{t(`drilldown.assetStatus.${a.status}`)}</Pill>
                        </td>
                        <td className="px-3 py-2 text-right font-mono">{money.node(a.market_value, a.market_value_reason, { decimals: 2 })}</td>
                        <td className={`px-3 py-2 text-right font-mono ${toneClass(a.unrealized)}`}>
                          <div>{money.node(a.unrealized, a.unrealized_reason, { decimals: 2, signed: true })}</div>
                          {showUnrealizedNative && a.unrealized_native != null && (
                            <div className="money-value text-slate-400">
                              {fmtNative(a.unrealized_native, a.native_currency, { decimals: 2, signed: true })}
                            </div>
                          )}
                        </td>
                        <td className={`px-3 py-2 text-right font-mono ${toneClass(a.realized)}`}>
                          <div>{money.node(a.realized, a.realized_reason, { decimals: 2, signed: true })}</div>
                          {showRealizedNative && a.realized_native != null && a.realized_native !== 0 && (
                            <div className="money-value text-slate-400">
                              {fmtNative(a.realized_native, realizedCur, { decimals: 2, signed: true })}
                            </div>
                          )}
                        </td>
                        <td className={`px-3 py-2 text-right font-mono font-bold ${toneClass(a.lifetime)}`}>
                          {money.node(a.lifetime, a.lifetime_reason, { decimals: 2, signed: true })}
                        </td>
                        <td className="px-3 py-2 text-right font-mono text-slate-500">
                          {fmtPct(a.share_of_lifetime_pct, 1)}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
              <tfoot>
                <tr className="bg-slate-50 dark:bg-surface-dark/60 border-t border-slate-200 dark:border-border-dark font-semibold">
                  <td colSpan={6} className="px-3 py-2 text-slate-600 dark:text-slate-300">
                    {t('drilldown.reconciliation.assetsSum')}
                  </td>
                  <td className={`px-3 py-2 text-right font-mono font-bold ${toneClass(data.reconciliation.assets_sum)}`}>
                    {money.node(data.reconciliation.assets_sum, data.headline.lifetime_pl_reason, { decimals: 2, signed: true })}
                  </td>
                  <td className="px-3 py-2 text-right font-mono text-slate-500">
                    {data.reconciliation.difference == null
                      ? t('drilldown.couldNotVerify')
                      : data.reconciliation.reconciled
                        ? t('drilldown.reconciled')
                        : t('drilldown.unreconciled')}
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>
        </div>
      )}

      {tab === 'periods' && (
        <div className="space-y-4">
          <div className="border border-slate-200 dark:border-border-dark rounded-lg overflow-hidden">
            <div className="px-3 py-2 bg-slate-50 dark:bg-surface-dark/50 border-b border-slate-200 dark:border-border-dark text-xs font-bold text-slate-700 dark:text-slate-200">
              {t('drilldown.periods.yearlyTitle')}
            </div>
            {data.periods.years.length === 0 ? (
              <div className="p-3">
                {data.periods.unavailable_reason ? (
                  <Notice tone={data.periods.unavailable_reason === 'computation_failed' ? 'danger' : 'warning'}>
                    {t('drilldown.periods.unavailable', { reason: translateReason(t, data.periods.unavailable_reason) })}
                  </Notice>
                ) : (
                  <div className="text-xs text-slate-400">{t('drilldown.periods.noPeriods')}</div>
                )}
              </div>
            ) : (
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-200 dark:border-border-dark text-slate-500">
                    <th className="px-3 py-2">{t('drilldown.columns.year')}</th>
                    <th className="px-3 py-2 text-right">{t('drilldown.columns.opening')}</th>
                    <th className="px-3 py-2 text-right">{t('drilldown.columns.netFlow')}</th>
                    <th className="px-3 py-2 text-right">{t('drilldown.columns.gain')}</th>
                    <th className="px-3 py-2 text-right">{t('drilldown.columns.closing')}</th>
                    <th className="px-3 py-2 text-right">{t('drilldown.columns.months')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
                  {data.periods.years.map((y) => (
                    <tr key={y.year}>
                      <td className="px-3 py-2 font-mono font-semibold">{y.year}</td>
                      <td className="px-3 py-2 text-right font-mono">{money.node(y.opening_value, null, { decimals: 2 })}</td>
                      <td className="px-3 py-2 text-right font-mono">{money.node(y.net_external_flow, null, { decimals: 2, signed: true })}</td>
                      <td className={`px-3 py-2 text-right font-mono font-bold ${toneClass(y.investment_gain)}`}>
                        {money.node(y.investment_gain, null, { decimals: 2, signed: true })}
                      </td>
                      <td className="px-3 py-2 text-right font-mono">{money.node(y.closing_value, null, { decimals: 2 })}</td>
                      <td className="px-3 py-2 text-right font-mono text-slate-500">{y.month_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>

          {data.periods.bridge_to_headline ? (
            <div className="border border-slate-200 dark:border-border-dark rounded-lg overflow-hidden">
              <div className="px-3 py-2 bg-slate-50 dark:bg-surface-dark/50 border-b border-slate-200 dark:border-border-dark text-xs font-bold text-slate-700 dark:text-slate-200">
                {t('drilldown.periods.bridgeTitle')}
              </div>
              <div className="divide-y divide-slate-100 dark:divide-border-dark text-xs">
                {data.periods.bridge_to_headline.lines.map((line) => {
                  const b = data.periods.bridge_to_headline!;
                  const lineParams = {
                    start: b.period_start ?? '',
                    end: b.as_of ?? '',
                    last: b.last_month_end ?? '',
                    today: b.today ?? '',
                  };
                  return (
                    <div key={line.key} className="px-3 py-2 flex items-center justify-between gap-4">
                      <span className="text-slate-600 dark:text-slate-300">
                        {t(`overview.bridge.lines.${line.key}`, { ...lineParams, defaultValue: line.key })}
                      </span>
                      <span className={`font-mono font-semibold ${toneClass(line.amount)}`}>
                        {money.node(line.amount, data.headline.lifetime_pl_reason, { decimals: 2, signed: true })}
                      </span>
                    </div>
                  );
                })}
                <div className="px-3 py-2 bg-slate-50 dark:bg-surface-dark/50 flex items-center justify-between gap-4 font-bold">
                  <span>{t('drilldown.periods.overviewLifetime')}</span>
                  <span className={`font-mono ${toneClass(data.periods.bridge_to_headline.overview_lifetime_pl)}`}>
                    {money.node(data.periods.bridge_to_headline.overview_lifetime_pl, data.headline.lifetime_pl_reason, { decimals: 2, signed: true })}
                  </span>
                </div>
              </div>
            </div>
          ) : data.periods.bridge_unavailable_reason ? (
            <Notice tone={data.periods.bridge_unavailable_reason === 'computation_failed' ? 'danger' : 'warning'}>
              {t('drilldown.periods.bridgeUnavailable', {
                reason: translateReason(t, data.periods.bridge_unavailable_reason),
              })}
            </Notice>
          ) : null}
        </div>
      )}

      {outsideCount > 0 && (
        <div className="border border-slate-200 dark:border-border-dark rounded-lg">
          <Disclosure
            open={showOutside}
            onToggle={() => setShowOutside((v) => !v)}
            label={t('drilldown.disclosures.uncostedExcluded', {
              uncosted: data.uncosted_assets.length,
              excluded: data.excluded_assets.length,
            })}
            testId="drilldown-outside-toggle"
            style={{ padding: '10px 12px' }}
          />
          {showOutside && (
            <div className="px-3 pb-3 space-y-1.5 text-xs">
              {[...data.uncosted_assets, ...data.excluded_assets].map((item) => (
                <div key={`${item.asset_id}-${item.reason}`} className="flex items-center justify-between gap-2 py-1 border-t border-slate-100 dark:border-border-dark">
                  <div>
                    <span className="font-semibold text-slate-700 dark:text-slate-200">{item.name}</span>
                    <span className="ml-2 text-slate-400">{localizedClassName(item.top_class, item.top_class_cn, lang)}</span>
                  </div>
                  <div className="flex items-center gap-3 font-mono">
                    <span>{money.node(item.market_value, item.market_value_reason, { decimals: 2 })}</span>
                    {((item.realized != null && Math.abs(item.realized) > 0.005) || item.realized_reason) && (
                      <span className={toneClass(item.realized)}>
                        {money.node(item.realized, item.realized_reason, { decimals: 2, signed: true })}
                      </span>
                    )}
                    {item.reason && <Pill tone="neutral">{translateAssetReason(t, item.reason)}</Pill>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
