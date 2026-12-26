/** Data Sources → CN Funds workbook corrections (BACKLOG D1). Synthetic rows only. */
import React from 'react';
import { fireEvent, render, screen, waitFor } from '../test-utils';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import i18n from '../src/i18n';
import { CnLedgerCorrections } from '../components/settings/CnLedgerCorrections';
import { api } from '../src/services/api';

vi.mock('../src/services/api', () => ({
    api: { getCnLedgerCorrections: vi.fn(), archiveCnLedgerCorrections: vi.fn() },
}));

const item = (id: number) => ({
    transaction_id: id, replacement_id: id + 100, detected_at: null, transaction_date: '2026-09-11',
    fund_code: '999999', fund_name: 'Synthetic Fund', transaction_type: 'dividend_reinvest', quantity: 500,
    changed: [{ field: 'price_unit', before: 1.2345, after: 1.2456 }],
});

beforeEach(async () => {
    vi.resetAllMocks();
    await i18n.changeLanguage('en');
});

describe('CN Funds workbook corrections', () => {
    it('shows nothing while there is nothing to archive', async () => {
        vi.mocked(api.getCnLedgerCorrections).mockResolvedValue({ items: [], count: 0 });
        const { container } = render(<CnLedgerCorrections />);
        await waitFor(() => expect(api.getCnLedgerCorrections).toHaveBeenCalled());
        expect(container.querySelector('[data-testid="cn-ledger-corrections"]')).toBeNull();
    });

    it('lists what changed and archives only after an inline confirm', async () => {
        vi.mocked(api.getCnLedgerCorrections).mockResolvedValueOnce({ items: [item(1), item(2)], count: 2 })
            .mockResolvedValue({ items: [], count: 0 });
        vi.mocked(api.archiveCnLedgerCorrections).mockResolvedValue({ archived: 2 });
        render(<CnLedgerCorrections />);
        expect(await screen.findByText('2 old rows to archive')).toBeInTheDocument();
        expect(screen.getByTestId('cn-ledger-row-1')).toHaveTextContent('NAV: 1.2345 → 1.2456');
        expect(screen.getByTestId('cn-ledger-row-1')).toHaveTextContent('Reinvested dividend');

        fireEvent.click(screen.getByRole('button', { name: /Archive 2 old rows$/ }));
        expect(api.archiveCnLedgerCorrections).not.toHaveBeenCalled();
        expect(screen.getByTestId('cn-ledger-confirm')).toHaveTextContent('The corrected rows stay.');
        fireEvent.click(screen.getByRole('button', { name: /^Archive$/ }));
        await waitFor(() => expect(api.archiveCnLedgerCorrections).toHaveBeenCalledWith([1, 2]));
        expect(await screen.findByText('Archived 2 old rows. Cost and P&L use the change at the next sync.')).toBeInTheDocument();
    });

    it('shows only the text added to a note', async () => {
        vi.mocked(api.getCnLedgerCorrections).mockResolvedValue({ items: [{ ...item(1), changed: [
            { field: 'memo', before: 'Dividend; web 2026-09-11', after: 'Dividend; web 2026-09-11；NAV corrected per statement' }] }], count: 1 });
        render(<CnLedgerCorrections />);
        expect(await screen.findByTestId('cn-ledger-row-1')).toHaveTextContent('Note: + NAV corrected per statement');
    });

    const unclear = (id: number) => ({
        ...item(id), replacement_id: null, status: 'needs_choice' as const, reason: 'several_fits' as const, changed: [],
        candidates: [
            { transaction_id: id + 10, transaction_date: '2026-09-11', transaction_type: 'dividend_reinvest', account: 'Synthetic Account',
              quantity: 500, amount: 912.5, changed: [{ field: 'amount_gross', before: 912.45, after: 912.5 }] },
            { transaction_id: id + 11, transaction_date: '2026-09-11', transaction_type: 'dividend_reinvest', account: 'Synthetic Account',
              quantity: 500, amount: 180.0, changed: [{ field: 'counterparty', before: 'card A', after: 'card B' }] },
        ],
    });

    it('archives an unclear row only after a candidate is chosen (B32)', async () => {
        vi.mocked(api.getCnLedgerCorrections).mockResolvedValueOnce({ items: [unclear(1)], count: 1 })
            .mockResolvedValue({ items: [], count: 0 });
        vi.mocked(api.archiveCnLedgerCorrections).mockResolvedValue({ archived: 1 });
        render(<CnLedgerCorrections />);
        const choice = await screen.findByTestId('cn-ledger-choice-1');
        expect(choice).toHaveTextContent('Choose the corrected row');
        expect(choice).toHaveTextContent('several later rows fit');
        expect(screen.getByTestId('cn-ledger-candidate-11')).toHaveTextContent('Amount: 912.45 → 912.5');
        expect(screen.getByTestId('cn-ledger-waiting')).toHaveTextContent('1 row waits for your choice');
        expect(screen.getByRole('button', { name: /Archive 0 old rows$/ })).toBeDisabled();

        fireEvent.click(screen.getAllByRole('radio')[0]);
        expect(screen.queryByTestId('cn-ledger-waiting')).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: /Archive 1 old row$/ }));
        fireEvent.click(screen.getByRole('button', { name: /^Archive$/ }));
        await waitFor(() => expect(api.archiveCnLedgerCorrections).toHaveBeenCalledWith([1], { 1: 11 }));
    });

    it('archives the clear rows and leaves an unchosen unclear row listed', async () => {
        vi.mocked(api.getCnLedgerCorrections).mockResolvedValue({ items: [item(1), unclear(2)], count: 2 });
        vi.mocked(api.archiveCnLedgerCorrections).mockResolvedValue({ archived: 1 });
        render(<CnLedgerCorrections />);
        expect(await screen.findByText('2 old rows to archive')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: /Archive 1 old row$/ }));
        fireEvent.click(screen.getByRole('button', { name: /^Archive$/ }));
        await waitFor(() => expect(api.archiveCnLedgerCorrections).toHaveBeenCalledWith([1]));
    });

    it('reads in Chinese', async () => {
        await i18n.changeLanguage('zh-CN');
        vi.mocked(api.getCnLedgerCorrections).mockResolvedValue({ items: [item(1)], count: 1 });
        render(<CnLedgerCorrections />);
        expect(await screen.findByText('人民币基金工作簿的更正')).toBeInTheDocument();
        expect(screen.getByTestId('cn-ledger-row-1')).toHaveTextContent('净值: 1.2345 → 1.2456');
    });
});
