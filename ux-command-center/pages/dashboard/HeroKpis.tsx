import React from 'react';
import { Sparkline } from './DashboardCharts';
import { KPI, PerformanceReturns, MarketStatusComposite, CashFlowAnalysis } from '../../src/services/api';
import { CurrencyEffectCard, FxRateStrip, type FxLoad } from './FxHero';
import type { FxEffectResponse, FxRateResponse } from '../../src/services/api';
import { sameCurrency, servedOf } from '../../src/services/servedCurrency';
import { useMoney, type FmtOpts } from '../../src/utils/useMoney';
import { useLanguage } from '../../src/context/useLanguage';
import { useTranslation } from 'react-i18next';
import { formatDate, formatPercent } from '../../src/utils/formatMoney';

/** Program BIL / WS-2: identical defaults to the deleted local implementation
 *  (signed=true, digits=1, U+2212 minus) — a straight import swap. */
const fmtPct = formatPercent;

/** Dashboard money style (compact, U+2212 sign before the symbol) for `useMoney(served).str(v, DASH)`. */
export const DASH: FmtOpts = { compact: true, signStyle: 'prefix' };

export { fmtPct };

interface HeroProps {
  kpi: KPI | null;
  perfReturns: PerformanceReturns | null;
  marketStatus: MarketStatusComposite | null;
  cashFlow: CashFlowAnalysis | null;
  sparkData: number[];
  delta30d: number | null;
  pct30d: number | null;
  sinceLabel: string;
  /** Why `delta30d` is null when it is not just missing data (`currency_mismatch`); tooltip of the dash. */
  deltaReason?: string | null;
  /** GET /market/fx-rate (undefined = loading, null = request failed). Drives the rate strip. */
  fxRate?: FxLoad<FxRateResponse>;
  /** GET /performance/fx-effect?period=ytd (undefined = loading, null = request failed). */
  fxEffect?: FxLoad<FxEffectResponse>;
  /** Opens the XIRR headline drill-down drawer from the Net Worth card. */
  onOpenXirrDrilldown?: () => void;
}

const cardStyle: React.CSSProperties = {
  background: 'var(--color-card)',
  border: '1px solid var(--color-border)',
  borderRadius: 12,
  boxShadow: 'var(--shadow-sm)',
  padding: 20,
};

const eyebrowStyle: React.CSSProperties = {
  fontSize: 10, fontWeight: 700, textTransform: 'uppercase' as const,
  letterSpacing: '0.05em', color: 'var(--color-fg-3)',
};

const monoKpi: React.CSSProperties = {
  fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: 24,
};

const subLabel: React.CSSProperties = {
  fontSize: 9, fontWeight: 700, color: 'var(--color-fg-4)', letterSpacing: '0.06em',
};

const subVal = (color: string): React.CSSProperties => ({
  fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: 12, color,
});

