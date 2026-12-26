/** Compass Ratio Management Bar (docs/api-specs/ratio-management.md, Sections B & D). */
import React, { useCallback, useEffect, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { api } from '../../src/services/api';
import { useCurrency } from '../../src/context/useCurrency';
import { useLanguage } from '../../src/context/useLanguage';
import { usePortfolioFilter } from '../../src/context/usePortfolioFilter';
import { servedOf } from '../../src/services/servedCurrency';
import { useMoney } from '../../src/utils/useMoney';
import { ActionBtn, Card, CardHeader, Disclosure, Notice, Pill } from '../operations';
import { RatioBandVisual } from './RatioBandVisual';
import { RatioConfigModal } from './RatioConfigModal';
import type { RatioBandStatus, RatioGroupEvaluation, RatioManagementStatus } from './ratioTypes';

type PillTone = 'neutral' | 'primary' | 'success' | 'warning' | 'danger';

const STATUS_TONE: Record<RatioBandStatus, PillTone> = {
  exception_low: 'danger',
  exception_high: 'danger',
  buy: 'primary',
  reduce: 'warning',
  hold: 'success',
  unknown: 'neutral',
};

const captionStyle: React.CSSProperties = { fontSize: 11, color: 'var(--color-fg-3)' };
const monoVal: React.CSSProperties = { fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: 20, color: 'var(--color-fg-1)' };
const moneySpan = <span className="money-value" />;

function hasFraction(value: number | null | undefined): boolean {
  return value != null && Math.abs(value - Math.round(value)) > 1e-6;
}

export function RatioManagementBar() {
  const { t } = useTranslation('reports');
  const { lang } = useLanguage();
  const { currency } = useCurrency();
  const { includeNonRebalanceable } = usePortfolioFilter();
  const [data, setData] = useState<RatioManagementStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [configOpen, setConfigOpen] = useState(false);
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({});

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.getRatioManagementStatus();
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : t('ratio.errors.loadStatus'));
    } finally {
      setLoading(false);
    }
  }, [t]);

  useEffect(() => { void load(); }, [load, currency]);

  const money = useMoney(servedOf(data));
  const fmtMoney = (v: number | null | undefined) => (v == null ? '—' : money.str(v, { decimals: 2 }));
  const fmtStepMoney = (v: number | null | undefined, step?: number | null) => {
    if (v == null) return '—';
    const decimals = hasFraction(v) || hasFraction(step) ? 2 : 0;
    return money.str(v, { decimals });
  };

  const reasonText = (code: string | null | undefined) =>
    code ? t(`ratio.reason.${code}`, { defaultValue: code }) : '';

  const groupLabel = (g: RatioGroupEvaluation) => (lang === 'zh-CN' && g.name_cn ? g.name_cn : g.name);
  const toggleGroup = (key: string) => setOpenGroups((prev) => ({ ...prev, [key]: !prev[key] }));

  const renderDenominatorLine = (status: RatioManagementStatus) => {
    const d = status.denominator;
    if (d.effective_denominator == null) {
      return (
        <Notice tone="danger" action={<ActionBtn onClick={() => setConfigOpen(true)}>{t('ratio.configure')}</ActionBtn>}>
          {t('ratio.denominatorUnavailable', { reason: reasonText(d.effective_denominator_reason ?? d.emergency_fund_reason) })}
        </Notice>
      );
    }
    if (d.emergency_fund_status === 'not_set') {
      return (
        <Notice tone="warning" action={<ActionBtn onClick={() => setConfigOpen(true)}>{t('ratio.setEmergencyFund')}</ActionBtn>}>
          <Trans
            t={t}
            i18nKey="ratio.emergencyFundNotSet"
            values={{ gross: fmtMoney(d.investable_net_worth) }}
            components={{ money: moneySpan }}
          />
        </Notice>
      );
    }
    return (
      <div style={{ display: 'grid', gap: 8 }}>
        <div
          data-testid="ratio-denominator-strip"
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            gap: '4px 12px',
            fontSize: 12,
            color: 'var(--color-fg-2)',
            fontFamily: 'var(--font-mono)',
          }}
        >
          <span>
            <Trans
              t={t}
              i18nKey="ratio.denominatorEquation"
              values={{
                denom: fmtMoney(d.effective_denominator),
                investable: fmtMoney(d.investable_net_worth),
                ef: fmtMoney(d.emergency_fund_amount),
              }}
              components={{ denom: moneySpan, investable: moneySpan, ef: moneySpan }}
            />
          </span>
          <span style={captionStyle}>
            {t(includeNonRebalanceable ? 'ratio.denominatorNoteWithIlliquid' : 'ratio.denominatorNote')}
          </span>
        </div>
        {d.emergency_fund_status === 'partial' && (
          <Notice tone="warning">
            {t('ratio.emergencyFundPartial', { assets: d.emergency_fund_unmatched_asset_ids.join(', ') })}
          </Notice>
        )}
      </div>
    );
  };

  const renderActionLine = (g: RatioGroupEvaluation) => {
    if (g.status === 'unknown') {
      return (
        <div style={{ fontSize: 12, color: 'var(--color-fg-3)' }}>
          {t('ratio.statusUnknownReason', { reason: reasonText(g.status_reason ?? g.current_pct_reason) })}
        </div>
      );
    }
    if (g.status === 'hold') {
      return <div style={{ fontSize: 12, color: 'var(--color-success)' }}>{t('ratio.actionHold')}</div>;
    }
    const pctStr = g.action_target_pct != null ? `${g.action_target_pct.toFixed(2)}%` : '—';
    const isException = g.requires_exception_review;
    const isBelowStep = g.action_reason === 'below_rounding_step';

    if (isBelowStep) {
      return (
        <div style={{ display: 'grid', gap: 2 }}>
          {isException && (
            <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-danger)' }}>
              {t('ratio.exceptionFirst')}
            </div>
          )}
          <div style={{ fontSize: 12, color: 'var(--color-fg-2)' }}>
            <Trans
              t={t}
              i18nKey="ratio.belowRoundingStep"
              values={{ raw: fmtMoney(g.raw_action_amount), step: fmtStepMoney(g.rounding_step) }}
              components={{ raw: moneySpan, step: moneySpan }}
            />
          </div>
        </div>
      );
    }

    const actionKey = g.action_direction === 'buy'
      ? (isException ? 'ratio.actionBuyRef' : 'ratio.actionBuy')
      : (isException ? 'ratio.actionReduceRef' : 'ratio.actionReduce');

    return (
      <div style={{ display: 'grid', gap: 2 }}>
        {isException && (
          <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-danger)' }}>
            {t('ratio.exceptionFirst')}
          </div>
        )}
        <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-fg-1)' }}>
          <Trans
            t={t}
            i18nKey={actionKey}
            values={{ amount: fmtStepMoney(g.action_amount, g.rounding_step), pct: pctStr }}
            components={{ amount: moneySpan }}
          />
        </div>
        <div style={captionStyle}>
          <Trans
            t={t}
            i18nKey="ratio.exactGapNote"
            values={{ raw: fmtMoney(g.raw_action_amount) }}
            components={{ raw: moneySpan }}
          />
        </div>
      </div>
    );
  };

  return (
    <div data-testid="ratio-management-bar">
      <Card padding={0}>
        <CardHeader
          icon="tune"
          title={t('ratio.title')}
          sub={t('ratio.subtitle')}
          right={(
            <ActionBtn icon="settings" onClick={() => setConfigOpen(true)}>
              {t('ratio.configure')}
            </ActionBtn>
          )}
        />

        <div style={{ padding: '14px 20px 18px', display: 'grid', gap: 14 }}>
          {loading && !data && <div style={captionStyle}>{t('ratio.loading')}</div>}

          {error && (
            <Notice tone="danger" action={<ActionBtn onClick={load}>{t('ratio.retry')}</ActionBtn>}>
              {error}
            </Notice>
          )}

          {data && (
            <>
              {renderDenominatorLine(data)}

              {data.overlap_warnings.length > 0 && (
                <Notice tone="warning">
                  {t('ratio.overlapWarning', {
                    items: data.overlap_warnings.map((w) => `${w.asset_id} (${w.group_keys.join(', ')})`).join('; '),
                  })}
                </Notice>
              )}

              {data.groups.length === 0 ? (
                <div
                  data-testid="ratio-empty"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 12,
                    padding: '10px 12px',
                    borderRadius: 8,
                    border: '1px dashed var(--color-border)',
                    fontSize: 12,
                    color: 'var(--color-fg-3)',
                  }}
                >
                  <span>{t('ratio.emptyGroups')}</span>
                  <ActionBtn icon="add" onClick={() => setConfigOpen(true)}>{t('ratio.editor.addGroup')}</ActionBtn>
                </div>
              ) : (
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(340px, 100%), 1fr))', gap: 12 }}>
                  {data.groups.map((g) => {
                    const isOpen = !!openGroups[g.group_key];
                    return (
                      <React.Fragment key={g.group_key}>
                        <Card padding={14} style={{ boxShadow: 'none' }}>
                          <div data-testid={`ratio-group-${g.group_key}`} style={{ display: 'grid', gap: 10 }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                                <span style={{ fontSize: 14, fontWeight: 700, color: 'var(--color-fg-1)' }}>{groupLabel(g)}</span>
                                <Pill>{g.matched_assets.length}</Pill>
                              </div>
                              <Pill tone={STATUS_TONE[g.status]}>{t(`ratio.status.${g.status}`)}</Pill>
                            </div>

                            <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
                              <span data-testid={`ratio-pct-${g.group_key}`} style={monoVal}>
                                {g.current_pct != null ? `${g.current_pct.toFixed(2)}%` : '—'}
                              </span>
                              <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-3)' }}>
                                {t('ratio.targetBandSummary', {
                                  target: g.target_pct.toFixed(2),
                                  buy: g.buy_below_pct.toFixed(2),
                                  sell: g.sell_above_pct.toFixed(2),
                                })}
                              </span>
                            </div>

                            <RatioBandVisual
                              currentPct={g.current_pct}
                              targetPct={g.target_pct}
                              buyBelowPct={g.buy_below_pct}
                              sellAbovePct={g.sell_above_pct}
                              exceptionLowPct={g.exception_low_pct}
                              exceptionHighPct={g.exception_high_pct}
                              status={g.status}
                            />

                            {renderActionLine(g)}

                            {g.funding_source_note && (
                              <div style={captionStyle}>
                                {t('ratio.fundingSourceLine', { note: g.funding_source_note })}
                              </div>
                            )}

                            <div>
                              <Disclosure
                                open={isOpen}
                                onToggle={() => toggleGroup(g.group_key)}
                                testId={`ratio-matched-toggle-${g.group_key}`}
                                style={{ padding: '4px 0 0' }}
                                label={t('ratio.matchedAssetsLabel', { count: g.matched_assets.length })}
                                extra={(
                                  <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-3)' }}>
                                    · <span className="money-value">{fmtMoney(g.group_value)}</span>
                                  </span>
                                )}
                              />
                              {isOpen && (
                                <div data-testid={`ratio-matched-panel-${g.group_key}`} style={{ display: 'grid', gap: 4, paddingTop: 6, fontSize: 11 }}>
                                  {g.matched_assets.map((a) => (
                                    <div
                                      key={a.asset_id}
                                      style={{
                                        display: 'flex',
                                        justifyContent: 'space-between',
                                        gap: 8,
                                        fontFamily: 'var(--font-mono)',
                                        color: 'var(--color-fg-2)',
                                      }}
                                    >
                                      <span>{a.asset_name} ({a.asset_id})</span>
                                      <span>
                                        <span className="money-value">{fmtMoney(a.market_value)}</span>
                                        {' · '}
                                        {a.share_pct != null ? `${a.share_pct.toFixed(2)}%` : '—'}
                                      </span>
                                    </div>
                                  ))}
                                  {g.oldest_snapshot_date && (
                                    <div style={captionStyle}>
                                      {t('ratio.oldestSnapshot', { date: g.oldest_snapshot_date })}
                                    </div>
                                  )}
                                  {g.excluded_emergency_fund_asset_ids.length > 0 && (
                                    <div style={{ color: 'var(--color-warning)' }}>
                                      {t('ratio.excludedEf', { assets: g.excluded_emergency_fund_asset_ids.join(', ') })}
                                    </div>
                                  )}
                                  {g.excluded_non_rebalanceable_asset_ids.length > 0 && (
                                    <div style={{ color: 'var(--color-warning)' }}>
                                      {t('ratio.excludedIlliquid', { assets: g.excluded_non_rebalanceable_asset_ids.join(', ') })}
                                    </div>
                                  )}
                                  {g.invalid_match_references.length > 0 && (
                                    <div style={{ color: 'var(--color-danger)' }}>
                                      {t('ratio.invalidRefs', { refs: g.invalid_match_references.join(', ') })}
                                    </div>
                                  )}
                                </div>
                              )}
                            </div>
                          </div>
                        </Card>
                      </React.Fragment>
                    );
                  })}
                </div>
              )}
            </>
          )}
        </div>
      </Card>

      {configOpen && (
        <RatioConfigModal
          onClose={() => setConfigOpen(false)}
          onChanged={() => { void load(); }}
        />
      )}
    </div>
  );
}
