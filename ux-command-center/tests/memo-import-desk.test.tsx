/** Vitest suite for Phase 3B (P17 + P8(6)) Strategy Import Confirmation Desk (docs/api-specs/memo-import-and-ai-runs.md). Synthetic fixtures only. */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '../test-utils';
import i18n from '../src/i18n';
import { MemoImportApiError, type MemoParseResponse, type ProposalBatchDetail } from '../src/services/api/memoImport';
import { StrategyImportDeskModal } from '../components/memo-import/StrategyImportDeskModal';
import { WatchDeskTab } from '../components/watchers/WatchDeskTab';
import { MemoManager } from '../components/ai-advisor/MemoManager';

const mocks = vi.hoisted(() => ({
  llmConfigured: true,
  parseMemos: vi.fn(),
  proposeJson: vi.fn(),
  listProposalBatches: vi.fn(),
  getProposalBatch: vi.fn(),
  patchProposalItem: vi.fn(),
  deleteProposalItem: vi.fn(),
  bulkSelectProposalItems: vi.fn(),
  applyProposalBatch: vi.fn(),
  undoProposalBatch: vi.fn(),
  discardProposalBatch: vi.fn(),
  getStrategyMemos: vi.fn(),
  getObligations: vi.fn(),
  getCashEarmarks: vi.fn(),
  getAssetTheses: vi.fn(),
  getDeviationExemptions: vi.fn(),
}));

vi.mock('../components/ai-advisor/useLlmStatus', () => ({
  useLlmStatus: () => mocks.llmConfigured,
}));

vi.mock('../src/services/authFetch', () => ({
  authFetch: vi.fn(async () => ({ ok: false, status: 404, json: async () => null })),
  getAuthToken: vi.fn(() => 'test-token'),
  createAuthSSE: vi.fn(),
}));

vi.mock('../src/services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/services/api')>();
  return {
    ...actual,
    ...mocks,
    api: { ...actual.api, ...mocks },
  };
});

