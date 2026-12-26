/** Phase 3A Scenario Pack Export 2.0 UI & API client tests. Synthetic fixtures only. */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '../test-utils';
import i18n from '../src/i18n';
import { withServed } from '../src/services/servedCurrency';
import {
  ExportAPI,
  parseContentDispositionFilename,
  type ScenarioPackCatalogResponse,
} from '../src/services/api/market';
import { ScenarioPackExportModal } from '../components/export/ScenarioPackExportModal';
import { MonthlyCheckCockpit } from '../components/monthly-check/MonthlyCheckCockpit';
import type { MonthlyCheckResponse } from '../components/monthly-check/monthlyCheckTypes';

const authFetchMock = vi.hoisted(() => vi.fn());
const getMonthlyCheckSnapshotMock = vi.hoisted(() => vi.fn());

vi.mock('../src/services/authFetch', () => ({
  authFetch: (...args: unknown[]) => authFetchMock(...args),
  createAuthSSE: vi.fn(),
  getAuthToken: () => null,
}));

vi.mock('../src/services/api/monthlyCheck', () => ({
  monthlyCheckApi: { getMonthlyCheckSnapshot: (...args: unknown[]) => getMonthlyCheckSnapshotMock(...args) },
}));

const CATALOG_FIXTURE: ScenarioPackCatalogResponse = {
  packs: [
    { id: 'monthly_check', requires_asset_id: false, default_filename_prefix: 'Huinsight_Monthly_Check_Pack', section_keys: ['readiness'] },
    { id: 'quarterly_north_star', requires_asset_id: false, default_filename_prefix: 'Huinsight_Quarterly_North_Star_Pack', section_keys: ['north_star'] },
    { id: 'single_asset_decision', requires_asset_id: true, default_filename_prefix: 'Huinsight_Single_Asset', section_keys: ['position_summary'] },
    { id: 'risk_verification', requires_asset_id: false, default_filename_prefix: 'Huinsight_Risk_Verification_Pack', section_keys: ['liquidity_isolation'] },
    { id: 'full', requires_asset_id: false, default_filename_prefix: 'Personal_Investment_Analysis_Context', section_keys: ['portfolio_state'] },
  ],
  candidate_assets: [
    {
      asset_id: 'DEMO_EQ_A',
      display_name: 'ACME Broad Index ETF',
      asset_class: 'US Equity',
      asset_class_cn: '美股',
      is_held: true,
      has_thesis: true,
      has_anchor: true,
    },
    {
      asset_id: 'DEMO_WATCH_B',
      display_name: 'Synthetic Watch Corp',
      asset_class: 'Equity',
      asset_class_cn: '股票',
      is_held: false,
      has_thesis: false,
      has_anchor: true,
    },
  ],
};

function makeJsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ 'Content-Type': 'application/json' }),
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as unknown as Response;
}

function makeMarkdownResponse(markdown: string, headersInit?: Record<string, string>, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({
      'Content-Type': 'text/markdown; charset=utf-8',
      'X-Reporting-Currency': 'CNY',
      ...headersInit,
    }),
    text: async () => markdown,
    blob: async () => new Blob([markdown], { type: 'text/markdown' }),
    json: async () => ({}),
  } as unknown as Response;
}

function makeMinimalCockpitSnapshot(): MonthlyCheckResponse {
  const cnyResp = { headers: new Headers({ 'X-Reporting-Currency': 'CNY' }) } as unknown as Response;
  const base: MonthlyCheckResponse = {
    reporting_currency: 'CNY',
    fx_rate: 7.0,
    fx_as_of: '2026-12-24',
    currency_meta: {
      requested: 'CNY', requested_from: 'default', fx_pair: 'USDCNY',
      fx_source: 'FRED:DEXCHUS', fx_basis: 'stored', reason: null,
    },
    as_of: '2026-12-24',
    checklist_summary: {
      overall_status: 'ready', partial: false, has_blockers: false, blocker_reasons: [],
      data_ready: true, month_end_waiting_incomplete: false, month_end_overdue: false,
      stale_sources_count: 0, unknown_sources_count: 0, month_end_state: 'reviewed',
      ratio_actions_count: 0, ratio_exception_count: 0, unexempted_drifting_count: 0,
      valuation_recheck_count: 0, valuation_vetoed_count: 0, valuation_incomplete_count: 0,
      anchors_alert_count: 0, deadlines_overdue_count: 0, deadlines_due_soon_count: 0,
      theses_due_count: 0, exemptions_expired_count: 0, decisions_required_count: 0,
      valuation_not_assessed_count: 0,
    },
    failed_sections: [],
    intake_and_freshness: null,
    ratio_management: null,
    valuation: null,
    watchers: null,
    decisions_queue: null,
  };
  return withServed(cnyResp, base);
}

