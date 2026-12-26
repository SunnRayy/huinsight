import React, { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ChipBtn, ActionBtn, Icon, Notice, Pill } from '../operations';
import { api } from '../../src/services/api';
import { StrategyImportDeskModal } from '../memo-import/StrategyImportDeskModal';
import { ObligationsSection } from './ObligationsSection';
import { CashEarmarksSection } from './CashEarmarksSection';
import { AssetThesesSection } from './AssetThesesSection';
import { DeviationExemptionsSection } from './DeviationExemptionsSection';
import type { WatchDeskSection } from './watcherTypes';

const SECTIONS: readonly { id: WatchDeskSection; icon: string }[] = [
  { id: 'obligations', icon: 'event_upcoming' },
  { id: 'earmarks', icon: 'savings' },
  { id: 'theses', icon: 'menu_book' },
  { id: 'exemptions', icon: 'verified_user' },
];

const VALID_SECTIONS = new Set<string>(SECTIONS.map((s) => s.id));
const GUIDE_DISMISSED_KEY = 'uis.watchDesk.guideDismissed.v1';

function readGuideDismissed(): boolean {
  try {
    return localStorage.getItem(GUIDE_DISMISSED_KEY) === 'true';
  } catch {
    return false;
  }
}

interface SummaryCounts {
  overdueObligations: number | null;
  dueSoonObligations: number | null;
  activeObligations: number | null;
  activeEarmarks: number | null;
  reviewDueTheses: number | null;
  heldWithThesis: number | null;
  eligibleThesesTotal: number | null;
  activeExemptions: number | null;
  expiredExemptions: number | null;
}

const EMPTY_COUNTS: SummaryCounts = {
  overdueObligations: null,
  dueSoonObligations: null,
  activeObligations: null,
  activeEarmarks: null,
  reviewDueTheses: null,
  heldWithThesis: null,
  eligibleThesesTotal: null,
  activeExemptions: null,
  expiredExemptions: null,
};

const SUMMARY_GRID: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))',
  gap: 12,
};

