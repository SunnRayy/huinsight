/** Section 2 of Monthly-Check Cockpit: Ratio Lights, Investable Denominator & Allocation Alignment. */
import React from 'react';
import { Link } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import type { Served } from '../../src/services/servedCurrency';
import { useMoney } from '../../src/utils/useMoney';
import { formatDate, formatPercent } from '../../src/utils/formatMoney';
import { localizedClassName } from '../../src/utils/localizedClassName';
import { Card, CardHeader, Notice, Pill } from '../operations';
import { pct2 } from '../valuation/d1Parts';
import { CHIP_STYLE, LINK_STYLE, SUB_CARD } from './cockpitStyles';
import type { RatioBandStatus, RatioGroupEvaluation } from '../ratio/ratioTypes';
import type { MonthlyCheckRatioSection } from './monthlyCheckTypes';

type PillTone = 'neutral' | 'primary' | 'success' | 'warning' | 'danger';

const RATIO_STATUS_TONE: Record<RatioBandStatus, PillTone> = {
  exception_low: 'danger', exception_high: 'danger', buy: 'primary', reduce: 'warning', hold: 'success', unknown: 'neutral',
};
const MONEY_SPAN = <span className="money-value" />;

function hasFraction(value: number | null | undefined): boolean {
  return value != null && Math.abs(value - Math.round(value)) > 1e-6;
}

interface Props {
  ratio: MonthlyCheckRatioSection | null;
  served: Served;
}

