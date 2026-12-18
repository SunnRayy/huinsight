import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';

import RuntimeParams from '../components/settings/RuntimeParams';

// An unknown cost must render as "—", never $0.0000; a partial sum carries a marker.

vi.mock('../src/services/api', () => ({
  SettingsAPI: {
    getLLMUsage: vi.fn().mockResolvedValue({
      models: [
        { model_used: 'syn/unknown-model', calls: 2, prompt_tokens: 10, completion_tokens: 5, total_tokens: 15, cost_usd: null, unknown_cost_calls: 2, success_calls: 2, failure_calls: 0, last_used: null },
        { model_used: 'syn/mixed-model', calls: 3, prompt_tokens: 10, completion_tokens: 5, total_tokens: 15, cost_usd: 1.2345, unknown_cost_calls: 1, success_calls: 3, failure_calls: 0, last_used: null },
        { model_used: 'syn/known-model', calls: 1, prompt_tokens: 10, completion_tokens: 5, total_tokens: 15, cost_usd: 0.5, unknown_cost_calls: 0, success_calls: 1, failure_calls: 0, last_used: null },
      ],
      total_calls: 6,
      total_tokens: 45,
      total_cost_usd: 1.7345,
      total_unknown_cost_calls: 3,
    }),
  },
}));

afterEach(cleanup);

function renderIt() {
  return render(
    <RuntimeParams
      settings={{ channels: [], primary_model: 'a/b', fallback_models: [], temperature: 0.7, max_output_tokens: 4096 } as never}
      availableModels={[{ value: 'a/b', label: 'a / b' }]}
      onChange={() => {}}
    />,
  );
}

describe('RuntimeParams Usage & Cost table', () => {
  it('shows em dash for unknown, marker for partial, plain figure for known', async () => {
    renderIt();
    await waitFor(() => expect(screen.getByText('syn/unknown-model')).toBeTruthy());

    const unknownRow = screen.getByText('syn/unknown-model').closest('tr')!;
    expect(unknownRow.textContent).toContain('—');
    expect(unknownRow.textContent).not.toContain('$0.0000');

    const mixedRow = screen.getByText('syn/mixed-model').closest('tr')!;
    expect(mixedRow.textContent).toContain('$1.2345');
    expect(mixedRow.textContent).toContain('+ unknown');
    expect(mixedRow.querySelector('[title="1 calls have no known price"]')).toBeTruthy();

    const knownRow = screen.getByText('syn/known-model').closest('tr')!;
    expect(knownRow.textContent).toContain('$0.5000');
    expect(knownRow.textContent).not.toContain('unknown');

    const totalRow = document.querySelector('tfoot tr')!;
    expect(totalRow.textContent).toContain('$1.7345');
    expect(totalRow.textContent).toContain('+ unknown');
  });
});
