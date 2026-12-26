/** Shared UI helpers for Strategy → Rules & Reminders modals and empty states. */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, Icon, Pill } from '../operations';

export const MORE_PANEL_STYLE: React.CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  gap: 12,
  padding: 12,
  borderRadius: 8,
  border: '1px solid var(--color-border-soft)',
  background: 'var(--color-bg)',
};

const TOGGLE_BTN_STYLE: React.CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 6,
  alignSelf: 'flex-start',
  background: 'none',
  border: 'none',
  padding: '4px 0',
  cursor: 'pointer',
  fontSize: 12,
  fontWeight: 600,
  color: 'var(--color-fg-2)',
};

export const MoreOptionsToggle: React.FC<{
  open: boolean;
  count: number;
  testId: string;
  onToggle: () => void;
}> = ({ open, count, testId, onToggle }) => {
  const { t } = useTranslation('aiAdvisor');
  return (
    <button
      type="button"
      data-testid={testId}
      aria-expanded={open}
      onClick={onToggle}
      style={TOGGLE_BTN_STYLE}
    >
      <Icon name={open ? 'expand_more' : 'chevron_right'} size={16} color="var(--color-fg-3)" />
      <span>{t('watchDesk.moreOptions')}</span>
      {!open && count > 0 && (
        <Pill tone="primary">{t('watchDesk.moreOptionsCount', { count })}</Pill>
      )}
    </button>
  );
};

export const WatchDeskEmptyState: React.FC<{
  testId: string;
  title: string;
  example: string;
  addLabel: string;
  onAdd: () => void;
}> = ({ testId, title, example, addLabel, onAdd }) => (
  <div
    data-testid={testId}
    style={{
      padding: '28px 20px',
      display: 'flex',
      flexDirection: 'column',
      alignItems: 'center',
      textAlign: 'center',
      gap: 8,
    }}
  >
    <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--color-fg-2)' }}>{title}</div>
    <div style={{ fontSize: 12, color: 'var(--color-fg-3)', maxWidth: 520, lineHeight: 1.5 }}>{example}</div>
    <div style={{ marginTop: 4 }}>
      <ActionBtn variant="primary" icon="add" onClick={onAdd}>{addLabel}</ActionBtn>
    </div>
  </div>
);
