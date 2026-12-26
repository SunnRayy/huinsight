/** B76: the internal_transfer tag of a month that dated flows cover is a normal classified row whatever the
 *  month's net amount: no "Orphaned" badge, notice or filter, and nothing that suggests removing it. */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, within } from '../test-utils';
import i18n from '../src/i18n';
import { CashFlowClassification } from '../pages/CashFlowClassification';
import { api } from '../src/services/api';
import type { ClassifiedFlow } from '../src/services/api/types';
import { withServed } from '../src/services/servedCurrency';

const served = <T,>(currency: 'CNY' | 'USD', data: T): T =>
  withServed(new Response(null, { headers: { 'X-Reporting-Currency': currency } }), data);

const coveredMonth = (month: string, over: Partial<ClassifiedFlow> = {}): ClassifiedFlow => ({
  source_table: 'fs_cash_delta',
  source_row_key: `fscash:Wealth_CMB|${month}`,
  classification: 'internal_transfer',
  tagged_by: 'manual',
  amount: 0,
  flow_date: `${month}-01`,
  asset_id: 'Wealth_CMB',
  transaction_type: 'cash_delta',
  rule_id: null,
  note: null,
  orphaned: false,
  ...over,
});

async function showClassified(rows: ClassifiedFlow[], currency: 'CNY' | 'USD' = 'CNY') {
  vi.spyOn(api, 'getUnclassifiedFlows').mockResolvedValue(served(currency, []));
  vi.spyOn(api, 'getClassifiedFlows').mockResolvedValue(served(currency, rows));
  render(<CashFlowClassification />);
  fireEvent.click(await screen.findByRole('button', { name: /^(Classified|已分类)/ }));
}

const rowOf = async (day: string) => (await screen.findByText(day)).closest('tr') as HTMLElement;

beforeEach(async () => {
  vi.restoreAllMocks();
  await i18n.changeLanguage('en');
});
afterEach(() => { vi.restoreAllMocks(); });

describe('CashFlowClassification: B76 covered months of any net amount', () => {
  it.each([
    ['en', 'Orphaned', 'Cash Δ (monthly)', 'Internal transfer'],
    ['zh-CN', '孤立', '现金Δ（月度）', '内部转账'],
  ])('shows asset, month and amount, with no orphan badge, notice or filter (%s)', async (
    lang, orphanBadge, typeLabel, tagLabel,
  ) => {
    await i18n.changeLanguage(lang);
    await showClassified([
      coveredMonth('2026-03'),
      coveredMonth('2026-04', { amount: 400 }),
      coveredMonth('2026-05', { amount: -999 }),
    ]);

    for (const [day, amount, color] of [
      ['2026-03-01', '¥0', 'var(--color-fg-3)'],
      ['2026-04-01', '¥400', 'var(--color-success)'],
      ['2026-05-01', '−¥999', 'var(--color-danger)'],
    ]) {
      const row = await rowOf(day);
      expect(within(row).getByText('Wealth_CMB')).toBeInTheDocument();
      expect(within(row).getByText(typeLabel)).toBeInTheDocument();
      expect(within(row).getAllByText(tagLabel).length).toBeGreaterThan(0);
      expect(within(row).getByText(amount).getAttribute('style')).toContain(color);
    }
    expect(screen.queryByText(orphanBadge)).not.toBeInTheDocument();
    expect(screen.queryByTestId('orphaned-tags-notice')).not.toBeInTheDocument();
    expect(screen.queryByTestId('show-orphaned-btn')).not.toBeInTheDocument();
    expect(screen.queryByTestId('orphaned-only-toggle')).not.toBeInTheDocument();
  });

  it.each([
    ['en', 'CNY' as const, 'missing_value', 'No value is stored for this holding.'],
    ['zh-CN', 'USD' as const, 'missing_native', undefined],
  ])('an unknown amount is — with its reason, still no orphan (%s, %s)', async (lang, currency, reason, copy) => {
    await i18n.changeLanguage(lang);
    await showClassified([coveredMonth('2026-03', { amount: null, amount_reason: reason })], currency);

    const row = await rowOf('2026-03-01');
    const unknown = row.querySelector(`[data-reason="${reason}"]`) as HTMLElement;
    expect(unknown).toHaveTextContent('—');
    const why = copy ?? i18n.t(`common:money.unknown.${reason}`);
    expect(within(unknown).getByRole('button', { name: why })).toBeInTheDocument();
    expect(within(row).getByText('Wealth_CMB')).toBeInTheDocument();
    expect(screen.queryByTestId('orphaned-tags-notice')).not.toBeInTheDocument();
  });

  it('only a real orphan is counted and offered for removal', async () => {
    await showClassified([
      coveredMonth('2026-03'),
      coveredMonth('2026-02', { asset_id: null, amount: null, transaction_type: null, orphaned: true }),
    ]);
    expect(await screen.findByTestId('orphaned-tags-notice')).toHaveTextContent('1 tag points to');
    fireEvent.click(screen.getByTestId('show-orphaned-btn'));
    expect(await screen.findByText('Orphaned')).toBeInTheDocument();
    expect(screen.getByText('2026-02-01')).toBeInTheDocument();
    expect(screen.queryByText('2026-03-01')).not.toBeInTheDocument();
  });
});
