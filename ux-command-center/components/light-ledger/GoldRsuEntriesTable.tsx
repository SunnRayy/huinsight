/** Active web ledger entries table for Paper Gold and RSU (Phase 1D Part 2). */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { useNativeMoney } from '../../src/utils/useMoney';
import { ChipBtn, Notice, Pill } from '../operations';
import type { WebLedgerEntry, WebLedgerTxType } from './lightLedgerTypes';

interface Props {
  entries: WebLedgerEntry[];
  loading: boolean;
  disabled: boolean;
  deletingId: number | null;
  deleteError: string | null;
  onEdit: (entry: WebLedgerEntry) => void;
  onDelete: (entryId: number) => void;
}

export const GoldRsuEntriesTable: React.FC<Props> = ({
  entries, loading, disabled, deletingId, deleteError, onEdit, onDelete,
}) => {
  const { t } = useTranslation('operations');
  const native = useNativeMoney();

  const typeLabel = (tp: WebLedgerTxType) =>
    tp === 'buy' ? t('lightLedger.entries.typeBuy')
      : tp === 'sell' ? t('lightLedger.entries.typeSell')
        : tp === 'interest' ? t('lightLedger.entries.typeInterest')
          : t('lightLedger.entries.typeVest');

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      {deleteError && (
        <div data-testid="web-ledger-delete-error">
          <Notice tone="danger">{deleteError}</Notice>
        </div>
      )}
      <div style={{ border: '1px solid var(--color-border-soft)', borderRadius: 8, overflowX: 'auto' }}>
      {loading && entries.length === 0 ? (
        <div style={{ padding: 14, fontSize: 12, color: 'var(--color-fg-4)' }}>{t('lightLedger.entries.loading')}</div>
      ) : entries.length === 0 ? (
        <div style={{ padding: 14, fontSize: 12, color: 'var(--color-fg-4)' }}>{t('lightLedger.entries.empty')}</div>
      ) : (
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
          <thead>
            <tr style={{ borderBottom: '1px solid var(--color-border-soft)', textAlign: 'left', color: 'var(--color-fg-4)', fontSize: 10, textTransform: 'uppercase' }}>
              <th style={{ padding: '7px 10px' }}>{t('lightLedger.entries.colDate')}</th>
              <th style={{ padding: '7px 10px' }}>{t('lightLedger.entries.colAsset')}</th>
              <th style={{ padding: '7px 10px' }}>{t('lightLedger.entries.colType')}</th>
              <th style={{ padding: '7px 10px', textAlign: 'right' }}>{t('lightLedger.entries.colQty')}</th>
              <th style={{ padding: '7px 10px', textAlign: 'right' }}>{t('lightLedger.entries.colPrice')}</th>
              <th style={{ padding: '7px 10px', textAlign: 'right' }}>{t('lightLedger.entries.colGross')}</th>
              <th style={{ padding: '7px 10px', textAlign: 'right' }}>{t('lightLedger.entries.colActions')}</th>
            </tr>
          </thead>
          <tbody>
            {entries.map((entry) => (
              <tr key={entry.id} style={{ borderTop: '1px solid var(--color-border-soft)' }}>
                <td style={{ padding: '7px 10px', fontFamily: 'var(--font-mono)' }}>{entry.transaction_date}</td>
                <td style={{ padding: '7px 10px', fontFamily: 'var(--font-mono)' }}>{entry.asset_id}</td>
                <td style={{ padding: '7px 10px' }}>
                  <Pill tone={entry.transaction_type === 'sell' ? 'warning' : 'success'}>{typeLabel(entry.transaction_type)}</Pill>
                </td>
                <td style={{ padding: '7px 10px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                  <span className="money-value">{entry.quantity}</span>
                </td>
                <td style={{ padding: '7px 10px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                  <span className="money-value">{native(entry.unit_price, entry.currency, { decimals: 2 })}</span>
                </td>
                <td style={{ padding: '7px 10px', textAlign: 'right', fontFamily: 'var(--font-mono)' }}>
                  <span className="money-value">{native(entry.gross_amount, entry.currency, { decimals: 2 })}</span>
                </td>
                <td style={{ padding: '7px 10px', textAlign: 'right', whiteSpace: 'nowrap' }}>
                  <div style={{ display: 'inline-flex', gap: 6 }}>
                    <ChipBtn type="button" onClick={() => onEdit(entry)} disabled={disabled}>
                      {t('lightLedger.entries.edit')}
                    </ChipBtn>
                    <ChipBtn type="button" onClick={() => onDelete(entry.id)} disabled={disabled}>
                      {deletingId === entry.id ? t('lightLedger.entries.deleting') : t('lightLedger.entries.delete')}
                    </ChipBtn>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      </div>
    </div>
  );
};
