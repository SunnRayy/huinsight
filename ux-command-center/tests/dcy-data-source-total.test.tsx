/**
 * F5 (third ultrareview): the Net Value total on Settings > Data Sources adds the readers that have a stored
 * CNY value. A reader with no sync record (null) does not turn the total into "—"; only "no reader has one" does.
 */
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '../test-utils';
import { DataSourceManager } from '../components/settings/DataSourceManager';

const mocks = vi.hoisted(() => ({
  getSources: vi.fn(), getSourceHealth: vi.fn(), getMarketDataStatus: vi.fn(), getRefreshSchedule: vi.fn(),
}));
vi.mock('../src/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/services/api')>();
  return { ...actual, SettingsAPI: { ...actual.SettingsAPI, ...mocks } };
});

const entry = (reader: string, net: number | null) => ({
  reader, last_sync_at: null, row_count: 1, net_value_cny: net, file_path: null, file_modified: null,
  file_size_bytes: null, file_stale: false, status: 'ok',
});

function seed(values: Array<number | null>) {
  mocks.getSources.mockResolvedValue({ sources: [], fallback_dir: '/x' });
  mocks.getSourceHealth.mockResolvedValue({ last_sync_at: null, all_healthy: true, sources: values.map((v, i) => entry(`r${i}`, v)) });
  mocks.getMarketDataStatus.mockResolvedValue({ providers: [], staleness: 'never' });
  mocks.getRefreshSchedule.mockResolvedValue({ enabled: false, interval_minutes: 60 });
}

const totalCell = async () => {
  const label = await screen.findByText(/^Net value/i);
  return label.parentElement as HTMLElement;
};

beforeEach(() => vi.clearAllMocks());

describe('Data Sources Net Value total', () => {
  it('sums the readers that have a value when one reader has none', async () => {
    seed([1000, null, 2500]);
    render(<DataSourceManager />);
    const cell = await totalCell();
    await waitFor(() => expect(cell.textContent).toContain('¥3,500'));
    expect(cell.querySelector('[data-reason]')).toBeNull();
  });

  it('is a dash only when no reader has a value', async () => {
    seed([null, null]);
    render(<DataSourceManager />);
    const cell = await totalCell();
    await waitFor(() => expect(cell.querySelector('[data-reason]')).not.toBeNull());
  });
});
