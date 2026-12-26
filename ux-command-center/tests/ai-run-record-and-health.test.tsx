/** Vitest suite for Phase 3B (P4) RunRecordStrip (Brief & Reviews) and ChainHealthCheckCard (/ai-models). Synthetic fixtures only. */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '../test-utils';
import i18n from '../src/i18n';
import type { AIRunMeta, LLMChainHealthResponse } from '../src/services/api';
import { RunRecordStrip } from '../components/advisor/RunRecordStrip';
import { ChainHealthCheckCard } from '../components/settings/ChainHealthCheckCard';
import { ReviewFlow } from '../components/ai-advisor/ReviewFlow';
import { AdvisorBrief } from '../pages/advisor/AdvisorBrief';
import { Settings } from '../pages/Settings';

const mocks = vi.hoisted(() => ({
  getLLMHealthCheck: vi.fn(),
  runLLMHealthCheck: vi.fn(),
  getLatestBrief: vi.fn(),
  getBriefHistory: vi.fn(),
  getBriefById: vi.fn(),
  getContextPreview: vi.fn(),
  getAdvisorLLMSettings: vi.fn(),
  getReviewHistory: vi.fn(),
  getReviewById: vi.fn(),
  getFullLLMSettings: vi.fn(),
  getLLMUsage: vi.fn(),
  getProfile: vi.fn(),
  getDecisionAlerts: vi.fn(),
  getReviewsScoreboard: vi.fn(),
  getValueTrapPendingCount: vi.fn(),
  getValuationReviews: vi.fn(),
}));

vi.mock('../components/ai-advisor/useLlmStatus', () => ({
  useLlmStatus: () => true,
}));

vi.mock('../src/services/authFetch', () => ({
  authFetch: vi.fn(async () => ({ ok: false, status: 404, json: async () => null })),
  getAuthToken: vi.fn(() => 'test-token'),
  createAuthSSE: vi.fn(),
}));

vi.mock('../src/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/services/api')>();
  return {
    ...actual,
    getLLMHealthCheck: mocks.getLLMHealthCheck,
    runLLMHealthCheck: mocks.runLLMHealthCheck,
    getLatestBrief: mocks.getLatestBrief,
    getBriefHistory: mocks.getBriefHistory,
    getBriefById: mocks.getBriefById,
    getContextPreview: mocks.getContextPreview,
    getLLMSettings: mocks.getAdvisorLLMSettings,
    getReviewHistory: mocks.getReviewHistory,
    getReviewById: mocks.getReviewById,
    getReviewsScoreboard: mocks.getReviewsScoreboard,
    SettingsAPI: {
      ...actual.SettingsAPI,
      getLLMSettings: mocks.getFullLLMSettings,
      getLLMUsage: mocks.getLLMUsage,
      getProfile: mocks.getProfile,
    },
    api: {
      ...actual.api,
      getLLMHealthCheck: mocks.getLLMHealthCheck,
      runLLMHealthCheck: mocks.runLLMHealthCheck,
      getDecisionAlerts: mocks.getDecisionAlerts,
      getValueTrapPendingCount: mocks.getValueTrapPendingCount,
      getValuationReviews: mocks.getValuationReviews,
    },
  };
});