beforeEach(async () => {
  vi.clearAllMocks();
  authFetchMock.mockImplementation(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes('/market/fx-rate')) {
      return makeJsonResponse({ rate: 7.0, as_of: '2026-12-24', stale: false, reason: null });
    }
    if (url.includes('/settings/reporting-currency')) {
      return makeJsonResponse({ reporting_currency: 'CNY', stored: 'CNY', usd_rate_available: true });
    }
    if (url.includes('/export/scenario-packs')) {
      return makeJsonResponse(CATALOG_FIXTURE);
    }
    if (url.includes('/export/ai-context')) {
      return makeMarkdownResponse('# Monthly Check Pack\nAs of: 2026-12-24 | Pack: monthly_check\nAmounts in CNY; USD/CNY 7.0000 (2026-12-24, stored).', {
        'Content-Disposition': 'attachment; filename="Huinsight_Monthly_Check_Pack_20261224.md"',
        'X-Scenario-Pack': 'monthly_check',
        'X-Content-Language': 'en',
      });
    }
    return makeJsonResponse({});
  });
  Object.defineProperty(navigator, 'clipboard', {
    value: { writeText: vi.fn().mockResolvedValue(undefined) },
    configurable: true,
    writable: true,
  });
  Object.defineProperty(URL, 'createObjectURL', {
    value: vi.fn().mockReturnValue('blob:synthetic-pack'),
    configurable: true,
    writable: true,
  });
  Object.defineProperty(URL, 'revokeObjectURL', {
    value: vi.fn(),
    configurable: true,
    writable: true,
  });
  await act(async () => {
    await i18n.changeLanguage('en');
  });
});

afterEach(async () => {
  cleanup();
  vi.restoreAllMocks();
  await act(async () => {
    await i18n.changeLanguage('en');
  });
});

describe('ExportAPI client & Content-Disposition parsing', () => {
  it('keeps zero-arg downloadAiContext() backwards-compatible and parses filenames with safe fallbacks', async () => {
    const createUrlSpy = vi.mocked(URL.createObjectURL);
    const revokeUrlSpy = vi.mocked(URL.revokeObjectURL);
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

    // Zero-arg call hits exact /api/export/ai-context with no extra query string
    authFetchMock.mockResolvedValueOnce(makeMarkdownResponse('# Legacy Full'));
    await ExportAPI.downloadAiContext();
    expect(authFetchMock).toHaveBeenCalledWith('/api/export/ai-context');
    expect(createUrlSpy).toHaveBeenCalledTimes(1);
    expect(clickSpy).toHaveBeenCalledTimes(1);
    expect(revokeUrlSpy).toHaveBeenCalledWith('blob:synthetic-pack');

    // Header parsing & non-ASCII fallback
    expect(
      parseContentDispositionFilename('attachment; filename="Huinsight_Risk_Verification_Pack_20261224.md"'),
    ).toBe('Huinsight_Risk_Verification_Pack_20261224.md');
    expect(
      parseContentDispositionFilename(null, { pack: 'single_asset_decision', assetId: '中文标的/DEMO_EQ_A' }),
    ).toMatch(/^Huinsight_Single_Asset_DEMO_EQ_A_\d{8}\.md$/);

    // fetchScenarioPack returns structured headers + markdown
    authFetchMock.mockResolvedValueOnce(
      makeMarkdownResponse('# Single Asset\n¥100,000', {
        'Content-Disposition': 'attachment; filename=Huinsight_Single_Asset_DEMO_EQ_A_20261224.md',
        'X-Scenario-Pack': 'single_asset_decision',
        'X-Content-Language': 'zh-CN',
        'X-Reporting-Currency': 'USD',
      }),
    );
    const fetched = await ExportAPI.fetchScenarioPack({
      pack: 'single_asset_decision',
      assetId: 'DEMO_EQ_A',
      language: 'zh-CN',
    });
    expect(authFetchMock).toHaveBeenLastCalledWith(
      '/api/export/ai-context?pack=single_asset_decision&asset_id=DEMO_EQ_A&language=zh-CN',
    );
    expect(fetched).toEqual({
      markdown: '# Single Asset\n¥100,000',
      filename: 'Huinsight_Single_Asset_DEMO_EQ_A_20261224.md',
      pack: 'single_asset_decision',
      reportingCurrency: 'USD',
      contentLanguage: 'zh-CN',
    });
  });
});