function makeSampleBatch(overrides: Partial<ProposalBatchDetail> = {}): ProposalBatchDetail {
  return {
    batch_id: 14, batch_key: 'memo-20261224-a1b2c3d4', source_type: 'memo_markdown',
    source_label: '2026-10-15-q4-strategy.md (+1 more)', source_memo_id: 19, source_memo_ids: [18, 19],
    summary: 'Extracted 4 strategy updates from 2 memos.', status: 'pending_review',
    counts: { total: 4, create: 1, update: 1, duplicate_skip: 1, conflict: 1, invalid: 0, selected: 2 },
    run_meta: {
      model_used: 'gemini/gemini-2.5-flash', primary_model: 'gemini/gemini-2.5-flash', fallback_used: false,
      attempted_models: ['gemini/gemini-2.5-flash'], context_sections: ['candidate_assets', 'existing_rules', 'chunks:3'],
      duration_ms: 3420, usage: { prompt_tokens: 5200, completion_tokens: 980, total_tokens: 6180 },
      chunk_count: 3, failed_chunks: 0,
    },
    can_undo: false, review_token: 'sha256:token-v1',
    created_at: '2026-12-24T15:30:00Z', updated_at: '2026-12-24T15:30:00Z',
    reviewed_at: null, applied_at: null, undone_at: null, discard_reason: null, warnings: [],
    items: [
      {
        id: 41, item_index: 0, entity_type: 'ratio_group', target_key: 'metal_basket', diff_action: 'update',
        existing_snapshot: { group_key: 'metal_basket', name: 'Metal Basket', target_pct: 6, buy_below_pct: 5, sell_above_pct: 8, notes: 'Old note' },
        field_diffs: [{ field: 'target_pct', before: 6, after: 7 }, { field: 'sell_above_pct', before: 8, after: 9 }],
        payload: { group_key: 'metal_basket', name: 'Metal Basket', target_pct: 7, buy_below_pct: 5, sell_above_pct: 9, match_asset_ids: ['DEMO_METAL_A'], match_classes: [], notes: null },
        validation_errors: [], warnings: ['clears_live_value:notes'],
        source_excerpt: 'Raise Metal Basket target to 7% (buy below 5%, trim above 9%).',
        source_file: '2026-12-20-year-end-checklist.md',
        selected: true, status: 'pending_review', applied_entity_ref: null, error_code: null, applied_at: null, undone_at: null,
      },
      {
        id: 42, item_index: 1, entity_type: 'obligation', target_key: null, diff_action: 'create',
        existing_snapshot: null, field_diffs: [],
        payload: { title: 'Annual standing-order review', category: 'review_calendar', due_date: '2027-01-28', remind_days_before: 14 },
        validation_errors: [], warnings: [],
        source_excerpt: '01-28: Complete annual standing-order review.',
        source_file: '2026-12-20-year-end-checklist.md',
        selected: true, status: 'pending_review', applied_entity_ref: null, error_code: null, applied_at: null, undone_at: null,
      },
      {
        id: 43, item_index: 2, entity_type: 'cash_earmark', target_key: 'id:9', diff_action: 'duplicate_skip',
        existing_snapshot: { name: 'Q1 Equity Deployment Pool', amount: 100000, currency: 'CNY' }, field_diffs: [],
        payload: { name: 'Q1 Equity Deployment Pool', purpose: 'Staged buys', category: 'deployment_pool', allocation_mode: 'fixed_amount', amount: 100000, currency: 'CNY', status: 'active' },
        validation_errors: [], warnings: [], source_excerpt: null, source_file: null,
        selected: false, status: 'pending_review', applied_entity_ref: null, error_code: null, applied_at: null, undone_at: null,
      },
      {
        id: 44, item_index: 3, entity_type: 'obligation', target_key: 'natural:bad', diff_action: 'conflict',
        existing_snapshot: null, field_diffs: [],
        payload: { title: '', category: 'review_calendar', due_date: '2027-02-01', remind_days_before: 7 },
        validation_errors: ['obligation_title_invalid'], warnings: [], source_excerpt: null, source_file: null,
        selected: false, status: 'pending_review', applied_entity_ref: null, error_code: null, applied_at: null, undone_at: null,
      },
    ],
    ...overrides,
  };
}

beforeEach(async () => {
  vi.clearAllMocks();
  mocks.llmConfigured = true;
  await act(async () => { await i18n.changeLanguage('en'); });
  mocks.listProposalBatches.mockResolvedValue({ pending_count: 2, batches: [makeSampleBatch()] });
  mocks.getProposalBatch.mockResolvedValue(makeSampleBatch());
});

afterEach(async () => {
  cleanup();
  await act(async () => { await i18n.changeLanguage('en'); });
});