function makeHealthResponse(liveProbe = false): LLMChainHealthResponse {
  return {
    checked_at: '2026-12-24T15:35:00Z',
    live_probe: liveProbe,
    overall_status: liveProbe ? 'degraded' : 'healthy',
    ready_count: 2,
    total_chain_count: 3,
    primary_model: 'gemini/gemini-2.5-flash',
    chain: [
      {
        index: 0,
        role: 'primary',
        model: 'gemini/gemini-2.5-flash',
        provider: 'gemini',
        model_name: 'gemini-2.5-flash',
        channel_found: true,
        channel_name: 'Google Gemini',
        channel_enabled: true,
        model_listed_on_channel: true,
        api_key_env: 'GEMINI_API_KEY',
        key_configured: true,
        config_status: 'ready',
        probe_status: liveProbe ? 'error' : 'not_run',
        probe_latency_ms: liveProbe ? 840 : null,
        probe_error_type: liveProbe ? 'RateLimitError' : null,
      },
      {
        index: 1,
        role: 'fallback',
        model: 'deepseek/deepseek-chat',
        provider: 'deepseek',
        model_name: 'deepseek-chat',
        channel_found: true,
        channel_name: 'DeepSeek',
        channel_enabled: true,
        model_listed_on_channel: true,
        api_key_env: 'DEEPSEEK_API_KEY',
        key_configured: true,
        config_status: 'ready',
        probe_status: liveProbe ? 'ok' : 'not_run',
        probe_latency_ms: liveProbe ? 610 : null,
        probe_error_type: null,
      },
      {
        index: 2,
        role: 'fallback',
        model: 'anthropic/claude-3-5-haiku',
        provider: 'anthropic',
        model_name: 'claude-3-5-haiku',
        channel_found: true,
        channel_name: 'Anthropic',
        channel_enabled: false,
        model_listed_on_channel: true,
        api_key_env: 'ANTHROPIC_API_KEY',
        key_configured: false,
        config_status: 'missing_key',
        probe_status: liveProbe ? 'skipped' : 'not_run',
        probe_latency_ms: null,
        probe_error_type: null,
      },
    ],
    recent_runs: [
      {
        id: 88,
        report_type: 'brief',
        model_used: 'deepseek/deepseek-chat',
        primary_model: 'gemini/gemini-2.5-flash',
        fallback_used: true,
        total_tokens: 2410,
        duration_ms: 3890,
        success: true,
        created_at: '2026-12-24T15:10:00Z',
      },
    ],
    warnings: liveProbe ? ['primary_model_probe_failed_fallback_available'] : [],
  };
}

beforeEach(async () => {
  vi.clearAllMocks();
  await act(async () => { await i18n.changeLanguage('en'); });
  mocks.getLLMHealthCheck.mockResolvedValue(makeHealthResponse(false));
  mocks.runLLMHealthCheck.mockResolvedValue(makeHealthResponse(true));
  mocks.getContextPreview.mockResolvedValue({});
  mocks.getAdvisorLLMSettings.mockResolvedValue({ primary_model: 'gemini/gemini-2.5-flash', fallback_models: ['deepseek/deepseek-chat'], temperature: 0.2, max_output_tokens: 2048 });
  mocks.getProfile.mockResolvedValue({ philosophy: { goal: 'Long-term discipline' } });
  mocks.getDecisionAlerts.mockResolvedValue({ alerts: [] });
  mocks.getReviewsScoreboard.mockResolvedValue({ months: [], summary: { awaiting: 0, due: 0 } });
  mocks.getValueTrapPendingCount.mockResolvedValue({ open: 0, overdue: 0 });
  mocks.getValuationReviews.mockResolvedValue({ counts: { needs_decision: 0 }, reviews: [] });
  mocks.getLLMUsage.mockResolvedValue({ models: [], total_calls: 0, total_tokens: 0, total_cost_usd: 0, total_unknown_cost_calls: 0 });
});

afterEach(async () => {
  cleanup();
  await act(async () => { await i18n.changeLanguage('en'); });
});

