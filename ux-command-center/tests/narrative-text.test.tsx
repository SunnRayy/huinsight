/**
 * NarrativeText — AI report narratives rendered as light structure (BACKLOG P10).
 * Synthetic text only; the shapes mirror what the models write.
 */
import React from 'react';
import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '../test-utils';
import { NarrativeText, parseNarrative, splitLead } from '../components/ai-advisor/NarrativeText';

const REVIEW = [
  '本周期共记录4笔交易，均已关联备忘。',
  '',
  '【第一步：对抗性审查】',
  '1. 2026-01-05 卖出 示例基金A（100份），属清仓操作：',
  '- 反方论点：',
  '  ① 估值处于低位，卖出可能过早。',
  '  ② 执行晚于计划窗口两天。',
  '- 正方回应：按规则执行退出，**纪律优先**。',
  '',
  '【第二步：执行质量审查】',
  '- 规则归类与执行：两笔均属合规桶，执行略有拖延，但不影响整体结论，后续应按自动化指令执行以避免再次拖延。'.repeat(4),
].join('\n');

describe('parseNarrative', () => {
  it('turns 【…】 lines into headings and keeps every marker as written', () => {
    const blocks = parseNarrative(REVIEW);
    expect(blocks.filter((b) => b.kind === 'heading').map((b) => b.text)).toEqual(['第一步：对抗性审查', '第二步：执行质量审查']);
    const items = blocks.filter((b) => b.kind === 'item');
    expect(items.map((b) => (b as { marker: string }).marker)).toEqual(['1.', '•', '①', '②', '•', '•']);
    expect(items.find((b) => (b as { marker: string }).marker === '①')).toMatchObject({ level: 2 });
  });

  it('splits inline "STEP n …:" labels in English briefs into headings', () => {
    const blocks = parseNarrative('STEP 0 DATA TIMESTAMP CHECK: Data is current. STEP 4 STRATEGIC LAYER (CYCLE): Markets are mixed.');
    expect(blocks).toEqual([
      { kind: 'heading', text: 'STEP 0 DATA TIMESTAMP CHECK' },
      { kind: 'para', text: 'Data is current.' },
      { kind: 'heading', text: 'STEP 4 STRATEGIC LAYER (CYCLE)' },
      { kind: 'para', text: 'Markets are mixed.' },
    ]);
  });

  it('leaves plain prose as one paragraph per line', () => {
    expect(parseNarrative('第一句。\n第二句。')).toEqual([
      { kind: 'para', text: '第一句。' },
      { kind: 'para', text: '第二句。' },
    ]);
  });

  it('keeps the paragraphs before the first heading as the lead', () => {
    const { lead, rest } = splitLead(parseNarrative(REVIEW));
    expect(lead).toEqual([{ kind: 'para', text: '本周期共记录4笔交易，均已关联备忘。' }]);
    expect(rest[0]).toEqual({ kind: 'heading', text: '第一步：对抗性审查' });
  });
});

describe('NarrativeText', () => {
  it('shows the lead and folds a long analysis behind a toggle when the section has items', () => {
    render(<NarrativeText text={REVIEW} hasItems />);
    expect(screen.getByText('本周期共记录4笔交易，均已关联备忘。')).toBeInTheDocument();
    expect(screen.queryByTestId('narrative-rest')).toBeNull();
    const toggle = screen.getByTestId('narrative-toggle');
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByTestId('narrative-outline')).toHaveTextContent('第一步：对抗性审查 · 第二步：执行质量审查');
    fireEvent.click(toggle);
    expect(screen.getByTestId('narrative-rest')).toBeInTheDocument();
    expect(screen.getAllByTestId('narrative-heading')).toHaveLength(2);
    expect(screen.getByText('纪律优先').tagName).toBe('STRONG');
  });

  it('shows everything without a toggle when the section has no items', () => {
    render(<NarrativeText text={REVIEW} hasItems={false} />);
    expect(screen.getByTestId('narrative-rest')).toBeInTheDocument();
    expect(screen.queryByTestId('narrative-toggle')).toBeNull();
  });

  it('shows a short narrative in full', () => {
    render(<NarrativeText text={'概述。\n【要点】\n- 一条。'} hasItems />);
    expect(screen.getByTestId('narrative-rest')).toBeInTheDocument();
    expect(screen.queryByTestId('narrative-toggle')).toBeNull();
  });
});
