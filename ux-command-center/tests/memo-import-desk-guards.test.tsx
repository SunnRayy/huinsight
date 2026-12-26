/** Vitest suite for Bugs 2B/2C/2D: Confirmation Desk asset dropdown & localized warnings/diagnostics. */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '../test-utils';
import i18n from '../src/i18n';
import { MemoImportApiError, type ProposalBatchDetail } from '../src/services/api/memoImport';
import { StrategyImportDeskModal } from '../components/memo-import/StrategyImportDeskModal';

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

function makeGuardBatch(): ProposalBatchDetail {
  return {
    batch_id: 31,
    batch_key: 'memo-20261225-guard',
    source_type: 'memo_markdown',
    source_label: '2026-12-25-strategy.md',
    source_memo_id: null,
    source_memo_ids: [],
    summary: 'Guard batch',
    status: 'pending_review',
    counts: { total: 4, create: 1, update: 1, duplicate_skip: 0, conflict: 2, invalid: 2, selected: 1 },
    run_meta: null,
    can_undo: false,
    review_token: 'sha256:guard-v1',
    created_at: '2026-12-25T08:00:00Z',
    updated_at: '2026-12-25T08:00:00Z',
    reviewed_at: null,
    applied_at: null,
    undone_at: null,
    discard_reason: null,
    warnings: ['ignored_unset_emergency_fund'],
    candidate_assets: [
      { asset_id: 'US_STK_SGOV', asset_name: 'T-Bill ETF', asset_class: 'Cash', asset_class_cn: '现金', is_held: true },
      { asset_id: 'US_STK_IBIT', asset_name: 'BTC ETF', asset_class: 'Crypto', asset_class_cn: '加密货币', is_held: true },
      { asset_id: 'DEMO_SOLD_OLD', asset_name: 'Old Sold ETF', asset_class: 'Equity', asset_class_cn: '股票', is_held: false },
    ],
    items: [
      {
        id: 101,
        item_index: 0,
        entity_type: 'emergency_fund',
        target_key: 'singleton',
        diff_action: 'update',
        existing_snapshot: { mode: 'fixed_amount', fixed_amount: 40000, fixed_currency: 'CNY' },
        field_diffs: [{ field: 'mode', before: 'fixed_amount', after: 'unset' }],
        payload: { mode: 'unset', fixed_amount: null, fixed_currency: null, linked_asset_ids: [] },
        validation_errors: [],
        warnings: ['downgrades_emergency_fund_to_unset', 'clears_live_value:fixed_amount'],
        source_excerpt: null,
        source_file: null,
        selected: false,
        status: 'pending_review',
        applied_entity_ref: null,
        error_code: null,
        applied_at: null,
        undone_at: null,
      },
      {
        id: 102,
        item_index: 1,
        entity_type: 'cash_earmark',
        target_key: 'natural:sgov pool',
        diff_action: 'conflict',
        existing_snapshot: null,
        field_diffs: [],
        payload: {
          name: 'SGOV Pool', purpose: 'Dry powder', category: 'deployment_pool',
          allocation_mode: 'linked_asset_amount', asset_id: 'LEGACY_CUSTOM_X', amount: 5000, currency: 'USD', status: 'active',
        },
        validation_errors: ['earmark_asset_not_held'],
        warnings: ['resolved_asset_id:SGOV->US_STK_SGOV'],
        source_excerpt: null,
        source_file: null,
        selected: false,
        status: 'pending_review',
        applied_entity_ref: null,
        error_code: null,
        applied_at: null,
        undone_at: null,
      },
      {
        id: 103,
        item_index: 2,
        entity_type: 'ratio_group',
        target_key: 'metal_grp',
        diff_action: 'conflict',
        existing_snapshot: null,
        field_diffs: [],
        payload: { group_key: 'metal_grp', name: 'Metal', target_pct: 7, buy_below_pct: 5, sell_above_pct: null, match_asset_ids: ['US_STK_IBIT'] },
        validation_errors: [
          'ratio_group_target_required',
          'ratio_group_sell_above_required',
          'ratio_group_buy_below_required',
          'ratio_group_exception_high_below_sell',
          'ratio_group_exception_low_above_buy',
        ],
        warnings: [],
        source_excerpt: null,
        source_file: null,
        selected: false,
        status: 'pending_review',
        applied_entity_ref: null,
        error_code: null,
        applied_at: null,
        undone_at: null,
      },
      {
        id: 104,
        item_index: 3,
        entity_type: 'asset_thesis',
        target_key: 'US_STK_IBIT',
        diff_action: 'create',
        existing_snapshot: null,
        field_diffs: [],
        payload: { asset_id: 'US_STK_IBIT', thesis_summary: 'Macro hedge', invalidation_criteria: 'Custody risk', status: 'active' },
        validation_errors: [],
        warnings: [],
        source_excerpt: null,
        source_file: null,
        selected: true,
        status: 'pending_review',
        applied_entity_ref: null,
        error_code: null,
        applied_at: null,
        undone_at: null,
      },
    ],
  };
}