describe('RunRecordStrip states & Brief / Review wiring', () => {
  it('renders normal model, sub-second & second durations, fallback badge (primary -> actual), and clean legacy null state', () => {
    const normalMeta: AIRunMeta = {
      model_used: 'gemini/gemini-2.5-flash',
      primary_model: 'gemini/gemini-2.5-flash',
      fallback_used: false,
      attempted_models: ['gemini/gemini-2.5-flash'],
      context_sections: ['rule_exceptions', 'portfolio', 'valuation', 'owner_edited'],
      duration_ms: 450,
      usage: { prompt_tokens: 1000, completion_tokens: 500, total_tokens: 1500 },
    };

    const { rerender } = render(<RunRecordStrip runMeta={normalMeta} />);
    expect(screen.getByTestId('run-record-model')).toHaveTextContent('gemini/gemini-2.5-flash');
    expect(screen.getByTestId('run-record-duration')).toHaveTextContent('450ms');
    expect(screen.queryByTestId('run-record-fallback-badge')).toBeNull();
    expect(screen.getAllByTestId('run-record-context-chip').map((el) => el.textContent)).toEqual([
      'Rule Exceptions',
      'Portfolio',
      'Valuation',
      'Edited Context',
    ]);

    // Fallback state (1.8s)
    rerender(
      <RunRecordStrip
        runMeta={{
          ...normalMeta,
          model_used: 'deepseek/deepseek-chat',
          primary_model: 'gemini/gemini-2.5-flash',
          fallback_used: true,
          duration_ms: 1820,
        }}
      />,
    );
    expect(screen.getByTestId('run-record-fallback-badge')).toHaveTextContent(
      'Fallback Triggered (gemini/gemini-2.5-flash → deepseek/deepseek-chat)',
    );
    expect(screen.getByTestId('run-record-duration')).toHaveTextContent('1.8s');

    // Legacy pre-V237 row with null fields — never displays 0ms or Fallback
    rerender(
      <RunRecordStrip
        runMeta={{
          model_used: 'gemini/gemini-2.0-flash',
          primary_model: null,
          fallback_used: null,
          attempted_models: [],
          context_sections: [],
          duration_ms: null,
          usage: null,
        }}
      />,
    );
    expect(screen.getByTestId('run-record-model')).toHaveTextContent('gemini/gemini-2.0-flash');
    expect(screen.queryByTestId('run-record-duration')).toBeNull();
    expect(screen.queryByTestId('run-record-fallback-badge')).toBeNull();
    expect(screen.getByTestId('run-record-strip')).not.toHaveTextContent('0ms');
  });

  it('wires RunRecordStrip into AdvisorBrief and ReviewFlow (with 3-question process-coach subtitle)', async () => {
    mocks.getLatestBrief.mockResolvedValueOnce({
      id: 10,
      report_type: 'brief',
      content_json: { macro_outlook: { narrative: 'Rules within bounds.' } },
      content_markdown: '# Brief',
      model_used: 'deepseek/deepseek-chat',
      created_at: '2026-12-24T15:00:00Z',
      context_config: { tiers: {} },
      usage: { prompt_tokens: 800, completion_tokens: 400, total_tokens: 1200 },
      run_meta: {
        model_used: 'deepseek/deepseek-chat',
        primary_model: 'gemini/gemini-2.5-flash',
        fallback_used: true,
        attempted_models: ['gemini/gemini-2.5-flash', 'deepseek/deepseek-chat'],
        context_sections: ['rule_exceptions', 'portfolio'],
        duration_ms: 2100,
        usage: { prompt_tokens: 800, completion_tokens: 400, total_tokens: 1200 },
      },
    });
    mocks.getBriefHistory.mockResolvedValueOnce([]);

    const briefView = render(<AdvisorBrief />, { initialEntries: ['/advisor/brief'] });
    expect(await screen.findByTestId('run-record-fallback-badge')).toHaveTextContent('gemini/gemini-2.5-flash → deepseek/deepseek-chat');
    expect(screen.getByTestId('run-record-duration')).toHaveTextContent('2.1s');
    briefView.unmount();

    // ReviewFlow setup subtitle + saved review RunRecordStrip
    mocks.getReviewHistory.mockResolvedValueOnce([
      {
        id: 7,
        title: 'Q4 Process Review',
        model_used: 'gemini/gemini-2.5-flash',
        created_at: '2026-12-24T12:00:00Z',
        period_start: '2026-11-01',
        period_end: '2026-11-30',
        fallback_used: false,
        duration_ms: 1500,
      },
    ]);
    mocks.getReviewById.mockResolvedValueOnce({
      id: 7,
      title: 'Q4 Process Review',
      model_used: 'gemini/gemini-2.5-flash',
      created_at: '2026-12-24T12:00:00Z',
      period_start: '2026-11-01',
      period_end: '2026-11-30',
      content_json: { trade_summary: { narrative: 'Followed ratio bands.' } },
      content_markdown: '# Review',
      prompt_text: null,
      raw_response_text: null,
      run_meta: {
        model_used: 'gemini/gemini-2.5-flash',
        primary_model: 'gemini/gemini-2.5-flash',
        fallback_used: false,
        attempted_models: ['gemini/gemini-2.5-flash'],
        context_sections: ['identity', 'strategy', 'transactions'],
        duration_ms: 1500,
        usage: null,
      },
    });

    const defaultCfg = {
      tiers: {
        identity: { enabled: true, detail: 'summary' as const },
        portfolio: { enabled: true, detail: 'summary' as const },
        market: { enabled: false, detail: 'summary' as const },
        strategy: { enabled: true, detail: 'summary' as const },
        transactions: { enabled: true, detail: 'summary' as const, timeframe: '30d' as const },
      },
      include_realtime: false,
    };

    render(<ReviewFlow contextConfig={defaultCfg} />);
    expect(screen.getByText(/3 focused process-discipline questions/i)).toBeInTheDocument();
    fireEvent.click(await screen.findByRole('button', { name: 'Open' }));
    expect(await screen.findByTestId('run-record-strip')).toHaveTextContent('gemini/gemini-2.5-flash');
    expect(screen.getByTestId('run-record-duration')).toHaveTextContent('1.5s');
  });
});

