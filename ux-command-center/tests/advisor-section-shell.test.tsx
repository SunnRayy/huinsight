import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import App from '../App';
import { Layout } from '../components/Layout';
import { AuthProvider } from '../src/context/useAuth';
import { ThemeProvider } from '../src/theme/useTheme';
import { PortfolioFilterProvider } from '../src/context/usePortfolioFilter';
import { render as renderWithProviders } from '../test-utils';
import i18n from '../src/i18n';

// Program RVW / WS-2: the tabbed /ai-advisor page became five pages under the AI Advisors
// menu section. These tests drive the real App router (BrowserRouter on jsdom's location)
// so the routes, the redirect and `?tab=` are the ones App.tsx declares. Each tab's content
// component is stubbed: what it renders is covered by its own tests.

const apiMocks = vi.hoisted(() => ({
  computeBehavioralMetrics: vi.fn(),
  generateBrief: vi.fn(),
  getBriefById: vi.fn(),
  getBriefHistory: vi.fn(),
  getContextPreview: vi.fn(),
  getLatestBehavioralMetrics: vi.fn(),
  getLatestBrief: vi.fn(),
  getLLMSettings: vi.fn(),
  getLlmStatus: vi.fn(),
  getMemoDecisionCounts: vi.fn(),
  getProfile: vi.fn(),
  getReviewsScoreboard: vi.fn(),
  getDecisionAlerts: vi.fn(),
  listInsights: vi.fn(),
  renderAdvisorContext: vi.fn(),
}));

vi.mock('../src/services/api', () => ({
  API_BASE: '/api',
  computeBehavioralMetrics: apiMocks.computeBehavioralMetrics,
  generateBrief: apiMocks.generateBrief,
  getBriefById: apiMocks.getBriefById,
  getBriefHistory: apiMocks.getBriefHistory,
  getContextPreview: apiMocks.getContextPreview,
  getLatestBehavioralMetrics: apiMocks.getLatestBehavioralMetrics,
  getLatestBrief: apiMocks.getLatestBrief,
  getLLMSettings: apiMocks.getLLMSettings,
  getLlmStatus: apiMocks.getLlmStatus,
  getMemoDecisionCounts: apiMocks.getMemoDecisionCounts,
  getReviewsScoreboard: apiMocks.getReviewsScoreboard,
  api: { getDecisionAlerts: apiMocks.getDecisionAlerts },
  listInsights: apiMocks.listInsights,
  renderAdvisorContext: apiMocks.renderAdvisorContext,
  SettingsAPI: { getProfile: apiMocks.getProfile },
}));

// Layout, the auth and currency providers fetch directly; answer every call with a 404.
vi.mock('../src/services/authFetch', () => ({
  authFetch: vi.fn(async () => ({ ok: false, status: 404, json: async () => null })),
  getAuthToken: vi.fn(() => 'test-token'),
  createAuthSSE: vi.fn(),
}));

const stub = (name: string) => () => <div data-testid={`stub-${name}`}>{name}</div>;
vi.mock('../components/ai-advisor/AssetAnalyzer', () => ({ AssetAnalyzer: stub('AssetAnalyzer') }));
vi.mock('../components/ai-advisor/MemoManager', () => ({ MemoManager: stub('MemoManager') }));
vi.mock('../components/ai-advisor/PendingVerificationList', () => ({
  PendingVerificationList: stub('PendingVerificationList'),
}));
vi.mock('../components/ai-advisor/TradeRecorder', () => ({ TradeRecorder: stub('TradeRecorder') }));
vi.mock('../components/advisor/DecisionsLog', () => ({ DecisionsLog: stub('DecisionsLog') }));
vi.mock('../components/advisor/StrategyAlignmentCards', () => ({
  StrategyAlignmentCards: stub('StrategyAlignmentCards'),
}));
vi.mock('../components/advisor/ReviewsScoreboard', () => ({ ReviewsScoreboard: stub('ReviewsScoreboard') }));
vi.mock('../components/ai-advisor/CrossCheckAudit', () => ({ CrossCheckAudit: stub('CrossCheckAudit') }));
vi.mock('../components/ai-advisor/ReviewFlow', () => ({ ReviewFlow: stub('ReviewFlow') }));
vi.mock('../components/ai-advisor/BehavioralRadar', () => ({ BehavioralRadar: stub('BehavioralRadar') }));
vi.mock('../components/ai-advisor/InsightManager', () => ({ InsightManager: stub('InsightManager') }));
vi.mock('../components/UnforcedErrors', () => ({ UnforcedErrors: stub('UnforcedErrors') }));
vi.mock('../pages/ValueTrapReviews', () => ({ ValueTrapReviews: stub('ValueTrapReviews') }));
vi.mock('../components/watchers/WatchDeskTab', () => ({ WatchDeskTab: stub('WatchDeskTab') }));
vi.mock('../components/watchers/ValuationReviewsTab', () => ({ ValuationReviewsTab: stub('ValuationReviewsTab') }));

