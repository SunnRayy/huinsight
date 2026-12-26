/**
 * B60 batch 1: a failed request on a settings or write page is shown to the user, not only logged to
 * the console (DataSourceManager, ImportAdaptersPanel, TradeRecorder, ImportWorkbench, RiskProfiles,
 * ClassificationRules). A sample of the paths, plus the shared banner.
 */
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '../test-utils';
import { ActionErrorBanner } from '../components/ActionErrorBanner';
import { DataSourceManager } from '../components/settings/DataSourceManager';
import { RiskProfiles } from '../pages/RiskProfiles';

const settings = vi.hoisted(() => ({
  getSources: vi.fn(), getSourceHealth: vi.fn(), getMarketDataStatus: vi.fn(), getRefreshSchedule: vi.fn(),
  updateRefreshSchedule: vi.fn(),
}));
const taxonomy = vi.hoisted(() => ({ getClasses: vi.fn() }));
const risk = vi.hoisted(() => ({
  getProfiles: vi.fn(), getAllocations: vi.fn(), createProfile: vi.fn(), updateAllocations: vi.fn(), activateProfile: vi.fn(),
}));
vi.mock('../src/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/services/api')>();
  return {
    ...actual,
    SettingsAPI: { ...actual.SettingsAPI, ...settings },
    TaxonomyAPI: { ...actual.TaxonomyAPI, ...taxonomy },
    RiskProfileAPI: { ...actual.RiskProfileAPI, ...risk },
  };
});

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(console, 'error').mockImplementation(() => {});
  settings.getSources.mockResolvedValue({ sources: [], fallback_dir: '/x' });
  settings.getSourceHealth.mockResolvedValue({ last_sync_at: null, all_healthy: true, sources: [] });
  settings.getMarketDataStatus.mockResolvedValue({ providers: [], staleness: 'never' });
  settings.getRefreshSchedule.mockResolvedValue({ enabled: false, interval_minutes: 60 });
  risk.getProfiles.mockResolvedValue([{ id: 1, name: 'Balanced', is_active: false }]);
  risk.getAllocations.mockResolvedValue([]);
  taxonomy.getClasses.mockResolvedValue([]);
});

describe('ActionErrorBanner', () => {
  it('renders nothing without a message, and dismisses', () => {
    const onDismiss = vi.fn();
    const { rerender } = render(<ActionErrorBanner message={null} onDismiss={onDismiss} />);
    expect(screen.queryByRole('alert')).toBeNull();
    rerender(<ActionErrorBanner message="Boom" onDismiss={onDismiss} />);
    expect(screen.getByRole('alert').textContent).toContain('Boom');
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(onDismiss).toHaveBeenCalled();
  });
});

describe('DataSourceManager failures are shown', () => {
  it('says so when part of the page failed to load', async () => {
    settings.getMarketDataStatus.mockRejectedValue(new Error('HTTP 500'));
    render(<DataSourceManager />);
    const banner = await screen.findByTestId('data-source-error');
    expect(banner.textContent).toMatch(/could not be loaded/i);
  });
});

describe('RiskProfiles failures are shown', () => {
  it('says so when the asset classes fail to load', async () => {
    taxonomy.getClasses.mockRejectedValue(new Error('HTTP 503'));
    render(<RiskProfiles />);
    await waitFor(() => expect(screen.getByText(/Could not load the asset classes.*HTTP 503/)).toBeTruthy());
  });

  it('says so when activating a profile fails', async () => {
    risk.activateProfile.mockRejectedValue(new Error('HTTP 409'));
    render(<RiskProfiles />);
    fireEvent.click(await screen.findByText('Balanced'));  // the activate button shows on the selected profile
    fireEvent.click(await screen.findByRole('button', { name: /set as active/i }));
    await waitFor(() => expect(screen.getByText(/Could not activate that profile.*HTTP 409/)).toBeTruthy());
  });
});
