import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { ImportAdaptersPanel } from '../components/settings/ImportAdaptersPanel';

// The panel is a collapsed card that expands into a 5-step wizard
// (Adapter -> File -> Validate -> Stage -> Approve). A single footer button
// ("Continue", then "Approve & import" on step 5) advances it and is gated by
// the current step's precondition.

const mocks = vi.hoisted(() => ({
  uploadImportAdapterFile: vi.fn(),
  configureImportAdapter: vi.fn(),
  validateImportAdapter: vi.fn(),
  stageImportAdapter: vi.fn(),
  getStagedRows: vi.fn(),
  approveImportAdapter: vi.fn(),
}));

vi.mock('../src/services/api', () => ({
  SettingsAPI: mocks,
}));

const continueButton = () => screen.getByRole('button', { name: /^Continue/ });

function expandWizard() {
  render(<ImportAdaptersPanel />);
  fireEvent.click(screen.getByText('Add data source'));
}

function selectFile(name = 'positions.csv') {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  const file = new File(['Symbol,Qty\nAAPL,10\n'], name, { type: 'text/csv' });
  fireEvent.change(input, { target: { files: [file] } });
  return file;
}

async function advanceToValidateStep() {
  expandWizard();
  fireEvent.click(continueButton()); // Adapter -> File (holdings is preselected)
  selectFile();
  fireEvent.click(continueButton()); // File -> Validate (uploads)
  await screen.findByText('Symbol');
}

describe('ImportAdaptersPanel', () => {
  beforeEach(() => {
    Object.values(mocks).forEach((m) => m.mockReset());
    // Upload infers only asset_id; the required `quantity` column is left unmapped.
    mocks.uploadImportAdapterFile.mockResolvedValue({
      run_id: 7,
      headers: ['Symbol', 'Qty'],
      inferred_mapping: { asset_id: 'Symbol' },
      preview_rows: [{ Symbol: 'AAPL', Qty: 10 }],
      total_rows: 1,
    });
    mocks.validateImportAdapter.mockResolvedValue({ valid: true, warnings: [], errors: [], row_counts: { total: 1 } });
    mocks.configureImportAdapter.mockResolvedValue({ ok: true });
    mocks.stageImportAdapter.mockResolvedValue({ staged_rows: 1 });
    mocks.getStagedRows.mockResolvedValue({ rows: [], count: 0 });
    mocks.approveImportAdapter.mockResolvedValue({ ok: true });
  });

  it('starts collapsed and expands to the adapter choices with Accounts disabled', () => {
    render(<ImportAdaptersPanel />);
    expect(screen.getByText('Click to expand wizard')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Holdings/ })).not.toBeInTheDocument();

    fireEvent.click(screen.getByText('Add data source'));

    expect(screen.getByRole('button', { name: /Holdings/ })).toBeEnabled();
    expect(screen.getByRole('button', { name: /Transactions/ })).toBeEnabled();
    expect(screen.getByRole('button', { name: /Accounts/ })).toBeDisabled();
    expect(screen.getByText('Step 1 of 5')).toBeInTheDocument();
  });

  it('disables Continue on the file step until a file is selected, then uploads it', async () => {
    expandWizard();
    fireEvent.click(screen.getByRole('button', { name: /Transactions/ }));
    fireEvent.click(continueButton());

    expect(screen.getByText('Step 2 of 5')).toBeInTheDocument();
    expect(continueButton()).toBeDisabled();

    const file = selectFile();
    expect(continueButton()).toBeEnabled();

    fireEvent.click(continueButton());
    await waitFor(() => expect(mocks.uploadImportAdapterFile).toHaveBeenCalledTimes(1));
    // adapter key, chosen import type, the file, and header row 1 -> skip 0 rows
    expect(mocks.uploadImportAdapterFile).toHaveBeenCalledWith('custom', 'transactions', file, 0);
    expect(mocks.validateImportAdapter).toHaveBeenCalledWith('custom', 7);
  });

  it('blocks staging while a required column is unmapped', async () => {
    await advanceToValidateStep();

    expect(screen.getByText('Step 3 of 5')).toBeInTheDocument();
    expect(continueButton()).toBeDisabled();
    expect(mocks.stageImportAdapter).not.toHaveBeenCalled();

    // Map Qty -> quantity; both required holdings fields are now mapped.
    const selects = screen.getAllByRole('combobox') as HTMLSelectElement[];
    const qtySelect = selects.find((s) => s.closest('tr')?.textContent?.includes('Qty'))!;
    fireEvent.change(qtySelect, { target: { value: 'quantity' } });

    expect(continueButton()).toBeEnabled();
    fireEvent.click(continueButton());

    await screen.findByText('Step 4 of 5');
    expect(mocks.configureImportAdapter).toHaveBeenCalledWith('custom', {
      run_id: 7,
      column_mapping: { asset_id: 'Symbol', quantity: 'Qty' },
      fx_rate: 1.0,
    });
    expect(mocks.stageImportAdapter).toHaveBeenCalledWith('custom', 7);
  });

  it('requires a source system before approve, and sends it with the prefixes', async () => {
    await advanceToValidateStep();
    const selects = screen.getAllByRole('combobox') as HTMLSelectElement[];
    const qtySelect = selects.find((s) => s.closest('tr')?.textContent?.includes('Qty'))!;
    fireEvent.change(qtySelect, { target: { value: 'quantity' } });
    fireEvent.click(continueButton());
    await screen.findByText('Step 4 of 5');

    expect(continueButton()).toBeDisabled();

    fireEvent.change(screen.getByPlaceholderText('e.g., schwab, ibkr, my_bank'), {
      target: { value: 'My Bank' },
    });
    const prefixInput = screen.getByPlaceholderText('add prefix + Enter');
    fireEvent.keyDown(prefixInput, { key: 'Enter', target: { value: 'MB_' } });

    expect(continueButton()).toBeEnabled();
    fireEvent.click(continueButton());
    expect(screen.getByText('Step 5 of 5')).toBeInTheDocument();

    // On success the panel calls window.location.reload(); jsdom logs
    // "Not implemented: navigation" for that, which is expected here.
    fireEvent.click(screen.getByRole('button', { name: 'Approve & import' }));
    await waitFor(() => expect(mocks.approveImportAdapter).toHaveBeenCalledTimes(1));
    expect(mocks.approveImportAdapter).toHaveBeenCalledWith(
      'custom',
      expect.objectContaining({
        // input is normalised to a lowercase slug
        source_system: 'mybank',
        asset_prefixes: ['MB_'],
      }),
    );
  });
});
