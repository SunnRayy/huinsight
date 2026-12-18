import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ActionBtn, Card, CardHeader, Notice, OpsTable } from '../operations';
import type { ColDef } from '../operations';
import { getReviewsScoreboard } from '../../src/services/api';
import { VERDICT_LABELS } from '../../src/services/api/advisor';
import type { ScoreboardMonth, ScoreboardResponse } from '../../src/services/api/advisor';
import { linkStyle } from './DecisionsLogTable';
import { VerdictPill, formatHitRate, useVerdictLabel } from './verdicts';

// Program RVW WS-4: the verdict scoreboard at the top of the Reviews page's Review tab
// (replaces the Review Center page). One hit rate (good calls over decisive verdicts) with
// neutral beside it. Contract: docs/api-specs/advisor-decisions-reviews.md,
// GET /advisor/reviews/scoreboard. A failure stays inside this card.

const statLabel: React.CSSProperties = { fontSize: 10 };
const statValue: React.CSSProperties = {
  fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: 18, color: 'var(--color-fg-1)',
};
const muted: React.CSSProperties = { fontSize: 11, color: 'var(--color-fg-4)' };

function ScoreboardBody({ data }: { data: ScoreboardResponse }) {
  const { t } = useTranslation('aiAdvisor');
  const verdictLabel = useVerdictLabel();
  const hr = data.hit_rate;
  const judged = data.by_who.owner + data.by_who.auto;

  const monthCols: ColDef<ScoreboardMonth>[] = [
    { label: t('scoreboard.col.month'), key: 'month', mono: true, nowrap: true },
    ...VERDICT_LABELS.map((v): ColDef<ScoreboardMonth> => ({
      label: verdictLabel(v), align: 'right', mono: true, render: (m) => m[v],
    })),
  ];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14, padding: '14px 20px 16px' }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '12px 28px', alignItems: 'flex-end' }}>
        <div data-testid="scoreboard-hit-rate">
          <div className="uis-eyebrow" style={statLabel}>{t('scoreboard.hitRate')}</div>
          <div style={statValue}>{formatHitRate(hr)}</div>
          <div style={muted}>
            {hr.rate == null
              ? t('scoreboard.noRate')
              : t('scoreboard.hitRateCounts', { good: hr.good_calls, decisive: hr.decisive })}
            {' · '}
            {t('scoreboard.neutral', { count: hr.neutral })}
          </div>
        </div>
        {VERDICT_LABELS.map((v) => (
          <div key={v} data-testid={`scoreboard-count-${v}`}>
            <VerdictPill label={v} />
            <div style={statValue}>{data.by_verdict[v]}</div>
          </div>
        ))}
      </div>

      <div style={{ fontSize: 12, color: 'var(--color-fg-2)' }}>
        {t('scoreboard.ownShare', { own: data.by_who.owner, total: judged })}
      </div>

      {data.months.length === 0 ? (
        <div style={muted}>{t('scoreboard.noMonths')}</div>
      ) : (
        <div style={{ overflowX: 'auto', border: '1px solid var(--color-border-soft)', borderRadius: 8 }}>
          <OpsTable<ScoreboardMonth> cols={monthCols} rows={data.months} rowKey={(m) => m.month} density="compact" />
        </div>
      )}

      <div style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12 }}>
        <Link to="/advisor/decisions?tab=awaiting-verdict" style={linkStyle}>
          {t('scoreboard.awaiting', { count: data.awaiting_verdict, due: data.due_for_verdict })}
        </Link>
        {data.loss_reviews && (
          <Link to="/advisor/reviews?tab=loss-reviews" style={linkStyle}>
            {t('scoreboard.lossReviews', { count: data.loss_reviews.open, overdue: data.loss_reviews.overdue })}
          </Link>
        )}
      </div>
    </div>
  );
}

export function ReviewsScoreboard() {
  const { t } = useTranslation('aiAdvisor');
  const [data, setData] = useState<ScoreboardResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await getReviewsScoreboard());
    } catch (e) {
      setData(null);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const sub = data
    ? t('scoreboard.window', { months: data.window.months, from: data.window.from, to: data.window.to })
    : undefined;

  return (
    <Card padding={0}>
      <CardHeader icon="scoreboard" title={t('scoreboard.title')} sub={sub} />
      {loading ? (
        <div role="status" style={{ padding: '18px 20px', fontSize: 12, color: 'var(--color-fg-3)' }}>
          {t('scoreboard.loading')}
        </div>
      ) : error ? (
        <div style={{ padding: 16 }}>
          <Notice
            tone="danger"
            detail={error}
            action={<ActionBtn icon="refresh" onClick={load}>{t('scoreboard.retry')}</ActionBtn>}
          >
            {t('scoreboard.errorTitle')}
          </Notice>
        </div>
      ) : data ? (
        <ScoreboardBody data={data} />
      ) : null}
    </Card>
  );
}
