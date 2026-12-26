import React from 'react';
import { fireEvent, render, screen, waitFor } from '../test-utils';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import i18n from '../src/i18n';
import { SimilarInsightsPanel } from '../components/ai-advisor/SimilarInsightsPanel';
import { findSimilarInsights, mergeInsightGroup } from '../src/services/api';
import type { InsightItem, SimilarInsightGroupsResponse } from '../src/services/api';

vi.mock('../src/services/api', () => ({ findSimilarInsights: vi.fn(), mergeInsightGroup: vi.fn() }));

const groups: SimilarInsightGroupsResponse = {
  considered: 40, model_used: 'fake',
  groups: [
    { theme: 'Quarterly rebalance', merged_title: 'Rebalance once a quarter', primary_id: 9, cases_after_merge: 3, promotable_after_merge: true,
      members: [
        { id: 9, title: 'Rebalance on a fixed calendar', status: 'principle', category: 'strategy', source_report_id: 19, report_date: '2026-01-31' },
        { id: 21, title: 'Refine the rebalance calendar', status: 'recurring', category: 'strategy', source_report_id: 28, report_date: '2026-02-28' },
        { id: 55, title: 'Write down the rebalance date', status: 'raw', category: 'process', source_report_id: 72, report_date: '2026-04-30' },
      ] },
    { theme: 'Order batching', merged_title: 'Batch small orders', primary_id: 30, cases_after_merge: 1, promotable_after_merge: false,
      members: [
        { id: 30, title: 'Batch small orders', status: 'raw', category: 'strategy', source_report_id: 32, report_date: '2026-03-31' },
        { id: 31, title: 'Place orders on one day', status: 'raw', category: 'process', source_report_id: null, report_date: null },
      ] },
  ],
};

beforeEach(async () => {
  vi.resetAllMocks();
  await i18n.changeLanguage('en');
});

describe('Insight Library: similar insights', () => {
  it('lists the proposed groups and merges one into the kept insight', async () => {
    vi.mocked(findSimilarInsights).mockResolvedValue(groups);
    vi.mocked(mergeInsightGroup).mockResolvedValue({ id: 9, validated_cases: 3, cases_added: 2 } as InsightItem & { cases_added: number });
    const onMerged = vi.fn();
    render(<React.StrictMode><SimilarInsightsPanel onMerged={onMerged} onClose={vi.fn()} /></React.StrictMode>);
    expect(screen.getByRole('status')).toHaveTextContent('Comparing insights…');
    expect(await screen.findByText('2 groups · 40 insights compared')).toBeInTheDocument();
    expect(findSimilarInsights).toHaveBeenCalledTimes(1); // once, even under StrictMode
    const quarterly = screen.getByRole('region', { name: 'Quarterly rebalance' });
    expect(quarterly).toHaveTextContent('3 validated cases after merging');
    expect(quarterly).toHaveTextContent('Promotable');
    expect(quarterly).toHaveTextContent('Kept');
    expect(screen.getByText('—')).toBeInTheDocument(); // deleted review has no date

    // The combined wording is editable and goes with the merge.
    const box = screen.getByLabelText('Combined rule (you can edit it)', { selector: '#merged-wording-9' });
    expect(box).toHaveValue('Rebalance once a quarter');
    fireEvent.change(box, { target: { value: 'Rebalance once a quarter; never mid-month' } });
    fireEvent.click(screen.getByRole('button', { name: /Merge 2 into the kept one/ }));
    await waitFor(() => expect(mergeInsightGroup).toHaveBeenCalledWith(9, [21, 55], 'Rebalance once a quarter; never mid-month'));
    expect(await screen.findByText('Merged 2 insights into #9 · 3 validated cases')).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Quarterly rebalance' })).not.toBeInTheDocument();
    expect(onMerged).toHaveBeenCalled();

    // Unticking a member leaves it out of the merge; the outcome no longer claims promotable.
    fireEvent.click(screen.getByRole('checkbox', { name: 'Merge #31 into the kept one' }));
    expect(screen.getByRole('button', { name: /Merge 0 into the kept one/ })).toBeDisabled();
    expect(screen.getByText('1 validated case if all are merged')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Skip' }));
    expect(screen.queryByRole('region', { name: 'Order batching' })).not.toBeInTheDocument();
  });

  it('shows the server reason when a merge is refused', async () => {
    vi.mocked(findSimilarInsights).mockResolvedValue(groups);
    vi.mocked(mergeInsightGroup).mockRejectedValue(new Error('Insight 21 is missing or already merged'));
    render(<SimilarInsightsPanel onMerged={vi.fn()} onClose={vi.fn()} />);
    fireEvent.click(await screen.findByRole('button', { name: /Merge 1 into the kept one/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent('The merge did not go through.');
    expect(screen.getByRole('alert')).toHaveTextContent('Insight 21 is missing or already merged');
  });

  it('says so when nothing matches, and when the comparison fails (zh)', async () => {
    await i18n.changeLanguage('zh-CN');
    vi.mocked(findSimilarInsights).mockResolvedValueOnce({ groups: [], considered: 4, model_used: 'fake' });
    const { unmount } = render(<SimilarInsightsPanel onMerged={vi.fn()} onClose={vi.fn()} />);
    expect(await screen.findByText('没有表达相同观点的洞察，无需合并。')).toBeInTheDocument();
    unmount();
    vi.mocked(findSimilarInsights).mockRejectedValueOnce(new Error('ERR_INSIGHT_GROUPS_LLM'));
    render(<SimilarInsightsPanel onMerged={vi.fn()} onClose={vi.fn()} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('无法比较这些洞察。');
  });
});
