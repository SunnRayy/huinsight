/** Phase 1C tests: Month-End Intake Desk (P13) & Per-Source Freshness Editor (A4). */
import React from 'react';
import fs from 'node:fs';
import path from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '../test-utils';
import i18n from '../src/i18n';
import enSystem from '../src/i18n/locales/en/system.json';
import zhSystem from '../src/i18n/locales/zh-CN/system.json';
import { MonthEndIntakeDesk } from '../components/intake/MonthEndIntakeDesk';
import { DataSourceManager } from '../components/settings/DataSourceManager';
import { IntakeApiError, type IntakeBatch, type PreflightReport } from '../components/intake/intakeTypes';

const apiMocks = vi.hoisted(() => ({
  createIntakeBatch: vi.fn(),
  uploadIntakeFile: vi.fn(),
  overrideIntakeFile: vi.fn(),
  deleteIntakeFile: vi.fn(),
  validateIntakeBatch: vi.fn(),
  commitIntakeBatch: vi.fn(),
  getLatestIntakeRun: vi.fn(),
  updateSourceFreshness: vi.fn(),
}));

const settingsMocks = vi.hoisted(() => ({
  getSources: vi.fn(),
  getSourceHealth: vi.fn(),
  getMarketDataStatus: vi.fn(),
  getRefreshSchedule: vi.fn(),
  updateSources: vi.fn(),
}));

vi.mock('../src/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/services/api')>();
  return {
    ...actual,
    api: { ...actual.api, ...apiMocks },
    SettingsAPI: { ...actual.SettingsAPI, ...settingsMocks },
  };
});

function makeBatch(overrides: Partial<IntakeBatch> = {}): IntakeBatch {
  return {
    batch_id: 'batch-001',
    target_month: '2026-11',
    created_at: '2026-12-02T10:00:00Z',
    expires_at: '2026-12-02T11:00:00Z',
    sync_allowed: false,
    files: [
      {
        file_id: 'f-1',
        original_filename: 'Summary_Draft.xlsx',
        stored_name: 'f-1.xlsx',
        size_bytes: 20480,
        reader_key: 'financial_summary',
        role: 'workbook',
        confidence: 'high',
        detected_by: 'sheets',
        report_date: '2026-11-30',
        suggested_filename: 'Financial_Summary_202611.xlsx',
        commit_filename: 'Financial_Summary_202611.xlsx',
        target_pattern: '*.xlsx',
        reason: null,
      },
      {
        file_id: 'f-2',
        original_filename: 'Broker_Pos.csv',
        stored_name: 'f-2.csv',
        size_bytes: 4096,
        reader_key: 'schwab',
        role: 'positions',
        confidence: 'high',
        detected_by: 'headers',
        report_date: '2026-11-30',
        suggested_filename: 'Individual-Positions-2026-11-30.csv',
        commit_filename: 'Individual-Positions-2026-11-30.csv',
        target_pattern: 'Individual-Positions-*.csv',
        reason: null,
      },
    ],
    ...overrides,
  };
}

function makeReport(overrides: Partial<PreflightReport> = {}): PreflightReport {
  return {
    target_month: '2026-11',
    month_end: '2026-11-30',
    pass_count: 2,
    info_count: 1,
    warn_count: 0,
    fail_count: 0,
    can_commit: true,
    requires_warning_ack: false,
    checks: [
      {
        check_id: 'PF-01',
        category: 'workbook_integrity',
        title_key: 'intake.checks.cachedFormulas',
        severity: 'pass',
        blocking: false,
        file: 'Summary_Draft.xlsx',
        file_origin: 'staged',
        sheet: null,
        row: null,
        cell: null,
        detail: 'All formulas have cached values.',
        fix_hint: null,
      },
      {
        check_id: 'PF-08',
        category: 'summary',
        title_key: 'intake.checks.batchSummary',
        severity: 'info',
        blocking: false,
        file: null,
        file_origin: null,
        sheet: null,
        row: null,
        cell: null,
        detail: 'Target month 2026-11 summary.',
        fix_hint: null,
        data: {
          currency: 'CNY',
          basis: 'raw_workbook',
          target_month: '2026-11',
          month_end: '2026-11-30',
          twr_scope_total: 500000,
          twr_scope_share_of_liquid_pct: 72.4,
          external_flows: { count: 2, net_sum: 10000, currency: 'CNY' },
          rsu_cumulative_shares: { ACME: 120 },
          filename_renames: [
            { original: 'Summary_Draft.xlsx', commit: 'Financial_Summary_202611.xlsx', reader_key: 'financial_summary', role: 'workbook' },
          ],
          projected_readers_present: ['financial_summary', 'schwab'],
          ttfund_cli_staged: false,
        },
      },
    ],
    ...overrides,
  };
}

