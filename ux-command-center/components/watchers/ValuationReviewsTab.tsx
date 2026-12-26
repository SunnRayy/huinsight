import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ActionBtn, Card, CardHeader, ChipBtn, Notice, Pill } from '../operations';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { api } from '../../src/services/api';
import { useLanguage } from '../../src/context/useLanguage';
import { formatDate, formatNumber, formatPercent } from '../../src/utils/formatMoney';
import { localizedClassName } from '../../src/utils/localizedClassName';
import { ValuationRulingModal } from './ValuationRulingModal';
import type {
  ValuationReviewItem, ValuationReviewsResponse, ValuationRuling,
  ValuationRulingRequest, ValuationScanResponse,
} from './watcherTypes';

type QueueFilter = 'needs_decision' | 'ruled_active' | 'resolved' | 'all';

const STATUS_TONE: Record<ValuationReviewItem['status'], 'danger' | 'warning' | 'primary' | 'success' | 'neutral'> = {
  pending_scan: 'danger',
  open: 'danger',
  ruled: 'primary',
  resolved_cooled: 'success',
  resolved_sold: 'neutral',
};

const LIVE_TONE: Record<ValuationReviewItem['live_state'], 'danger' | 'success' | 'warning' | 'neutral'> = {
  triggered: 'danger',
  clear: 'success',
  unknown: 'warning',
  not_held: 'neutral',
};

function addDaysIso(baseIso: string, days: number): string {
  const [y, m, d] = baseIso.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

const ROW_STYLE: React.CSSProperties = {
  padding: '16px 20px',
  borderBottom: '1px solid var(--color-border-soft)',
  display: 'flex',
  flexDirection: 'column',
  gap: 8,
};

const CTA_LINK_STYLE: React.CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 4,
  padding: '5px 10px',
  borderRadius: 6,
  border: '1px solid var(--color-primary)',
  background: 'var(--color-card)',
  color: 'var(--color-primary)',
  fontSize: 11,
  fontWeight: 600,
  textDecoration: 'none',
  whiteSpace: 'nowrap',
};

