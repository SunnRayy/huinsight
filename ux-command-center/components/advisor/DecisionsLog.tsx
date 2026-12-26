import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ActionBtn, Card, CardHeader, ChipBtn, IconBtn, Notice, Pill } from '../operations';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { MatchTransactionModal } from '../ai-advisor/MatchTransactionModal';
import { aiAdvisorVerify, getAdvisorDecisions } from '../../src/services/api';
import type { Decision, DecisionStatusFilter, DecisionSummary } from '../../src/services/api/advisor';
import { DecisionsLogTable, linkStyle } from './DecisionsLogTable';
import { formatHitRate } from './verdicts';

// Program RVW WS-3: the Decisions page's Log tab — what was done, why, and how it turned
// out (replaces the Decision Hub timeline and scorecard). Contract:
// docs/api-specs/advisor-decisions-reviews.md, GET /advisor/decisions.

export const PAGE_SIZE = 50;
const STATUSES: DecisionStatusFilter[] = ['all', 'awaiting', 'judged'];

interface LogData {
  summary: DecisionSummary;
  total: number;
  rows: Decision[];
}

function parseMemoId(raw: string | null): number | null {
  if (raw == null || raw === '') return null;
  const n = Number(raw);
  return Number.isInteger(n) ? n : null;
}

function SummaryLine({ summary }: { summary: DecisionSummary }) {
  const { t } = useTranslation('aiAdvisor');
  const hr = summary.hit_rate;
  return (
    <div
      data-testid="decisions-summary"
      style={{
        display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', gap: '4px 14px',
        padding: '10px 20px', fontSize: 12, color: 'var(--color-fg-2)',
        borderBottom: '1px solid var(--color-border-soft)',
      }}
    >
      <span>{t('decisionsLog.summary.count', { count: summary.decision_count })}</span>
      <span>
        {t('decisionsLog.summary.hitRate')}{' '}
        <strong style={{ fontFamily: 'var(--font-mono)', color: 'var(--color-fg-1)' }}>{formatHitRate(hr)}</strong>{' '}
        <span style={{ color: 'var(--color-fg-4)' }}>
          {hr.rate == null
            ? t('decisionsLog.summary.noRate')
            : t('decisionsLog.summary.hitRateCounts', { good: hr.good_calls, decisive: hr.decisive })}
          {' · '}
          {t('decisionsLog.summary.neutral', { count: hr.neutral })}
        </span>
      </span>
      <span>
        {t('decisionsLog.summary.awaiting', { count: summary.awaiting_verdict })}
        {summary.awaiting_verdict > 0 && (
          <>
            {', '}
            <Link to="/advisor/decisions?tab=awaiting-verdict" style={linkStyle}>
              {t('decisionsLog.summary.due', { count: summary.due_for_verdict })}
            </Link>
          </>
        )}
      </span>
    </div>
  );
}