describe('StrategyImportDeskModal & entry triggers', () => {
  it('uploads multiple .md files, parses with archive_memos, and renders RunRecordStrip & all 4 diff states', async () => {
    const parseRes: MemoParseResponse = {
      ...makeSampleBatch(),
      archived_memos: [{ filename: '2026-10-15-q4.md', memo_id: 18, memo_date: '2026-10-15', title: 'Q4 Plan', reused_existing: false }],
      files_processed: [
        { filename: '2026-10-15-q4.md', memo_date: '2026-10-15', title: 'Q4 Plan', chunk_count: 2, extracted_count: 2 },
        { filename: '2026-12-20-end.md', memo_date: '2026-12-20', title: 'Year End', chunk_count: 1, extracted_count: 2 },
      ],
      superseded_count: 1,
    };
    mocks.parseMemos.mockResolvedValueOnce(parseRes);
    const onApplied = vi.fn();

    render(<StrategyImportDeskModal open onClose={vi.fn()} onApplied={onApplied} />);

    const input = await screen.findByTestId('memo-file-input');
    const f1 = new File(['# Q4 Plan\n\nTarget 6%.'], '2026-10-15-q4.md', { type: 'text/markdown' });
    const f2 = new File(['# Year End\n\nRaise target to 7%.'], '2026-12-20-end.md', { type: 'text/markdown' });
    await act(async () => {
      fireEvent.change(input, { target: { files: [f1, f2] } });
    });

    expect(await screen.findByText('2026-10-15-q4.md')).toBeInTheDocument();
    expect(screen.getByText('2026-12-20-end.md')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('archive-memos-checkbox'));
    fireEvent.click(screen.getByTestId('memo-parse-submit-btn'));

    await waitFor(() => {
      expect(mocks.parseMemos).toHaveBeenCalledWith(
        expect.objectContaining({
          archive_memos: true,
          files: [
            { filename: '2026-10-15-q4.md', content: '# Q4 Plan\n\nTarget 6%.' },
            { filename: '2026-12-20-end.md', content: '# Year End\n\nRaise target to 7%.' },
          ],
        }),
      );
    });
    expect(onApplied).toHaveBeenCalledTimes(1);

    // RunRecordStrip rendered
    expect(await screen.findByTestId('run-record-strip')).toHaveTextContent('gemini/gemini-2.5-flash');
    expect(screen.getByTestId('run-record-duration')).toHaveTextContent('3.4s');

    // Diff badges, field_diffs before -> after, clears_live_value pill, disabled conflict checkbox
    const updateCard = screen.getByTestId('proposal-item-card-41');
    expect(updateCard).toHaveTextContent('Update');
    expect(screen.getByTestId('proposal-item-diffs-41')).toHaveTextContent('6');
    expect(screen.getByTestId('proposal-item-diffs-41')).toHaveTextContent('7');
    expect(within(updateCard).getByTestId('clears-live-value-pill')).toHaveTextContent('Clears live value: Notes');

    expect(screen.getByTestId('proposal-item-card-42')).toHaveTextContent('New');
    expect(screen.getByTestId('proposal-item-card-43')).toHaveTextContent('Already up to date');
    expect(screen.getByTestId('proposal-item-checkbox-43')).not.toBeChecked();

    expect(screen.getByTestId('proposal-item-card-44')).toHaveTextContent('Needs fix');
    expect(screen.getByTestId('proposal-item-checkbox-44')).toBeDisabled();
    expect(screen.getByTestId('proposal-item-errors-44')).toHaveTextContent('Enter a title between 1 and 120 characters.');
  });

  it('warns when LLM key is off, preserves pasted JSON when proposeJson fails, and clears/closes on success', async () => {
    mocks.llmConfigured = false;
    const staged = makeSampleBatch({ batch_id: 22, source_type: 'json_import', source_label: 'External AI Strategy Session' });
    mocks.proposeJson
      .mockRejectedValueOnce(new MemoImportApiError('Invalid entity_type in JSON', 422, { code: 'ERR_PROPOSAL_ITEMS_INVALID' }))
      .mockResolvedValueOnce(staged);

    render(<StrategyImportDeskModal open onClose={vi.fn()} />);

    expect(await screen.findByTestId('memo-import-llm-off-warning')).toBeInTheDocument();
    expect(screen.getByTestId('memo-parse-submit-btn')).toBeDisabled();

    fireEvent.click(screen.getByTestId('switch-to-json-tab-btn'));
    expect(await screen.findByTestId('json-proposal-panel')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('insert-json-template-btn'));
    const textarea = screen.getByLabelText('JSON Proposal Payload') as HTMLTextAreaElement;
    expect(textarea.value).toContain('External AI Strategy Session');

    // First attempt fails -> user input and panel MUST stay intact alongside error banner
    fireEvent.click(screen.getByTestId('propose-json-submit-btn'));
    expect(await screen.findByText(/Invalid entity_type in JSON/i)).toBeInTheDocument();
    expect(screen.getByTestId('json-proposal-panel')).toBeInTheDocument();
    expect((screen.getByLabelText('JSON Proposal Payload') as HTMLTextAreaElement).value).toContain('External AI Strategy Session');

    // Second attempt succeeds -> clears & closes JSON panel and shows batch #22
    fireEvent.click(screen.getByTestId('propose-json-submit-btn'));
    await waitFor(() => expect(mocks.proposeJson).toHaveBeenCalledTimes(2));
    expect(screen.queryByTestId('json-proposal-panel')).toBeNull();
    expect(await screen.findByTestId('active-proposal-batch-review')).toHaveTextContent('Batch #22');

    mocks.discardProposalBatch.mockResolvedValueOnce({ ...staged, status: 'discarded' });
    fireEvent.click(screen.getByTestId('discard-proposal-batch-btn'));
    await waitFor(() => expect(mocks.discardProposalBatch).toHaveBeenCalledWith(22));
  });

  it('supports checkbox toggle, inline quick-edit PATCH, single-item DELETE, and stale review_token 409 refresh + retry apply', async () => {
    const initial = makeSampleBatch();
    mocks.getProposalBatch.mockResolvedValueOnce(initial);

    render(<StrategyImportDeskModal open initialTab="queue" onClose={vi.fn()} />);
    fireEvent.click(await screen.findByTestId('proposal-batch-row-14'));
    expect(await screen.findByTestId('proposal-item-card-41')).toBeInTheDocument();

    // 1. Toggle checkbox on item 42
    const afterUncheck = makeSampleBatch({
      items: initial.items.map((it) => (it.id === 42 ? { ...it, selected: false } : it)),
    });
    mocks.patchProposalItem.mockResolvedValueOnce({ batch_id: 14, counts: afterUncheck.counts, item: afterUncheck.items[1], batch: afterUncheck });
    fireEvent.click(screen.getByTestId('proposal-item-checkbox-42'));
    await waitFor(() => expect(mocks.patchProposalItem).toHaveBeenCalledWith(14, 42, { selected: false }));

    // 2. Inline quick-edit item 41: rejected save keeps form open without unhandled rejection, retry closes
    fireEvent.click(screen.getByTestId('proposal-item-edit-41'));
    const editor = screen.getByTestId('proposal-item-editor-41');
    const targetInput = within(editor).getByLabelText('Target %');
    fireEvent.change(targetInput, { target: { value: '7.5' } });
    mocks.patchProposalItem.mockRejectedValueOnce(new MemoImportApiError('Invalid band range', 422));
    fireEvent.click(screen.getByTestId('proposal-item-save-41'));
    expect(await screen.findByText(/Invalid band range/i)).toBeInTheDocument();
    expect(screen.getByTestId('proposal-item-editor-41')).toBeInTheDocument();

    const afterEdit = makeSampleBatch({
      review_token: 'sha256:token-v2',
      items: initial.items.map((it) => (it.id === 41 ? { ...it, payload: { ...it.payload, target_pct: 7.5 } } : it)),
    });
    mocks.patchProposalItem.mockResolvedValueOnce({ batch_id: 14, counts: afterEdit.counts, item: afterEdit.items[0], batch: afterEdit });
    fireEvent.click(screen.getByTestId('proposal-item-save-41'));
    await waitFor(() => {
      expect(mocks.patchProposalItem).toHaveBeenLastCalledWith(
        14,
        41,
        // Only the field typed into, so the server keeps the live value of every other one.
        { payload: expect.objectContaining({ group_key: 'metal_basket', target_pct: 7.5 }), edited_fields: ['target_pct'] },
      );
    });
    expect(screen.queryByTestId('proposal-item-editor-41')).toBeNull();

    // 3. Single-item discard (DELETE item 44)
    const afterDelete = makeSampleBatch({
      review_token: 'sha256:token-v3',
      items: afterEdit.items.filter((it) => it.id !== 44),
    });
    mocks.deleteProposalItem.mockResolvedValueOnce({ batch_id: 14, removed_item_id: 44, batch: afterDelete });
    fireEvent.click(screen.getByTestId('proposal-item-discard-44'));
    await waitFor(() => expect(mocks.deleteProposalItem).toHaveBeenCalledWith(14, 44));
    expect(screen.queryByTestId('proposal-item-card-44')).toBeNull();

    // 4. Confirm & Apply -> 409 ERR_APPLY_STALE_DIFF -> auto-refresh -> retry succeeds
    const refreshedBatch = { ...afterDelete, review_token: 'sha256:token-v4-fresh' };
    mocks.applyProposalBatch.mockRejectedValueOnce(
      new MemoImportApiError('Stale diff', 409, { code: 'ERR_APPLY_STALE_DIFF' }),
    );
    mocks.getProposalBatch.mockResolvedValueOnce(refreshedBatch);

    fireEvent.click(screen.getByTestId('apply-proposal-batch-btn'));
    expect(await screen.findByTestId('stale-diff-refresh-notice')).toBeInTheDocument();
    expect(mocks.applyProposalBatch).toHaveBeenCalledWith(14, { review_token: 'sha256:token-v3', item_ids: [41, 42] });

    const appliedBatch: ProposalBatchDetail = { ...refreshedBatch, status: 'applied', can_undo: true };
    mocks.applyProposalBatch.mockResolvedValueOnce({ batch: appliedBatch, applied_count: 2, skipped_count: 1, applied_refs: [] });
    fireEvent.click(screen.getByTestId('apply-proposal-batch-btn'));
    await waitFor(() => {
      expect(mocks.applyProposalBatch).toHaveBeenCalledWith(14, { review_token: 'sha256:token-v4-fresh', item_ids: [41, 42] });
    });

    // 5. Undo -> 409 ERR_UNDO_CONCURRENT_EDIT -> Force undo anyway
    mocks.undoProposalBatch.mockRejectedValueOnce(
      new MemoImportApiError('Conflict', 409, {
        code: 'ERR_UNDO_CONCURRENT_EDIT',
        conflicts: [
          {
            item_id: 42,
            entity_type: 'obligation',
            target_key: 'id:51',
            conflict_kind: 'referenced_by_live_rule',
            applied_updated_at: '2026-12-24T15:31:00Z',
            live_updated_at: '2026-12-24T15:31:00Z',
            referencing_entities: ['deviation_exemption:12'],
          },
        ],
      }),
    );
    fireEvent.click(await screen.findByTestId('undo-proposal-batch-btn'));
    const conflictBanner = await screen.findByTestId('undo-conflict-banner');
    expect(conflictBanner).toHaveTextContent('deviation_exemption:12');

    mocks.undoProposalBatch.mockResolvedValueOnce({
      batch: { ...appliedBatch, status: 'undone', can_undo: false },
      reverted_count: 2,
      skipped_deleted_count: 0,
      warnings: [],
    });
    fireEvent.click(screen.getByTestId('force-undo-confirm-btn'));
    await waitFor(() => expect(mocks.undoProposalBatch).toHaveBeenCalledWith(14, { force: true }));
  });

  it('wires Import from Memo / AI CTA + pending badge in WatchDeskTab and MemoManager in EN & zh-CN', async () => {
    mocks.getObligations.mockResolvedValue({ as_of: '2026-12-24', summary: { active: 0, overdue: 0, due_soon: 0, snoozed: 0, completed: 0 }, obligations: [] });
    mocks.getCashEarmarks.mockResolvedValue({ as_of: '2026-12-24', reconciliation: { active_earmarks_count: 0, emergency_fund_status: 'not_set', overlap_warnings: [], over_allocated_assets: [] }, earmarks: [], candidate_assets: [] });
    mocks.getAssetTheses.mockResolvedValue({ as_of: '2026-12-24', summary: { total_active: 0, held_with_thesis: 0, held_rebalanceable_non_cash_total: 0, review_due_count: 0, anchor_invalidated_count: 0 }, theses: [], candidate_assets: [] });
    mocks.getDeviationExemptions.mockResolvedValue({ as_of: '2026-12-24', exemptions: [], candidate_classes: [] });
    mocks.getStrategyMemos.mockResolvedValue({ memos: [] });

    const wd = render(<WatchDeskTab />);
    const wdBtn = await screen.findByTestId('watch-desk-import-cta');
    await waitFor(() => expect(wdBtn).toHaveTextContent('2'));
    fireEvent.click(wdBtn);
    expect(await screen.findByRole('dialog')).toHaveTextContent('Strategy Import Confirmation Desk');
    wd.unmount();

    await act(async () => { await i18n.changeLanguage('zh-CN'); });
    render(<MemoManager />);
    const mmBtn = await screen.findByTestId('memo-manager-import-cta');
    await waitFor(() => expect(mmBtn).toHaveTextContent('从策略文档 / AI 导入'));
    expect(mmBtn).toHaveTextContent('2');
  });

  it('renders batch-level and non-clears_live_value item-level warnings without duplicates in EN & zh-CN', async () => {
    const base = makeSampleBatch();
    const warnBatch = makeSampleBatch({
      warnings: [
        'items_truncated_at_50',
        'unknown_entity_type_dropped:2026-10-15-q4.md:legacy_rule',
        'dropped_non_object_payload',
        'memo_date_fallback_today:undated.md',
        'chunk_failed:2026-10-15-q4.md#2',
      ],
      items: [
        { ...base.items[0], warnings: ['clears_live_value:notes', 'clears_live_value:notes'] },
        { ...base.items[1], warnings: ['extracted_date_in_past:obligation:2026-05-01', 'stripped_unknown_reference:earmark_id:999'] },
        {
          ...base.items[2],
          id: 45,
          entity_type: 'asset_thesis',
          diff_action: 'create',
          payload: { asset_id: 'DEMO_UNKNOWN_X', thesis_summary: 'Core moat', invalidation_criteria: 'Margin loss', status: 'active' },
          warnings: ['unrecognized_asset_id:DEMO_UNKNOWN_X'],
        },
      ],
    });
    mocks.getProposalBatch.mockResolvedValueOnce(warnBatch);

    render(<StrategyImportDeskModal open initialTab="queue" onClose={vi.fn()} />);
    fireEvent.click(await screen.findByTestId('proposal-batch-row-14'));

    const batchNotice = await screen.findByTestId('batch-import-warnings');
    expect(batchNotice).toHaveTextContent('Truncated to 50 items maximum per batch.');
    expect(batchNotice).toHaveTextContent('Ignored unrecognized entity type "legacy_rule" in 2026-10-15-q4.md.');
    expect(batchNotice).toHaveTextContent('Ignored malformed proposal item with non-object payload.');
    expect(batchNotice).toHaveTextContent('No date found in "undated.md" — defaulted memo date to today.');
    expect(batchNotice).toHaveTextContent('Could not extract proposals from section 2026-10-15-q4.md#2.');

    // Deduplicated clears_live_value pill + all non-clears_live_value item warning pills
    expect(within(screen.getByTestId('proposal-item-card-41')).getAllByTestId('clears-live-value-pill')).toHaveLength(1);
    const obPills = within(screen.getByTestId('proposal-item-card-42')).getAllByTestId('proposal-item-warning-pill');
    expect(obPills.map((el) => el.textContent)).toEqual([
      'Date is in the past (2026-05-01)',
      'Ignored unknown reference (Linked cash earmark=999); existing link preserved',
    ]);
    expect(within(screen.getByTestId('proposal-item-card-45')).getByTestId('proposal-item-warning-pill')).toHaveTextContent(
      'Unrecognized asset ID: DEMO_UNKNOWN_X',
    );

    // Switch to zh-CN and verify localized batch & item warnings
    await act(async () => { await i18n.changeLanguage('zh-CN'); });
    expect(screen.getByTestId('batch-import-warnings')).toHaveTextContent('已截断至单批上限 50 条。');
    expect(screen.getByTestId('batch-import-warnings')).toHaveTextContent('文档分段 2026-10-15-q4.md#2 提取失败。');
    expect(within(screen.getByTestId('proposal-item-card-42')).getAllByTestId('proposal-item-warning-pill')[0]).toHaveTextContent(
      '提取日期早于今天（2026-05-01）',
    );
    expect(within(screen.getByTestId('proposal-item-card-45')).getByTestId('proposal-item-warning-pill')).toHaveTextContent(
      '未识别的资产代码：DEMO_UNKNOWN_X',
    );
  });
});