beforeEach(async () => {
  vi.clearAllMocks();
  await i18n.changeLanguage('en');
  apiMocks.getLatestIntakeRun.mockResolvedValue({ latest: null });
});

describe('Month-End Intake Desk (P13)', () => {
  it('uploads multiple files sequentially 1-per-request, auto-validates, and wraps PF-08 money figures in .money-value', async () => {
    const emptyBatch = makeBatch({ files: [] });
    const afterOne = makeBatch({ files: [makeBatch().files[0]] });
    const afterTwo = makeBatch();
    const order: string[] = [];

    apiMocks.createIntakeBatch.mockImplementation(async () => {
      order.push('create');
      return emptyBatch;
    });
    apiMocks.uploadIntakeFile.mockImplementation(async (_id: string, file: File) => {
      order.push(`upload:${file.name}`);
      return file.name === 'Summary_Draft.xlsx' ? afterOne : afterTwo;
    });
    apiMocks.validateIntakeBatch.mockImplementation(async () => {
      order.push('validate');
      return makeReport();
    });

    render(<MonthEndIntakeDesk />);
    const input = screen.getByTestId('intake-file-input') as HTMLInputElement;
    const f1 = new File(['xlsx-bytes'], 'Summary_Draft.xlsx');
    const f2 = new File(['csv-bytes'], 'Broker_Pos.csv');

    fireEvent.change(input, { target: { files: [f1, f2] } });

    await waitFor(() => expect(screen.getByTestId('preflight-report')).toBeInTheDocument());
    expect(order).toEqual(['create', 'upload:Summary_Draft.xlsx', 'upload:Broker_Pos.csv', 'validate']);
    expect(screen.getByText(/Will save as Financial_Summary_202611\.xlsx/)).toBeInTheDocument();

    // PF-08 Demo Mode .money-value check (totals, external flows, and RSU share counts)
    const scopeTotal = screen.getByTestId('pf08-twr-scope-total');
    const flowsNet = screen.getByTestId('pf08-external-flows-net');
    const rsuShares = screen.getByTestId('pf08-rsu-ACME');
    expect(scopeTotal).toHaveClass('money-value');
    expect(flowsNet).toHaveClass('money-value');
    expect(rsuShares).toHaveClass('money-value');
    expect(scopeTotal.textContent).toContain('500,000.00');
    expect(flowsNet.textContent).toContain('10,000.00');
    expect(rsuShares.textContent).toBe('120');

    // Localhost sync guard: sync_allowed=false disables sync checkbox
    const syncCheckbox = screen.getByTestId('intake-trigger-sync') as HTMLInputElement;
    expect(syncCheckbox.disabled).toBe(true);
    expect(syncCheckbox.checked).toBe(false);
  });

  it('disables Commit on blocking failure and unlocks Commit only after warning acknowledgement', async () => {
    apiMocks.createIntakeBatch.mockResolvedValue(makeBatch({ files: [] }));
    apiMocks.uploadIntakeFile.mockResolvedValue(makeBatch({ files: [makeBatch().files[0]] }));
    apiMocks.validateIntakeBatch.mockResolvedValueOnce(makeReport({
      fail_count: 1,
      can_commit: false,
      checks: [
        {
          check_id: 'PF-03a',
          category: 'formula_integrity',
          title_key: 'intake.checks.noHardcodedFx',
          severity: 'fail',
          blocking: true,
          file: 'Summary_Draft.xlsx',
          file_origin: 'staged',
          sheet: '资产负债',
          row: 46,
          cell: 'M46',
          detail: 'Formula multiplies by literal FX rate.',
          fix_hint: 'Reference USD Rate cell instead.',
        },
      ],
    }));

    render(<MonthEndIntakeDesk />);
    const input = screen.getByTestId('intake-file-input');
    fireEvent.change(input, { target: { files: [new File(['a'], 'Summary_Draft.xlsx')] } });

    await waitFor(() => expect(screen.getByTestId('preflight-failures')).toBeInTheDocument());
    expect(screen.getByText('资产负债 · M46')).toBeInTheDocument();
    const commitBtn = screen.getByRole('button', { name: /Commit files/i });
    expect(commitBtn).toBeDisabled();
    expect(screen.queryByTestId('intake-ack-warnings')).not.toBeInTheDocument();

    // Now re-check returns a warning with 0 blocking failures
    apiMocks.validateIntakeBatch.mockResolvedValueOnce(makeReport({
      warn_count: 1,
      fail_count: 0,
      can_commit: true,
      requires_warning_ack: true,
      checks: [
        {
          check_id: 'PF-02',
          category: 'data_freshness',
          title_key: 'intake.checks.unchangedRawInput',
          severity: 'warn',
          blocking: false,
          file: 'Summary_Draft.xlsx',
          file_origin: 'staged',
          sheet: '资产负债',
          row: 46,
          cell: 'D46',
          detail: 'Balance matches prior month.',
          fix_hint: 'Confirm balance is genuinely unchanged.',
        },
      ],
    }));
    fireEvent.click(screen.getByTestId('intake-recheck-btn'));

    await waitFor(() => expect(screen.getByTestId('preflight-warnings')).toBeInTheDocument());
    const ack = screen.getByTestId('intake-ack-warnings') as HTMLInputElement;
    expect(ack.checked).toBe(false);
    expect(screen.getByRole('button', { name: /Commit files/i })).toBeDisabled();

    fireEvent.click(ack);
    expect(screen.getByRole('button', { name: /Commit files/i })).toBeEnabled();
  });

  it('handles 410 expired batch with inline reset CTA and 503 rollback_incomplete with unrestored files', async () => {
    const onCommitted = vi.fn();
    apiMocks.createIntakeBatch.mockResolvedValue(makeBatch({ files: [], sync_allowed: true }));
    apiMocks.uploadIntakeFile.mockResolvedValue(makeBatch({ files: [makeBatch().files[0]], sync_allowed: true }));
    apiMocks.validateIntakeBatch.mockResolvedValue(makeReport());
    apiMocks.commitIntakeBatch.mockRejectedValueOnce(
      new IntakeApiError('Rollback could not restore GCS', 503, {
        code: 'ERR_INTAKE_COMMIT_FAILED',
        rollback_incomplete: true,
        unrestored_files: ['financial_summary/Financial_Summary_202611.xlsx'],
      }),
    );

    render(<MonthEndIntakeDesk onCommitted={onCommitted} />);
    fireEvent.change(screen.getByTestId('intake-file-input'), {
      target: { files: [new File(['a'], 'Summary_Draft.xlsx')] },
    });

    await waitFor(() => expect(screen.getByRole('button', { name: /Commit & Sync/i })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: /Commit & Sync/i }));

    const inlineErr = await screen.findByTestId('intake-inline-error');
    expect(inlineErr).toHaveTextContent('financial_summary/Financial_Summary_202611.xlsx');
    expect(inlineErr).toHaveTextContent(/rollback could not restore/i);

    // Next attempt hits 410 expired batch -> shows reset CTA
    apiMocks.commitIntakeBatch.mockRejectedValueOnce(
      new IntakeApiError('Batch expired', 410, { code: 'ERR_INTAKE_BATCH_EXPIRED' }),
    );
    fireEvent.click(screen.getByRole('button', { name: /Commit & Sync/i }));

    const resetBtn = await screen.findByTestId('intake-expired-reset');
    fireEvent.click(resetBtn);
    expect(screen.queryByTestId('intake-staged-files')).not.toBeInTheDocument();
    expect(onCommitted).not.toHaveBeenCalled();
  });

  it('offers one-click Apply rename on PF-00b warnings and calls overrideIntakeFile + re-validates', async () => {
    const initialBatch = makeBatch({ files: [makeBatch().files[1]] });
    const renamedBatch = makeBatch({
      files: [{ ...makeBatch().files[1], commit_filename: 'Individual-Positions-2026-11-30-z.csv' }],
    });
    apiMocks.createIntakeBatch.mockResolvedValue(makeBatch({ files: [] }));
    apiMocks.uploadIntakeFile.mockResolvedValue(initialBatch);
    apiMocks.validateIntakeBatch.mockResolvedValueOnce(makeReport({
      warn_count: 1,
      fail_count: 0,
      requires_warning_ack: true,
      checks: [
        {
          check_id: 'PF-00b',
          category: 'file_selection',
          title_key: 'intake.checks.alphabeticalSelection',
          severity: 'warn',
          blocking: false,
          file: 'Individual-Positions-2026-11-30.csv',
          file_origin: 'staged',
          sheet: null,
          row: null,
          cell: null,
          detail: 'Existing file sorts after staged upload.',
          fix_hint: "Rename commit_filename to 'Individual-Positions-2026-11-30-z.csv'.",
          data: {
            existing_winner: 'Individual-Positions-2026-11-30_older.csv',
            suggested_commit_filename: 'Individual-Positions-2026-11-30-z.csv',
          },
        },
      ],
    }));
    apiMocks.overrideIntakeFile.mockResolvedValue(renamedBatch);
    apiMocks.validateIntakeBatch.mockResolvedValueOnce(makeReport({ warn_count: 0, fail_count: 0 }));

    render(<MonthEndIntakeDesk />);
    fireEvent.change(screen.getByTestId('intake-file-input'), {
      target: { files: [new File(['csv'], 'Broker_Pos.csv')] },
    });

    const applyBtn = await screen.findByTestId('apply-rename-f-2');
    expect(applyBtn).toHaveTextContent('Apply rename');
    fireEvent.click(applyBtn);

    await waitFor(() =>
      expect(apiMocks.overrideIntakeFile).toHaveBeenCalledWith('batch-001', 'f-2', {
        commit_filename: 'Individual-Positions-2026-11-30-z.csv',
      }),
    );
    await waitFor(() => expect(apiMocks.validateIntakeBatch).toHaveBeenCalledTimes(2));
  });

  it('hides unknown:unsupported option for recognized files, ignores unknown override, and localizes enums in zh-CN', async () => {
    await i18n.changeLanguage('zh-CN');
    const mixedBatch = makeBatch({
      files: [
        { ...makeBatch().files[0], detected_by: 'content', confidence: 'high' },
        {
          file_id: 'f-unk',
          original_filename: 'mystery.csv',
          stored_name: 'f-unk.csv',
          size_bytes: 512,
          reader_key: 'unknown',
          role: 'unsupported',
          confidence: 'none',
          detected_by: 'unsupported',
          report_date: null,
          suggested_filename: null,
          commit_filename: 'mystery.csv',
          target_pattern: null,
          reason: 'Unrecognized file',
        },
      ],
    });
    apiMocks.createIntakeBatch.mockResolvedValue(makeBatch({ files: [] }));
    apiMocks.uploadIntakeFile.mockResolvedValue(mixedBatch);
    apiMocks.validateIntakeBatch.mockResolvedValue(makeReport());

    render(<MonthEndIntakeDesk />);
    fireEvent.change(screen.getByTestId('intake-file-input'), {
      target: { files: [new File(['x'], 'Summary_Draft.xlsx')] },
    });

    const knownRow = await screen.findByTestId('staged-file-f-1');
    expect(knownRow).toHaveTextContent('按内容识别 · 高置信度');
    expect(knownRow.textContent).not.toContain('content · high');
    const knownSelect = within(knownRow).getByLabelText('Summary_Draft.xlsx 的数据源类型') as HTMLSelectElement;
    const knownOptionValues = Array.from(knownSelect.options).map(o => o.value);
    expect(knownOptionValues).not.toContain('unknown:unsupported');

    const unkRow = screen.getByTestId('staged-file-f-unk');
    const unkSelect = within(unkRow).getByLabelText('mystery.csv 的数据源类型') as HTMLSelectElement;
    expect(Array.from(unkSelect.options).map(o => o.value)).toContain('unknown:unsupported');
    fireEvent.change(unkSelect, { target: { value: 'unknown:unsupported' } });
    expect(apiMocks.overrideIntakeFile).not.toHaveBeenCalled();
  });

  it('covers every intake.checks.* key emitted by backend src/services/intake/*.py in both EN and zh-CN', () => {
    const intakeDir = path.resolve(__dirname, '../../src/services/intake');
    const pyFiles = fs.readdirSync(intakeDir).filter(f => f.endsWith('.py'));
    const emitted = new Set<string>();
    const re = /intake\.checks\.([A-Za-z0-9_]+)/g;
    for (const file of pyFiles) {
      const content = fs.readFileSync(path.join(intakeDir, file), 'utf-8');
      for (const m of content.matchAll(re)) {
        emitted.add(m[1]);
      }
    }
    expect(emitted.size).toBeGreaterThanOrEqual(15);
    const enChecks = (enSystem.intake?.checks ?? {}) as Record<string, string>;
    const zhChecks = (zhSystem.intake?.checks ?? {}) as Record<string, string>;
    for (const key of emitted) {
      expect(enChecks[key], `Missing EN intake.checks.${key}`).toBeTruthy();
      expect(zhChecks[key], `Missing zh-CN intake.checks.${key}`).toBeTruthy();
    }
  });

  it('clears stale report and unchecks ackWarnings on targetMonth change or failed mutation', async () => {
    apiMocks.createIntakeBatch.mockResolvedValue(makeBatch({ files: [] }));
    apiMocks.uploadIntakeFile.mockResolvedValueOnce(makeBatch({ files: [makeBatch().files[0]] }));
    apiMocks.validateIntakeBatch.mockResolvedValue(makeReport({
      warn_count: 1,
      fail_count: 0,
      requires_warning_ack: true,
      checks: [
        {
          check_id: 'PF-02',
          category: 'value_hygiene',
          title_key: 'intake.checks.unchangedRawInput',
          severity: 'warn',
          blocking: false,
          file: 'Summary_Draft.xlsx',
          file_origin: 'staged',
          sheet: '资产负债',
          row: 10,
          cell: 'D10',
          detail: 'Matches prior month.',
          fix_hint: 'Verify unchanged.',
        },
      ],
    }));

    render(<MonthEndIntakeDesk />);
    fireEvent.change(screen.getByTestId('intake-file-input'), {
      target: { files: [new File(['a'], 'Summary_Draft.xlsx')] },
    });

    const ack = (await screen.findByTestId('intake-ack-warnings')) as HTMLInputElement;
    fireEvent.click(ack);
    expect(ack.checked).toBe(true);
    expect(screen.getByRole('button', { name: /Commit files/i })).toBeEnabled();

    // Changing target month clears stale report and disables commit until re-validated
    fireEvent.change(screen.getByLabelText('Target month'), { target: { value: '2026-10' } });
    expect(screen.queryByTestId('preflight-report')).not.toBeInTheDocument();
    expect(screen.queryByTestId('intake-ack-warnings')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Commit files/i })).toBeDisabled();

    // Re-validate and tick ackWarnings again, then trigger a failing upload -> stale report must be cleared
    fireEvent.click(screen.getByTestId('intake-recheck-btn'));
    const ack2 = (await screen.findByTestId('intake-ack-warnings')) as HTMLInputElement;
    fireEvent.click(ack2);
    expect(screen.getByRole('button', { name: /Commit files/i })).toBeEnabled();

    apiMocks.uploadIntakeFile.mockRejectedValueOnce(new Error('Upload rejected'));
    fireEvent.change(screen.getByTestId('intake-file-input'), {
      target: { files: [new File(['bad'], 'Bad.csv')] },
    });

    await waitFor(() => expect(screen.getByTestId('intake-inline-error')).toHaveTextContent('Upload rejected'));
    expect(screen.queryByTestId('preflight-report')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Commit files/i })).toBeDisabled();
  });

  it('blurs PF-04 and PF-06 check detail text with .money-value for Demo Mode', async () => {
    apiMocks.createIntakeBatch.mockResolvedValue(makeBatch({ files: [] }));
    apiMocks.uploadIntakeFile.mockResolvedValue(makeBatch({ files: [makeBatch().files[0]] }));
    apiMocks.validateIntakeBatch.mockResolvedValue(makeReport({
      warn_count: 2,
      fail_count: 0,
      requires_warning_ack: true,
      checks: [
        {
          check_id: 'PF-04',
          category: 'cross_file_reconciliation',
          title_key: 'intake.checks.schwabBalanceMatch',
          severity: 'warn',
          blocking: false,
          file: 'Broker_Pos.csv',
          file_origin: 'staged',
          sheet: '资产负债',
          row: 10,
          cell: 'F10',
          detail: 'Broker total ($50000.00) differs from Financial Summary ($49900.00).',
          fix_hint: 'Verify export date.',
        },
        {
          check_id: 'PF-06',
          category: 'cross_file_reconciliation',
          title_key: 'intake.checks.goldGrams',
          severity: 'warn',
          blocking: false,
          file: 'Gold.xlsx',
          file_origin: 'staged',
          sheet: '黄金交易记录',
          row: null,
          cell: null,
          detail: 'Paper gold ledger (100.0000 g) differs from Financial Summary (99.0000 g).',
          fix_hint: 'Reconcile ledger.',
        },
      ],
    }));

    render(<MonthEndIntakeDesk />);
    fireEvent.change(screen.getByTestId('intake-file-input'), {
      target: { files: [new File(['a'], 'Summary_Draft.xlsx')] },
    });

    const pf04Detail = await screen.findByTestId('check-detail-PF-04');
    const pf06Detail = screen.getByTestId('check-detail-PF-06');
    expect(pf04Detail).toHaveClass('money-value');
    expect(pf06Detail).toHaveClass('money-value');
  });

  it('ignores drops and disables month input, override, and remove while busy, and commits report.target_month', async () => {
    let resolveValidate!: (rep: PreflightReport) => void;
    apiMocks.createIntakeBatch.mockResolvedValue(makeBatch({ files: [] }));
    apiMocks.uploadIntakeFile.mockResolvedValue(makeBatch({ files: [makeBatch().files[0]] }));
    apiMocks.validateIntakeBatch.mockImplementation(
      () => new Promise<PreflightReport>(resolve => { resolveValidate = resolve; }),
    );
    apiMocks.commitIntakeBatch.mockResolvedValue({
      batch_id: 'batch-001',
      committed: true,
      target_month: '2026-11',
      committed_files: [{ reader_key: 'financial_summary', role: 'workbook', filename: 'Financial_Summary_202611.xlsx', path: '/data/fs.xlsx' }],
      ttfund_imported: null,
      sync_started_at: null,
      sync_skipped_reason: null,
    });

    render(<MonthEndIntakeDesk />);
    fireEvent.change(screen.getByTestId('intake-file-input'), {
      target: { files: [new File(['a'], 'Summary_Draft.xlsx')] },
    });

    // While validation is in flight (busy === true):
    await waitFor(() => expect(screen.getByTestId('staged-file-f-1')).toBeInTheDocument());
    expect(screen.getByLabelText('Target month')).toBeDisabled();
    const row = screen.getByTestId('staged-file-f-1');
    expect(within(row).getByLabelText('Source role for Summary_Draft.xlsx')).toBeDisabled();
    expect(within(row).getByLabelText('Remove Summary_Draft.xlsx')).toBeDisabled();

    // Dropping another file while busy must be ignored
    fireEvent.drop(screen.getByTestId('intake-dropzone'), {
      dataTransfer: { files: [new File(['b'], 'Extra.csv')] },
    });
    expect(apiMocks.uploadIntakeFile).toHaveBeenCalledTimes(1);

    // Finish validation with report.target_month = '2026-11' (even though targetMonth input is blank '')
    resolveValidate(makeReport({ target_month: '2026-11' }));
    const commitBtn = await screen.findByRole('button', { name: /Commit files/i });
    await waitFor(() => expect(commitBtn).toBeEnabled());
    fireEvent.click(commitBtn);

    await waitFor(() =>
      expect(apiMocks.commitIntakeBatch).toHaveBeenCalledWith('batch-001', {
        acknowledge_warnings: false,
        trigger_sync: false,
        target_month: '2026-11',
      }),
    );
  });
});

