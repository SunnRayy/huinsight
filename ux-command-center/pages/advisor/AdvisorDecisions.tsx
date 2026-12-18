import React from 'react';
import { useTranslation } from 'react-i18next';
import { PendingVerificationList } from '../../components/ai-advisor/PendingVerificationList';
import { TradeRecorder } from '../../components/ai-advisor/TradeRecorder';
import { AdvisorPageShell, useTabParam } from '../../components/advisor/AdvisorPageShell';
import { DecisionsLog } from '../../components/advisor/DecisionsLog';

// Program RVW / WS-2: the awaiting-verdict list (from the old Review tab) and the old
// Record Trade tab, moved unchanged. WS-3: the Log tab (default) — the Decision Hub's
// trade record (why → verdict → outcome) on the one decision definition.
const TAB_IDS = ['log', 'awaiting-verdict', 'record-trade'] as const;

export const AdvisorDecisions: React.FC = () => {
  const { t } = useTranslation('aiAdvisor');
  const [activeTab, setActiveTab] = useTabParam(TAB_IDS);
  return (
    <AdvisorPageShell
      title={t('sectionPages.decisions.title')}
      subtitle={t('sectionPages.decisions.subtitle')}
      tabs={[
        { id: 'log', label: t('decisionsLog.tab') },
        { id: 'awaiting-verdict', label: t('page.tabs.awaitingVerdict') },
        { id: 'record-trade', label: t('page.tabs.recordTrade') },
      ]}
      activeTab={activeTab}
      onTabChange={setActiveTab}
    >
      {activeTab === 'record-trade' ? (
        <TradeRecorder />
      ) : activeTab === 'awaiting-verdict' ? (
        <PendingVerificationList />
      ) : (
        <DecisionsLog />
      )}
    </AdvisorPageShell>
  );
};
