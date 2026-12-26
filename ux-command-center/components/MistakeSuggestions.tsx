import React from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ActionBtn, Icon, Notice, Pill } from './operations';
import type { MistakeProposal } from '../src/services/api/types';
import { pct, shortDate } from './value-trap/reviewFilters';
import { sourceUrl } from './mistakeDrafts';

// Program RVW WS-6 / D7: the "Suggested" block above the mistakes log. Each line is a candidate
// derived read-only by GET /north-star/unforced-errors/proposals; Accept opens the prefilled form
// (nothing is saved until Save), Dismiss records that it should not be proposed again.
// The parent renders this only when there is at least one proposal.

interface MistakeSuggestionsProps {
  proposals: MistakeProposal[];
  minDropPp: number | null;
  /** A dismiss or restore is running: every action waits for it. */
  busy: boolean;
  error: string | null;
  onAccept: (p: MistakeProposal) => void;
  onDismiss: (p: MistakeProposal) => void;
}

const proposalKey = (p: MistakeProposal) => `${p.source_type}:${p.source_key}`;

/** What a suggestion says; also used for the dismissed ones. */
export function SuggestionLine({ proposal: p }: { proposal: MistakeProposal }) {
  const { t } = useTranslation('reports');
  const lr = p.loss_review;
  if (lr) {
    return (
      <>
        {t('unforcedErrors.suggested.lossReviewLine', {
          asset: lr.asset_name || lr.asset_id, date: shortDate(lr.ruled_at),
          then: pct(lr.return_at_ruling_pct), now: pct(lr.return_now_pct),
        })}
      </>
    );
  }
  return (
    <>
      {p.suggested_date && <span style={{ color: 'var(--color-fg-4)', marginRight: 6 }}>{shortDate(p.suggested_date)}</span>}
      {p.text}
    </>
  );
}

export function MistakeSuggestions({ proposals, minDropPp, busy, error, onAccept, onDismiss }: MistakeSuggestionsProps) {
  const { t } = useTranslation('reports');
  return (
    <div
      data-testid="mistake-suggestions"
      style={{
        display: 'flex', flexDirection: 'column', gap: 8, padding: 14, borderRadius: 10,
        border: '1px solid var(--color-border)', background: 'var(--fill-primary-soft)',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <Icon name="lightbulb" size={16} color="var(--color-primary)" />
        <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-fg-1)' }}>{t('unforcedErrors.suggested.title')}</span>
        <Pill tone="primary">{proposals.length}</Pill>
        <span style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>{t('unforcedErrors.suggested.subtitle')}</span>
      </div>
      {proposals.map((p) => {
        const key = proposalKey(p);
        return (
          <div
            key={key}
            data-testid={`mistake-suggestion-${key}`}
            style={{
              display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 8,
              padding: '8px 10px', borderRadius: 8, background: 'var(--color-card)', border: '1px solid var(--color-border-soft)',
            }}
          >
            <div style={{ minWidth: 0, flex: '1 1 260px', fontSize: 12, color: 'var(--color-fg-2)' }}>
              <div><SuggestionLine proposal={p} /></div>
              <div style={{ marginTop: 2, fontSize: 11, color: 'var(--color-fg-4)' }}>
                {p.loss_review
                  ? minDropPp != null && t('unforcedErrors.suggested.ruleHint', { pp: minDropPp })
                  : t('unforcedErrors.suggested.reviewHint')}{' '}
                <Link to={sourceUrl(p.source_type, p.source_id)} style={{ color: 'var(--color-primary)', fontWeight: 600, textDecoration: 'none' }}>
                  {t(`unforcedErrors.source.${p.source_type}`, { id: p.source_id })}
                </Link>
              </div>
            </div>
            <div style={{ display: 'flex', gap: 6 }}>
              <ActionBtn variant="primary" icon="add" onClick={() => onAccept(p)} disabled={busy}>
                {t('unforcedErrors.suggested.accept')}
              </ActionBtn>
              <ActionBtn icon="close" onClick={() => onDismiss(p)} disabled={busy}>
                {t('unforcedErrors.suggested.dismiss')}
              </ActionBtn>
            </div>
          </div>
        );
      })}
      {error && <Notice tone="danger">{error}</Notice>}
    </div>
  );
}
