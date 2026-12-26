/** Section 3 of Monthly-Check Cockpit: Core Index Valuation & Anchors. */
import React from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import { useNativeMoney } from '../../src/utils/useMoney';
import { localizedClassName } from '../../src/utils/localizedClassName';
import { Card, CardHeader, Notice, Pill } from '../operations';
import { ExpiredPill, GatePill, METRIC_NAME, num2, pct2, RecheckPill, shownValue, useReadingName } from '../valuation/d1Parts';
import { CHIP_STYLE, LINK_STYLE, SUB_CARD, TD_STYLE, TH_STYLE } from './cockpitStyles';
import type { AnchorStatus, ValuationAnchor } from '../valuation/d1Types';
import type { MonthlyCheckValuationSection } from './monthlyCheckTypes';

type PillTone = 'neutral' | 'primary' | 'success' | 'warning' | 'danger';

const ANCHOR_STATUS_TONE: Record<AnchorStatus, PillTone> = {
  below_recovery: 'success', neutral: 'neutral', near_invalidation: 'warning', invalidated: 'danger',
};

function formatDcaMultiplier(mult: number | null, pausedLabel: string): string {
  if (mult == null) return '—';
  if (mult === 0) return pausedLabel;
  return `${mult}×`;
}

interface Props {
  valuation: MonthlyCheckValuationSection | null;
}

