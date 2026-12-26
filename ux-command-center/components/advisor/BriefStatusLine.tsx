import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Notice } from '../operations';
import { api, getReviewsScoreboard } from '../../src/services/api';
import type { ScoreboardResponse } from '../../src/services/api/advisor';
import { linkStyle } from './DecisionsLogTable';

// Program RVW WS-7: one line at the top of the Brief — what is waiting on the owner, from
// data other pages already use (the Reviews scoreboard counts and the Dashboard alerts).
// Each part shows only when its number is above zero; when nothing is waiting the line is
// not rendered. A failed check is a part of its own: a missing line would read as "nothing waits" (B66).

type Waiting = Pick<ScoreboardResponse, 'awaiting_verdict' | 'due_for_verdict' | 'loss_reviews'>;

export function BriefStatusLine() {
  const { t } = useTranslation('aiAdvisor');
  const [waiting, setWaiting] = useState<Waiting | null>(null);
  const [alertCount, setAlertCount] = useState<number | null>(null);
  const [unchecked, setUnchecked] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const sb = await getReviewsScoreboard();
        if (!cancelled) setWaiting(sb);
      } catch (e) {
        console.warn('Brief status line: the reviews scoreboard could not be loaded', e);
        if (!cancelled) setUnchecked(true);
      }
    })();
    (async () => {
      try {
        const res = await api.getDecisionAlerts();
        if (cancelled) return;
        setAlertCount(Array.isArray(res?.alerts) ? res.alerts.length : null);
        if (res?.failed_checks?.length) setUnchecked(true);
      } catch (e) {
        console.warn('Brief status line: the alerts could not be loaded', e);
        if (!cancelled) setUnchecked(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const parts: React.ReactNode[] = [];
  if (waiting && waiting.awaiting_verdict > 0) {
    parts.push(
      <Link key="verdicts" to="/advisor/decisions?tab=awaiting-verdict" style={linkStyle}>
        {t('scoreboard.awaiting', { count: waiting.awaiting_verdict, due: waiting.due_for_verdict })}
      </Link>,
    );
  }
  if (waiting?.loss_reviews && waiting.loss_reviews.open > 0) {
    parts.push(
      <Link key="loss-reviews" to="/advisor/reviews?tab=loss-reviews" style={linkStyle}>
        {t('scoreboard.lossReviews', { count: waiting.loss_reviews.open, overdue: waiting.loss_reviews.overdue })}
      </Link>,
    );
  }
  if (alertCount != null && alertCount > 0) {
    parts.push(
      <Link key="alerts" to="/" style={linkStyle}>
        {t('briefStatus.alerts', { count: alertCount })}
      </Link>,
    );
  }
  if (unchecked) parts.push(<span key="unchecked" data-testid="brief-status-unchecked">{t('briefStatus.unchecked')}</span>);
  if (parts.length === 0) return null;

  return (
    <div className="mb-4" data-testid="brief-status-line">
      <Notice tone="info">
        <span style={{ display: 'inline-flex', flexWrap: 'wrap', gap: '4px 14px' }}>{parts}</span>
      </Notice>
    </div>
  );
}