export const WatchDeskTab: React.FC = () => {
  const { t } = useTranslation('aiAdvisor');
  const [params, setParams] = useSearchParams();
  const rawSection = params.get('section');
  const section: WatchDeskSection =
    rawSection && VALID_SECTIONS.has(rawSection) ? (rawSection as WatchDeskSection) : 'obligations';

  const [counts, setCounts] = useState<SummaryCounts>(EMPTY_COUNTS);
  const [guideDismissed, setGuideDismissed] = useState<boolean>(readGuideDismissed);
  const [importOpen, setImportOpen] = useState(false);
  const [pendingImportCount, setPendingImportCount] = useState(0);

  const loadPendingImports = useCallback(async (isActive?: () => boolean) => {
    const fn = (api as { listProposalBatches?: (status?: string) => Promise<{ pending_count?: number }> })?.listProposalBatches;
    if (typeof fn !== 'function') return;
    try {
      const res = await fn('pending_review');
      if (isActive && !isActive()) return;
      const next = typeof res?.pending_count === 'number' ? res.pending_count : 0;
      setPendingImportCount((prev) => (prev === next ? prev : next));
    } catch {
      // Silent fallback when memo-import endpoint is unmocked or unavailable.
    }
  }, []);

  useEffect(() => {
    let active = true;
    void loadPendingImports(() => active);
    return () => { active = false; };
  }, [loadPendingImports]);

  const dismissGuide = () => {
    setGuideDismissed(true);
    try {
      localStorage.setItem(GUIDE_DISMISSED_KEY, 'true');
    } catch {
      // Ignore storage quota / privacy-mode errors; state already updated.
    }
  };

  const loadSummary = useCallback(async () => {
    const [ob, em, th, ex] = await Promise.allSettled([
      api.getObligations('active'),
      api.getCashEarmarks('active'),
      api.getAssetTheses('active'),
      api.getDeviationExemptions(false),
    ]);
    setCounts({
      overdueObligations: ob.status === 'fulfilled' ? ob.value.summary.overdue : null,
      dueSoonObligations: ob.status === 'fulfilled' ? ob.value.summary.due_soon : null,
      activeObligations: ob.status === 'fulfilled' ? ob.value.summary.active : null,
      activeEarmarks: em.status === 'fulfilled' ? em.value.reconciliation.active_earmarks_count : null,
      reviewDueTheses: th.status === 'fulfilled' ? th.value.summary.review_due_count : null,
      heldWithThesis: th.status === 'fulfilled' ? th.value.summary.held_with_thesis : null,
      eligibleThesesTotal: th.status === 'fulfilled' ? th.value.summary.held_rebalanceable_non_cash_total : null,
      activeExemptions: ex.status === 'fulfilled'
        ? ex.value.exemptions.filter((e) => e.effective_state === 'active').length
        : null,
      expiredExemptions: ex.status === 'fulfilled'
        ? ex.value.exemptions.filter((e) => e.is_active && (e.effective_state === 'expired' || e.effective_state === 'lapsed_earmark')).length
        : null,
    });
  }, []);

  useEffect(() => { loadSummary(); }, [loadSummary]);

  const setSection = (nextSection: WatchDeskSection) => {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set('tab', 'watch-desk');
        next.set('section', nextSection);
        return next;
      },
      { replace: true },
    );
  };

  const renderBadge = (id: WatchDeskSection): React.ReactNode => {
    if (id === 'obligations') {
      if (counts.overdueObligations != null && counts.overdueObligations > 0) {
        return <Pill tone="danger">{t('watchDesk.summary.overdueCount', { count: counts.overdueObligations })}</Pill>;
      }
      if (counts.dueSoonObligations != null && counts.dueSoonObligations > 0) {
        return <Pill tone="warning">{t('watchDesk.summary.dueSoonCount', { count: counts.dueSoonObligations })}</Pill>;
      }
      if (counts.activeObligations != null) {
        return <Pill tone="neutral">{t('watchDesk.summary.activeCount', { count: counts.activeObligations })}</Pill>;
      }
    }
    if (id === 'earmarks' && counts.activeEarmarks != null) {
      return <Pill tone="primary">{t('watchDesk.summary.activeCount', { count: counts.activeEarmarks })}</Pill>;
    }
    if (id === 'theses') {
      if (counts.reviewDueTheses != null && counts.reviewDueTheses > 0) {
        return <Pill tone="warning">{t('watchDesk.summary.dueCount', { count: counts.reviewDueTheses })}</Pill>;
      }
      if (counts.heldWithThesis != null && counts.eligibleThesesTotal != null) {
        return <Pill tone="neutral">{`${counts.heldWithThesis} / ${counts.eligibleThesesTotal}`}</Pill>;
      }
    }
    if (id === 'exemptions') {
      if (counts.expiredExemptions != null && counts.expiredExemptions > 0) {
        return <Pill tone="warning">{t('watchDesk.summary.expiredCount', { count: counts.expiredExemptions })}</Pill>;
      }
      if (counts.activeExemptions != null) {
        return <Pill tone="success">{t('watchDesk.summary.activeCount', { count: counts.activeExemptions })}</Pill>;
      }
    }
    return null;
  };

  return (
    <div data-testid="watch-desk-tab" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
        <ChipBtn
          type="button"
          data-testid="watch-desk-import-cta"
          icon="upload_file"
          onClick={() => setImportOpen(true)}
        >
          {t('memoImport.entryCta')}
          {pendingImportCount > 0 && <Pill tone="warning">{pendingImportCount}</Pill>}
        </ChipBtn>
      </div>
      {!guideDismissed && (
        <div data-testid="watch-desk-guide-banner">
          <Notice
            tone="info"
            action={
              <ChipBtn data-testid="watch-desk-guide-dismiss" onClick={dismissGuide}>
                {t('watchDesk.guideBanner.dismiss')}
              </ChipBtn>
            }
          >
            {t('watchDesk.guideBanner.text')}
          </Notice>
        </div>
      )}
      <div style={SUMMARY_GRID} role="tablist" aria-label={t('watchDesk.sectionsLabel')}>
        {SECTIONS.map((s) => {
          const selected = section === s.id;
          return (
            <button
              key={s.id}
              type="button"
              role="tab"
              aria-selected={selected}
              data-testid={`watch-desk-section-${s.id}`}
              onClick={() => setSection(s.id)}
              style={{
                textAlign: 'left',
                padding: '12px 14px',
                borderRadius: 10,
                cursor: 'pointer',
                border: selected ? '1px solid var(--color-primary)' : '1px solid var(--color-border)',
                background: selected ? 'var(--fill-primary-soft)' : 'var(--color-card)',
                boxShadow: 'var(--shadow-sm)',
                display: 'flex',
                flexDirection: 'column',
                gap: 6,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                  <Icon name={s.icon} size={16} color={selected ? 'var(--color-primary)' : 'var(--color-fg-3)'} />
                  {t(`watchDesk.sections.${s.id}.label`)}
                </span>
                {renderBadge(s.id)}
              </div>
              <span style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>
                {t(`watchDesk.sections.${s.id}.desc`)}
              </span>
            </button>
          );
        })}
      </div>

      {section === 'obligations' && <ObligationsSection onChanged={loadSummary} />}
      {section === 'earmarks' && <CashEarmarksSection onChanged={loadSummary} />}
      {section === 'theses' && <AssetThesesSection onChanged={loadSummary} />}
      {section === 'exemptions' && <DeviationExemptionsSection onChanged={loadSummary} />}
      <StrategyImportDeskModal
        open={importOpen}
        onClose={() => setImportOpen(false)}
        onApplied={() => {
          void loadSummary();
          void loadPendingImports();
        }}
        onPendingCountChange={setPendingImportCount}
      />
    </div>
  );
};
