import React from 'react';
import { Icon } from './Icon';

interface ChecklistRowProps {
  done: boolean;
  title: React.ReactNode;
  /** One-line status under the title. */
  status?: React.ReactNode;
  /** Right-aligned actions (only shown while not done unless `actionsWhenDone`). */
  actions?: React.ReactNode;
  actionsWhenDone?: boolean;
  /** Expanded content under the row (how-to, tables, notices). */
  children?: React.ReactNode;
  testId?: string;
}

/** Icon, title, one-line status and right-aligned actions: the RowHeading pattern of the
 *  returns-inputs card, generalised for the Month-end data checklist (P10 C1). */
export function ChecklistRow({ done, title, status, actions, actionsWhenDone, children, testId }: ChecklistRowProps) {
  return (
    <li data-testid={testId} data-done={done ? 'true' : 'false'} style={{
      listStyle: 'none', padding: '12px 20px', borderTop: '1px solid var(--color-border-soft)',
      display: 'flex', flexDirection: 'column', gap: 8,
    }}>
      <div style={{ display: 'flex', alignItems: 'flex-start', gap: 10, flexWrap: 'wrap' }}>
        <span aria-hidden="true" style={{ display: 'inline-flex' }}>
          <Icon name={done ? 'check_circle' : 'radio_button_unchecked'} size={18}
            color={done ? 'var(--zone-green-fg)' : 'var(--color-fg-4)'} />
        </span>
        <div style={{ flex: '1 1 260px', minWidth: 0, display: 'flex', flexDirection: 'column', gap: 2 }}>
          <span className="uis-body" style={{ color: done ? 'var(--color-fg-3)' : 'var(--color-fg-1)' }}>{title}</span>
          {status && <span style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>{status}</span>}
        </div>
        {actions && (!done || actionsWhenDone) && (
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8, marginLeft: 'auto' }}>{actions}</div>
        )}
      </div>
      {children && <div style={{ paddingLeft: 28, display: 'flex', flexDirection: 'column', gap: 8 }}>{children}</div>}
    </li>
  );
}
