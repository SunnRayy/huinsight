import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import RuntimeParams from '../components/settings/RuntimeParams';
import type { FullLLMSettingsUpdate } from '../src/services/api';

// 2026-11-14: the channel's models were changed to gemini-4-*, leaving the saved
// primary (gemini/gemini-3.8-flash) in no enabled channel. The controlled
// <select> then displayed its first option (gemini-4-hydrogen) while the real
// value — the one briefs run on — stayed 3.8-flash, and Save stayed disabled.
// Saved fallbacks outside every channel were silently hidden too.

vi.mock('../src/services/api', () => ({
  SettingsAPI: {
    getLLMUsage: vi.fn().mockResolvedValue({ models: [], total_calls: 0, total_tokens: 0, total_cost_usd: 0 }),
  },
}));

const availableModels = [
  { value: 'gemini/gemini-4-hydrogen', label: 'Gemini / gemini-4-hydrogen' },
  { value: 'gemini/gemini-4-carbon', label: 'Gemini / gemini-4-carbon' },
];

function settings(overrides: Partial<FullLLMSettingsUpdate> = {}): FullLLMSettingsUpdate {
  return {
    channels: [],
    primary_model: 'gemini/gemini-3.8-flash',
    fallback_models: ['gemini/gemini-4-carbon', 'gemini/gemini-2.5-pro', 'gemini/gemini-3.8-flash'],
    temperature: 0.7,
    max_output_tokens: 4096,
    ...overrides,
  } as FullLLMSettingsUpdate;
}

afterEach(cleanup);

describe('RuntimeParams — saved models outside every enabled channel', () => {
  it('shows the saved primary instead of the first option, with a warning', () => {
    render(<RuntimeParams settings={settings()} availableModels={availableModels} onChange={vi.fn()} />);
    const select = screen.getByRole('combobox', { name: 'Primary Model' }) as HTMLSelectElement;
    expect(select.value).toBe('gemini/gemini-3.8-flash');
    expect(select.selectedOptions[0].textContent).toContain('gemini/gemini-3.8-flash');
    expect(screen.getByRole('alert')).toBeTruthy();
  });

  it('choosing a channel model reports the change so Save can enable', async () => {
    const onChange = vi.fn();
    render(<RuntimeParams settings={settings()} availableModels={availableModels} onChange={onChange} />);
    await userEvent.selectOptions(
      screen.getByRole('combobox', { name: 'Primary Model' }),
      'gemini/gemini-4-hydrogen',
    );
    expect(onChange).toHaveBeenCalledWith({ primary_model: 'gemini/gemini-4-hydrogen' });
  });

  it('lists every saved fallback, flagging orphaned and primary-duplicate entries', () => {
    render(<RuntimeParams settings={settings()} availableModels={availableModels} onChange={vi.fn()} />);
    expect(screen.getByText('gemini/gemini-2.5-pro')).toBeTruthy();
    expect(screen.getAllByText('same as primary')).toHaveLength(1);
    // 2.5-pro is orphaned; the primary-duplicate shows sameAsPrimary instead.
    expect(screen.getAllByText('not in any enabled channel')).toHaveLength(1);
  });

  it('shows no warning when the primary is in a channel', () => {
    render(
      <RuntimeParams
        settings={settings({ primary_model: 'gemini/gemini-4-hydrogen', fallback_models: ['gemini/gemini-4-carbon'] })}
        availableModels={availableModels}
        onChange={vi.fn()}
      />,
    );
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByText('not in any enabled channel')).toBeNull();
  });
});
