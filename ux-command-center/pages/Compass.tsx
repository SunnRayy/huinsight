/** Compass thin tab shell (Rule 25 — Allocation Report + Monthly Check under /compass). */
import React, { useState } from 'react';
import { useInRouterContext } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useTabParam } from '../components/advisor/AdvisorPageShell';
import { MonthlyCheckCockpit } from '../components/monthly-check/MonthlyCheckCockpit';
import { CompassAllocationTab } from './CompassAllocationTab';

type CompassTab = 'allocation' | 'monthly-check';

const COMPASS_TABS: readonly CompassTab[] = ['allocation', 'monthly-check'] as const;

const TAB_BAR_STYLE: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 4,
  padding: '0 24px',
  borderBottom: '1px solid var(--color-border)',
  background: 'var(--color-card)',
  position: 'sticky',
  top: 0,
  zIndex: 15,
};

function getTabBtnStyle(active: boolean): React.CSSProperties {
  return {
    padding: '10px 14px',
    fontSize: 13,
    fontWeight: active ? 700 : 500,
    color: active ? 'var(--color-primary)' : 'var(--color-fg-3)',
    background: 'transparent',
    border: 'none',
    borderBottom: active ? '2px solid var(--color-primary)' : '2px solid transparent',
    marginBottom: -1,
    cursor: 'pointer',
    whiteSpace: 'nowrap',
  };
}

interface ShellBodyProps {
  activeTab: CompassTab;
  onTabChange: (tab: CompassTab) => void;
}

const CompassShellBody: React.FC<ShellBodyProps> = ({ activeTab, onTabChange }) => {
  const { t } = useTranslation('reports');

  return (
    <div style={{ minHeight: '100vh', background: 'var(--color-bg)' }}>
      <div role="tablist" aria-label={t('compass.tabs.tablistAria')} style={TAB_BAR_STYLE}>
        <button
          type="button"
          role="tab"
          data-testid="compass-tab-allocation"
          aria-selected={activeTab === 'allocation'}
          onClick={() => onTabChange('allocation')}
          style={getTabBtnStyle(activeTab === 'allocation')}
        >
          {t('compass.tabs.allocation')}
        </button>
        <button
          type="button"
          role="tab"
          data-testid="compass-tab-monthly-check"
          aria-selected={activeTab === 'monthly-check'}
          onClick={() => onTabChange('monthly-check')}
          style={getTabBtnStyle(activeTab === 'monthly-check')}
        >
          {t('compass.tabs.monthlyCheck')}
        </button>
      </div>

      {activeTab === 'monthly-check' ? <MonthlyCheckCockpit /> : <CompassAllocationTab />}
    </div>
  );
};

const CompassRoutedShell: React.FC = () => {
  const [activeTab, setActiveTab] = useTabParam<CompassTab>(COMPASS_TABS);
  return <CompassShellBody activeTab={activeTab} onTabChange={setActiveTab} />;
};

const CompassStaticShell: React.FC = () => {
  const [activeTab, setActiveTab] = useState<CompassTab>('allocation');
  return <CompassShellBody activeTab={activeTab} onTabChange={setActiveTab} />;
};

export const Compass: React.FC = () => {
  const inRouter = useInRouterContext();
  return inRouter ? <CompassRoutedShell /> : <CompassStaticShell />;
};
