// Program DCY WS-6 6-4b: the currency a stored brief, review or analysis was written in comes from the row,
// never from the view currency (use-money.md U6.4, text-outputs-currency.md T11). Synthetic data only.
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

import { AdvisorBrief } from '../pages/advisor/AdvisorBrief';
import { ContextCurrencyNote, WrittenIn, statedCurrencyOf, writtenCurrencyOf } from '../components/ai-advisor/WrittenIn';
import { PortfolioFilterProvider } from '../src/context/usePortfolioFilter';
import { setRequestCurrency } from '../src/services/reportingCurrency';
import { withServed, servedOf } from '../src/services/servedCurrency';

const apiMocks = vi.hoisted(() => ({
  getLatestBrief: vi.fn(),
  getBriefById: vi.fn(),
  getBriefHistory: vi.fn(),
  getContextPreview: vi.fn(),
  renderAdvisorContext: vi.fn(),
  generateBrief: vi.fn(),
  getLLMSettings: vi.fn(),
  getAnalysisHistory: vi.fn(),
  searchAnalyzableAssets: vi.fn(),
  getReviewsScoreboard: vi.fn(),
  getDecisionAlerts: vi.fn(),
}));

vi.mock('../src/services/api', () => ({
  ...apiMocks,
  api: { getDecisionAlerts: apiMocks.getDecisionAlerts },
}));

const brief = (extra: Record<string, unknown> = {}) => ({
  id: 5,
  report_type: 'brief',
  content_json: {},
  content_markdown: '# brief',
  model_used: 'test/model',
  created_at: '2026-03-20T08:00:00Z',
  context_config: { tiers: {} },
  usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 },
  ...extra,
});

beforeEach(() => {
  cleanup();
  vi.clearAllMocks();
  apiMocks.getBriefHistory.mockResolvedValue([]);
  apiMocks.getContextPreview.mockResolvedValue({});
  apiMocks.getLLMSettings.mockResolvedValue({ primary_model: 'test/model', fallback_models: [], temperature: 0.2, max_output_tokens: 2048 });
  apiMocks.getAnalysisHistory.mockResolvedValue([]);
  apiMocks.searchAnalyzableAssets.mockResolvedValue([]);
  apiMocks.getReviewsScoreboard.mockResolvedValue({ awaiting_verdict: 0, due_for_verdict: 0, loss_reviews: null });
  apiMocks.getDecisionAlerts.mockResolvedValue({ alerts: [], counts: { high: 0, medium: 0, low: 0 } });
});

describe('writtenCurrencyOf', () => {
  it('reads the row, falls back to its stored config, and defaults a row without the keys to CNY', () => {
    expect(writtenCurrencyOf({ written_currency: 'USD' })).toBe('USD');
    expect(writtenCurrencyOf({ context_config: { reporting_currency: 'USD' } })).toBe('USD');
    expect(writtenCurrencyOf({ portfolio_context: { reporting_currency: 'USD' } })).toBe('USD');
    expect(writtenCurrencyOf({})).toBe('CNY');
    expect(writtenCurrencyOf(null)).toBe('CNY');
    expect(writtenCurrencyOf({ written_currency: 'EUR' as never })).toBe('CNY');
    expect(statedCurrencyOf({})).toBeNull();
  });
});

describe('WrittenIn', () => {
  it('names the written currency, not the view currency', () => {
    setRequestCurrency('CNY');
    render(<WrittenIn row={{ written_currency: 'USD' }} />);
    expect(screen.getByTestId('written-in').textContent).toBe('Written in USD');
    setRequestCurrency(null);
  });

  it('strict shows nothing when the row does not state a currency', () => {
    const { container } = render(<WrittenIn row={{}} strict />);
    expect(container.textContent).toBe('');
  });
});

describe('ContextCurrencyNote', () => {
  const served = (currency: 'CNY' | 'USD', requested: 'CNY' | 'USD' | null) => ({
    currency, fxRate: null, fxAsOf: null, fxBasis: null, requested, reason: null, known: true,
  } as const);

  it('says nothing in the CNY view (no "in ... terms" label there)', () => {
    const { container } = render(<ContextCurrencyNote served={served('CNY', 'CNY')} />);
    expect(container.textContent).toBe('');
  });
  it('states the amounts currency when the render was served in USD', () => {
    render(<ContextCurrencyNote served={served('USD', 'USD')} />);
    expect(screen.getByTestId('context-amounts-in').textContent).toBe('Amounts in USD');
  });
  it('shows the "Shown in CNY" note when USD was asked and CNY came back', () => {
    render(<ContextCurrencyNote served={{ ...served('CNY', 'USD'), reason: 'rate_unavailable' }} />);
    expect(screen.getByTestId('served-cny-note')).toBeTruthy();
  });
  it('is empty before any render', () => {
    const { container } = render(<ContextCurrencyNote served={null} />);
    expect(container.textContent).toBe('');
  });
});

describe('servedOf on a render response', () => {
  it('reads the envelope the backend sent', () => {
    const res = new Response('{}', { headers: { 'X-Reporting-Currency': 'USD' } });
    expect(servedOf(withServed(res, { context_text: 'x' })).currency).toBe('USD');
  });
});

describe('AdvisorBrief footer', () => {
  const renderPage = () =>
    render(
      <PortfolioFilterProvider>
        <MemoryRouter>
          <AdvisorBrief />
        </MemoryRouter>
      </PortfolioFilterProvider>,
    );

  it('a brief written in USD says so in a CNY view', async () => {
    setRequestCurrency('CNY');
    apiMocks.getLatestBrief.mockResolvedValue(brief({ written_currency: 'USD', written_fx_rate: 7.1, written_fx_as_of: '2026-03-19' }));
    renderPage();
    await waitFor(() => expect(screen.getByTestId('written-in').textContent).toBe('Written in USD'));
    setRequestCurrency(null);
  });

  it('a brief without the keys reads CNY', async () => {
    setRequestCurrency('USD');
    apiMocks.getLatestBrief.mockResolvedValue(brief());
    renderPage();
    await waitFor(() => expect(screen.getByTestId('written-in').textContent).toBe('Written in CNY'));
    setRequestCurrency(null);
  });
});
