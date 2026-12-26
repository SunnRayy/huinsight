/**
 * What changed since the last sync (docs/api-specs/since-last-sync.md Sections B, D).
 *
 * A sync check, so it lives on Sync History only (D1, revised 2026-12-19): a full-width card under the
 * Pipeline and Source Freshness panels, always showing the latest pair of syncs. Built from the
 * Operations primitives (Card, CardHeader, OpsKpi, Pill, Notice, Disclosure, OpsTable, InfoTip) and the
 * design tokens, Day and Night. Amounts are in the served currency R; the forecast inputs stay in the
 * goal currency G. An unknown part is a sentence, never 0.
 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '../../src/services/api';
import type { SinceLastSyncAsset, SinceLastSyncCause, SinceLastSyncResponse } from '../../src/services/api';
import { usePortfolioFilter } from '../../src/context/usePortfolioFilter';
import { useLanguage } from '../../src/context/useLanguage';
import { servedOf } from '../../src/services/servedCurrency';
import { useMoney } from '../../src/utils/useMoney';
import { Card, CardHeader, Notice, OpsKpi, Pill } from '../operations';
import { FxAmount } from '../performance/FxAmount';
import { AssetChips, AssetTable, CauseRows, secondary } from './SinceLastSyncParts';

function dayLabel(iso: string, lang: string): string {
  const d = new Date(`${iso}T00:00:00`);
  return new Intl.DateTimeFormat(lang === 'zh-CN' ? 'zh-CN' : 'en-US', { month: 'short', day: 'numeric' }).format(d);
}

function timeLabel(iso: string | null, lang: string): string {
  if (!iso) return '';
  return new Intl.DateTimeFormat(lang === 'zh-CN' ? 'zh-CN' : 'en-US', { hour: '2-digit', minute: '2-digit' }).format(new Date(iso));
}

function signedYears(v: number): string {
  const r = Math.round(v * 10) / 10;
  return `${r > 0 ? '+' : r < 0 ? '−' : ''}${Math.abs(r).toFixed(1)}`;
}

const muted: React.CSSProperties = { fontFamily: 'var(--font-sans)', fontSize: 13, fontWeight: 500, color: 'var(--color-fg-4)' };

interface Props {
  /** Bumped by the page after Refresh Runs or a sync it started, so the card reloads with the run list. */
  refreshKey?: number;
}