beforeEach(() => {
  vi.clearAllMocks();
  apiMocks.getBriefHistory.mockResolvedValue([]);
  apiMocks.getContextPreview.mockResolvedValue({});
  apiMocks.getLatestBehavioralMetrics.mockResolvedValue([]);
  apiMocks.getLatestBrief.mockResolvedValue(null);
  apiMocks.getLLMSettings.mockResolvedValue({ primary_model: 'test/model', fallback_models: [] });
  apiMocks.getLlmStatus.mockResolvedValue({ configured: true });
  apiMocks.getMemoDecisionCounts.mockResolvedValue({});
  apiMocks.getProfile.mockResolvedValue({ philosophy: { goal: 'set' } });
  apiMocks.getReviewsScoreboard.mockRejectedValue(new Error('not under test here'));
  apiMocks.getDecisionAlerts.mockRejectedValue(new Error('not under test here'));
  apiMocks.listInsights.mockResolvedValue([]);
});

afterEach(() => {
  cleanup();
  window.history.replaceState({}, '', '/');
});

function renderAppAt(url: string) {
  window.localStorage.setItem('uis-auth-token', 'test-token');
  window.history.replaceState({}, '', url);
  return render(
    <AuthProvider>
      <ThemeProvider>
        <PortfolioFilterProvider>
          <App />
        </PortfolioFilterProvider>
      </ThemeProvider>
    </AuthProvider>,
  );
}

const tabStrip = () => screen.getByRole('tablist');
const selectedTab = () =>
  within(tabStrip()).getAllByRole('tab').find((tab) => tab.getAttribute('aria-selected') === 'true');

const PAGES: { path: string; title: string; subtitle: string; tabs: string[]; firstContent: string }[] = [
  { path: '/advisor/brief', title: 'Brief', subtitle: 'What should I do now?', tabs: ['Brief', 'Analyze'], firstContent: 'Context Settings' },
  {
    path: '/advisor/strategy',
    title: 'Strategy',
    subtitle: 'What is my plan, and am I following it?',
    tabs: ['Memos', 'Alignment', 'Rules & Reminders'],
    firstContent: 'MemoManager',
  },
  {
    path: '/advisor/decisions',
    title: 'Decisions',
    subtitle: 'What did I do, why, and how did it turn out?',
    tabs: ['Log', 'Awaiting verdict', 'Record Trade'],
    firstContent: 'DecisionsLog',
  },
  {
    path: '/advisor/reviews',
    title: 'Reviews',
    subtitle: 'What did I do correctly, and what not?',
    tabs: ['Review', 'Loss reviews', 'Valuation reviews'],
    firstContent: 'ReviewFlow',
  },
  {
    path: '/advisor/lessons',
    title: 'Lessons',
    subtitle: 'What have I learned, and what do I keep getting wrong?',
    tabs: ['Insights', 'Mistakes'],
    firstContent: 'InsightManager',
  },
];