export const CockpitValuationCard: React.FC<Props> = ({ valuation }) => {
  const { t } = useTranslation('reports');
  const { lang } = useLanguage();
  const nativeMoney = useNativeMoney();
  const readingName = useReadingName();

  const renderAnchorPill = (a: ValuationAnchor) => {
    if (a.status) {
      return (
        <Pill tone={ANCHOR_STATUS_TONE[a.status]}>
          {t(`monthlyCheck.valuation.anchorStatus.${a.status}`, { defaultValue: a.status })}
        </Pill>
      );
    }
    const reasonKey = a.status_reason ? `monthlyCheck.valuation.anchorReason.${a.status_reason}` : 'monthlyCheck.valuation.anchorReason.unknown';
    return <Pill tone="neutral">{t(reasonKey, { defaultValue: a.status_reason ?? '—' })}</Pill>;
  };

  const valuationHref = valuation?.links.valuation || '/valuation';
  const hasIncompleteGate = Boolean(
    valuation && (valuation.d1.csi.some((r) => r.veto_gate === 'incomplete') || valuation.d1.hsi.veto_gate === 'incomplete'),
  );

  const valHeaderRight = valuation ? (
    <Link to={valuationHref} data-testid="cockpit-link-valuation" style={LINK_STYLE}>
      {t('monthlyCheck.valuation.openValuation')}
    </Link>
  ) : undefined;

  return (
    <div data-testid="cockpit-section-valuation">
      <Card padding={0}>
        <CardHeader
          icon="monitoring"
          title={t('monthlyCheck.valuation.title')}
          sub={t('monthlyCheck.valuation.subtitle')}
          right={valHeaderRight}
        />
        <div style={{ padding: '14px 20px 18px', display: 'grid', gap: 14 }}>
          {!valuation ? (
            <Notice tone="warning">{t('monthlyCheck.sectionUnavailable')}</Notice>
          ) : (
            <>
              {hasIncompleteGate && (
                <div data-testid="cockpit-valuation-incomplete-notice">
                  <Notice
                    tone="warning"
                    action={
                      <Link to={valuationHref} data-testid="cockpit-valuation-incomplete-cta" style={LINK_STYLE}>
                        {t('monthlyCheck.valuation.goToValuation')}
                      </Link>
                    }
                  >
                    {t('monthlyCheck.valuation.incompleteGateHint')}
                  </Notice>
                </div>
              )}

              {/* CSI 5-row summary */}
              {valuation.d1.csi.length === 0 ? (
                <div
                  data-testid="cockpit-valuation-empty"
                  style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 10, fontSize: 12, color: 'var(--color-fg-4)' }}
                >
                  <span>{t('monthlyCheck.valuation.emptyIndexes')}</span>
                  <Link to={valuationHref} data-testid="cockpit-valuation-empty-cta" style={LINK_STYLE}>
                    {t('monthlyCheck.valuation.goToValuation')}
                  </Link>
                </div>
              ) : (
                <div style={{ overflowX: 'auto' }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                    <thead>
                      <tr>
                        <th style={TH_STYLE}>{t('monthlyCheck.valuation.colIndex')}</th>
                        <th style={{ ...TH_STYLE, textAlign: 'right' }}>{t('monthlyCheck.valuation.colPctile')}</th>
                        <th style={TH_STYLE}>{t('monthlyCheck.valuation.colGate')}</th>
                        <th style={{ ...TH_STYLE, textAlign: 'right' }}>{t('monthlyCheck.valuation.colDca')}</th>
                        <th style={TH_STYLE}>{t('monthlyCheck.valuation.colFlags')}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {valuation.d1.csi.map((row) => {
                        const shown = shownValue(row);
                        return (
                          <tr key={row.series_key}>
                            <td style={{ ...TD_STYLE, fontWeight: 600 }}>
                              {localizedClassName(row.name, row.name_cn, lang)}
                              <span style={{ marginLeft: 6, fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-4)' }}>
                                {row.code}
                              </span>
                            </td>
                            <td style={{ ...TD_STYLE, textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                              {shown ? pct2(shown.value.percentile) : '—'}
                            </td>
                            <td style={TD_STYLE}>
                              <GatePill gate={row.veto_gate} />
                            </td>
                            <td style={{ ...TD_STYLE, textAlign: 'right', fontFamily: 'var(--font-mono)', fontWeight: 600 }}>
                              {formatDcaMultiplier(row.dca_multiplier, t('monthlyCheck.valuation.dcaPausedShort'))}
                            </td>
                            <td style={TD_STYLE}>
                              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                                <RecheckPill row={row} nearPp={valuation.d1.method.near_pp} />
                                {shown && <ExpiredPill value={shown.value} />}
                                {row.is_manual && <Pill tone="primary">{t('monthlyCheck.valuation.manualBadge')}</Pill>}
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}

              {/* Hang Seng Dual-Source Gate & DCA Pause */}
              <div style={SUB_CARD} data-testid="cockpit-hsi-block">
                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <strong style={{ fontSize: 12, color: 'var(--color-fg-1)' }}>
                      {t('monthlyCheck.valuation.hsiTitle')}
                    </strong>
                    <GatePill gate={valuation.d1.hsi.veto_gate} />
                    <Pill
                      tone={
                        valuation.d1.hsi.dca_pause === true
                          ? 'danger'
                          : valuation.d1.hsi.dca_pause === false
                            ? 'success'
                            : 'neutral'
                      }
                    >
                      {valuation.d1.hsi.dca_pause === true
                        ? t('monthlyCheck.valuation.hsiPauseYes')
                        : valuation.d1.hsi.dca_pause === false
                          ? t('monthlyCheck.valuation.hsiPauseNo')
                          : t('monthlyCheck.valuation.hsiPauseUnknown')}
                    </Pill>
                  </div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                    {valuation.d1.hsi.sources.map((src) => {
                      const sv = shownValue(src);
                      return (
                        <span key={src.series_key} style={CHIP_STYLE}>
                          <span>{readingName(src)}</span>
                          <strong style={{ fontFamily: 'var(--font-mono)' }}>
                            {sv ? pct2(sv.value.percentile) : '—'}
                          </strong>
                          <RecheckPill row={src} nearPp={valuation.d1.method.near_pp} />
                        </span>
                      );
                    })}
                  </div>
                </div>
              </div>

              {/* Valuation Anchors (native currency listing prices) */}
              {valuation.anchors.length > 0 && (
                <div style={{ display: 'grid', gap: 6 }} data-testid="cockpit-valuation-anchors">
                  <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--color-fg-3)' }}>
                    {t('monthlyCheck.valuation.anchorsTitle', { count: valuation.anchors.length })}
                  </div>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                    {valuation.anchors.map((a) => (
                      <div key={`${a.ticker}-${a.metric}`} style={CHIP_STYLE}>
                        <strong style={{ fontFamily: 'var(--font-mono)', color: 'var(--color-fg-1)' }}>{a.ticker}</strong>
                        <span>{METRIC_NAME[a.metric]}</span>
                        <span style={{ fontFamily: 'var(--font-mono)' }}>{num2(a.current_value, lang)}</span>
                        <span className="money-value" style={{ fontFamily: 'var(--font-mono)', color: 'var(--color-fg-3)' }}>
                          {nativeMoney(a.price, a.price_currency, { decimals: 2 })}
                        </span>
                        {a.invalidation?.target_price != null && (
                          <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--color-fg-4)' }}>
                            {t('monthlyCheck.valuation.anchorLinePrice', {
                              price: nativeMoney(a.invalidation.target_price, a.price_currency, { decimals: 2 }),
                            })}
                          </span>
                        )}
                        {renderAnchorPill(a)}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </Card>
    </div>
  );
};