export const SinceLastSyncCard: React.FC<Props> = ({ refreshKey = 0 }) => {
  const { t } = useTranslation('portfolio');
  const { lang } = useLanguage();
  const { includeNonRebalanceable } = usePortfolioFilter();
  const [data, setData] = useState<SinceLastSyncResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [assetsOpen, setAssetsOpen] = useState(false);
  const [showAll, setShowAll] = useState(false);
  const money = useMoney(servedOf(data));
  const requestId = useRef(0);

  const load = useCallback(async () => {
    const id = ++requestId.current;  // a newer request (scope toggle, refresh) wins over a slower older one
    setLoading(true);
    try {
      const body = await api.getSinceLastSync(includeNonRebalanceable);
      if (id !== requestId.current) return;
      setData(body);
      setError(null);
    } catch (e) {
      if (id !== requestId.current) return;
      setData(null);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, [includeNonRebalanceable]);

  useEffect(() => { load(); }, [load, refreshKey]);

  const nw = data?.net_worth ?? null;
  const sameDay = data?.start && data?.end && data.start.as_of === data.end.as_of;
  const range = data?.start && data?.end ? (
    <span data-testid="since-last-sync-range" style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--color-fg-3)' }}>
      {dayLabel(data.start.as_of, lang)}{sameDay ? ` ${timeLabel(data.start.recorded_at, lang)}` : ''}
      {' → '}
      {dayLabel(data.end.as_of, lang)}{sameDay ? ` ${timeLabel(data.end.recorded_at, lang)}` : ''}
    </span>
  ) : null;
  const gap = !!nw && (data?.problems ?? []).includes('bridge_gap');
  const right = (
    <>
      {range}
      {nw && (
        <span data-testid="since-last-sync-status">
          {gap ? <Pill tone="warning">{t('sinceLastSync.statusGap')}</Pill>
               : <Pill tone="success">{t('sinceLastSync.statusReconciled')}</Pill>}
        </span>
      )}
      {data?.scope && <Pill>{t(`sinceLastSync.scope.${data.scope}`)}</Pill>}
      {data?.end?.started_by === 'agent' && (
        <span title={t('sinceLastSync.agentTitle')} data-testid="since-last-sync-agent"><Pill tone="primary">{t('sinceLastSync.agent')}</Pill></span>
      )}
    </>
  );
  const sub = data?.start_rule === 'previous_run'
    ? <span data-testid="since-last-sync-previous-run">{t('sinceLastSync.previousRun')}</span>
    : t('sinceLastSync.subtitle');

  function renderBody(d: SinceLastSyncResponse, n: NonNullable<SinceLastSyncResponse['net_worth']>) {
    const label = (a: SinceLastSyncAsset) => (lang === 'zh-CN' && a.name_cn ? a.name_cn : a.name);
    const names = new Map(n.assets.map((a) => [a.asset_id, label(a)]));
    const nameOf = (id: string) => names.get(id) ?? id;
    // Amounts show without decimals: a cent of rounding with no asset behind it is not a cause (B67).
    const shown = n.causes.filter((c) => Math.round(Math.abs(c.amount)) !== 0 || c.asset_count > 0 || c.reason);
    const causeNote = (c: SinceLastSyncCause) => {
      if (c.key === 'constant_value' && c.reason === 'not_recorded') return t('sinceLastSync.insuranceNotRecorded');
      if (c.key === 'trades' && n.external_money_in) {
        return t('sinceLastSync.newMoney', { amount: money.str(n.external_money_in, { decimals: 0 }) });
      }
      return null;
    };
    const f = d.forecast;
    const pct = n.change_pct == null ? null : `${n.change_pct > 0 ? '+' : ''}${n.change_pct.toFixed(2)}%`;
    const valuation = n.recorded_after != null && n.valuation_basis_after != null ? t('sinceLastSync.valuationBasis', {
      recorded: money.str(n.recorded_after, { decimals: 0 }),
      basis: money.str(n.valuation_basis_after, { decimals: 0, signed: true, signStyle: 'prefix' }),
    }) : null;
    const forecastTip = f ? (
      <>
        <div>{t('sinceLastSync.stepOrder')}</div>
        {(f.inputs_before.contribution_status !== 'available' || f.inputs_after.contribution_status !== 'available') && (
          <div data-testid="since-last-sync-contribution">{t('sinceLastSync.contributionState', {
            before: t(`sinceLastSync.contributionStatus.${f.inputs_before.contribution_status}`),
            after: t(`sinceLastSync.contributionStatus.${f.inputs_after.contribution_status}`),
          })}</div>
        )}
        {f.evaluation_currency !== money.currency && <div>{t('sinceLastSync.evaluatedIn', { currency: f.evaluation_currency })}</div>}
      </>
    ) : null;
    const years = f && (f.years_before != null && f.years_after != null
      ? t('sinceLastSync.yearsLine', { before: f.years_before.toFixed(1), after: f.years_after.toFixed(1) })
      : t('sinceLastSync.yearsUnreachable', {
          before: f.years_before != null ? f.years_before.toFixed(1) : t('sinceLastSync.notReached'),
          after: f.years_after != null ? f.years_after.toFixed(1) : t('sinceLastSync.notReached'),
        }));
    return (
      <>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
          <OpsKpi dense label={t('sinceLastSync.kpi.netWorth')}
                  value={<FxAmount value={n.change} symbol={money.symbol} testId="since-last-sync-change" />}
                  sub={pct ? t('sinceLastSync.kpi.netWorthSub', { pct, after: money.str(n.after, { decimals: 0 }) }) : undefined}
                  tip={valuation ? { label: t('sinceLastSync.valuationTip'), content: valuation } : undefined} />
          <div data-testid="since-last-sync-pnl" style={{ display: 'grid' }}>
            <OpsKpi dense label={t('sinceLastSync.kpi.pnl')}
                    value={d.pnl ? <FxAmount value={d.pnl.lifetime.change} symbol={money.symbol} />
                                 : <span style={muted}>{t('sinceLastSync.kpi.notShown')}</span>}
                    sub={d.pnl ? t('sinceLastSync.kpi.pnlSub')
                               : t(`sinceLastSync.reasons.${d.pnl_reason ?? 'no_previous_sync_snapshot'}`)} />
          </div>
          <div data-testid="since-last-sync-forecast" style={{ display: 'grid' }}>
            <OpsKpi dense label={t('sinceLastSync.kpi.forecast')}
                    value={f && f.change != null ? t('sinceLastSync.kpi.years', { value: signedYears(f.change) })
                      : <span style={muted}>{f ? years : t('sinceLastSync.kpi.notRecorded')}</span>}
                    sub={f ? <>
                          {f.change != null && <div>{years}</div>}
                          <div data-testid="since-last-sync-steps">
                            {f.steps.map((s) => `${t(`sinceLastSync.steps.${s.key}`)} ${s.change == null ? t('sinceLastSync.stepUnreachable') : signedYears(s.change)}`).join(' · ')}
                          </div>
                        </> : t(`sinceLastSync.reasons.${d.forecast_reason ?? 'forecast_not_recorded'}`)}
                    tip={forecastTip ? { label: t('sinceLastSync.forecastTip'), content: forecastTip } : undefined} />
          </div>
        </div>

        <div style={{ display: 'grid', gap: 6 }}>
          <span className="uis-eyebrow">{t('sinceLastSync.causesTitle')}</span>
          <CauseRows causes={shown} symbol={money.symbol} note={causeNote}
                     marketTip={n.not_included_note ? t('sinceLastSync.qdiiNote', { count: n.not_included_note.count }) : null} />
        </div>

        {gap && (
          <div data-testid="since-last-sync-gap">
            <Notice tone="warning">{t('sinceLastSync.gap', { amount: money.str(n.not_attributed, { decimals: 0, signed: true, signStyle: 'prefix' }) })}</Notice>
          </div>
        )}
        {n.unknown_assets.length > 0 && (
          <div data-testid="since-last-sync-unknown">
            <Notice tone="warning">{t('sinceLastSync.unknownAssets', { count: n.unknown_assets.length })}</Notice>
          </div>
        )}

        <AssetChips nw={n} nameOf={nameOf} />
        {valuation && <div data-testid="since-last-sync-valuation" style={secondary}>{valuation}</div>}
        <div style={{ margin: '0 -20px -16px' }}>
          <AssetTable assets={n.assets} symbol={money.symbol} label={label}
                      open={assetsOpen} onToggle={() => setAssetsOpen((o) => !o)}
                      showAll={showAll} onShowAll={() => setShowAll((s) => !s)} />
        </div>
      </>
    );
  }

  let body: React.ReactNode;
  if (loading && !data && !error) {
    body = <div style={secondary}>{t('sinceLastSync.loading')}</div>;
  } else if (error) {
    body = <div data-testid="since-last-sync-error"><Notice tone="danger">{t('sinceLastSync.loadError', { message: error })}</Notice></div>;
  } else if (!data || !nw) {
    body = (
      <div data-testid="since-last-sync-reason" style={secondary}>
        {t(`sinceLastSync.reasons.${data?.net_worth_reason ?? 'no_previous_sync_snapshot'}`)}
      </div>
    );
  } else {
    body = renderBody(data, nw);
  }

  return (
    <section data-testid="since-last-sync">
      <Card padding={0}>
        <CardHeader icon="compare_arrows" title={t('sinceLastSync.title')} sub={sub} right={right} />
        <div style={{ padding: '16px 20px', display: 'grid', gap: 16 }}>{body}</div>
      </Card>
    </section>
  );
};
