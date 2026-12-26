import React, { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import type { UnrealizedBucket, UnrealizedPnlDrilldown as UnrealizedPnlDrilldownData } from '../../src/services/api';
import { useLanguage } from '../../src/context/useLanguage';
import { useNativeMoney, type Money } from '../../src/utils/useMoney';
import { localizedClassName } from '../../src/utils/localizedClassName';
import { Disclosure, Notice, Pill } from '../operations';
import { fmtPct, NEGATIVE_CLS, POSITIVE_CLS, toneClass, translateAssetReason } from './drilldownFormat';

interface Props {
  data: UnrealizedPnlDrilldownData;
  money: Money;
}

type TabKey = 'buckets' | 'by_class' | 'by_vintage';

const BucketTable: React.FC<{
  bucket: UnrealizedBucket;
  money: Money;
  emptyLabel: string;
}> = ({ bucket, money, emptyLabel }) => {
  const { t } = useTranslation('performance');
  const { lang } = useLanguage();
  const fmtNative = useNativeMoney();

  if (bucket.assets.length === 0) {
    return <div className="px-3 py-4 text-xs text-slate-400">{emptyLabel}</div>;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left border-collapse text-xs">
        <thead>
          <tr className="border-b border-slate-200 dark:border-border-dark text-slate-500">
            <th className="px-3 py-2">{t('drilldown.columns.asset')}</th>
            <th className="px-3 py-2">{t('drilldown.columns.class')}</th>
            <th className="px-3 py-2 text-right">{t('drilldown.columns.costBasis')}</th>
            <th className="px-3 py-2 text-right">{t('drilldown.columns.marketValue')}</th>
            <th className="px-3 py-2 text-right">{t('drilldown.columns.unrealized')}</th>
            <th className="px-3 py-2 text-right">{t('drilldown.columns.unrealizedPct')}</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
          {bucket.assets.map((a) => {
            const showNative = a.native_currency && a.native_currency !== money.currency && a.unrealized_native != null;
            return (
              <tr key={a.asset_id} className="hover:bg-slate-50/70 dark:hover:bg-surface-dark/30">
                <td className="px-3 py-2">
                  <div className="font-semibold text-slate-800 dark:text-slate-100">{a.name}</div>
                  <div className="font-mono text-slate-400">{a.asset_id}</div>
                </td>
                <td className="px-3 py-2 text-slate-600 dark:text-slate-300">
                  {localizedClassName(a.top_class, a.top_class_cn, lang)}
                </td>
                <td className="px-3 py-2 text-right font-mono">{money.node(a.cost_basis, a.cost_basis_reason, { decimals: 2 })}</td>
                <td className="px-3 py-2 text-right font-mono">{money.node(a.market_value, a.market_value_reason, { decimals: 2 })}</td>
                <td className={`px-3 py-2 text-right font-mono font-bold ${toneClass(a.unrealized)}`}>
                  <div>{money.node(a.unrealized, a.unrealized_reason, { decimals: 2, signed: true })}</div>
                  {showNative && (
                    <div className="money-value text-slate-400 font-normal">
                      {fmtNative(a.unrealized_native, a.native_currency, { decimals: 2, signed: true })}
                    </div>
                  )}
                </td>
                <td className={`px-3 py-2 text-right font-mono ${toneClass(a.unrealized_pct)}`}>
                  {fmtPct(a.unrealized_pct)}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
};

export const UnrealizedPnlDrilldown: React.FC<Props> = ({ data, money }) => {
  const { t } = useTranslation('performance');
  const { lang } = useLanguage();
  const [tab, setTab] = useState<TabKey>('buckets');
  const [lossesOpen, setLossesOpen] = useState(true);
  const [gainsOpen, setGainsOpen] = useState(true);
  const [flatOpen, setFlatOpen] = useState(false);
  const [outsideOpen, setOutsideOpen] = useState(false);

  const uncostedUnknown = data.uncosted_assets.find((a) => a.market_value == null);
  const uncostedTotal = uncostedUnknown
    ? null
    : data.uncosted_assets.reduce((acc, a) => acc + (a.market_value as number), 0);
  const uncostedReason = uncostedUnknown?.market_value_reason ?? null;
  const unknownBucket = data.buckets.unknown;

  const summaryCards = [
    {
      key: 'losses',
      label: t('drilldown.unrealized.lossesTitle', { count: data.buckets.losses.count }),
      value: data.buckets.losses.total_unrealized,
      reason: data.buckets.losses.total_unrealized_reason ?? null,
      signed: true,
    },
    {
      key: 'gains',
      label: t('drilldown.unrealized.gainsTitle', { count: data.buckets.gains.count }),
      value: data.buckets.gains.total_unrealized,
      reason: data.buckets.gains.total_unrealized_reason ?? null,
      signed: true,
    },
    {
      key: 'flat',
      label: t('drilldown.status.cashFlat'),
      value: data.buckets.flat_cash.market_value,
      reason: data.buckets.flat_cash.market_value_reason ?? null,
      signed: false,
    },
    {
      key: 'uncosted',
      label: t('drilldown.status.uncosted'),
      value: uncostedTotal,
      reason: uncostedReason,
      signed: false,
    },
  ];

  const showDilutionNote =
    data.headline.non_cash_cost_basis != null &&
    data.headline.cost_basis != null &&
    data.headline.cost_basis > data.headline.non_cash_cost_basis;

  const outsideCount = data.uncosted_assets.length + data.excluded_assets.length;
  const tabItems: Array<{ key: TabKey; label: string }> = [
    { key: 'buckets', label: t('drilldown.tabs.lossesGains') },
    { key: 'by_class', label: t('drilldown.tabs.byClass') },
    { key: 'by_vintage', label: t('drilldown.tabs.byVintage') },
  ];

  return (
    <div data-testid="drilldown-unrealized-pnl" className="space-y-4">
      {/* Bucket summary strip */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
        {summaryCards.map((c) => (
          <div key={c.key} data-testid={`unrealized-summary-${c.key}`} className="p-3 rounded-lg border border-slate-200 dark:border-border-dark bg-slate-50/50 dark:bg-surface-dark/40">
            <div className="text-xs text-slate-500 dark:text-slate-400 font-medium">{c.label}</div>
            <div className={`text-sm font-mono font-bold mt-1 ${c.signed ? toneClass(c.value) : 'text-slate-800 dark:text-slate-100'}`}>
              {money.node(c.value, c.reason, { compact: true, signed: c.signed })}
            </div>
          </div>
        ))}
      </div>

      {/* Denominator dilution callout */}
      {showDilutionNote && (
        <Notice tone="info">
          <Trans
            t={t}
            i18nKey="drilldown.unrealized.dilutionNote"
            values={{
              allPct: fmtPct(data.headline.unrealized_pct),
              allCost: money.str(data.headline.cost_basis, { compact: true }),
              nonCashCost: money.str(data.headline.non_cash_cost_basis, { compact: true }),
              nonCashPct: fmtPct(data.headline.non_cash_unrealized_pct),
            }}
            components={{
              costAll: <span className="money-value font-mono font-semibold" />,
              costNonCash: <span className="money-value font-mono font-semibold" />,
            }}
          />
        </Notice>
      )}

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

      {tab === 'buckets' && (
        <div className="space-y-3">
          {/* Losses expanded by default */}
          <div data-testid="unrealized-losses-section" className="border border-rose-200 dark:border-rose-900/40 rounded-lg overflow-hidden">
            <Disclosure
              open={lossesOpen}
              onToggle={() => setLossesOpen((v) => !v)}
              label={t('drilldown.unrealized.lossesTitle', { count: data.buckets.losses.count })}
              testId="unrealized-losses-toggle"
              extra={
                <span className={`font-mono text-xs font-bold ${NEGATIVE_CLS}`}>
                  {money.node(data.buckets.losses.total_unrealized, data.buckets.losses.total_unrealized_reason, { decimals: 2, signed: true })}
                </span>
              }
              style={{ padding: '10px 12px' }}
            />
            {lossesOpen && (
              <BucketTable
                bucket={data.buckets.losses}
                money={money}
                emptyLabel={t('drilldown.unrealized.noLosses')}
              />
            )}
          </div>

          {/* Gains */}
          <div data-testid="unrealized-gains-section" className="border border-emerald-200 dark:border-emerald-900/40 rounded-lg overflow-hidden">
            <Disclosure
              open={gainsOpen}
              onToggle={() => setGainsOpen((v) => !v)}
              label={t('drilldown.unrealized.gainsTitle', { count: data.buckets.gains.count })}
              testId="unrealized-gains-toggle"
              extra={
                <span className={`font-mono text-xs font-bold ${POSITIVE_CLS}`}>
                  {money.node(data.buckets.gains.total_unrealized, data.buckets.gains.total_unrealized_reason, { decimals: 2, signed: true })}
                </span>
              }
              style={{ padding: '10px 12px' }}
            />
            {gainsOpen && (
              <BucketTable
                bucket={data.buckets.gains}
                money={money}
                emptyLabel={t('drilldown.unrealized.noGains')}
              />
            )}
          </div>

          {/* Unknown in R (missing_rate / missing_native) */}
          {unknownBucket && unknownBucket.count > 0 && (
            <div data-testid="unrealized-unknown-section" className="border border-amber-200 dark:border-amber-900/40 rounded-lg overflow-hidden space-y-2 p-3">
              <div className="text-xs font-bold text-amber-700 dark:text-amber-400">
                {t('drilldown.unrealized.unknownTitle', { currency: money.currencyName, count: unknownBucket.count })}
              </div>
              <Notice tone="warning">
                {t('drilldown.unrealized.unknownNote', { count: unknownBucket.count })}
              </Notice>
              <BucketTable
                bucket={unknownBucket}
                money={money}
                emptyLabel={t('drilldown.empty.assets')}
              />
            </div>
          )}

          {/* Flat / Cash collapsed by default */}
          {data.buckets.flat_cash.count > 0 && (
            <div className="border border-slate-200 dark:border-border-dark rounded-lg overflow-hidden">
              <Disclosure
                open={flatOpen}
                onToggle={() => setFlatOpen((v) => !v)}
                label={t('drilldown.disclosures.flatCash', { count: data.buckets.flat_cash.count })}
                testId="unrealized-flat-toggle"
                style={{ padding: '10px 12px' }}
              />
              {flatOpen && (
                <BucketTable
                  bucket={data.buckets.flat_cash}
                  money={money}
                  emptyLabel={t('drilldown.empty.assets')}
                />
              )}
            </div>
          )}

          {/* Reconciliation footer */}
          <div className="px-3 py-2 rounded-lg bg-slate-50 dark:bg-surface-dark/50 border border-slate-200 dark:border-border-dark flex items-center justify-between text-xs font-semibold">
            <span>{t('drilldown.reconciliation.bucketsSum')}</span>
            <span className={`font-mono font-bold ${toneClass(data.reconciliation.gains_plus_losses)}`}>
              {money.node(data.reconciliation.gains_plus_losses, data.headline.unrealized_pl_reason, { decimals: 2, signed: true })}
            </span>
          </div>
        </div>
      )}

      {tab === 'by_class' && (
        <div className="border border-slate-200 dark:border-border-dark rounded-lg overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-slate-50 dark:bg-surface-dark/50 border-b border-slate-200 dark:border-border-dark text-slate-500">
                <th className="px-3 py-2">{t('drilldown.columns.class')}</th>
                <th className="px-3 py-2 text-right">{t('drilldown.columns.costBasis')}</th>
                <th className="px-3 py-2 text-right">{t('drilldown.columns.marketValue')}</th>
                <th className="px-3 py-2 text-right">{t('drilldown.columns.unrealized')}</th>
                <th className="px-3 py-2 text-right">{t('drilldown.columns.unrealizedPct')}</th>
                <th className="px-3 py-2 text-right">{t('drilldown.columns.lossesCount')}</th>
                <th className="px-3 py-2 text-right">{t('drilldown.columns.gainsCount')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
              {data.by_class.map((c) => (
                <tr key={c.top_class}>
                  <td className="px-3 py-2 font-semibold">{localizedClassName(c.top_class, c.top_class_cn, lang)}</td>
                  <td className="px-3 py-2 text-right font-mono">{money.node(c.cost_basis, c.cost_basis_reason, { decimals: 2 })}</td>
                  <td className="px-3 py-2 text-right font-mono">{money.node(c.market_value, c.market_value_reason, { decimals: 2 })}</td>
                  <td className={`px-3 py-2 text-right font-mono font-bold ${toneClass(c.unrealized)}`}>
                    {money.node(c.unrealized, c.unrealized_reason, { decimals: 2, signed: true })}
                  </td>
                  <td className={`px-3 py-2 text-right font-mono ${toneClass(c.unrealized_pct)}`}>{fmtPct(c.unrealized_pct)}</td>
                  <td className="px-3 py-2 text-right font-mono text-rose-500">{c.loss_count}</td>
                  <td className="px-3 py-2 text-right font-mono text-emerald-500">{c.gain_count}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === 'by_vintage' && (
        <div className="border border-slate-200 dark:border-border-dark rounded-lg overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-slate-50 dark:bg-surface-dark/50 border-b border-slate-200 dark:border-border-dark text-slate-500">
                <th className="px-3 py-2">{t('drilldown.columns.year')}</th>
                <th className="px-3 py-2 text-right">{t('drilldown.columns.count')}</th>
                <th className="px-3 py-2 text-right">{t('drilldown.columns.costBasis')}</th>
                <th className="px-3 py-2 text-right">{t('drilldown.columns.marketValue')}</th>
                <th className="px-3 py-2 text-right">{t('drilldown.columns.unrealized')}</th>
                <th className="px-3 py-2 text-right">{t('drilldown.columns.unrealizedPct')}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-border-dark">
              {data.by_vintage.map((v) => (
                <tr key={v.year}>
                  <td className="px-3 py-2 font-mono font-semibold">
                    {v.year === 'unknown' ? t('drilldown.unrealized.vintageUnknown') : v.year}
                  </td>
                  <td className="px-3 py-2 text-right font-mono">{v.count}</td>
                  <td className="px-3 py-2 text-right font-mono">{money.node(v.cost_basis, v.cost_basis_reason, { decimals: 2 })}</td>
                  <td className="px-3 py-2 text-right font-mono">{money.node(v.market_value, v.market_value_reason, { decimals: 2 })}</td>
                  <td className={`px-3 py-2 text-right font-mono font-bold ${toneClass(v.unrealized)}`}>
                    {money.node(v.unrealized, v.unrealized_reason, { decimals: 2, signed: true })}
                  </td>
                  <td className={`px-3 py-2 text-right font-mono ${toneClass(v.unrealized_pct)}`}>{fmtPct(v.unrealized_pct)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {outsideCount > 0 && (
        <div className="border border-slate-200 dark:border-border-dark rounded-lg">
          <Disclosure
            open={outsideOpen}
            onToggle={() => setOutsideOpen((v) => !v)}
            label={t('drilldown.disclosures.uncostedExcluded', {
              uncosted: data.uncosted_assets.length,
              excluded: data.excluded_assets.length,
            })}
            testId="unrealized-outside-toggle"
            style={{ padding: '10px 12px' }}
          />
          {outsideOpen && (
            <div className="px-3 pb-3 space-y-1.5 text-xs">
              {[...data.uncosted_assets, ...data.excluded_assets].map((item) => (
                <div key={`${item.asset_id}-${item.reason}`} className="flex items-center justify-between gap-2 py-1 border-t border-slate-100 dark:border-border-dark">
                  <div>
                    <span className="font-semibold">{item.name}</span>
                    <span className="ml-2 text-slate-400">{localizedClassName(item.top_class, item.top_class_cn, lang)}</span>
                  </div>
                  <div className="flex items-center gap-3 font-mono">
                    <span>{money.node(item.market_value, item.market_value_reason, { decimals: 2 })}</span>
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
