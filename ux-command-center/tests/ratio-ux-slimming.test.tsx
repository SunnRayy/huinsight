/** Frontend tests for RatioGroupForm class deduplication and collapsible Advanced settings. Synthetic data only. */
import React, { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '../test-utils';
import i18n from '../src/i18n';
import { draftFromGroup, emptyDraft, RatioGroupForm, slugFromName, type GroupDraft } from '../components/ratio/RatioGroupForm';
import type { CandidateAsset, CandidateClass, RatioGroupConfig } from '../components/ratio/ratioTypes';

const ASSETS: CandidateAsset[] = [
  { asset_id: 'DEMO_METAL_01', asset_name: 'Demo Metal ETF', asset_class: 'Gold', asset_class_cn: '黄金', is_cash_like: false },
];

const CLASSES_WITH_DUPE: CandidateClass[] = [
  { name: 'Other Commodity ', name_cn: '其他商品旧', parent_name: 'Commodity' },
  { name: 'Other Commodity', name_cn: '其他贵金属', parent_name: 'Commodity' },
  { name: 'Silver ', name_cn: '白银', parent_name: 'Commodity ' },
  { name: '   ', name_cn: '空白', parent_name: null },
  { name: 'Gold', name_cn: '黄金', parent_name: 'Commodity' },
];

const SIMPLE_GROUP: RatioGroupConfig = {
  group_key: 'gold_core',
  name: 'Gold Core',
  name_cn: null,
  match_asset_ids: [],
  match_classes: ['Gold'],
  target_pct: 7,
  buy_below_pct: 5,
  sell_above_pct: 9,
  exception_low_pct: null,
  exception_high_pct: null,
  rounding_step: 100,
  funding_source_note: null,
  notes: null,
};

const ADVANCED_GROUP: RatioGroupConfig = {
  ...SIMPLE_GROUP,
  group_key: 'metal_adv',
  name_cn: '贵金属篮子',
  exception_low_pct: 3,
  exception_high_pct: 12,
  rounding_step: 500,
  funding_source_note: 'Cash reserve',
};

function Harness({
  initialDraft,
  classes = CLASSES_WITH_DUPE,
  groupError = null,
  onSave = vi.fn(),
}: {
  initialDraft: GroupDraft;
  classes?: CandidateClass[];
  groupError?: string | null;
  onSave?: (draft: GroupDraft) => void;
}) {
  const [draft, setDraft] = useState<GroupDraft>(initialDraft);
  return (
    <RatioGroupForm
      draft={draft}
      assets={ASSETS}
      classes={classes}
      saving={false}
      groupError={groupError}
      onChange={(updater) => setDraft(updater)}
      onCancel={vi.fn()}
      onSave={() => onSave(draft)}
    />
  );
}

beforeEach(async () => {
  await act(async () => {
    await i18n.changeLanguage('en');
  });
});

afterEach(async () => {
  cleanup();
  await act(async () => {
    await i18n.changeLanguage('en');
  });
});

describe('RatioGroupForm UX slimming & class deduplication', () => {
  it('deduplicates trailing-whitespace classes in zh-CN and renders 其他贵金属 exactly once', async () => {
    await act(async () => {
      await i18n.changeLanguage('zh-CN');
    });
    render(<Harness initialDraft={emptyDraft()} />);

    const otherMetalBtns = screen.getAllByRole('button', { name: /其他贵金属/ });
    expect(otherMetalBtns).toHaveLength(1);
    expect(otherMetalBtns[0]).toHaveTextContent('其他贵金属 (Other Commodity)');
    expect(screen.queryByRole('button', { name: /其他商品旧/ })).toBeNull();
    expect(screen.getByRole('button', { name: /白银 \(Silver\)/ })).toBeInTheDocument();
  });

  it('collapses Advanced settings by default on Create and expands on toggle to submit advanced fields', () => {
    const onSave = vi.fn();
    render(<Harness initialDraft={emptyDraft()} onSave={onSave} />);

    // Core fields visible immediately
    expect(screen.getByLabelText(/Group Name/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Target %/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Buy Below %/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Reduce Above %/)).toBeInTheDocument();
    expect(screen.getByTestId('ratio-group-classes-picker')).toBeInTheDocument();
    expect(screen.getByTestId('ratio-group-assets-picker')).toBeInTheDocument();

    // Advanced fields hidden by default
    const toggle = screen.getByTestId('ratio-advanced-toggle');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByTestId('ratio-advanced-fields')).toBeNull();
    expect(screen.queryByLabelText(/Rounding Step/)).toBeNull();

    // Expand and fill advanced fields
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('ratio-advanced-fields')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Group Name \*/), { target: { value: 'Metals' } });
    fireEvent.change(screen.getByLabelText(/Target %/), { target: { value: '7' } });
    fireEvent.change(screen.getByLabelText(/Buy Below %/), { target: { value: '5' } });
    fireEvent.change(screen.getByLabelText(/Reduce Above %/), { target: { value: '9' } });
    fireEvent.change(screen.getByLabelText(/Exception Low %/), { target: { value: '3' } });
    fireEvent.change(screen.getByLabelText(/Rounding Step/), { target: { value: '500' } });
    fireEvent.click(screen.getByRole('button', { name: 'Gold' }));

    // Collapse back -> toggle displays count badge for the 2 custom advanced values
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(toggle).toHaveTextContent('2 set');

    fireEvent.click(screen.getByRole('button', { name: 'Save Group' }));
    expect(onSave).toHaveBeenCalledTimes(1);
    expect(onSave.mock.calls[0][0]).toMatchObject({
      name: 'Metals',
      exception_low_pct: '3',
      rounding_step: '500',
      match_classes: ['Gold'],
    });
  });

  it('keeps Advanced collapsed when editing a simple group, auto-expands when custom advanced values exist', () => {
    const { unmount } = render(<Harness initialDraft={draftFromGroup(SIMPLE_GROUP)} />);
    expect(screen.getByTestId('ratio-advanced-toggle')).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByTestId('ratio-advanced-fields')).toBeNull();
    unmount();

    render(<Harness initialDraft={draftFromGroup(ADVANCED_GROUP)} />);
    expect(screen.getByTestId('ratio-advanced-toggle')).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('ratio-advanced-fields')).toBeInTheDocument();
    expect(screen.getByLabelText(/Rounding Step/)).toHaveValue('500');
  });

  it('auto-expands Advanced settings if a group save error occurs while custom advanced values are present', () => {
    const draftWithAdv = { ...emptyDraft(), name: 'Metals', exception_low_pct: '4' };
    const { rerender } = render(
      <RatioGroupForm
        draft={draftWithAdv}
        assets={ASSETS}
        classes={CLASSES_WITH_DUPE}
        saving={false}
        groupError={null}
        onChange={vi.fn()}
        onCancel={vi.fn()}
        onSave={vi.fn()}
      />,
    );
    expect(screen.getByTestId('ratio-advanced-toggle')).toHaveAttribute('aria-expanded', 'false');

    rerender(
      <RatioGroupForm
        draft={draftWithAdv}
        assets={ASSETS}
        classes={CLASSES_WITH_DUPE}
        saving={false}
        groupError="Bands must satisfy constraints"
        onChange={vi.fn()}
        onCancel={vi.fn()}
        onSave={vi.fn()}
      />,
    );
    expect(screen.getByTestId('ratio-advanced-toggle')).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByTestId('ratio-group-save-error')).toHaveTextContent('Bands must satisfy constraints');
  });

  it('auto-expands Advanced on any create error even without custom advanced fields', () => {
    const simpleCreateDraft = { ...emptyDraft(), name: 'ETF' };
    const { rerender } = render(
      <RatioGroupForm
        draft={simpleCreateDraft}
        assets={ASSETS}
        classes={CLASSES_WITH_DUPE}
        saving={false}
        groupError={null}
        onChange={vi.fn()}
        onCancel={vi.fn()}
        onSave={vi.fn()}
      />,
    );
    expect(screen.getByTestId('ratio-advanced-toggle')).toHaveAttribute('aria-expanded', 'false');

    rerender(
      <RatioGroupForm
        draft={simpleCreateDraft}
        assets={ASSETS}
        classes={CLASSES_WITH_DUPE}
        saving={false}
        groupError="A ratio group with this key already exists."
        onChange={vi.fn()}
        onCancel={vi.fn()}
        onSave={vi.fn()}
      />,
    );
    expect(screen.getByTestId('ratio-advanced-toggle')).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByLabelText(/Group Key/)).toBeInTheDocument();
  });

  it('resets Advanced disclosure cleanly when switching directly between two groups', () => {
    const { rerender } = render(
      <RatioGroupForm
        draft={draftFromGroup(SIMPLE_GROUP)}
        assets={ASSETS}
        classes={CLASSES_WITH_DUPE}
        saving={false}
        onChange={vi.fn()}
        onCancel={vi.fn()}
        onSave={vi.fn()}
      />,
    );
    expect(screen.getByTestId('ratio-advanced-toggle')).toHaveAttribute('aria-expanded', 'false');

    rerender(
      <RatioGroupForm
        draft={draftFromGroup(ADVANCED_GROUP)}
        assets={ASSETS}
        classes={CLASSES_WITH_DUPE}
        saving={false}
        onChange={vi.fn()}
        onCancel={vi.fn()}
        onSave={vi.fn()}
      />,
    );
    expect(screen.getByTestId('ratio-advanced-toggle')).toHaveAttribute('aria-expanded', 'true');

    rerender(
      <RatioGroupForm
        draft={draftFromGroup(SIMPLE_GROUP)}
        assets={ASSETS}
        classes={CLASSES_WITH_DUPE}
        saving={false}
        onChange={vi.fn()}
        onCancel={vi.fn()}
        onSave={vi.fn()}
      />,
    );
    expect(screen.getByTestId('ratio-advanced-toggle')).toHaveAttribute('aria-expanded', 'false');
  });

  it('generates collision-free slugs within the 40-char backend key limit', () => {
    expect(slugFromName('ETF', ['metal_basket'])).toBe('etf');
    expect(slugFromName('ETF', ['etf'])).toBe('etf_2');
    expect(slugFromName('ETF', ['etf', 'etf_2'])).toBe('etf_3');

    const longName = 'a'.repeat(50);
    const first = slugFromName(longName, []);
    const second = slugFromName(longName, [first]);
    expect(first).toMatch(/^[a-z0-9][a-z0-9_-]{0,39}$/);
    expect(second).toMatch(/^[a-z0-9][a-z0-9_-]{0,39}$/);
    expect(second).not.toBe(first);
  });
});
