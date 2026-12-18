import React from 'react';
import { Icon } from './Icon';

interface DisclosureProps {
  open: boolean;
  onToggle: () => void;
  label: string;
  testId?: string;
  /** Shown beside the label (e.g. an InfoTip). */
  extra?: React.ReactNode;
  /** Defaults to the CardHeader inset (16px 20px 4px). */
  style?: React.CSSProperties;
}

/** Eyebrow row that opens and closes a block, collapsed by default (the owner 2026-11-20).
 *  Promoted from Performance → Currency for "How this is measured" and similar (P10 C1). */
export function Disclosure({ open, onToggle, label, testId, extra, style }: DisclosureProps) {
  return (
    <div style={{ padding: '16px 20px 4px', display: 'flex', alignItems: 'center', gap: 6, ...style }}>
      <button
        type="button" onClick={onToggle} aria-expanded={open} data-testid={testId}
        style={{ display: 'inline-flex', alignItems: 'center', gap: 4, background: 'none', border: 0, padding: 0, cursor: 'pointer', color: 'var(--color-fg-3)' }}
      >
        <span aria-hidden="true" style={{ display: 'inline-flex' }}><Icon name={open ? 'expand_more' : 'chevron_right'} size={16} color="var(--color-fg-3)" /></span>
        <span className="uis-eyebrow">{label}</span>
      </button>
      {extra}
    </div>
  );
}
