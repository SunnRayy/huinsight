import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  api,
  type DrilldownMetric,
  type DrilldownSurface,
  type LifetimeGainDrilldown as LifetimeGainData,
  type PerformancePeriod,
  type UnrealizedPnlDrilldown as UnrealizedPnlData,
  type XirrDrilldown as XirrData,
} from '../../src/services/api';
import { useCurrency } from '../../src/context/useCurrency';
import { servedOf } from '../../src/services/servedCurrency';
import { useMoney } from '../../src/utils/useMoney';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { ServedCnyNote } from '../ServedCnyNote';
import { ModalShell, Pill } from '../operations';
import { fmtPct, translateReason } from './drilldownFormat';
import { LifetimeGainDrilldown } from './LifetimeGainDrilldown';
import { UnrealizedPnlDrilldown } from './UnrealizedPnlDrilldown';
import { XirrDrilldown } from './XirrDrilldown';

export interface HeadlineDrilldownDrawerProps {
  metric: DrilldownMetric | null;
  period: PerformancePeriod;
  includeNonRebalanceable: boolean;
  surface?: DrilldownSurface;
  onClose: () => void;
}

type DrilldownPayload = LifetimeGainData | UnrealizedPnlData | XirrData;

export const HeadlineDrilldownDrawer: React.FC<HeadlineDrilldownDrawerProps> = ({
  metric,
  period,
  includeNonRebalanceable,
  surface = 'returns' as DrilldownSurface,
  onClose,
}) => {
  const { t } = useTranslation('performance');
  const { currency, switchEpoch } = useCurrency();
  const [data, setData] = useState<DrilldownPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [hasError, setHasError] = useState(false);
  const [bannerDismissed, setBannerDismissed] = useState(false);
  const [reloadTick, setReloadTick] = useState(0);
  const requestSeqRef = useRef(0);

  const money = useMoney(servedOf(data));

  const fetchDrilldown = useCallback(async () => {
    if (!metric) return;
    const reqId = ++requestSeqRef.current;
    setLoading(true);
    setHasError(false);
    setBannerDismissed(false);
    setData(null);
    try {
      let payload: DrilldownPayload;
      if (metric === 'lifetime_gain') {
        payload = await api.getLifetimeGainDrilldown(period, includeNonRebalanceable);
      } else if (metric === 'unrealized_pnl') {
        payload = await api.getUnrealizedPnlDrilldown(period, includeNonRebalanceable);
      } else {
        payload = await api.getXirrDrilldown(period, includeNonRebalanceable, surface);
      }
      if (requestSeqRef.current !== reqId) return;
      setData(payload);
    } catch (err) {
      if (requestSeqRef.current !== reqId) return;
      console.error('Headline drill-down fetch failed:', err);
      setData(null);
      setHasError(true);
    } finally {
      if (requestSeqRef.current === reqId) {
        setLoading(false);
      }
    }
  }, [metric, period, includeNonRebalanceable, surface]);

  useEffect(() => {
    if (!metric) {
      requestSeqRef.current += 1;
      setData(null);
      setHasError(false);
      setLoading(false);
      return;
    }
    fetchDrilldown();
    return () => {
      requestSeqRef.current += 1;
    };
  }, [metric, fetchDrilldown, reloadTick, currency, switchEpoch]);

  useEffect(() => {
    if (!metric) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [metric, onClose]);

  if (!metric) return null;

  const title = t(`drilldown.titles.${metric}`);
  let subtitle: string | undefined;
  if (data) {
    if (data.metric === 'xirr' && data.start_date && data.end_date) {
      subtitle = t('drilldown.windowMeta', { start: data.start_date, end: data.end_date });
    } else if (data.metric !== 'xirr' && data.snapshot_date) {
      subtitle = t('drilldown.snapshotMeta', { date: data.snapshot_date });
    }
  }

  const renderHeadlineBadge = () => {
    if (!data) return null;
    const reconciled = data.reconciliation.reconciled;
    let headlineDisplay: React.ReactNode;
    if (data.metric === 'lifetime_gain') {
      headlineDisplay = money.node(data.headline.lifetime_pl, data.headline.lifetime_pl_reason, { decimals: 2, signed: true });
    } else if (data.metric === 'unrealized_pnl') {
      headlineDisplay = money.node(data.headline.unrealized_pl, data.headline.unrealized_pl_reason, { decimals: 2, signed: true });
    } else {
      headlineDisplay = (
        <span className="inline-flex items-baseline gap-2">
          <span className="font-mono">{fmtPct(data.headline.xirr_pct)}</span>
          {data.headline.xirr_pct == null && data.headline.xirr_reason && (
            <span className="text-xs font-normal text-slate-500 dark:text-slate-400">
              {t('drilldown.xirr.unavailableReason', { reason: translateReason(t, data.headline.xirr_reason) })}
            </span>
          )}
        </span>
      );
    }

    const canVerify =
      data.metric === 'xirr'
        ? data.reconciliation.gain_difference != null && data.reconciliation.flow_difference != null
        : data.reconciliation.difference != null;

    const badgeTone = !canVerify ? 'neutral' : reconciled ? 'success' : 'warning';
    const badgeLabel = !canVerify
      ? t('drilldown.couldNotVerify')
      : data.metric === 'xirr'
        ? reconciled
          ? t('drilldown.xirrReconciled')
          : t('drilldown.xirrUnreconciled')
        : reconciled
          ? t('drilldown.reconciled')
          : t('drilldown.unreconciled');

    return (
      <div
        data-testid="drilldown-header-strip"
        className="mb-4 p-3 rounded-lg border border-slate-200 dark:border-border-dark bg-slate-50/70 dark:bg-surface-dark/50 flex flex-wrap items-center justify-between gap-3"
      >
        <div className="space-y-1">
          <div className="text-xl font-mono font-bold text-slate-900 dark:text-white">{headlineDisplay}</div>
          <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
            <Pill tone="primary">{t(`drilldown.periodLabels.${period}`)}</Pill>
            <Pill tone="neutral">{t(`drilldown.scope.${data.scope.key}`)}</Pill>
            {data.metric === 'lifetime_gain' && <span>{t(`drilldown.periodNotes.${data.scope.period_note}`)}</span>}
            {data.metric !== 'xirr' && <span>{t('drilldown.scope.fxConstant')}</span>}
            {money.inTerms && <span data-testid="drilldown-in-terms">{money.inTerms}</span>}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span data-testid="drilldown-reconciliation-badge">
            <Pill tone={badgeTone}>{badgeLabel}</Pill>
          </span>
        </div>
      </div>
    );
  };

  return (
    <ModalShell
      title={title}
      subtitle={subtitle}
      width={920}
      onClose={onClose}
      closeLabel={t('drilldown.close')}
      footer={
        <button
          type="button"
          onClick={onClose}
          className="px-4 py-1.5 rounded-md text-xs font-semibold border border-slate-200 dark:border-border-dark bg-white dark:bg-card-dark text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-surface-dark"
        >
          {t('drilldown.close')}
        </button>
      }
    >
      <div data-testid="headline-drilldown-drawer">
        {data && <ServedCnyNote served={money.served} />}
        {hasError && (
          <div className="space-y-2">
            {!bannerDismissed && (
              <ActionErrorBanner
                message={t('drilldown.loadError')}
                onDismiss={() => setBannerDismissed(true)}
                testId="drilldown-error"
              />
            )}
            <button
              type="button"
              data-testid="drilldown-retry"
              onClick={() => setReloadTick((n) => n + 1)}
              className="px-3 py-1.5 rounded-md text-xs font-semibold bg-primary text-white hover:bg-blue-600"
            >
              {t('drilldown.retry')}
            </button>
          </div>
        )}
        {loading && (
          <div data-testid="drilldown-loading" className="py-10 text-center text-xs text-slate-400 animate-pulse">
            {t('drilldown.loading')}
          </div>
        )}
        {!loading && !hasError && data && (
          <>
            {renderHeadlineBadge()}
            {data.metric === 'lifetime_gain' && <LifetimeGainDrilldown data={data} money={money} />}
            {data.metric === 'unrealized_pnl' && <UnrealizedPnlDrilldown data={data} money={money} />}
            {data.metric === 'xirr' && <XirrDrilldown data={data} money={money} />}
          </>
        )}
      </div>
    </ModalShell>
  );
};
