import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { getMemoDecisionCounts } from '../../src/services/api';
import type { MemoDecisionCounts } from '../../src/services/api/advisor';
import { linkStyle } from './DecisionsLogTable';

// Program RVW WS-6b: under each strategy memo, how many decisions were made under it, linking
// to the Decisions log filtered to that memo. Contract: docs/api-specs/advisor-strategy.md,
// GET /advisor/strategy/memo-decision-counts.

/** The per-memo counts, or null while loading or when they could not be loaded (unknown, not 0). */
export function useMemoDecisionCounts(): MemoDecisionCounts | null {
  const [counts, setCounts] = useState<MemoDecisionCounts | null>(null);
  useEffect(() => {
    let live = true;
    getMemoDecisionCounts()
      .then((c) => {
        if (live) setCounts(c);
      })
      .catch((e) => {
        // Deliberate (B60): null = unknown, so no count is shown; the memo itself is unaffected.
        console.error('Failed to load memo decision counts', e);
      });
    return () => {
      live = false;
    };
  }, []);
  return counts;
}

export function MemoDecisionCount({ memoId, counts }: { memoId: number; counts: MemoDecisionCounts | null }) {
  const { t } = useTranslation('aiAdvisor');
  if (counts == null) return null;
  const count = counts[String(memoId)] ?? 0;
  return (
    <div className="mt-1 text-xs" data-testid={`memo-decisions-${memoId}`}>
      {count > 0 ? (
        <Link
          to={`/advisor/decisions?memo_id=${memoId}`}
          onClick={(e) => e.stopPropagation()}
          style={{ ...linkStyle, fontSize: 11 }}
        >
          {t('strategyPage.memoDecisions', { count })}
        </Link>
      ) : (
        <span style={{ fontSize: 11, color: 'var(--color-fg-4)' }}>{t('strategyPage.memoDecisionsNone')}</span>
      )}
    </div>
  );
}
