import React, { Suspense, lazy } from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import { Layout } from './components/Layout';
import { useAuth } from './src/context/useAuth';
import { LoginPage } from './pages/LoginPage';
import { DemoModeProvider } from './src/context/useDemoMode';
import { CurrencyProvider, useCurrency } from './src/context/useCurrency';
import { LanguageProvider } from './src/context/useLanguage';
import { Dashboard } from './pages/Dashboard';

// Route-level code splitting (cloud-speed plan, phase 3): each page below is
// its own chunk, fetched when first visited. Dashboard and Login stay in the
// main bundle because one of them is always the first screen.
const page = <T extends string>(load: () => Promise<Record<T, React.ComponentType>>, name: T) =>
  lazy(() => load().then((m) => ({ default: m[name] })));
const RiskMatrix = page(() => import('./pages/RiskMatrix'), 'RiskMatrix');
const Performance = page(() => import('./pages/Performance'), 'Performance');
const WealthOS = page(() => import('./pages/WealthOS'), 'WealthOS');
const Compass = page(() => import('./pages/Compass'), 'Compass');
const Audit = page(() => import('./pages/Audit'), 'Audit');
const Taxonomy = page(() => import('./pages/Taxonomy'), 'Taxonomy');
const RiskProfiles = page(() => import('./pages/RiskProfiles'), 'RiskProfiles');
const TransactionBrowser = page(() => import('./pages/TransactionBrowser'), 'TransactionBrowser');
const ImportWorkbench = page(() => import('./pages/ImportWorkbench'), 'ImportWorkbench');
const AssetAudit = page(() => import('./pages/AssetAudit'), 'AssetAudit');
const AssetClassAudit = page(() => import('./pages/AssetClassAudit'), 'AssetClassAudit');
const AssetCaseFile = page(() => import('./pages/AssetCaseFile'), 'AssetCaseFile');
const TierAudit = page(() => import('./pages/TierAudit'), 'TierAudit');
const ClassificationRules = page(() => import('./pages/ClassificationRules'), 'ClassificationRules');
const BalanceSheet = page(() => import('./pages/BalanceSheet'), 'BalanceSheet');
const IncomeExpense = page(() => import('./pages/IncomeExpense'), 'IncomeExpense');
const Analytics = page(() => import('./pages/Analytics'), 'Analytics');
const MarketSentiment = page(() => import('./pages/MarketSentiment'), 'MarketSentiment');
// AI Advisors section (Program RVW / WS-2): five pages that replaced the tabbed /ai-advisor page.
const AdvisorBrief = page(() => import('./pages/advisor/AdvisorBrief'), 'AdvisorBrief');
const AdvisorStrategy = page(() => import('./pages/advisor/AdvisorStrategy'), 'AdvisorStrategy');
const AdvisorDecisions = page(() => import('./pages/advisor/AdvisorDecisions'), 'AdvisorDecisions');
const AdvisorReviews = page(() => import('./pages/advisor/AdvisorReviews'), 'AdvisorReviews');
const AdvisorLessons = page(() => import('./pages/advisor/AdvisorLessons'), 'AdvisorLessons');
const Settings = page(() => import('./pages/Settings'), 'Settings');
const Valuation = page(() => import('./pages/Valuation'), 'Valuation');
const CashFlowClassification = page(() => import('./pages/CashFlowClassification'), 'CashFlowClassification');
const MonthlyAttribution = page(() => import('./pages/MonthlyAttribution'), 'MonthlyAttribution');

/** Remounts every page after a currency switch (use-money.md U3.4): each fetches again with the new currency. */
const KeyedSuspense: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { switchEpoch } = useCurrency();
  return (
    <Suspense key={switchEpoch} fallback={<div style={{ padding: 32, color: 'var(--color-fg-4)' }}><span className="material-symbols-outlined" style={{ fontSize: 20, animation: 'spin 1s linear infinite' }}>sync</span></div>}>
      {children}
    </Suspense>
  );
};

function App() {
  const { isAuthenticated } = useAuth();

  if (!isAuthenticated) {
    return <LoginPage />;
  }

  return (
    <CurrencyProvider>
    <LanguageProvider>
    <DemoModeProvider>
    <Router>
      <Layout>
        <KeyedSuspense>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/risk" element={<RiskMatrix />} />
          <Route path="/performance" element={<Performance />} />
          <Route path="/wealth" element={<WealthOS />} />
          <Route path="/compass" element={<Compass />} />
          <Route path="/audit" element={<Audit />} />
          <Route path="/taxonomy" element={<Taxonomy />} />
          <Route path="/risk-profiles" element={<RiskProfiles />} />
          <Route path="/transactions" element={<TransactionBrowser />} />
          <Route path="/import" element={<ImportWorkbench />} />
          <Route path="/asset-class-audit" element={<AssetClassAudit />} />
          <Route path="/asset-audit" element={<AssetAudit />} />
          <Route path="/asset-case-file" element={<AssetCaseFile />} />
          <Route path="/tier-audit" element={<TierAudit />} />
          <Route path="/classification-rules" element={<ClassificationRules />} />
          <Route path="/balance-sheet" element={<BalanceSheet />} />
          <Route path="/income-expense" element={<IncomeExpense />} />
          <Route path="/analytics" element={<Analytics />} />
          <Route path="/market-sentiment" element={<MarketSentiment />} />
          <Route path="/advisor/brief" element={<AdvisorBrief />} />
          <Route path="/advisor/strategy" element={<AdvisorStrategy />} />
          <Route path="/advisor/memos" element={<Navigate to="/advisor/strategy" replace />} />
          <Route path="/advisor/decisions" element={<AdvisorDecisions />} />
          <Route path="/advisor/reviews" element={<AdvisorReviews />} />
          <Route path="/advisor/lessons" element={<AdvisorLessons />} />
          <Route path="/ai-advisor" element={<Navigate to="/advisor/brief" replace />} />
          {/* Retired pages (Program RVW WS-8): each old route lands on the page/tab that absorbed it. */}
          <Route path="/verify" element={<Navigate to="/advisor/reviews" replace />} />
          <Route path="/decisions" element={<Navigate to="/advisor/decisions" replace />} />
          <Route path="/value-trap-reviews" element={<Navigate to="/advisor/reviews?tab=loss-reviews" replace />} />
          <Route path="/strategy" element={<Navigate to="/advisor/strategy?tab=alignment" replace />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/ai-models" element={<Settings />} />
          <Route path="/ai-prompts" element={<Settings />} />
          <Route path="/data-sources" element={<Settings />} />
          <Route path="/valuation" element={<Valuation />} />
          <Route path="/cash-flow-classification" element={<CashFlowClassification />} />
          <Route path="/monthly-attribution" element={<MonthlyAttribution />} />
        </Routes>
        </KeyedSuspense>
      </Layout>
    </Router>
    </DemoModeProvider>
    </LanguageProvider>
    </CurrencyProvider>
  );
}

export default App;