export function DecisionsLog() {
  const { t } = useTranslation('aiAdvisor');
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const memoId = parseMemoId(params.get('memo_id'));
  const [status, setStatus] = useState<DecisionStatusFilter>('all');
  const [data, setData] = useState<LogData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [matchingDecision, setMatchingDecision] = useState<Decision | null>(null);
  // Only the newest request may write state (a filter change while a page is loading).
  const requestSeq = useRef(0);

  const loadFirstPage = useCallback(async () => {
    const seq = ++requestSeq.current;
    setLoading(true);
    setError(null);
    setMoreError(null);
    setExpandedId(null);
    try {
      const res = await getAdvisorDecisions({ status, memo_id: memoId, limit: PAGE_SIZE, offset: 0 });
      if (seq !== requestSeq.current) return;
      setData({ summary: res.summary, total: res.total, rows: res.decisions });
    } catch (e) {
      if (seq !== requestSeq.current) return;
      setData(null);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (seq === requestSeq.current) setLoading(false);
    }
  }, [status, memoId]);

  useEffect(() => {
    loadFirstPage();
  }, [loadFirstPage]);

  const loadMore = async () => {
    if (!data) return;
    const seq = requestSeq.current;
    setLoadingMore(true);
    setMoreError(null);
    try {
      const res = await getAdvisorDecisions({ status, memo_id: memoId, limit: PAGE_SIZE, offset: data.rows.length });
      if (seq !== requestSeq.current) return;
      setData({ summary: res.summary, total: res.total, rows: [...data.rows, ...res.decisions] });
    } catch (e) {
      if (seq !== requestSeq.current) return;
      setMoreError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoadingMore(false);
    }
  };

  const clearMemo = () => {
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      next.delete('memo_id');
      return next;
    }, { replace: true });
  };

  const handleSetCurrency = async (d: Decision, currency: string) => {
    setActionError(null);
    try {
      await aiAdvisorVerify.updateTradeCurrency(d.id, currency);
      await loadFirstPage();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    }
  };

  const memoTitle = memoId != null ? data?.rows.find((d) => d.why.memo?.id === memoId)?.why.memo?.title : undefined;
  const filtered = status !== 'all' || memoId != null;

  const filters = (
    <>
      {STATUSES.map((s) => (
        <React.Fragment key={s}>
          <ChipBtn primary={status === s} onClick={() => setStatus(s)}>
            {t(`decisionsLog.filter.${s}`)}
          </ChipBtn>
        </React.Fragment>
      ))}
      {memoId != null && (
        <span data-testid="memo-filter-chip" style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
          <Pill tone="primary">
            {memoTitle ? t('decisionsLog.memoChipTitle', { title: memoTitle }) : t('decisionsLog.memoChip', { id: memoId })}
          </Pill>
          <IconBtn icon="close" ariaLabel={t('decisionsLog.clearMemo')} onClick={clearMemo} />
        </span>
      )}
    </>
  );

  let body: React.ReactNode;
  if (loading) {
    body = (
      <div role="status" style={{ padding: '24px 20px', fontSize: 12, color: 'var(--color-fg-3)' }}>
        {t('decisionsLog.loading')}
      </div>
    );
  } else if (error) {
    body = (
      <div style={{ padding: 16 }}>
        <Notice
          tone="danger"
          detail={error}
          action={<ActionBtn icon="refresh" onClick={loadFirstPage}>{t('decisionsLog.retry')}</ActionBtn>}
        >
          {t('decisionsLog.errorTitle')}
        </Notice>
      </div>
    );
  } else if (data && data.summary.decision_count === 0) {
    body = (
      <div data-testid="decisions-empty" style={{ padding: '28px 20px', textAlign: 'center', fontSize: 12, color: 'var(--color-fg-3)' }}>
        <div style={{ fontWeight: 700, color: 'var(--color-fg-1)', marginBottom: 4 }}>{t('decisionsLog.emptyTitle')}</div>
        <p style={{ margin: '0 auto 10px', maxWidth: 520 }}>{t('decisionsLog.emptyBody')}</p>
        <Link to="/advisor/decisions?tab=record-trade" style={linkStyle}>{t('decisionsLog.emptyCta')}</Link>
      </div>
    );
  } else if (data) {
    body = (
      <>
        <SummaryLine summary={data.summary} />
        {data.rows.length === 0 ? (
          <div style={{ padding: '24px 20px', textAlign: 'center', fontSize: 12, color: 'var(--color-fg-4)' }}>
            {filtered ? t('decisionsLog.noMatch') : t('decisionsLog.emptyTitle')}
          </div>
        ) : (
          <DecisionsLogTable
            rows={data.rows}
            expandedId={expandedId}
            onToggle={(id) => setExpandedId((cur) => (cur === id ? null : id))}
            onMatch={(d) => setMatchingDecision(d)}
            onSetCurrency={handleSetCurrency}
          />
        )}
        <div style={{
          display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 8,
          padding: '10px 20px', borderTop: '1px solid var(--color-border-soft)',
        }}>
          <span style={{ fontSize: 11, fontFamily: 'var(--font-mono)', color: 'var(--color-fg-4)' }}>
            {t('decisionsLog.shown', { shown: data.rows.length, total: data.total })}
          </span>
          {data.rows.length < data.total && (
            <ActionBtn icon="expand_more" onClick={loadMore} disabled={loadingMore}>
              {loadingMore ? t('decisionsLog.loadingMore') : t('decisionsLog.loadMore')}
            </ActionBtn>
          )}
        </div>
        {moreError && (
          <div style={{ padding: '0 20px 12px' }}>
            <Notice tone="danger" detail={moreError}>{t('decisionsLog.loadMoreFailed')}</Notice>
          </div>
        )}
      </>
    );
  }

  return (
    <>
      <Card padding={0}>
        <CardHeader icon="history_edu" title={t('decisionsLog.title')} sub={t('decisionsLog.subtitle')} right={filters} />
        {actionError && (
          <div style={{ padding: '12px 20px 0' }}>
            <ActionErrorBanner message={actionError} onDismiss={() => setActionError(null)} testId="decisions-log-action-error" />
          </div>
        )}
        {body}
      </Card>
      {matchingDecision && (
        <MatchTransactionModal
          trade={{
            id: matchingDecision.id,
            asset_id: matchingDecision.asset_id,
            asset_name: matchingDecision.asset_name,
            log_date: matchingDecision.date,
            action: matchingDecision.action,
            amount: matchingDecision.amount,
            currency: matchingDecision.currency,
          }}
          onClose={() => setMatchingDecision(null)}
          onMatched={() => {
            setMatchingDecision(null);
            loadFirstPage();
          }}
          onJudgeWithoutMatch={() => {
            const tid = matchingDecision.id;
            setMatchingDecision(null);
            navigate(`/advisor/decisions?tab=awaiting-verdict&trade_id=${tid}`);
          }}
        />
      )}
    </>
  );
}
