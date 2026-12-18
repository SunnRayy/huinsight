import React from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '../test-utils';
import userEvent from '@testing-library/user-event';
import { Audit } from '../pages/Audit';
import type { PortfolioAuditSummary } from '../src/services/api';

// pages/Audit.tsx is the "Portfolio Health Audit" page: it loads one
// OperationsAPI.getPortfolioAudit() summary and can trigger
// AuditAPI.runOnDemandAudit(). (The old sync-log "Audit & Sync Center" with
// getAuditLogs/getAuditSummary no longer exists.)

const apiMocks = vi.hoisted(() => ({
  getPortfolioAudit: vi.fn(),
  runOnDemandAudit: vi.fn(),
}));

vi.mock('../src/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/services/api')>();
  return {
    ...actual,
    OperationsAPI: { ...actual.OperationsAPI, getPortfolioAudit: apiMocks.getPortfolioAudit },
    AuditAPI: { ...actual.AuditAPI, runOnDemandAudit: apiMocks.runOnDemandAudit },
  };
});

const createSummary = (): PortfolioAuditSummary => ({
  last_sync_timestamp: '2026-11-13T22:15:00',
  integrity: { passed: 14, total: 16, all_passed: false },
  integrity_grouped: [
    {
      cat: 'Valuation',
      pass: 2,
      total: 4,
      fails: [
        { name: 'net_worth_jump', actual: '12.5%', thr: '10%', details: 'Net worth moved 12.5% day-over-day' },
        { name: 'cost_basis_zero', actual: '3', thr: '0', details: '' },
      ],
    },
    { cat: 'Shadow', pass: 4, total: 4, fails: [] },
  ],
  open_anomalies: 2,
  reader_warnings: 1,
  legacy_influence_cases: 0,
  global_health: [],
  asset_classes: [
    {
      class_name: 'US Equity',
      class_name_cn: null,
      current_value: 500000,
      status: 'healthy',
      source_signal_summary: [{ source_system: 'Schwab', asset_count: 3 }],
      open_case_count: 0,
    },
  ],
  source_strip: [],
  sync_changelog: [
    { kind: 'warning', title: 'Cost basis gap detected', detail: 'AAPL missing lots', date: '2026-11-13', ts: '2026-11-13T22:15:00' },
    { kind: 'info', title: 'Schwab rows refreshed', detail: '12 rows', date: '2026-11-13', ts: '2026-11-13T22:14:00' },
  ],
  source_reconciliation: [
    {
      source: 'IBKR',
      db_count: 42,
      db_value: 1000000,
      prior_count: 40,
      prior_value: 980000,
      count_delta: 2,
      value_delta_pct: 2.0,
      status: 'ok',
      last_sync: '2026-11-13T22:15:00',
    },
  ],
});

beforeEach(() => {
  apiMocks.getPortfolioAudit.mockReset();
  apiMocks.runOnDemandAudit.mockReset();
  apiMocks.getPortfolioAudit.mockResolvedValue(createSummary());
  apiMocks.runOnDemandAudit.mockResolvedValue({});
});

describe('audit page', () => {
  it('renders the KPI strip from the portfolio audit summary', async () => {
    render(<Audit />);

    expect(await screen.findByText('Portfolio Health Audit')).toBeInTheDocument();
    // health score = round(14 / 16 * 100)
    expect(await screen.findByText('88%')).toBeInTheDocument();
    expect(screen.getByText('14/16 checks')).toBeInTheDocument();
    expect(screen.getByText('↓ see Integrity Gate')).toBeInTheDocument();
    expect(screen.getByText('last sync 2026-11-13')).toBeInTheDocument();
    expect(screen.getByText('no legacy influence')).toBeInTheDocument();
    expect(screen.getByText('14/16 PASS')).toBeInTheDocument();
  });

  it('expands failing integrity groups by default and collapses fully passing ones', async () => {
    const user = userEvent.setup();
    render(<Audit />);

    expect(await screen.findByText('net_worth_jump')).toBeInTheDocument();
    expect(screen.getByText('Actual: 12.5% · Threshold: 10%')).toBeInTheDocument();
    expect(screen.getByText('Check Transaction Evidence for unexpected large transactions.')).toBeInTheDocument();
    expect(screen.getByText('cost_basis_zero')).toBeInTheDocument();
    expect(screen.getByText('+ 2 passing checks not shown')).toBeInTheDocument();

    // The all-passing "Shadow" group starts collapsed.
    expect(screen.queryByText('All 4 checks passing')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Shadow/ }));
    expect(screen.getByText('All 4 checks passing')).toBeInTheDocument();
  });

  it('shows only changelog issues until all events are requested', async () => {
    const user = userEvent.setup();
    render(<Audit />);

    expect(await screen.findByText('Cost basis gap detected')).toBeInTheDocument();
    expect(screen.queryByText('Schwab rows refreshed')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Show all 2 events/ }));
    expect(screen.getByText('Schwab rows refreshed')).toBeInTheDocument();
  });

  it('reloads the summary when Refresh is clicked', async () => {
    const user = userEvent.setup();
    render(<Audit />);

    await screen.findByText('88%');
    expect(apiMocks.getPortfolioAudit).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole('button', { name: /Refresh/ }));
    await waitFor(() => expect(apiMocks.getPortfolioAudit).toHaveBeenCalledTimes(2));
  });

  it('runs an on-demand audit and then reloads the summary', async () => {
    const user = userEvent.setup();
    render(<Audit />);
    await screen.findByText('88%');

    await user.click(screen.getByRole('button', { name: /Run Audit/ }));

    await waitFor(() => expect(apiMocks.runOnDemandAudit).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(apiMocks.getPortfolioAudit).toHaveBeenCalledTimes(2));
    expect(await screen.findByText(/^Audit complete · /)).toBeInTheDocument();
  });

  it('shows an error banner when the summary fails to load', async () => {
    apiMocks.getPortfolioAudit.mockRejectedValueOnce(new Error('boom'));
    const errSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    render(<Audit />);

    expect(await screen.findByText('Failed to load portfolio audit.')).toBeInTheDocument();
    expect(screen.queryByText('88%')).not.toBeInTheDocument();
    errSpy.mockRestore();
  });
});