describe('ChainHealthCheckCard on /ai-models', () => {
  it('auto-loads static chain health + recent runs on /ai-models and runs 1-click live probe in EN & zh-CN', async () => {
    mocks.getFullLLMSettings.mockResolvedValue({
      channels: [
        { name: 'Google Gemini', provider: 'gemini', enabled: true, api_key_env: 'GEMINI_API_KEY', key_status: 'configured', models: ['gemini-2.5-flash'] },
      ],
      primary_model: 'gemini/gemini-2.5-flash',
      fallback_models: ['deepseek/deepseek-chat'],
      temperature: 0.2,
      max_output_tokens: 2048,
      key_source: 'env_file',
      keys_editable: true,
    });

    render(<Settings />, { initialEntries: ['/ai-models'] });

    const card = await screen.findByTestId('chain-health-check-card');
    await waitFor(() => expect(mocks.getLLMHealthCheck).toHaveBeenCalledTimes(1));
    expect(card).toHaveTextContent('Healthy');
    expect(card).toHaveTextContent('2 / 3 ready');
    expect(screen.getByTestId('chain-step-0')).toHaveTextContent('Primary');
    expect(screen.getByTestId('chain-step-2')).toHaveTextContent('Missing API key');
    expect(screen.getByTestId('recent-llm-run-88')).toHaveTextContent('3.9s');
    expect(screen.getByTestId('recent-llm-run-88')).toHaveTextContent('Fallback');

    // Trigger 1-click live probe
    fireEvent.click(screen.getByTestId('test-active-chain-btn'));
    await waitFor(() => expect(mocks.runLLMHealthCheck).toHaveBeenCalledWith(true));
    expect(await screen.findByText(/RateLimitError/i)).toBeInTheDocument();
    expect(card).toHaveTextContent('OK · 610ms');
    expect(card).toHaveTextContent('Degraded');

    // Switch to zh-CN
    await act(async () => { await i18n.changeLanguage('zh-CN'); });
    expect(screen.getByTestId('chain-health-check-card')).toHaveTextContent('模型链健康检查');
    expect(screen.getByTestId('test-active-chain-btn')).toHaveTextContent('测试当前模型链');
  });
});