describe('AI Advisors section — five pages', () => {
  it.each(PAGES)('$path renders its title, subtitle, tabs and first-tab content', async (p) => {
    renderAppAt(p.path);

    expect(await screen.findByRole('heading', { level: 1, name: p.title })).toBeInTheDocument();
    expect(screen.getByText(p.subtitle)).toBeInTheDocument();
    if (p.tabs.length) {
      expect(within(tabStrip()).getAllByRole('tab').map((tab) => tab.textContent)).toEqual(p.tabs);
      expect(selectedTab()?.textContent).toBe(p.tabs[0]);
    } else {
      expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
    }
    expect(await screen.findByText(p.firstContent)).toBeInTheDocument();
  });

  it('?tab= selects that tab', async () => {
    renderAppAt('/advisor/reviews?tab=loss-reviews');

    expect(await screen.findByTestId('stub-ValueTrapReviews')).toBeInTheDocument();
    expect(selectedTab()?.textContent).toBe('Loss reviews');
    expect(screen.queryByTestId('stub-ReviewFlow')).not.toBeInTheDocument();
  });

  it.each([
    ['/advisor/brief?tab=analyze', 'Analyze', 'stub-AssetAnalyzer'],
    ['/advisor/strategy?tab=alignment', 'Alignment', 'stub-StrategyAlignmentCards'],
    ['/advisor/strategy?tab=watch-desk', 'Rules & Reminders', 'stub-WatchDeskTab'],
    ['/advisor/decisions?tab=awaiting-verdict', 'Awaiting verdict', 'stub-PendingVerificationList'],
    ['/advisor/decisions?tab=record-trade', 'Record Trade', 'stub-TradeRecorder'],
    ['/advisor/reviews?tab=valuation-reviews', 'Valuation reviews', 'stub-ValuationReviewsTab'],
    ['/advisor/lessons?tab=mistakes', 'Mistakes', 'stub-UnforcedErrors'],
  ])('%s opens the %s tab', async (url, label, testId) => {
    renderAppAt(url);
    expect(await screen.findByTestId(testId)).toBeInTheDocument();
    expect(selectedTab()?.textContent).toBe(label);
  });

  it('an unknown ?tab= falls back to the first tab', async () => {
    renderAppAt('/advisor/lessons?tab=nonsense');

    expect(await screen.findByTestId('stub-InsightManager')).toBeInTheDocument();
    expect(screen.getByTestId('stub-BehavioralRadar')).toBeInTheDocument();
    expect(selectedTab()?.textContent).toBe('Insights');
  });

  it('changing tab writes ?tab= and replaces the history entry', async () => {
    const user = userEvent.setup();
    renderAppAt('/advisor/decisions');
    await screen.findByTestId('stub-DecisionsLog');
    const historyLength = window.history.length;

    await user.click(screen.getByRole('tab', { name: 'Record Trade' }));

    expect(await screen.findByTestId('stub-TradeRecorder')).toBeInTheDocument();
    expect(window.location.pathname).toBe('/advisor/decisions');
    expect(window.location.search).toBe('?tab=record-trade');
    expect(window.history.length).toBe(historyLength);
  });

  it('/advisor/memos redirects to /advisor/strategy (Memos tab)', async () => {
    renderAppAt('/advisor/memos');

    expect(await screen.findByRole('heading', { level: 1, name: 'Strategy' })).toBeInTheDocument();
    await waitFor(() => expect(window.location.pathname).toBe('/advisor/strategy'));
    expect(screen.getByTestId('stub-MemoManager')).toBeInTheDocument();
    expect(selectedTab()?.textContent).toBe('Memos');
  });

  it('/ai-advisor redirects to /advisor/brief', async () => {
    renderAppAt('/ai-advisor');

    expect(await screen.findByRole('heading', { level: 1, name: 'Brief' })).toBeInTheDocument();
    await waitFor(() => expect(window.location.pathname).toBe('/advisor/brief'));
    expect(window.location.search).toBe('');
  });

  // WS-8: the four retired pages redirect to the page/tab that absorbed them.
  it.each([
    ['/verify', 'Reviews', '/advisor/reviews', '', 'stub-ReviewFlow'],
    ['/decisions', 'Decisions', '/advisor/decisions', '', 'stub-DecisionsLog'],
    ['/value-trap-reviews', 'Reviews', '/advisor/reviews', '?tab=loss-reviews', 'stub-ValueTrapReviews'],
    ['/strategy', 'Strategy', '/advisor/strategy', '?tab=alignment', 'stub-StrategyAlignmentCards'],
  ])('%s redirects to the %s page', async (from, title, pathname, search, testId) => {
    renderAppAt(from);

    expect(await screen.findByRole('heading', { level: 1, name: title })).toBeInTheDocument();
    await waitFor(() => expect(window.location.pathname).toBe(pathname));
    expect(window.location.search).toBe(search);
    expect(await screen.findByTestId(testId)).toBeInTheDocument();
  });
});

describe('AI Advisors section — menu', () => {
  const renderLayout = () =>
    renderWithProviders(
      <ThemeProvider>
        <PortfolioFilterProvider>
          <Layout>
            <div>content</div>
          </Layout>
        </PortfolioFilterProvider>
      </ThemeProvider>,
    );

  const navLabels = (container: HTMLElement) =>
    Array.from(container.querySelectorAll('nav span.text-sm')).map((node) => node.textContent?.trim() || '');
  /** The entries under one section heading of the side menu. */
  const sectionLabels = (sectionTitle: string) => {
    const heading = screen.getByText(sectionTitle);
    return Array.from(heading.parentElement!.querySelectorAll('span.text-sm')).map((node) => node.textContent?.trim() || '');
  };
  const RETIRED_EN = ['Review Center', 'Decision Hub', 'Value-Trap Reviews', 'Strategy Alignment'];
  const RETIRED_ZH = ['复盘中心', '决策中枢', '价值陷阱复盘', '策略对齐'];

  afterEach(async () => {
    await act(async () => {
      await i18n.changeLanguage('en');
    });
  });

  it('lists exactly the five pages in loop order (plan → act → judge → learn) and nothing else', () => {
    const { container } = renderLayout();

    expect(sectionLabels('AI Advisors')).toEqual(['Brief', 'Strategy', 'Decisions', 'Reviews', 'Lessons']);
    const labels = navLabels(container);
    expect(labels).not.toContain('AI Advisor');
    expect(labels).not.toContain('Strategy Memos');
    // WS-8: the four older pages are retired (their routes redirect).
    for (const old of RETIRED_EN) expect(labels).not.toContain(old);
  });

  it('shows exactly the five pages in Chinese', async () => {
    await act(async () => {
      await i18n.changeLanguage('zh-CN');
    });
    const { container } = renderLayout();

    expect(sectionLabels('AI 顾问')).toEqual(['简报', '策略', '决策', '复盘', '经验']);
    const labels = navLabels(container);
    expect(labels).not.toContain('Strategy');
    for (const old of RETIRED_ZH) expect(labels).not.toContain(old);
  });
});