export const ValuationReviewsTab: React.FC = () => {
  const { t } = useTranslation('aiAdvisor');
  const { lang } = useLanguage();
  const [filter, setFilter] = useState<QueueFilter>('needs_decision');
  const [data, setData] = useState<ValuationReviewsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);
  const [scanResult, setScanResult] = useState<ValuationScanResponse | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [rulingTarget, setRulingTarget] = useState<ValuationReviewItem | null>(null);
  const [ruling, setRuling] = useState<ValuationRuling>('hold_overvalued');
  const [rationale, setRationale] = useState('');
  const [nextReviewDate, setNextReviewDate] = useState('');
  const [recheckStep, setRecheckStep] = useState('5');
  const [submitting, setSubmitting] = useState(false);
  const [rulingError, setRulingError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await api.getValuationReviews();
      setData(res);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const handleScan = async () => {
    setScanning(true);
    setActionError(null);
    setScanResult(null);
    try {
      const res = await api.scanValuationReviews();
      setScanResult(res);
      await load();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setScanning(false);
    }
  };

  const openRuling = (item: ValuationReviewItem) => {
    const baseDate = data?.as_of ?? new Date().toISOString().slice(0, 10);
    setRulingTarget(item);
    setRuling(item.ruling ?? 'hold_overvalued');
    setRationale('');
    setNextReviewDate(addDaysIso(baseDate, 60));
    setRecheckStep(String(item.recheck_percentile_step ?? 5));
    setRulingError(null);
  };

  const handleSubmitRuling = async () => {
    if (!rulingTarget) return;
    setSubmitting(true);
    setRulingError(null);
    const body: ValuationRulingRequest = {
      ...(rulingTarget.id != null ? { review_id: rulingTarget.id } : { asset_id: rulingTarget.asset_id }),
      ruling,
      rationale: rationale.trim(),
      next_review_date: nextReviewDate || null,
      recheck_percentile_step: recheckStep === '' ? null : Number(recheckStep),
    };
    try {
      await api.submitValuationRuling(body);
      setRulingTarget(null);
      await load();
    } catch (e) {
      setRulingError(e instanceof Error ? e.message : String(e));
    } finally {
      setSubmitting(false);
    }
  };

  const filterReviews = (items: ValuationReviewItem[]): ValuationReviewItem[] => {
    if (filter === 'needs_decision') return items.filter((r) => r.needs_decision);
    if (filter === 'ruled_active') return items.filter((r) => r.status === 'ruled' && r.is_latest && !r.recheck_due && r.is_held);
    if (filter === 'resolved') {
      return items.filter(
        (r) => r.status === 'resolved_sold' || r.status === 'resolved_cooled' || (r.status === 'ruled' && (!r.is_latest || !r.is_held)),
      );
    }
    return items;
  };

  const visible = data ? filterReviews(data.reviews) : [];
  const counts = data?.counts;

  const tabs: { id: QueueFilter; label: string; count: number }[] = counts
    ? [
        { id: 'needs_decision', label: t('valuationReviews.tabs.needsDecision'), count: counts.needs_decision },
        { id: 'ruled_active', label: t('valuationReviews.tabs.ruledActive'), count: counts.ruled_active },
        { id: 'resolved', label: t('valuationReviews.tabs.resolved'), count: counts.resolved },
        { id: 'all', label: t('valuationReviews.tabs.all'), count: data.reviews.length },
      ]
    : [];

  return (
    <div data-testid="valuation-reviews-tab" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <ActionErrorBanner message={actionError} onDismiss={() => setActionError(null)} />
      {scanResult && (
        <Notice tone="info" action={<ChipBtn onClick={() => setScanResult(null)}>{t('watchDesk.close')}</ChipBtn>}>
          {t('valuationReviews.scanSummary', {
            scanned: scanResult.scanned,
            opened: scanResult.opened,
            refreshed: scanResult.refreshed,
            cooled: scanResult.resolved_cooled,
            sold: scanResult.resolved_sold,
            notAssessed: scanResult.not_assessed,
          })}
        </Notice>
      )}

      <Card padding={0}>
        <CardHeader
          icon="trending_up"
          title={t('valuationReviews.title')}
          sub={t('valuationReviews.subtitle')}
          right={
            <>
              {counts && counts.not_assessed > 0 && (
                <span data-testid="valuation-not-assessed-pill">
                  <Pill tone="neutral">{t('valuationReviews.notAssessed', { count: counts.not_assessed })}</Pill>
                </span>
              )}
              <ActionBtn variant="primary" icon="radar" disabled={scanning} onClick={handleScan}>
                {scanning ? t('valuationReviews.scanning') : t('valuationReviews.scanNow')}
              </ActionBtn>
            </>
          }
        />

        {loading ? (
          <div role="status" style={{ padding: 20, fontSize: 12, color: 'var(--color-fg-3)' }}>
            {t('watchDesk.loading')}
          </div>
        ) : loadError ? (
          <div style={{ padding: 16 }}>
            <Notice tone="danger" detail={loadError} action={<ActionBtn icon="refresh" onClick={load}>{t('watchDesk.retry')}</ActionBtn>}>
              {t('valuationReviews.loadError')}
            </Notice>
          </div>
        ) : data ? (
          <>
            {counts && counts.not_assessed > 0 && (
              <div
                data-testid="valuation-not-assessed-notice"
                style={{ padding: '12px 20px', borderBottom: '1px solid var(--color-border-soft)' }}
              >
                <Notice
                  tone="info"
                  action={
                    <Link to="/valuation" data-testid="valuation-not-assessed-cta" style={CTA_LINK_STYLE}>
                      {t('valuationReviews.goToValuation')}
                    </Link>
                  }
                >
                  {t('valuationReviews.notAssessedNotice', { count: counts.not_assessed })}
                </Notice>
              </div>
            )}

            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, padding: '12px 20px', borderBottom: '1px solid var(--color-border-soft)' }}>
              {tabs.map((tb) => (
                <ChipBtn
                  key={tb.id}
                  primary={filter === tb.id}
                  data-testid={`valuation-review-filter-${tb.id}`}
                  onClick={() => setFilter(tb.id)}
                >
                  {`${tb.label} (${tb.count})`}
                </ChipBtn>
              ))}
            </div>

            {visible.length === 0 ? (
              <div
                data-testid="valuation-reviews-empty"
                style={{ padding: '28px 24px', textAlign: 'center', fontSize: 12, color: 'var(--color-fg-3)', lineHeight: 1.6, maxWidth: 620, margin: '0 auto' }}
              >
                {t(`valuationReviews.empty.${filter}`)}
              </div>
            ) : (
              <div>
                {visible.map((item) => {
                  const key = item.id != null ? `rev-${item.id}` : `live-${item.asset_id}`;
                  const useLiveReading =
                    item.current_metric !== null || item.current_value !== null || item.current_percentile !== null;
                  const readingMetric = useLiveReading ? item.current_metric : item.trigger_metric;
                  const readingValue = useLiveReading ? item.current_value : item.trigger_value;
                  const readingPercentile = useLiveReading ? item.current_percentile : item.trigger_percentile;
                  return (
                    <div key={key} data-testid={`valuation-review-row-${item.asset_id}`} style={ROW_STYLE}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, flexWrap: 'wrap' }}>
                        <div style={{ minWidth: 0 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                            <span style={{ fontSize: 14, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                              {item.asset_name || item.asset_id}
                            </span>
                            <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--color-fg-4)' }}>
                              {item.asset_id}
                            </span>
                            {item.asset_class && (
                              <Pill tone="neutral">{localizedClassName(item.asset_class, item.asset_class_cn, lang)}</Pill>
                            )}
                            <Pill tone={item.trigger_source === 'anchor_invalidated' ? 'danger' : 'warning'}>
                              {t(`valuationReviews.trigger.${item.trigger_source}`)}
                            </Pill>
                            <Pill tone={STATUS_TONE[item.status]}>
                              {t(`valuationReviews.status.${item.status}`)}
                            </Pill>
                            <Pill tone={LIVE_TONE[item.live_state]}>
                              {t(`valuationReviews.liveState.${item.live_state}`)}
                            </Pill>
                            {item.recheck_due && item.recheck_reason && (
                              <Pill tone="warning">{t(`valuationReviews.recheckReason.${item.recheck_reason}`)}</Pill>
                            )}
                          </div>
                          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 14px', fontSize: 11, color: 'var(--color-fg-3)', marginTop: 6, fontFamily: 'var(--font-mono)' }}>
                            {readingMetric && (
                              <span>
                                {t('valuationReviews.readingLabel', {
                                  metric: readingMetric,
                                  value: formatNumber(readingValue, lang, { decimals: 2 }),
                                  pct: formatPercent(readingPercentile, { signed: false, digits: 1 }),
                                })}
                              </span>
                            )}
                            {item.ruling && (
                              <span>
                                {t('valuationReviews.rulingSummary', {
                                  ruling: t(`valuationReviews.ruling.${item.ruling}`),
                                  pct: formatPercent(item.ruled_percentile, { signed: false, digits: 1 }),
                                })}
                              </span>
                            )}
                            {item.next_review_date && (
                              <span>{t('valuationReviews.nextReviewDate', { date: formatDate(item.next_review_date, lang) })}</span>
                            )}
                          </div>
                        </div>
                        {item.needs_decision && (
                          <ActionBtn variant="primary" icon="gavel" onClick={() => openRuling(item)}>
                            {item.status === 'ruled' ? t('valuationReviews.rerule') : t('valuationReviews.recordRuling')}
                          </ActionBtn>
                        )}
                      </div>

                      {item.rationale && (
                        <div style={{ fontSize: 12, color: 'var(--color-fg-2)', padding: '8px 10px', borderRadius: 6, background: 'var(--color-bg)', border: '1px solid var(--color-border-soft)' }}>
                          <span style={{ fontWeight: 600, color: 'var(--color-fg-3)', marginRight: 6 }}>
                            {t('valuationReviews.rationalePrefix')}
                          </span>
                          {item.rationale}
                        </div>
                      )}

                      {(item.thesis_summary || item.invalidation_criteria) && (
                        <div
                          data-testid={`valuation-review-thesis-${item.asset_id}`}
                          style={{ fontSize: 11, color: 'var(--color-fg-3)', padding: '8px 10px', borderRadius: 6, background: 'var(--fill-neutral-soft)' }}
                        >
                          {item.thesis_summary && (
                            <div>
                              <strong style={{ color: 'var(--color-fg-2)' }}>{t('valuationReviews.thesisLabel')}</strong>{' '}
                              {item.thesis_summary}
                            </div>
                          )}
                          {item.invalidation_criteria && (
                            <div style={{ marginTop: 2 }}>
                              <strong style={{ color: 'var(--color-fg-2)' }}>{t('valuationReviews.invalidationLabel')}</strong>{' '}
                              {item.invalidation_criteria}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </>
        ) : null}
      </Card>

      {rulingTarget && (
        <ValuationRulingModal
          target={rulingTarget}
          ruling={ruling}
          rationale={rationale}
          nextReviewDate={nextReviewDate}
          recheckStep={recheckStep}
          submitting={submitting}
          error={rulingError}
          onRulingChange={setRuling}
          onRationaleChange={setRationale}
          onNextReviewDateChange={setNextReviewDate}
          onRecheckStepChange={setRecheckStep}
          onDismissError={() => setRulingError(null)}
          onClose={() => setRulingTarget(null)}
          onSubmit={handleSubmitRuling}
        />
      )}
    </div>
  );
};
