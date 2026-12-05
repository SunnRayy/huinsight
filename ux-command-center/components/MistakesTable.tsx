import React from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import type { UnforcedError } from '../src/services/api/types';
import { EMPTY_VALUE } from '../src/utils/formatMoney';
import { useMoney, useStoredCnyMoney } from '../src/utils/useMoney';
import { CNY_UNKNOWN, type Served } from '../src/services/servedCurrency';
import { Icon, IconBtn, OpsTable } from './operations';
import type { ColDef } from './operations';
import { sourceUrl } from './mistakeDrafts';

// Program RVW WS-6: the mistakes log table (docs/api-specs/mistakes-log.md Section C) —
// date · what happened · est. cost ("—" when unknown) · linked rule · from · actions. Clicking a
// row expands the full text, the root cause and the linked rule in place.

const linkStyle: React.CSSProperties = { color: 'var(--color-primary)', fontWeight: 600, textDecoration: 'none' };
const mutedStyle: React.CSSProperties = { fontSize: 11, color: 'var(--color-fg-4)' };
const clampStyle: React.CSSProperties = {
  display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden',
};
/** Clicks on links and buttons inside a row must not toggle the row. */
const stop = (e: React.MouseEvent) => e.stopPropagation();

interface MistakesTableProps {
  entries: UnforcedError[];
  expandedId: number | null;
  selectedId: number | null;
  onToggle: (id: number) => void;
  onEdit: (e: UnforcedError) => void;
  onDelete: (e: UnforcedError) => void;
  /** Served currency of the list response (`servedOf(list)`); an untagged list reads as CNY. */
  served?: Served;
}

export function MistakesTable({ entries, expandedId, selectedId, onToggle, onEdit, onDelete, served = CNY_UNKNOWN }: MistakesTableProps) {
  const { t } = useTranslation(['reports', 'common']);
  const view = useMoney(served);
  const typed = useStoredCnyMoney();

  const costCell = (e: UnforcedError) => {
    const history = e.cost_edit_history ?? [];
    const money = (v: number | null) => typed.str(v);
    // Today's CNY view prints the cost as typed. In the USD view the cell is the served `est_cost_in_view`
    // and the tooltip says what was typed (use-money.md U6.4); an unknown conversion keeps its reason.
    const inView = view.currency !== 'CNY' && e.est_cost_cny != null;
    return (
      <span>
        {inView
          ? (
            <span title={t('common:money.costAsTyped', { amount: money(e.est_cost_cny), date: e.error_date ?? EMPTY_VALUE })}>
              {view.node(e.est_cost_in_view, e.est_cost_in_view_reason)}
            </span>
          )
          : money(e.est_cost_cny)}
        {history.length > 0 && (
          <span
            style={{ ...mutedStyle, marginLeft: 4, cursor: 'help' }}
            title={t('unforcedErrors.editHistory', {
              entries: history.map((h) => `${h.ts.slice(0, 10)}: ${money(h.old)} → ${money(h.new)}`).join('\n'),
            })}
          >
            {t('unforcedErrors.editedTag')}
          </span>
        )}
      </span>
    );
  };

  const cols: ColDef<UnforcedError>[] = [
    {
      label: t('unforcedErrors.columns.date'), mono: true, nowrap: true, width: 120,
      render: (e) => (
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
          <span aria-hidden="true" style={{ display: 'inline-flex', color: 'var(--color-fg-4)' }}>
            <Icon name={expandedId === e.id ? 'expand_less' : 'expand_more'} size={14} />
          </span>
          <button
            type="button"
            aria-expanded={expandedId === e.id}
            aria-label={t('unforcedErrors.toggleRow', { date: e.error_date ?? EMPTY_VALUE })}
            onClick={(ev) => { ev.stopPropagation(); onToggle(e.id); }}
            style={{ background: 'none', border: 'none', padding: 0, font: 'inherit', color: 'inherit', cursor: 'pointer' }}
          >
            {e.error_date ?? EMPTY_VALUE}
          </button>
        </span>
      ),
    },
    {
      label: t('unforcedErrors.columns.description'), width: '38%',
      render: (e) => {
        const expanded = expandedId === e.id;
        return (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <span style={expanded ? { whiteSpace: 'pre-wrap' } : clampStyle}>{e.description}</span>
            {expanded && (
              <div data-testid={`mistake-details-${e.id}`} style={{ marginTop: 4, paddingTop: 6, borderTop: '1px solid var(--color-border-soft)', display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div>
                  <div className="uis-eyebrow" style={{ fontSize: 10 }}>{t('unforcedErrors.rootCause')}</div>
                  {e.root_cause
                    ? <div style={{ whiteSpace: 'pre-wrap' }}>{e.root_cause}</div>
                    : <div style={mutedStyle}>{t('unforcedErrors.noRootCause')}</div>}
                </div>
                <div>
                  <div className="uis-eyebrow" style={{ fontSize: 10 }}>{t('unforcedErrors.linkedRule')}</div>
                  {e.linked_rule
                    ? <div style={{ whiteSpace: 'pre-wrap' }}>{e.linked_rule}</div>
                    : <div style={mutedStyle}>{t('unforcedErrors.noLinkedRule')}</div>}
                </div>
              </div>
            )}
          </div>
        );
      },
    },
    {
      label: t('unforcedErrors.columns.estCost'), align: 'right', mono: true, nowrap: true,
      render: costCell,
    },
    {
      label: t('unforcedErrors.columns.rule'),
      render: (e) => (e.linked_rule
        ? <span style={clampStyle}>{e.linked_rule}</span>
        : <span style={mutedStyle}>{EMPTY_VALUE}</span>),
    },
    {
      label: t('unforcedErrors.columns.from'), nowrap: true,
      render: (e) => (e.source_type && e.source_id != null
        ? (
          <Link to={sourceUrl(e.source_type, e.source_id)} onClick={stop} style={linkStyle}>
            {t(`unforcedErrors.source.${e.source_type}`, { id: e.source_id })}
          </Link>
        )
        : <span style={mutedStyle}>{EMPTY_VALUE}</span>),
    },
    {
      label: t('unforcedErrors.columns.actions'), nowrap: true, align: 'right',
      render: (e) => {
        const date = e.error_date ?? EMPTY_VALUE;
        return (
          <span onClick={stop} style={{ display: 'inline-flex', gap: 6 }}>
            <IconBtn
              icon="edit"
              title={t('unforcedErrors.editEntry', { date })}
              onClick={() => onEdit(e)}
            />
            <IconBtn
              icon="delete"
              danger
              title={t('unforcedErrors.deleteEntry', { date })}
              onClick={() => onDelete(e)}
            />
          </span>
        );
      },
    },
  ];

  return (
    <div data-testid="mistakes-table" style={{ overflowX: 'auto' }}>
      <OpsTable<UnforcedError>
        cols={cols}
        rows={entries}
        rowKey={(e) => e.id}
        selectedKey={selectedId}
        onRowClick={(e) => onToggle(e.id)}
        density="dense"
      />
    </div>
  );
}