describe('ScenarioPackExportModal UI', () => {
  it('mounts lazily with zero catalog requests while closed, then loads catalog and supports all 4 packs + full', async () => {
    const onClose = vi.fn();
    const { rerender } = render(
      <ScenarioPackExportModal open={false} onClose={onClose} defaultPack="risk_verification" />,
    );
    expect(screen.queryByTestId('scenario-pack-export-modal')).toBeNull();
    expect(authFetchMock.mock.calls.some(([u]) => String(u).includes('/export/scenario-packs'))).toBe(false);

    rerender(<ScenarioPackExportModal open={true} onClose={onClose} defaultPack="risk_verification" />);
    await screen.findByTestId('scenario-pack-export-modal');
    await waitFor(() => {
      expect(authFetchMock.mock.calls.some(([u]) => String(u).includes('/export/scenario-packs'))).toBe(true);
    });

    // defaultPack="risk_verification" is preselected
    expect(screen.getByTestId('scenario-pack-card-risk_verification')).toHaveAttribute('aria-checked', 'true');

    for (const packId of ['monthly_check', 'quarterly_north_star', 'single_asset_decision', 'risk_verification', 'full'] as const) {
      fireEvent.click(screen.getByTestId(`scenario-pack-card-${packId}`));
      expect(screen.getByTestId(`scenario-pack-card-${packId}`)).toHaveAttribute('aria-checked', 'true');
    }
  });

  it('gates Copy Markdown and Download .md on single_asset_decision until an asset is selected, then copies & downloads', async () => {
    const createUrlSpy = vi.mocked(URL.createObjectURL).mockReturnValue('blob:single-asset');
    const anchorDownloads: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      anchorDownloads.push(this.download);
    });

    render(<ScenarioPackExportModal open={true} onClose={vi.fn()} defaultPack="single_asset_decision" />);
    const picker = await screen.findByTestId('scenario-pack-asset-picker');
    const select = await within(picker).findByRole('combobox');

    const copyBtn = screen.getByRole('button', { name: /Copy Markdown/i });
    const downloadBtn = screen.getByRole('button', { name: /Download \.md/i });
    expect(copyBtn).toBeDisabled();
    expect(downloadBtn).toBeDisabled();
    expect(screen.getByTestId('scenario-pack-select-asset-hint')).toBeInTheDocument();

    // Option formats asset_id, display_name, and localizedClassName(asset_class, asset_class_cn, 'en')
    expect(within(select).getByRole('option', { name: /DEMO_EQ_A — ACME Broad Index ETF \(US Equity · Held · Thesis · Anchor\)/ })).toBeInTheDocument();

    fireEvent.change(select, { target: { value: 'DEMO_EQ_A' } });
    expect(copyBtn).not.toBeDisabled();
    expect(downloadBtn).not.toBeDisabled();

    // Switch output language toggle to zh-CN and copy Markdown
    const langSelect = screen.getByLabelText('Output language');
    fireEvent.change(langSelect, { target: { value: 'zh-CN' } });

    authFetchMock.mockImplementationOnce(async () =>
      makeMarkdownResponse('# 单标的决策包 · DEMO_EQ_A\n金额单位：人民币', {
        'Content-Disposition': 'attachment; filename="Huinsight_Single_Asset_DEMO_EQ_A_20261224.md"',
        'X-Scenario-Pack': 'single_asset_decision',
        'X-Content-Language': 'zh-CN',
      }),
    );
    fireEvent.click(copyBtn);

    await waitFor(() => {
      expect(navigator.clipboard.writeText).toHaveBeenCalledWith('# 单标的决策包 · DEMO_EQ_A\n金额单位：人民币');
    });
    expect(authFetchMock).toHaveBeenLastCalledWith(
      '/api/export/ai-context?pack=single_asset_decision&asset_id=DEMO_EQ_A&language=zh-CN',
    );
    expect(await screen.findByTestId('scenario-pack-copied-notice')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Copied!/i })).toBeInTheDocument();

    // Download .md
    authFetchMock.mockImplementationOnce(async () =>
      makeMarkdownResponse('# 单标的决策包 · DEMO_EQ_A', {
        'Content-Disposition': 'attachment; filename="Huinsight_Single_Asset_DEMO_EQ_A_20261224.md"',
      }),
    );
    fireEvent.click(downloadBtn);
    await waitFor(() => {
      expect(createUrlSpy).toHaveBeenCalled();
    });
    expect(anchorDownloads).toContain('Huinsight_Single_Asset_DEMO_EQ_A_20261224.md');
  });

  it('surfaces ActionErrorBanner on API failure or clipboard denial and localizes copy in zh-CN', async () => {
    await act(async () => {
      await i18n.changeLanguage('zh-CN');
    });

    render(<ScenarioPackExportModal open={true} onClose={vi.fn()} defaultPack="single_asset_decision" />);
    const picker = await screen.findByTestId('scenario-pack-asset-picker');
    const select = await within(picker).findByRole('combobox');

    // Verify zh-CN UI copy & localizedClassName ('美股')
    expect(screen.getByText('导出场景上下文包')).toBeInTheDocument();
    expect(screen.getByText('月检包')).toBeInTheDocument();
    expect(screen.getByText('季度北极星包')).toBeInTheDocument();
    expect(screen.getByText('单标的决策包')).toBeInTheDocument();
    expect(screen.getByText('风控核验包')).toBeInTheDocument();
    expect(within(select).getByRole('option', { name: /DEMO_EQ_A — ACME Broad Index ETF（美股 · 在持 · 持有逻辑 · 估值锚点）/ })).toBeInTheDocument();

    // Switch to monthly_check and simulate API 503 failure
    fireEvent.click(screen.getByTestId('scenario-pack-card-monthly_check'));
    authFetchMock.mockResolvedValueOnce(
      makeJsonResponse({ error: { code: 'ERR_DB_BUSY', message: 'Database temporarily busy' } }, 503),
    );
    fireEvent.click(screen.getByRole('button', { name: /复制Markdown/ }));
    const errBanner = await screen.findByTestId('scenario-pack-export-error');
    expect(errBanner).toHaveTextContent('Database temporarily busy');

    // Simulate clipboard failure fallback message in zh-CN
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: vi.fn().mockRejectedValue(new Error('NotAllowedError')) },
      configurable: true,
      writable: true,
    });
    fireEvent.click(screen.getByRole('button', { name: /复制Markdown/ }));
    await waitFor(() => {
      expect(screen.getByTestId('scenario-pack-export-error')).toHaveTextContent('无法复制到剪贴板，请改用「下载.md」。');
    });
  });

  it('falls back to static 5-pack catalog with ActionErrorBanner if catalog fetch fails, and opens from MonthlyCheckCockpit with monthly_check preselected', async () => {
    authFetchMock.mockImplementationOnce(async (input: RequestInfo | URL) => {
      if (String(input).includes('/export/scenario-packs')) {
        return makeJsonResponse({ error: { code: 'ERR_CATALOG', message: 'Catalog temporarily unavailable' } }, 500);
      }
      return makeJsonResponse({});
    });
    const { unmount } = render(<ScenarioPackExportModal open={true} onClose={vi.fn()} />);
    expect(await screen.findByTestId('scenario-pack-export-error')).toHaveTextContent('Catalog temporarily unavailable');
    expect(screen.getByTestId('scenario-pack-card-full')).toBeInTheDocument();
    unmount();

    authFetchMock.mockClear();
    getMonthlyCheckSnapshotMock.mockResolvedValue(makeMinimalCockpitSnapshot());
    render(<MonthlyCheckCockpit />);

    await screen.findByTestId('monthly-check-readiness-strip');
    expect(authFetchMock.mock.calls.some(([u]) => String(u).includes('/export/scenario-packs'))).toBe(false);

    const exportBtn = screen.getByRole('button', { name: /Export Pack/ });
    fireEvent.click(exportBtn);

    await screen.findByTestId('scenario-pack-export-modal');
    expect(screen.getByTestId('scenario-pack-card-monthly_check')).toHaveAttribute('aria-checked', 'true');
  });
});