beforeEach(async () => {
  vi.clearAllMocks();
  mocks.llmConfigured = true;
  await act(async () => { await i18n.changeLanguage('en'); });
  const batch = makeGuardBatch();
  mocks.listProposalBatches.mockResolvedValue({ pending_count: 1, batches: [batch] });
  mocks.getProposalBatch.mockResolvedValue(batch);
});

afterEach(async () => {
  cleanup();
  await act(async () => { await i18n.changeLanguage('en'); });
});

describe('Confirmation Desk asset dropdown & Bug 2B/2C/2D localization', () => {
  it('renders held-first FormSelect for asset_id preserving unknown values and saves picked holding', async () => {
    const batch = makeGuardBatch();
    render(<StrategyImportDeskModal open initialTab="queue" onClose={vi.fn()} />);

    fireEvent.click(await screen.findByTestId('proposal-batch-row-31'));
    expect(await screen.findByTestId('proposal-item-card-102')).toBeInTheDocument();

    // Open inline editor on cash_earmark with unknown existing asset_id 'LEGACY_CUSTOM_X'
    fireEvent.click(screen.getByTestId('proposal-item-edit-102'));
    const editor = screen.getByTestId('proposal-item-editor-102');
    const select = within(editor).getByLabelText('Asset ID') as HTMLSelectElement;
    expect(select.tagName).toBe('SELECT');
    // Existing custom value preserved as option (never blanked!)
    expect(select.value).toBe('LEGACY_CUSTOM_X');
    const optionValues = Array.from(select.options).map((o) => o.value);
    expect(optionValues).toEqual(['', 'US_STK_SGOV', 'US_STK_IBIT', 'DEMO_SOLD_OLD', 'LEGACY_CUSTOM_X']);

    // Switch to held asset US_STK_SGOV and save
    fireEvent.change(select, { target: { value: 'US_STK_SGOV' } });
    const updatedBatch: ProposalBatchDetail = {
      ...batch,
      items: batch.items.map((it) =>
        it.id === 102 ? { ...it, diff_action: 'create', validation_errors: [], selected: true, payload: { ...it.payload, asset_id: 'US_STK_SGOV' } } : it,
      ),
    };
    mocks.patchProposalItem.mockResolvedValueOnce({
      batch_id: 31, counts: updatedBatch.counts, item: updatedBatch.items[1], batch: updatedBatch,
    });
    fireEvent.click(screen.getByTestId('proposal-item-save-102'));

    await waitFor(() => {
      expect(mocks.patchProposalItem).toHaveBeenCalledWith(
        31,
        102,
        expect.objectContaining({ payload: expect.objectContaining({ asset_id: 'US_STK_SGOV' }) }),
      );
    });

    // asset_thesis also renders a <select> dropdown for asset_id
    fireEvent.click(screen.getByTestId('proposal-item-edit-104'));
    const thesisSelect = within(screen.getByTestId('proposal-item-editor-104')).getByLabelText('Asset ID') as HTMLSelectElement;
    expect(thesisSelect.tagName).toBe('SELECT');
    expect(thesisSelect.value).toBe('US_STK_IBIT');
  });

  it('localizes new Bug 2B/2C/2D warnings and validation diagnostics in EN and zh-CN', async () => {
    render(<StrategyImportDeskModal open initialTab="queue" onClose={vi.fn()} />);
    fireEvent.click(await screen.findByTestId('proposal-batch-row-31'));

    expect(await screen.findByTestId('batch-import-warnings')).toHaveTextContent(
      'Ignored memo note leaving emergency fund unspecified',
    );
    expect(screen.getByTestId('proposal-item-card-101')).toHaveTextContent(
      'Downgrades configured emergency fund to unset',
    );
    expect(screen.getByTestId('proposal-item-card-102')).toHaveTextContent('Mapped ticker SGOV → US_STK_SGOV');
    expect(screen.getByTestId('proposal-item-errors-102')).toHaveTextContent('Linked holding is not currently held');
    const rgErrs = screen.getByTestId('proposal-item-errors-103');
    expect(rgErrs).toHaveTextContent('Target % is required for a ratio group.');
    expect(rgErrs).toHaveTextContent('Sell-above % is required');
    expect(rgErrs).toHaveTextContent('Buy-below % is required');
    expect(rgErrs).toHaveTextContent('Exception high % must be greater than or equal to sell-above %');
    expect(rgErrs).toHaveTextContent('Exception low % must be less than or equal to buy-below %');

    await act(async () => { await i18n.changeLanguage('zh-CN'); });
    expect(screen.getByTestId('batch-import-warnings')).toHaveTextContent('已忽略备忘录中应急金未指定的说明');
    expect(screen.getByTestId('proposal-item-card-101')).toHaveTextContent('会将已配置的应急金降级为「未设置」');
    expect(screen.getByTestId('proposal-item-card-102')).toHaveTextContent('已将代码 SGOV 映射为 US_STK_SGOV');
    expect(screen.getByTestId('proposal-item-errors-102')).toHaveTextContent('关联持仓当前未持有');
    expect(screen.getByTestId('proposal-item-errors-103')).toHaveTextContent('比例管理组必须填写「目标比例 %」');
    expect(screen.getByTestId('proposal-item-errors-103')).toHaveTextContent('比例管理组必须填写「减仓线 %」');
    expect(screen.getByTestId('proposal-item-errors-103')).toHaveTextContent('「上限例外线 %」必须大于或等于「减仓线 %」');
  });

  it('explains a draft without recorded fields, applies only what is ticked, and names a link an undo would break', async () => {
    const batch = makeGuardBatch();
    const old = { ...batch, items: batch.items.map((it) => (it.id === 101 ? { ...it, warnings: ['draft_fields_unrecorded'] } : it)) };
    mocks.getProposalBatch.mockResolvedValue(old);
    render(<StrategyImportDeskModal open initialTab="queue" onClose={vi.fn()} />);
    fireEvent.click(await screen.findByTestId('proposal-batch-row-31'));

    expect(await screen.findByTestId('proposal-item-card-101')).toHaveTextContent('did not record which fields it changes');
    expect(screen.getByTestId('proposal-item-checkbox-101')).toBeEnabled(); // ticking it is the confirmation

    mocks.applyProposalBatch.mockResolvedValueOnce({
      batch: { ...old, status: 'applied', can_undo: true }, applied_count: 1, skipped_count: 3, applied_refs: [],
    });
    fireEvent.click(screen.getByTestId('apply-proposal-batch-btn'));
    await waitFor(() => expect(mocks.applyProposalBatch).toHaveBeenCalledWith(31, { review_token: 'sha256:guard-v1', item_ids: [104] }));

    mocks.undoProposalBatch.mockRejectedValueOnce(new MemoImportApiError('Conflict', 409, {
      code: 'ERR_UNDO_CONCURRENT_EDIT',
      conflicts: [{
        item_id: 101, entity_type: 'cash_earmark', target_key: 'id:9', conflict_kind: 'restores_missing_reference',
        applied_updated_at: null, live_updated_at: null, referencing_entities: ['obligation:7'],
      }],
    }));
    fireEvent.click(await screen.findByTestId('undo-proposal-batch-btn'));
    expect(await screen.findByText(/link to something that no longer exists: obligation:7/)).toBeInTheDocument();
  });
});
