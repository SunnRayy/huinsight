/** Sections 4 & 5 of Monthly-Check Cockpit: Watch Desk + Required Decisions & Pending Verdicts. */
import React from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import type { Served } from '../../src/services/servedCurrency';
import { useMoney } from '../../src/utils/useMoney';
import { formatDate, formatPercent } from '../../src/utils/formatMoney';
import { displayAssetName } from '../../src/utils/assetDisplay';
import { Card, CardHeader, Notice, Pill } from '../operations';
import { pct2 } from '../valuation/d1Parts';
import { KPI_BOX, KPI_GRID, KPI_LABEL, KPI_VAL, LINK_STYLE, QUEUE_BOX, ROW_ITEM } from './cockpitStyles';
import type { ObligationUrgency } from '../watchers/watcherTypes';
import type { MonthlyCheckDecisionsSection, MonthlyCheckWatchersSection } from './monthlyCheckTypes';

type PillTone = 'neutral' | 'primary' | 'success' | 'warning' | 'danger';

const URGENCY_TONE: Record<ObligationUrgency, PillTone> = {
  overdue: 'danger', due_soon: 'warning', upcoming: 'primary', snoozed: 'neutral', closed: 'neutral',
};

interface Props {
  watchers: MonthlyCheckWatchersSection | null;
  decisions: MonthlyCheckDecisionsSection | null;
  served: Served;
}

