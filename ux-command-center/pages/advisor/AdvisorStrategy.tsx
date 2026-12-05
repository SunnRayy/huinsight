import React from 'react';
import { useTranslation } from 'react-i18next';
import { MemoManager } from '../../components/ai-advisor/MemoManager';
import { AdvisorPageShell, useTabParam } from '../../components/advisor/AdvisorPageShell';
import { MemoDecisionCount, useMemoDecisionCounts } from '../../components/advisor/MemoDecisionCount';
import { StrategyAlignmentCards } from '../../components/advisor/StrategyAlignmentCards';

// Program RVW / WS-2 moved the Memos tab of the old AI Advisor page here unchanged.
// WS-6b (decision D9): Strategy Memos and the useful part of Strategy Alignment are one page.
// Memos (default) — the memo manager, each memo with the decisions made under it;
// Alignment — allocation vs the risk profile, decisions made under a memo, trading frequency.
const TAB_IDS = ['memos', 'alignment'] as const;

function MemosTab() {
  const counts = useMemoDecisionCounts();
  return <MemoManager renderMemoExtra={(memo) => <MemoDecisionCount memoId={memo.id} counts={counts} />} />;
}

export const AdvisorStrategy: React.FC = () => {
  const { t } = useTranslation('aiAdvisor');
  const [activeTab, setActiveTab] = useTabParam(TAB_IDS);
  return (
    <AdvisorPageShell
      title={t('sectionPages.strategy.title')}
      subtitle={t('sectionPages.strategy.subtitle')}
      tabs={[
        { id: 'memos', label: t('strategyPage.tabs.memos') },
        { id: 'alignment', label: t('strategyPage.tabs.alignment') },
      ]}
      activeTab={activeTab}
      onTabChange={setActiveTab}
    >
      {activeTab === 'alignment' ? <StrategyAlignmentCards /> : <MemosTab />}
    </AdvisorPageShell>
  );
};
