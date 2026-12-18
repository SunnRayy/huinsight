import React from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { Icon, OpsTable, Pill } from '../operations';
import type { ColDef } from '../operations';
import type { Decision } from '../../src/services/api/advisor';
import { EMPTY_VALUE, formatPercent } from '../../src/utils/formatMoney';
import { useNativeMoney } from '../../src/utils/useMoney';
import { VerdictPill } from './verdicts';

// Program RVW WS-3: one row per decision — date · asset · action · amount · why · verdict ·
// what next. Clicking a row expands the full reason and the owner's verdict note in place.

export const linkStyle: React.CSSProperties = {
  color: 'var(--color-primary)', fontWeight: 600, textDecoration: 'none',
};

const mutedStyle: React.CSSProperties = { fontSize: 11, color: 'var(--color-fg-4)' };

const clampStyle: React.CSSProperties = {
  display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden',
};

/** Clicks on links inside a row must not toggle the row. */
const stop = (e: React.MouseEvent) => e.stopPropagation();

interface DecisionsLogTableProps {
  rows: Decision[];
  expandedId: number | null;
  onToggle: (id: number) => void;
}

export function DecisionsLogTable({ rows, expandedId, onToggle }: DecisionsLogTableProps) {
  const native = useNativeMoney();
  const { t } = useTranslation('aiAdvisor');

  const cols: ColDef<Decision>[] = [
    {
      label: t('decisionsLog.col.date'), mono: true, nowrap: true, width: 110,
      render: (d) => (
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
          <span aria-hidden="true" style={{ display: 'inline-flex', color: 'var(--color-fg-4)' }}>
            <Icon name={expandedId === d.id ? 'expand_less' : 'expand_more'} size={14} />
          </span>
          <button
            type="button"
            aria-expanded={expandedId === d.id}
            onClick={(e) => { e.stopPropagation(); onToggle(d.id); }}
            aria-label={t('decisionsLog.toggleRow', { date: d.date.slice(0, 10) })}
            style={{ background: 'none', border: 'none', padding: 0, font: 'inherit', color: 'inherit', cursor: 'pointer' }}
          >
            {d.date.slice(0, 10)}
          </button>
        </span>
      ),
    },
    {
      label: t('decisionsLog.col.asset'),
      render: (d) => (
        <div style={{ minWidth: 0 }}>
          <Link to={`/asset-case-file?asset_id=${encodeURIComponent(d.asset_id)}`} onClick={stop} style={linkStyle}>
            {d.asset_name || d.asset_id}
          </Link>
          {d.asset_name && <div style={{ ...mutedStyle, fontFamily: 'var(--font-mono)' }}>{d.asset_id}</div>}
        </div>
      ),
    },
    {
      // The stored action is 'Buy' / 'Sell'; show it in the page language (BACKLOG B28, zh).
      label: t('decisionsLog.col.action'), nowrap: true,
      render: (d) => t(`tradeRecorder.${String(d.action).toLowerCase()}`, { defaultValue: d.action }),
    },
    {
      label: t('decisionsLog.col.amount'), align: 'right', mono: true, nowrap: true,
      render: (d) => native(d.amount, d.currency),
    },
    {
      label: t('decisionsLog.col.why'), width: '34%',
      render: (d) => {
        const expanded = expandedId === d.id;
        return (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            {d.why.reason ? (
              <span style={expanded ? { whiteSpace: 'pre-wrap' } : clampStyle}>{d.why.reason}</span>
            ) : (
              <span style={mutedStyle}>{t('decisionsLog.noReason')}</span>
            )}
            {d.why.memo && (
              <Link to="/advisor/strategy" onClick={stop} style={{ ...linkStyle, fontSize: 11 }}>
                {t('decisionsLog.memoLink', { title: d.why.memo.title })}
              </Link>
            )}
            {expanded && (
              <div style={{ marginTop: 4, paddingTop: 6, borderTop: '1px solid var(--color-border-soft)' }}>
                <div className="uis-eyebrow" style={{ fontSize: 10 }}>{t('decisionsLog.narrativeLabel')}</div>
                {d.verdict.narrative ? (
                  <div style={{ whiteSpace: 'pre-wrap' }}>{d.verdict.narrative}</div>
                ) : (
                  <div style={mutedStyle}>
                    {d.verdict.by === 'auto' ? t('decisionsLog.noNarrativeAuto') : t('decisionsLog.noNarrative')}
                  </div>
                )}
                {d.why.source && (
                  <div style={{ ...mutedStyle, marginTop: 4 }}>{t('decisionsLog.source', { source: d.why.source })}</div>
                )}
              </div>
            )}
          </div>
        );
      },
    },
    {
      label: t('decisionsLog.col.verdict'),
      render: (d) => (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4, alignItems: 'flex-start' }}>
          {d.verdict.label ? (
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
              <VerdictPill label={d.verdict.label} />
              {d.verdict.by && <span style={mutedStyle}>{t(`decisionsLog.by.${d.verdict.by}`)}</span>}
            </span>
          ) : d.verdict.status === 'due' ? (
            <Pill tone="warning">{t('decisionsLog.status.due')}</Pill>
          ) : (
            <Pill tone="neutral">{t('decisionsLog.status.awaiting')}</Pill>
          )}
          {d.verdict.outcome_pct != null && (
            <span style={{ ...mutedStyle, fontFamily: 'var(--font-mono)' }}>
              {t('decisionsLog.outcome', { pct: formatPercent(d.verdict.outcome_pct) })}
            </span>
          )}
        </div>
      ),
    },
    {
      label: t('decisionsLog.col.next'), nowrap: true,
      render: (d) => {
        // links.verify is the server's answer to "will the verify form take this trade?".
        // An unjudged trade it refuses (no matched transaction yet) must not get a link
        // that leads to a list where the trade does not appear.
        const canVerify = d.links.verify;
        const blocked = d.verdict.status !== 'judged' && !d.links.verify;
        const hasReview = d.links.review_ids.length > 0;
        if (!canVerify && !blocked && !hasReview) return <span style={mutedStyle}>{EMPTY_VALUE}</span>;
        return (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            {blocked && (
              <span style={mutedStyle} title={t('decisionsLog.needsMatchTitle')}>
                {t('decisionsLog.needsMatch')}
              </span>
            )}
            {canVerify && (
              <Link to="/advisor/decisions?tab=awaiting-verdict" onClick={stop} style={linkStyle}>
                {t('decisionsLog.giveVerdict')}
              </Link>
            )}
            {hasReview && (
              <Link to={`/advisor/reviews?report_id=${d.links.review_ids[0]}`} onClick={stop} style={linkStyle}>
                {t('decisionsLog.reviewLink')}
              </Link>
            )}
          </div>
        );
      },
    },
  ];

  return (
    <div style={{ overflowX: 'auto' }}>
      <OpsTable<Decision>
        cols={cols}
        rows={rows}
        rowKey={(d) => d.id}
        selectedKey={expandedId}
        onRowClick={(d) => onToggle(d.id)}
        density="dense"
      />
    </div>
  );
}