export const HeroKpis: React.FC<HeroProps> = ({
  kpi, perfReturns, marketStatus, cashFlow, sparkData, delta30d, pct30d, sinceLabel, deltaReason, fxRate, fxEffect, onOpenXirrDrilldown,
}) => {
  const { lang } = useLanguage();
  const { t } = useTranslation(['portfolio', 'common']);
  const kpiServed = servedOf(kpi);
  const money = useMoney(kpiServed);
  const fmt = (n: number | null | undefined, o: { signed?: boolean } = {}) => money.str(n, { ...DASH, ...o });
  const ytdPct = perfReturns?.twr_ytd;
  const xirr = perfReturns?.mwr_xirr;

  // Cash buffer: months of cash from the KPI cash and the cash-flow average. Two responses: the figure is
  // unknown (never 0) when either is missing or they came back in different currencies (use-money.md U1.2, U5.4).
  const avgExpense = cashFlow?.trends?.avg_expense ?? null;
  const cashHoldings = kpi?.cash_available ?? null;
  const cashMismatch = !!cashFlow && !!kpi && !sameCurrency(kpiServed, servedOf(cashFlow));
  const monthsCash = !cashMismatch && avgExpense != null && cashHoldings != null && avgExpense > 0 ? cashHoldings / avgExpense : null;
  const monthsCashWhy = t(`common:money.unknown.${cashMismatch ? 'currency_mismatch' : 'generic'}`);
  const cashTarget = 6;
  const cashPct = monthsCash != null ? Math.min(100, (monthsCash / cashTarget) * 100) : null;
  // Rule 22: say when the headline rests on non-live prices.
  const freshness = kpi?.price_freshness ?? null;
  const pricesDegraded = freshness?.status === 'unpriced' || freshness?.status === 'stale';
  const pricesNote = !freshness ? null
    : freshness.status === 'unpriced'
      ? t('dashboard.hero.pricesUnpriced', { pct: Math.round(freshness.unpriced_share * 100) })
      : freshness.status === 'stale' && freshness.last_price_at
        ? t('dashboard.hero.pricesStale', { date: formatDate(freshness.last_price_at, lang, { month: 'short', day: 'numeric', year: 'numeric' }) })
        : null;

  const verdictColor = !marketStatus ? 'var(--color-fg-4)' :
    marketStatus.verdict_color === 'green' || marketStatus.verdict_color === 'light-green' ? 'var(--color-success)' :
    marketStatus.verdict_color === 'yellow' ? 'var(--zone-yellow-fg)' :
    marketStatus.verdict_color === 'orange' ? 'var(--zone-orange-fg)' :
    'var(--zone-red-fg)';

  return (
    <>
    <div style={{ display: 'grid', gridTemplateColumns: '1.4fr 1fr 1fr 1fr 1fr', gap: 16 }}>
      {/* Net Worth */}
      <div style={cardStyle}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
          <span style={eyebrowStyle}>{t('dashboard.hero.netWorth')}</span>
          <span style={{
            fontSize: 10, fontWeight: 700, padding: '2px 8px', borderRadius: 4,
            background: 'var(--fill-neutral-soft)', color: 'var(--color-fg-3)',
          }}>{t('dashboard.hero.days30')}</span>
        </div>
        {/* The value never breaks (Chinese "¥227.36 万" would leave 万 alone on a
            line); when the card is too narrow the sparkline moves below instead. */}
        <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'flex-end', marginTop: 8, gap: 12 }}>
          <div>
            <div className="money-value" style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: 28, letterSpacing: '-0.01em', whiteSpace: 'nowrap' }}>
              {kpi ? fmt(kpi.net_worth) : '...'}
            </div>
            <div style={{ display: 'flex', gap: 14, marginTop: 8 }}>
              <div>
                <div style={subLabel}>{t('dashboard.hero.ytd')}</div>
                <div style={subVal(ytdPct != null ? (ytdPct >= 0 ? 'var(--color-success)' : 'var(--color-danger)') : 'var(--color-fg-4)')}>
                  {ytdPct != null ? fmtPct(ytdPct) : t('dashboard.hero.notAvailable')}
                </div>
              </div>
              <div>
                <div style={subLabel}>{t('dashboard.hero.xirr')}</div>
                {onOpenXirrDrilldown ? (
                  <button
                    type="button"
                    data-testid="dashboard-xirr-drilldown"
                    title={t('dashboard.hero.drilldownXirr')}
                    onClick={onOpenXirrDrilldown}
                    style={{
                      ...subVal(xirr != null ? (xirr >= 0 ? 'var(--color-success)' : 'var(--color-danger)') : 'var(--color-fg-4)'),
                      background: 'none', border: 'none', padding: 0, cursor: 'pointer',
                      textDecoration: 'underline', textDecorationStyle: 'dotted', textUnderlineOffset: 2,
                    }}
                  >
                    {xirr != null ? fmtPct(xirr) : t('dashboard.hero.notAvailable')}
                  </button>
                ) : (
                  <div style={subVal(xirr != null ? (xirr >= 0 ? 'var(--color-success)' : 'var(--color-danger)') : 'var(--color-fg-4)')}>
                    {xirr != null ? fmtPct(xirr) : t('dashboard.hero.notAvailable')}
                  </div>
                )}
              </div>
            </div>
          </div>
          {sparkData.length > 1 && <Sparkline data={sparkData} width={140} height={48} color="#3b82f6" />}
        </div>
        {pricesDegraded && pricesNote && (
          <div
            role="status"
            data-testid="net-worth-prices-degraded"
            style={{
              display: 'flex', alignItems: 'flex-start', gap: 6, marginTop: 10, padding: '6px 8px',
              borderRadius: 6, fontSize: 11, lineHeight: 1.35,
              background: freshness?.status === 'unpriced' ? 'var(--zone-orange-bg)' : 'var(--fill-neutral-soft)',
              color: freshness?.status === 'unpriced' ? 'var(--zone-orange-fg)' : 'var(--color-fg-3)',
            }}
          >
            <span className="material-symbols-outlined" style={{ fontSize: 14 }}>sync_problem</span>
            <span>{pricesNote}</span>
          </div>
        )}
      </div>

      {/* Vs Last Month */}
      <div style={cardStyle}>
        {/* Name the real baseline: the previous history point can be months old. */}
        <span style={eyebrowStyle}>{sinceLabel && sinceLabel !== '—' ? t('dashboard.hero.vsSince', { date: sinceLabel }) : t('dashboard.hero.vsLastMonth')}</span>
        {/* With non-live prices the change is not a market move — no red/green verdict. */}
        <div className="money-value" style={{ ...monoKpi, marginTop: 8, color: delta30d == null || freshness?.status === 'unpriced' ? 'var(--color-fg-4)' : (delta30d >= 0 ? 'var(--color-success)' : 'var(--color-danger)') }}>
          {delta30d != null ? fmt(delta30d, { signed: true }) : <span title={deltaReason ? t(`common:money.unknown.${deltaReason}`) : undefined}>{t('dashboard.hero.notAvailable')}</span>}
        </div>
        <div style={{ display: 'flex', gap: 14, marginTop: 8 }}>
          <div>
            <div style={subLabel}>{t('dashboard.hero.change')}</div>
            <div style={subVal(pct30d != null && freshness?.status !== 'unpriced' ? (pct30d >= 0 ? 'var(--color-success)' : 'var(--color-danger)') : 'var(--color-fg-4)')}>
              {pct30d != null ? fmtPct(pct30d) : t('dashboard.hero.notAvailable')}
            </div>
          </div>
          <div>
            <div style={subLabel}>{t('dashboard.hero.since')}</div>
            <div style={{ fontFamily: 'var(--font-mono)', fontWeight: 500, fontSize: 12, color: 'var(--color-fg-2)' }}>
              {sinceLabel}
            </div>
          </div>
        </div>
      </div>

      {/* Currency effect (YTD) — Program DCY */}
      <CurrencyEffectCard effect={fxEffect} rate={fxRate} cardStyle={cardStyle} />

      {/* Cash Buffer */}
      <div style={cardStyle}>
        <span style={eyebrowStyle}>{t('dashboard.hero.cashBuffer')}</span>
        <div style={{ ...monoKpi, marginTop: 8 }}>
          {monthsCash == null ? <span title={monthsCashWhy} style={{ cursor: 'help' }}>—</span> : monthsCash > 0 ? monthsCash.toFixed(1) : '—'}
          <span style={{ fontSize: 13, color: 'var(--color-fg-3)', marginLeft: 4 }}>{t('dashboard.hero.monthsOfSpending')}</span>
        </div>
        <div style={{ marginTop: 8 }}>
          <div style={{ height: 4, background: 'var(--color-border-soft)', borderRadius: 2, overflow: 'hidden' }}>
            <div style={{ width: `${cashPct ?? 0}%`, height: '100%', background: (cashPct ?? 0) > 60 ? 'var(--color-success)' : 'var(--color-warning)' }} />
          </div>
          <div style={{ fontSize: 10, color: 'var(--color-fg-4)', marginTop: 6, fontFamily: 'var(--font-mono)' }}>
            {cashPct != null ? t('dashboard.hero.cashTargetLine', { target: cashTarget, pct: cashPct.toFixed(0) }) : t('dashboard.hero.cashTargetOnly', { target: cashTarget })}
          </div>
        </div>
      </div>

      {/* Market Status */}
      <div style={cardStyle}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
          <span style={eyebrowStyle}>{t('dashboard.hero.marketStatus')}</span>
          <a href="/market-sentiment" style={{ fontSize: 11, color: 'var(--color-primary)', textDecoration: 'none', fontWeight: 500 }}>{t('dashboard.hero.detailsLink')}</a>
        </div>
        <div style={{ fontWeight: 700, fontSize: 24, color: verdictColor, marginTop: 8 }}>
          {marketStatus ? t(`dashboard.hero.verdicts.${marketStatus.verdict}`, { defaultValue: marketStatus.verdict }) : t('dashboard.hero.notAvailable')}
        </div>
        <div style={{ display: 'flex', gap: 14, marginTop: 8 }}>
          <div>
            <div style={subLabel}>{t('dashboard.hero.signals')}</div>
            <div style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: 12 }}>
              {marketStatus ? (
                <>
                  <span style={{ color: marketStatus.red_count > 0 ? 'var(--color-danger)' : 'var(--color-success)' }}>
                    {marketStatus.red_count > 0 ? t('dashboard.hero.redCount', { count: marketStatus.red_count }) : t('dashboard.hero.allClear')}
                  </span>
                  <span style={{ color: 'var(--color-fg-4)', marginLeft: 6 }}>{t('dashboard.hero.totalCount', { count: marketStatus.total_count })}</span>
                </>
              ) : <span style={{ color: 'var(--color-fg-4)' }}>{t('dashboard.hero.noData')}</span>}
            </div>
          </div>
        </div>
      </div>
    </div>
    {/* FX Rate Strip — reads /market/fx-rate (dated, sourced); never a default rate */}
    <FxRateStrip rate={fxRate} served={kpiServed} />
    </>
  );
};
