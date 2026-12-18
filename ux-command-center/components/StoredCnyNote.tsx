import React from 'react';
import { useTranslation } from 'react-i18next';

interface StoredCnyNoteProps {
  /** The currency the surrounding page is shown in (a response's served currency, or the view's); the note only appears when it is not CNY. */
  currency: 'CNY' | 'USD';
  /** `block`: "Stored at sync, in CNY" (a stored figure inside a converted page); `page`: the audit page note. */
  kind?: 'block' | 'page';
  /** A span for use inside a line of text (a stats bar) instead of a paragraph. */
  inline?: boolean;
  style?: React.CSSProperties;
}

/** "CNY by design" label for stored records (use-money.md U6.2). Once per block, never per cell; CNY view shows nothing. */
export const StoredCnyNote: React.FC<StoredCnyNoteProps> = ({ currency, kind = 'block', inline = false, style }) => {
  const { t } = useTranslation('common');
  if (currency === 'CNY') return null;
  const text = t(kind === 'page' ? 'money.auditStoredCny' : 'money.storedAtSync');
  if (inline) {
    return <span data-testid="stored-cny-note" style={{ marginLeft: 6, fontSize: 10, fontWeight: 400, textTransform: 'none', color: 'var(--color-fg-4)', ...style }}>({text})</span>;
  }
  return (
    <p data-testid="stored-cny-note" style={{ margin: '0 0 8px', fontSize: 11, color: 'var(--color-fg-4)', ...style }}>
      {text}
    </p>
  );
};
