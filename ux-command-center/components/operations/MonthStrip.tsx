import React from 'react';
import { Icon } from './Icon';

export type MonthCellTone = 'neutral' | 'success' | 'warning' | 'muted';

export interface MonthCell {
  key: string;
  /** Short month label, e.g. "Nov 2026". */
  label: string;
  /** State word under the label, e.g. "Included". */
  caption: string;
  icon: string;
  tone: MonthCellTone;
  /** Accessible / hover description of the month (its inputs). */
  title?: string;
  current?: boolean;
}

const TONE: Record<MonthCellTone, { fg: string; icon: string; border: string; bg: string }> = {
  neutral: { fg: 'var(--color-fg-2)', icon: 'var(--color-fg-3)', border: 'var(--color-border)', bg: 'var(--color-card)' },
  success: { fg: 'var(--color-fg-2)', icon: 'var(--zone-green-fg)', border: 'var(--color-border)', bg: 'var(--color-card)' },
  warning: { fg: 'var(--zone-yellow-fg)', icon: 'var(--zone-yellow-fg)', border: 'var(--zone-yellow-fg)', bg: 'var(--fill-warning-soft)' },
  muted: { fg: 'var(--color-fg-4)', icon: 'var(--color-fg-4)', border: 'var(--color-border-soft)', bg: 'transparent' },
};

/** A row of month cells, oldest first: one state per month (P10 C1, plan §5). */
export function MonthStrip({ cells, label, testId }: { cells: MonthCell[]; label: string; testId?: string }) {
  return (
    <ol aria-label={label} data-testid={testId} style={{
      listStyle: 'none', margin: 0, padding: 0, display: 'grid', gap: 6,
      gridTemplateColumns: `repeat(${Math.max(cells.length, 1)}, minmax(72px, 1fr))`, overflowX: 'auto',
    }}>
      {cells.map(cell => {
        const tone = TONE[cell.tone];
        return (
          <li key={cell.key} title={cell.title} aria-current={cell.current ? 'step' : undefined}
            data-state={cell.tone}
            style={{
              border: `1px solid ${tone.border}`, background: tone.bg, borderRadius: 8, padding: '8px 10px',
              display: 'flex', flexDirection: 'column', gap: 4, minWidth: 0,
            }}>
            <span className="uis-mono" style={{ fontSize: 11, color: tone.fg, whiteSpace: 'nowrap' }}>{cell.label}</span>
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 11, color: tone.fg }}>
              <span aria-hidden="true" style={{ display: 'inline-flex' }}><Icon name={cell.icon} size={14} color={tone.icon} /></span>
              <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{cell.caption}</span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}