export const CockpitRatioCard: React.FC<Props> = ({ ratio, served }) => {
  const { t } = useTranslation('reports');
  const { lang } = useLanguage();
  const money = useMoney(served);

  const fmtMoney = (v: number | null | undefined) => (v == null ? '—' : money.str(v, { decimals: 2 }));
  const fmtStepMoney = (v: number | null | undefined, step?: number | null) => {
    if (v == null) return '—';
    const decimals = hasFraction(v) || hasFraction(step) ? 2 : 0;
    return money.str(v, { decimals });
  };
  const ratioReason = (code: string | null | undefined) =>
    code ? t(`ratio.reason.${code}`, { defaultValue: code }) : '';

  const renderRatioAction = (g: RatioGroupEvaluation) => {
    if (g.status === 'unknown') {
      return (
        <div style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>
          {t('ratio.statusUnknownReason', { reason: ratioReason(g.status_reason ?? g.current_pct_reason) })}
        </div>
      );
    }
    if (g.status === 'hold') {
      return <div style={{ fontSize: 11, color: 'var(--zone-green-fg)' }}>{t('ratio.actionHold')}</div>;
    }
    if (g.action_reason === 'below_rounding_step') {
      return (
        <div style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>
          <Trans t={t} i18nKey="ratio.belowRoundingStep" values={{ raw: fmtMoney(g.raw_action_amount), step: fmtStepMoney(g.rounding_step) }} components={{ raw: MONEY_SPAN, step: MONEY_SPAN }} />
        </div>
      );
    }
    const pctStr = g.action_target_pct != null ? `${g.action_target_pct.toFixed(2)}%` : '—';
    const actionKey = g.action_direction === 'buy'
      ? (g.requires_exception_review ? 'ratio.actionBuyRef' : 'ratio.actionBuy')
      : (g.requires_exception_review ? 'ratio.actionReduceRef' : 'ratio.actionReduce');
    return (
      <div style={{ fontSize: 11, color: 'var(--color-fg-2)' }}>
        <Trans t={t} i18nKey={actionKey} values={{ amount: fmtStepMoney(g.action_amount, g.rounding_step), pct: pctStr }} components={{ amount: MONEY_SPAN }} />
      </div>
    );
  };

  const settingsHref = ratio?.links.settings || '/settings';
  const ratioHeaderRight = ratio ? (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
      <Link to={ratio.links.compass} data-testid="cockpit-link-compass" style={LINK_STYLE}>
        {t('monthlyCheck.ratio.openAllocation')}
      </Link>
      <Link to={ratio.links.alignment} data-testid="cockpit-link-alignment" style={LINK_STYLE}>
        {t('monthlyCheck.ratio.openAlignment')}
      </Link>
      <Link to={settingsHref} data-testid="cockpit-link-settings" style={LINK_STYLE}>
        {t('monthlyCheck.ratio.openSettings')}
      </Link>
    </div>
  ) : undefined;

  return (
    <div data-testid="cockpit-section-ratio">
      <Card padding={0}>
        <CardHeader
          icon="tune"
          title={t('monthlyCheck.ratio.title')}
          sub={t('monthlyCheck.ratio.subtitle')}
          right={ratioHeaderRight}
        />
        <div style={{ padding: '14px 20px 18px', display: 'grid', gap: 12 }}>
          {!ratio ? (
            <Notice tone="warning">{t('monthlyCheck.sectionUnavailable')}</Notice>
          ) : (
            <>
              {/* Denominator */}
              {ratio.status.denominator.basis === 'unavailable' || ratio.status.denominator.effective_denominator == null ? (
                <Notice
                  tone="danger"
                  action={
                    <Link to={settingsHref} data-testid="cockpit-denom-unavailable-cta" style={LINK_STYLE}>
                      {t('monthlyCheck.ratio.goToSettings')}
                    </Link>
                  }
                >
                  {t('ratio.denominatorUnavailable', {
                    reason: ratioReason(
                      ratio.status.denominator.effective_denominator_reason ?? ratio.status.denominator.emergency_fund_reason,
                    ),
                  })}
                </Notice>
              ) : ratio.status.denominator.emergency_fund_status === 'not_set' ? (
                <Notice
                  tone="warning"
                  action={
                    <Link to={settingsHref} data-testid="cockpit-ef-unset-cta" style={LINK_STYLE}>
                      {t('monthlyCheck.ratio.setEmergencyFund')}
                    </Link>
                  }
                >
                  <Trans t={t} i18nKey="ratio.emergencyFundNotSet" values={{ gross: fmtMoney(ratio.status.denominator.investable_net_worth) }} components={{ money: MONEY_SPAN }} />
                </Notice>
              ) : (
                <div data-testid="cockpit-ratio-denominator" style={{ fontSize: 12, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-2)' }}>
                  <Trans
                    t={t}
                    i18nKey="ratio.denominatorEquation"
                    values={{ denom: fmtMoney(ratio.status.denominator.effective_denominator), investable: fmtMoney(ratio.status.denominator.investable_net_worth), ef: fmtMoney(ratio.status.denominator.emergency_fund_amount) }}
                    components={{ denom: MONEY_SPAN, investable: MONEY_SPAN, ef: MONEY_SPAN }}
                  />
                </div>
              )}

              {ratio.status.overlap_warnings.length > 0 && (
                <Notice tone="warning">
                  {t('ratio.overlapWarning', {
                    items: ratio.status.overlap_warnings.map((w) => `${w.asset_id} (${w.group_keys.join(', ')})`).join('; '),
                  })}
                </Notice>
              )}

              {/* Ratio Groups */}
              {ratio.status.groups.length === 0 ? (
                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 10, fontSize: 12, color: 'var(--color-fg-4)' }}>
                  <span>{t('ratio.emptyGroups')}</span>
                  <Link to={settingsHref} data-testid="cockpit-empty-groups-cta" style={LINK_STYLE}>
                    {t('monthlyCheck.ratio.configureGroups')}
                  </Link>
                </div>
              ) : (
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 10 }}>
                  {ratio.status.groups.map((g) => (
                    <div key={g.group_key} style={SUB_CARD} data-testid={`cockpit-ratio-group-${g.group_key}`}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                        <span style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                          {lang === 'zh-CN' && g.name_cn ? g.name_cn : g.name}
                        </span>
                        <Pill tone={RATIO_STATUS_TONE[g.status]}>{t(`ratio.status.${g.status}`)}</Pill>
                      </div>
                      <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 8 }}>
                        <span style={{ fontFamily: 'var(--font-mono)', fontSize: 16, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                          {g.current_pct != null ? pct2(g.current_pct) : '—'}
                        </span>
                        <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-3)' }}>
                          {t('ratio.targetBandSummary', {
                            target: g.target_pct.toFixed(2),
                            buy: g.buy_below_pct.toFixed(2),
                            sell: g.sell_above_pct.toFixed(2),
                          })}
                        </span>
                      </div>
                      {renderRatioAction(g)}
                    </div>
                  ))}
                </div>
              )}

              {/* Allocation alignment & By-Design deviations */}
              <div style={{ display: 'grid', gap: 8, paddingTop: 6, borderTop: '1px solid var(--color-border-soft)' }}>
                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--color-fg-2)' }}>
                  <strong>{t('monthlyCheck.ratio.alignmentLabel')}</strong>
                  {ratio.allocation_summary.risk_profile_name && (
                    <Pill tone="neutral">{ratio.allocation_summary.risk_profile_name}</Pill>
                  )}
                  {ratio.allocation_summary.drifting_count == null ? (
                    <>
                      <Pill tone="warning">{t('monthlyCheck.ratio.noTargets')}</Pill>
                      <Link to="/risk-profiles" data-testid="cockpit-no-targets-cta" style={LINK_STYLE}>
                        {t('monthlyCheck.ratio.setTargets')}
                      </Link>
                    </>
                  ) : ratio.allocation_summary.unexempted_drifting_classes.length === 0 ? (
                    <Pill tone="success">{t('monthlyCheck.ratio.allAligned')}</Pill>
                  ) : (
                    ratio.allocation_summary.unexempted_drifting_classes.map((cls) => (
                      <span key={cls.class_name} style={CHIP_STYLE}>
                        <span>{localizedClassName(cls.class_name, cls.class_name_cn, lang)}</span>
                        <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, color: 'var(--zone-yellow-fg)' }}>
                          {formatPercent(cls.drift_pct, { digits: 1, signed: true })}
                        </span>
                      </span>
                    ))
                  )}
                </div>

                {ratio.allocation_summary.by_design_deviations.length > 0 && (
                  <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6 }} data-testid="cockpit-by-design-chips">
                    <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-fg-3)' }}>
                      {t('monthlyCheck.ratio.byDesignLabel', { count: ratio.allocation_summary.by_design_deviations.length })}
                    </span>
                    {ratio.allocation_summary.by_design_deviations.map((dev) => (
                      <span key={`${dev.class_name}-${dev.reason_code}`} style={CHIP_STYLE}>
                        <span>{localizedClassName(dev.class_name, dev.class_name_cn, lang)}</span>
                        {dev.drift_pct != null && (
                          <span style={{ fontFamily: 'var(--font-mono)' }}>
                            {formatPercent(dev.drift_pct, { digits: 1, signed: true })}
                          </span>
                        )}
                        <span style={{ color: 'var(--color-fg-3)' }}>{dev.reason_note}</span>
                        {dev.expires_on && (
                          <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--color-fg-4)' }}>
                            {t('monthlyCheck.ratio.expiresOn', { date: formatDate(dev.expires_on, lang) })}
                          </span>
                        )}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </Card>
    </div>
  );
};
