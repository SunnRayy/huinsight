import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ActionBtn, Disclosure } from './operations';
import type { DismissedMistakeProposal } from '../src/services/api/types';
import { SuggestionLine } from './MistakeSuggestions';
import { shortDate } from './value-trap/reviewFilters';
import { sourceUrl } from './mistakeDrafts';

// The dismissed suggestions of the mistakes log (docs/api-specs/mistakes-log.md Section C):
// collapsed by default, each with Restore. The parent renders this only when there is at least one.

interface DismissedSuggestionsProps {
  dismissed: DismissedMistakeProposal[];
  busy: boolean;
  onRestore: (d: DismissedMistakeProposal) => void;
}

const linkStyle: React.CSSProperties = { color: 'var(--color-primary)', fontWeight: 600, textDecoration: 'none' };

export function DismissedSuggestions({ dismissed, busy, onRestore }: DismissedSuggestionsProps) {
  const { t } = useTranslation('reports');
  const [open, setOpen] = useState(false);
  return (
    <div data-testid="dismissed-suggestions">
      <Disclosure
        open={open}
        onToggle={() => setOpen((v) => !v)}
        label={t('unforcedErrors.suggested.dismissedToggle', { total: dismissed.length })}
        testId="dismissed-suggestions-toggle"
        style={{ padding: 0 }}
      />
      {open && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 8 }}>
          {dismissed.map((d) => {
            const key = `${d.source_type}:${d.source_key}`;
            const source = (
              <Link to={sourceUrl(d.source_type, d.source_id)} style={linkStyle}>
                {t(`unforcedErrors.source.${d.source_type}`, { id: d.source_id ?? d.source_key })}
              </Link>
            );
            return (
              <div
                key={key}
                data-testid={`dismissed-suggestion-${key}`}
                style={{
                  display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 8,
                  padding: '8px 10px', borderRadius: 8, background: 'var(--color-card)', border: '1px solid var(--color-border-soft)',
                }}
              >
                <div style={{ minWidth: 0, flex: '1 1 260px', fontSize: 12, color: 'var(--color-fg-3)' }}>
                  <div>{d.proposal ? <SuggestionLine proposal={d.proposal} /> : source}</div>
                  <div style={{ marginTop: 2, fontSize: 11, color: 'var(--color-fg-4)' }}>
                    {t('unforcedErrors.suggested.dismissedOn', { date: shortDate(d.dismissed_at) })}{' '}
                    {!d.still_eligible && t('unforcedErrors.suggested.notEligible')}{' '}
                    {d.proposal && source}
                  </div>
                </div>
                <ActionBtn icon="undo" onClick={() => onRestore(d)} disabled={busy}>
                  {t('unforcedErrors.suggested.restore')}
                </ActionBtn>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
