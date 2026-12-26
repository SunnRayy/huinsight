/** P10 C4: the reader table shows each source's newest data day next to its status. */
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '../test-utils';
import { DataSourceManager } from '../components/settings/DataSourceManager';

const mocks = vi.hoisted(() => ({
  getSources: vi.fn(), getSourceHealth: vi.fn(), getMarketDataStatus: vi.fn(), getRefreshSchedule: vi.fn(),
}));
vi.mock('../src/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/services/api')>();
  return { ...actual, SettingsAPI: { ...actual.SettingsAPI, ...mocks } };
});

const source = (key: string, data_through: string | null) => ({
  key, enabled: true, reader: key, data_dir: null, file_patterns: { workbook: '*.xlsx' }, asset_prefixes: [],
  resolved_dir: null, fallback_active: false, file_found: true, file_path: `/x/${key}.xlsx`, file_size_bytes: 1,
  file_modified: null, label: key, authority: 'authoritative', authority_note: null, format: 'xlsx',
  can_fetch: false, last_update: null, unmapped_count: null, data_through,
});

beforeEach(() => {
  vi.clearAllMocks();
  mocks.getSources.mockResolvedValue({ sources: [source('cn_fund', '2026-09-11'), source('gold', null)], fallback_dir: '/x' });
  mocks.getSourceHealth.mockResolvedValue({ last_sync_at: null, all_healthy: true, sources: [] });
  mocks.getMarketDataStatus.mockResolvedValue({ providers: [], staleness: 'never' });
  mocks.getRefreshSchedule.mockResolvedValue({ enabled: false, interval_minutes: 60 });
});

describe('Data Sources: Data through column', () => {
  it('shows the data date, or a dash when unknown', async () => {
    render(<DataSourceManager />);
    expect(await screen.findByText('Data through')).toBeInTheDocument();
    expect(await screen.findByTestId('data-through-cn_fund')).toHaveTextContent('2026-09-11');
    expect(screen.getByTestId('data-through-gold')).toHaveTextContent('—');
  });
});