export const CockpitWatchersDecisionsCards: React.FC<Props> = ({ watchers, decisions, served }) => {
  const { t } = useTranslation('reports');
  const { lang } = useLanguage();
  const money = useMoney(served);

  const watchHeaderRight = watchers ? (
    <Link to={watchers.links.watch_desk} data-testid="cockpit-link-watch-desk" style={LINK_STYLE}>
      {t('monthlyCheck.watchers.openWatchDesk')}
    </Link>
  ) : undefined;

  const decisionsHeaderRight = decisions ? (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
      <Link to={decisions.links.valuation_reviews} data-testid="cockpit-link-valuation-reviews" style={LINK_STYLE}>
        {t('monthlyCheck.decisions.openValuationReviews')}
      </Link>
      <Link to={decisions.links.loss_reviews} data-testid="cockpit-link-loss-reviews" style={LINK_STYLE}>
        {t('monthlyCheck.decisions.openLossReviews')}
      </Link>
      <Link to={decisions.links.awaiting_verdict} data-testid="cockpit-link-awaiting-verdict" style={LINK_STYLE}>
        {t('monthlyCheck.decisions.openAwaitingVerdict')}
      </Link>
    </div>
  ) : undefined;

  const recon = watchers?.earmarks_reconciliation ?? null;
  const efNotSet = recon?.emergency_fund_status === 'not_set';
  const unencNegative = recon?.unencumbered_cash != null && recon.unencumbered_cash < 0;

  return (
    <>
      {/* Section 4: Watch Desk — Deadlines, Earmarks Isolation & Theses */}
      <div data-testid="cockpit-section-watchers">
        <Card padding={0}>
          <CardHeader
            icon="schedule"
            title={t('monthlyCheck.watchers.title')}
            sub={t('monthlyCheck.watchers.subtitle')}
            right={watchHeaderRight}
          />
          <div style={{ padding: '14px 20px 18px', display: 'grid', gap: 14 }}>
            {!watchers || !recon ? (
              <Notice tone="warning">{t('monthlyCheck.sectionUnavailable')}</Notice>
            ) : (
              <>
                {/* Cash Isolation Strip */}
                <div style={{ display: 'grid', gap: 8 }} data-testid="cockpit-cash-isolation-strip">
                  <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--color-fg-3)' }}>
                    {t('monthlyCheck.watchers.cashIsolationTitle')}
                  </div>
                  <div style={KPI_GRID}>
                    <div style={KPI_BOX}>
                      <div style={KPI_LABEL}>{t('monthlyCheck.watchers.liquidCash')}</div>
                      <div style={KPI_VAL}>
                        {money.node(recon.liquid_cash_total, recon.liquid_cash_reason, { decimals: 0 })}
                      </div>
                    </div>
                    <div style={KPI_BOX}>
                      <div style={KPI_LABEL}>{t('monthlyCheck.watchers.emergencyFund')}</div>
                      <div style={KPI_VAL} data-testid="cockpit-ef-value">
                        {efNotSet ? (
                          <Link
                            to="/settings"
                            data-testid="cockpit-watchers-ef-settings-link"
                            style={{ fontSize: 12, fontWeight: 600, color: 'var(--zone-yellow-fg)', textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}
                          >
                            <span>{t('monthlyCheck.watchers.efNotSet')}</span>
                            <span style={{ fontSize: 11, color: 'var(--color-primary)' }}>{t('monthlyCheck.watchers.setEmergencyFund')}</span>
                          </Link>
                        ) : (
                          money.node(recon.emergency_fund_in_liquid, recon.emergency_fund_in_liquid_reason, { decimals: 0 })
                        )}
                      </div>
                    </div>
                    <div style={KPI_BOX}>
                      <div style={KPI_LABEL}>
                        {t('monthlyCheck.watchers.liquidEarmarks', { count: recon.active_earmarks_count })}
                      </div>
                      <div style={KPI_VAL}>
                        {money.node(recon.liquid_earmarks_total, recon.liquid_earmarks_reason, { decimals: 0 })}
                      </div>
                    </div>
                    <div style={KPI_BOX} data-testid="cockpit-unencumbered-cash">
                      <div style={KPI_LABEL}>{t('monthlyCheck.watchers.unencumberedCash')}</div>
                      <div
                        style={{
                          ...KPI_VAL,
                          color: unencNegative ? 'var(--zone-red-fg)' : 'var(--color-fg-1)',
                        }}
                      >
                        {money.node(
                          recon.unencumbered_cash,
                          recon.unencumbered_cash_reason === 'gross_ef_unset' ? null : recon.unencumbered_cash_reason,
                          { decimals: 0 },
                        )}
                      </div>
                      {recon.unencumbered_cash_reason === 'gross_ef_unset' && (
                        <div
                          data-testid="cockpit-unencumbered-caveat"
                          style={{ fontSize: 10, color: 'var(--zone-yellow-fg)', marginTop: 4 }}
                        >
                          {t('monthlyCheck.watchers.unencumberedEfUnset')}
                        </div>
                      )}
                    </div>
                  </div>
                  {recon.overlap_warnings.length > 0 && (
                    <Notice tone="warning">
                      {t('monthlyCheck.watchers.earmarkOverlapWarning', {
                        items: recon.overlap_warnings.map((w) => `${w.earmark_name} (${w.asset_id})`).join(', '),
                      })}
                    </Notice>
                  )}
                  {recon.over_allocated_assets.length > 0 && (
                    <Notice tone="danger">
                      {t('monthlyCheck.watchers.overAllocatedWarning', {
                        assets: recon.over_allocated_assets.map((a) => a.asset_id).join(', '),
                      })}
                    </Notice>
                  )}
                </div>

                {/* Urgent Obligations */}
                <div style={QUEUE_BOX}>
                  <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <strong style={{ fontSize: 12, color: 'var(--color-fg-1)' }}>
                        {t('monthlyCheck.watchers.deadlinesTitle')}
                      </strong>
                      {watchers.obligations_summary.overdue > 0 && (
                        <Pill tone="danger">
                          {t('monthlyCheck.watchers.overdueCount', { count: watchers.obligations_summary.overdue })}
                        </Pill>
                      )}
                      {watchers.obligations_summary.due_soon > 0 && (
                        <Pill tone="warning">
                          {t('monthlyCheck.watchers.dueSoonCount', { count: watchers.obligations_summary.due_soon })}
                        </Pill>
                      )}
                      <Pill tone="neutral">
                        {t('monthlyCheck.watchers.activeCount', { count: watchers.obligations_summary.active })}
                      </Pill>
                    </div>
                  </div>
                  {watchers.urgent_obligations.length === 0 ? (
                    <div style={{ fontSize: 12, color: 'var(--color-fg-4)' }}>
                      {t('monthlyCheck.watchers.noUrgentDeadlines')}
                    </div>
                  ) : (
                    <div>
                      {watchers.urgent_obligations.map((ob) => (
                        <div key={ob.id} style={ROW_ITEM}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                            <Pill tone={URGENCY_TONE[ob.urgency]}>
                              {t(`monthlyCheck.watchers.urgency.${ob.urgency}`, { defaultValue: ob.urgency })}
                            </Pill>
                            <span style={{ fontWeight: 600, color: 'var(--color-fg-1)' }}>{ob.title}</span>
                          </div>
                          <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--color-fg-3)' }}>
                            {formatDate(ob.due_date, lang)}
                            {' · '}
                            {ob.days_until_due < 0
                              ? t('monthlyCheck.watchers.daysOverdue', { days: Math.abs(ob.days_until_due) })
                              : t('monthlyCheck.watchers.daysLeft', { days: ob.days_until_due })}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {/* Theses & Exemptions summary */}
                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 10, fontSize: 12, color: 'var(--color-fg-2)' }}>
                  <span>
                    {t('monthlyCheck.watchers.thesesCoverage', {
                      covered: watchers.theses_summary.held_with_thesis,
                      total: watchers.theses_summary.held_rebalanceable_non_cash_total,
                    })}
                  </span>
                  <Pill tone={watchers.theses_summary.review_due_count > 0 ? 'warning' : 'success'}>
                    {t('monthlyCheck.watchers.thesesDueCount', { count: watchers.theses_summary.review_due_count })}
                  </Pill>
                  {watchers.expired_exemptions_count > 0 && (
                    <Pill tone="warning">
                      {t('monthlyCheck.watchers.expiredExemptions', { count: watchers.expired_exemptions_count })}
                    </Pill>
                  )}
                  {watchers.due_theses.length > 0 && (
                    <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-3)' }}>
                      {watchers.due_theses.map((th) => displayAssetName(th.asset_id, th.asset_name)).join(' · ')}
                    </span>
                  )}
                </div>
              </>
            )}
          </div>
        </Card>
      </div>

      {/* Section 5: Bidirectional Required Decisions & Pending Verdicts */}
      <div data-testid="cockpit-section-decisions">
        <Card padding={0}>
          <CardHeader
            icon="gavel"
            title={t('monthlyCheck.decisions.title')}
            sub={t('monthlyCheck.decisions.subtitle')}
            right={decisionsHeaderRight}
          />
          <div style={{ padding: '14px 20px 18px', display: 'grid', gap: 12 }}>
            {!decisions ? (
              <Notice tone="warning">{t('monthlyCheck.sectionUnavailable')}</Notice>
            ) : (
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 12 }}>
                {/* 5a. Overvalued */}
                <div style={QUEUE_BOX} data-testid="cockpit-queue-overvalued">
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                    <strong style={{ fontSize: 12, color: 'var(--color-fg-1)' }}>
                      {t('monthlyCheck.decisions.overvaluedTitle')}
                    </strong>
                    {decisions.overvalued && (
                      <Pill tone={decisions.overvalued.counts.needs_decision > 0 ? 'danger' : 'success'}>
                        {decisions.overvalued.counts.needs_decision}
                      </Pill>
                    )}
                  </div>
                  {!decisions.overvalued ? (
                    <Notice tone="warning">{t('monthlyCheck.sectionUnavailable')}</Notice>
                  ) : (
                    <>
                      {decisions.overvalued.counts.not_assessed > 0 && (
                        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 6, fontSize: 11, color: 'var(--zone-yellow-fg)' }}>
                          <span>{t('monthlyCheck.decisions.notAssessedCount', { count: decisions.overvalued.counts.not_assessed })}</span>
                          <Link to="/valuation" data-testid="cockpit-overvalued-refresh-valuation-link" style={LINK_STYLE}>
                            {t('monthlyCheck.decisions.goToValuation')}
                          </Link>
                        </div>
                      )}
                      {decisions.overvalued.items.length === 0 ? (
                        <div style={{ fontSize: 12, color: 'var(--color-fg-4)' }}>{t('monthlyCheck.decisions.clear')}</div>
                      ) : (
                        decisions.overvalued.items.map((item) => (
                          <div key={`${item.asset_id}-${item.id ?? 'pending'}`} style={ROW_ITEM}>
                            <span style={{ fontWeight: 600 }}>{displayAssetName(item.asset_id, item.asset_name)}</span>
                            <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--zone-red-fg)' }}>
                              {item.current_percentile != null ? pct2(item.current_percentile) : item.trigger_source}
                            </span>
                          </div>
                        ))
                      )}
                      <Link to={decisions.links.valuation_reviews} style={LINK_STYLE}>
                        {t('monthlyCheck.decisions.reviewOvervalued')}
                      </Link>
                    </>
                  )}
                </div>

                {/* 5b. Deep Loss */}
                <div style={QUEUE_BOX} data-testid="cockpit-queue-loss">
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                    <strong style={{ fontSize: 12, color: 'var(--color-fg-1)' }}>
                      {t('monthlyCheck.decisions.lossTitle')}
                    </strong>
                    {decisions.loss_reviews && (
                      <Pill
                        tone={
                          decisions.loss_reviews.counts.open + decisions.loss_reviews.counts.due_for_recheck > 0
                            ? 'danger'
                            : 'success'
                        }
                      >
                        {decisions.loss_reviews.counts.open + decisions.loss_reviews.counts.due_for_recheck}
                      </Pill>
                    )}
                  </div>
                  {!decisions.loss_reviews ? (
                    <Notice tone="warning">{t('monthlyCheck.sectionUnavailable')}</Notice>
                  ) : (
                    <>
                      {decisions.loss_reviews.items.length === 0 ? (
                        <div style={{ fontSize: 12, color: 'var(--color-fg-4)' }}>{t('monthlyCheck.decisions.clear')}</div>
                      ) : (
                        decisions.loss_reviews.items.map((item) => (
                          <div key={item.id} style={ROW_ITEM}>
                            <span style={{ fontWeight: 600 }}>{displayAssetName(item.asset_id, item.asset_name)}</span>
                            <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--zone-red-fg)' }}>
                              {formatPercent(item.unrealized_return_pct, { digits: 1, signed: true })}
                            </span>
                          </div>
                        ))
                      )}
                      <Link to={decisions.links.loss_reviews} style={LINK_STYLE}>
                        {t('monthlyCheck.decisions.reviewLoss')}
                      </Link>
                    </>
                  )}
                </div>

                {/* 5c. Awaiting Verdict (P7) */}
                <div style={QUEUE_BOX} data-testid="cockpit-queue-verdict">
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                    <strong style={{ fontSize: 12, color: 'var(--color-fg-1)' }}>
                      {t('monthlyCheck.decisions.verdictTitle')}
                    </strong>
                    {decisions.awaiting_verdict && (
                      <Pill tone={decisions.awaiting_verdict.counts.due_for_verdict > 0 ? 'warning' : 'success'}>
                        {t('monthlyCheck.decisions.dueCount', { count: decisions.awaiting_verdict.counts.due_for_verdict })}
                      </Pill>
                    )}
                  </div>
                  {!decisions.awaiting_verdict ? (
                    <Notice tone="warning">{t('monthlyCheck.sectionUnavailable')}</Notice>
                  ) : (
                    <>
                      {decisions.awaiting_verdict.items.length === 0 ? (
                        <div style={{ fontSize: 12, color: 'var(--color-fg-4)' }}>{t('monthlyCheck.decisions.clear')}</div>
                      ) : (
                        decisions.awaiting_verdict.items.map((item) => (
                          <div key={item.id} style={ROW_ITEM}>
                            <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                              <Pill tone={item.verdict_status === 'due' ? 'warning' : 'neutral'}>
                                {t(`monthlyCheck.decisions.verdictState.${item.verdict_status}`, {
                                  defaultValue: item.verdict_status,
                                })}
                              </Pill>
                              <span style={{ fontWeight: 600 }}>{displayAssetName(item.asset_id, item.asset_name)}</span>
                            </div>
                            <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--color-fg-3)' }}>
                              {formatDate(item.log_date, lang)}
                            </span>
                          </div>
                        ))
                      )}
                      {decisions.awaiting_verdict.truncated && (
                        <div style={{ fontSize: 11, color: 'var(--color-fg-4)' }}>
                          {t('monthlyCheck.decisions.truncatedHint')}
                        </div>
                      )}
                      <Link to={decisions.links.awaiting_verdict} style={LINK_STYLE}>
                        {t('monthlyCheck.decisions.reviewVerdicts')}
                      </Link>
                    </>
                  )}
                </div>
              </div>
            )}
          </div>
        </Card>
      </div>
    </>
  );
};