describe('Per-Source Freshness Editor (A4)', () => {
  const sampleSource = {
    key: 'gold',
    enabled: true,
    reader: 'gold_reader',
    data_dir: null,
    file_patterns: { workbook: '*.xlsx' },
    asset_prefixes: [],
    resolved_dir: '/data/gold',
    fallback_active: false,
    file_found: true,
    file_path: '/data/gold/gold.xlsx',
    file_size_bytes: 1024,
    file_modified: '2026-11-20T00:00:00Z',
    label: 'Gold Ledger',
    authority: 'authoritative' as const,
    authority_note: null,
    format: 'xlsx' as const,
    can_fetch: false,
    last_update: null,
    unmapped_count: null,
    data_through: '2026-10-15',
    age_days: 50,
    threshold_days: 46,
    default_threshold_days: 46,
    custom_threshold_days: null,
    freshness_exempt: false,
    stale_status: 'stale' as const,
    file_stale: true,
  };

  beforeEach(() => {
    settingsMocks.getSources.mockResolvedValue({ sources: [sampleSource], fallback_dir: '/data' });
    settingsMocks.getSourceHealth.mockResolvedValue({ last_sync_at: null, all_healthy: false, sources: [] });
    settingsMocks.getMarketDataStatus.mockResolvedValue({ providers: [], staleness: 'never' });
    settingsMocks.getRefreshSchedule.mockResolvedValue({ enabled: false, interval_minutes: 60 });
  });

  it('rejects mistyped threshold via typedNumber and saves exempt toggle updating table pill immediately', async () => {
    apiMocks.updateSourceFreshness.mockResolvedValue({
      reader_key: 'gold',
      data_through: '2026-10-15',
      age_days: 50,
      threshold_days: 90,
      default_threshold_days: 46,
      custom_threshold_days: 90,
      freshness_exempt: true,
      stale_status: 'exempt',
      file_stale: false,
    });

    render(<DataSourceManager />);
    expect(await screen.findByTestId('sources-table')).toHaveAttribute('id', 'sources-table');
    expect(screen.getByTestId('freshness-status-gold')).toHaveTextContent('Stale');

    fireEvent.click(screen.getByLabelText('Edit stale threshold for Gold Ledger'));
    const dialog = await screen.findByRole('dialog');
    const daysInput = within(dialog).getByLabelText('Stale threshold (days)');

    // Invalid text "45d" is NOT silently turned into null
    fireEvent.change(daysInput, { target: { value: '45d' } });
    fireEvent.click(within(dialog).getByRole('button', { name: /Save/i }));
    expect(await within(dialog).findByTestId('freshness-inline-error')).toHaveTextContent('"45d" is not a valid number of days');
    expect(apiMocks.updateSourceFreshness).not.toHaveBeenCalled();

    // Valid integer + exempt toggle
    fireEvent.change(daysInput, { target: { value: '90' } });
    fireEvent.click(within(dialog).getByTestId('freshness-exempt-checkbox'));
    fireEvent.click(within(dialog).getByRole('button', { name: /Save/i }));

    await waitFor(() =>
      expect(apiMocks.updateSourceFreshness).toHaveBeenCalledWith('gold', {
        threshold_days: 90,
        exempt: true,
      }),
    );
    await waitFor(() => expect(screen.getByTestId('freshness-status-gold')).toHaveTextContent('Exempt'));
  });

  it('applies server SourceRegistryResponse when toggling source enabled/disabled', async () => {
    settingsMocks.updateSources.mockResolvedValue({
      fallback_dir: '/data',
      sources: [{ ...sampleSource, enabled: false, stale_status: 'disabled', file_stale: false }],
    });

    render(<DataSourceManager />);
    expect(await screen.findByTestId('freshness-status-gold')).toHaveTextContent('Stale');

    const row = screen.getByTestId('freshness-status-gold').closest('tr') as HTMLElement;
    const toggleBtn = Array.from(row.querySelectorAll('button')).find(
      b => b.className.includes('rounded-full') && b.className.includes('w-9'),
    ) as HTMLButtonElement;
    fireEvent.click(toggleBtn);

    await waitFor(() => expect(screen.getByTestId('freshness-status-gold')).toHaveTextContent('Disabled'));
  });
});
