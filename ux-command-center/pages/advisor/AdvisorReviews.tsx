import React from 'react';
import { useTranslation } from 'react-i18next';
import { useSearchParams } from 'react-router-dom';
import { CrossCheckAudit } from '../../components/ai-advisor/CrossCheckAudit';
import { ReviewFlow } from '../../components/ai-advisor/ReviewFlow';
import { AdvisorPageShell, useTabParam } from '../../components/advisor/AdvisorPageShell';
import { useAdvisorContextConfig } from '../../components/advisor/useAdvisorContextConfig';
import { ReviewsScoreboard } from '../../components/advisor/ReviewsScoreboard';
import { ValuationReviewsTab } from '../../components/watchers/ValuationReviewsTab';
import { ValueTrapReviews } from '../ValueTrapReviews';

// Program RVW / WS-2: the old Review tab (minus the awaiting-verdict list, now on
// Decisions) and the Value-Trap Reviews page as the Loss reviews tab, moved unchanged.
// WS-4: the verdict scoreboard (from Review Center) on top of the Review tab.
// Phase 2A (P14): Valuation reviews joins as the 3rd symmetric tab beside Loss reviews.
// WS-7 deep links: `?report_id=<id>` opens that saved review (Review tab);
// `?tab=loss-reviews&review_id=<id>` opens that loss review (handled inside ValueTrapReviews).
const TAB_IDS = ['review', 'loss-reviews', 'valuation-reviews'] as const;

export const AdvisorReviews: React.FC = () => {
  const { t } = useTranslation('aiAdvisor');
  const [activeTab, setActiveTab] = useTabParam(TAB_IDS);
  // The review used to read the Brief tab's context settings on the shared page; it now
  // starts from the same default the Brief page starts from (no settings panel here).
  const [contextConfig] = useAdvisorContextConfig();
  const [params] = useSearchParams();
  const rawReportId = Number(params.get('report_id'));
  const reportId = Number.isInteger(rawReportId) && rawReportId > 0 ? rawReportId : null;
  return (
    <AdvisorPageShell
      title={t('sectionPages.reviews.title')}
      subtitle={t('sectionPages.reviews.subtitle')}
      tabs={[
        { id: 'review', label: t('page.tabs.review') },
        { id: 'loss-reviews', label: t('page.tabs.lossReviews') },
        { id: 'valuation-reviews', label: t('page.tabs.valuationReviews') },
      ]}
      activeTab={activeTab}
      onTabChange={setActiveTab}
    >
      {activeTab === 'loss-reviews' ? (
        <ValueTrapReviews />
      ) : activeTab === 'valuation-reviews' ? (
        <ValuationReviewsTab />
      ) : (
        <div className="space-y-6">
          <ReviewsScoreboard />
          <CrossCheckAudit />
          <ReviewFlow contextConfig={contextConfig} initialReportId={reportId} />
        </div>
      )}
    </AdvisorPageShell>
  );
};
