/** Single-writer Cut-Over Manager modal for Gold_Excel & RSU_Excel (Phase 1D Part 2). */
import React, { useCallback, useEffect, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { lightLedgerApi } from '../../src/services/api/lightLedger';
import { ActionBtn, ChipBtn, FieldLabel, FormInput, ModalShell, Notice, Pill } from '../operations';
import type { AuthorityStatusResponse, LedgerSourceSystem, SourceAuthorityStatus } from './lightLedgerTypes';

interface Props {
  onClose: () => void;
  onChanged: () => void;
}

export const CutoverManagerModal: React.FC<Props> = ({ onClose, onChanged }) => {
  const { t } = useTranslation('operations');
  const [data, setData] = useState<AuthorityStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [dates, setDates] = useState<Record<string, string>>({});
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [ackMismatch, setAckMismatch] = useState<Record<string, boolean>>({});
  const [confirmDrop, setConfirmDrop] = useState<Record<string, boolean>>({});
  const [busySource, setBusySource] = useState<LedgerSourceSystem | null>(null);
  const [sourceError, setSourceError] = useState<Record<string, string | null>>({});

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await lightLedgerApi.getAuthority();
      setData(res);
      setDates((prev) => {
        const next = { ...prev };
        for (const s of res.sources) {
          if (!next[s.source_system]) {
            next[s.source_system] = s.latest_historical_tx_date || res.today;
          }
        }
        return next;
      });
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : t('lightLedger.cutover.loadError'));
    } finally {
      setLoading(false);
    }
  }, [t]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleCutover = async (src: SourceAuthorityStatus) => {
    const key = src.source_system;
    const cutoverDate = (dates[key] ?? '').trim();
    if (!cutoverDate) {
      setSourceError((p) => ({ ...p, [key]: t('lightLedger.cutover.errDateRequired') }));
      return;
    }
    setBusySource(key);
    setSourceError((p) => ({ ...p, [key]: null }));
    try {
      await lightLedgerApi.cutoverSource(key, {
        cutover_date: cutoverDate,
        note: notes[key]?.trim() || null,
        acknowledge_mismatch: src.qty_mismatch ? Boolean(ackMismatch[key]) : undefined,
      });
      setAckMismatch((p) => ({ ...p, [key]: false }));
      setNotes((p) => ({ ...p, [key]: '' }));
      await load();
      onChanged();
    } catch (err) {
      setSourceError((p) => ({
        ...p,
        [key]: err instanceof Error ? err.message : t('lightLedger.cutover.errCutoverFailed'),
      }));
    } finally {
      setBusySource(null);
    }
  };

  const handleRevert = async (src: SourceAuthorityStatus) => {
    const key = src.source_system;
    setBusySource(key);
    setSourceError((p) => ({ ...p, [key]: null }));
    try {
      await lightLedgerApi.revertSource(key, {
        confirm_drop_web_projection: src.web_entry_count > 0 ? Boolean(confirmDrop[key]) : undefined,
        note: notes[key]?.trim() || null,
      });
      setConfirmDrop((p) => ({ ...p, [key]: false }));
      setNotes((p) => ({ ...p, [key]: '' }));
      await load();
      onChanged();
    } catch (err) {
      setSourceError((p) => ({
        ...p,
        [key]: err instanceof Error ? err.message : t('lightLedger.cutover.errRevertFailed'),
      }));
    } finally {
      setBusySource(null);
    }
  };

  return (
    <ModalShell
      title={t('lightLedger.cutover.title')}
      subtitle={t('lightLedger.cutover.subtitle')}
      width={700}
      closeLabel={t('lightLedger.cutover.close')}
      onClose={() => { if (!busySource) onClose(); }}
      footer={<ChipBtn type="button" disabled={busySource !== null} onClick={onClose}>{t('lightLedger.cutover.close')}</ChipBtn>}
    >
      <div data-testid="cutover-manager-modal" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        {loading && !data && (
          <div style={{ fontSize: 12, color: 'var(--color-fg-4)' }}>{t('lightLedger.cutover.loading')}</div>
        )}
        {loadError && <Notice tone="danger">{loadError}</Notice>}

        {(data?.sources ?? []).map((src) => {
          const key = src.source_system;
          const isWeb = src.mode === 'web';
          const isBusy = busySource === key;
          const diff = Math.round((src.ledger_qty - src.current_holding_qty) * 1e6) / 1e6;
          const mismatchedAssets = src.assets.filter((a) => a.qty_mismatch);
          const cutoverBlocked = src.unsynced_upload_exists || (src.qty_mismatch && !ackMismatch[key]);
          const revertBlocked = src.web_entry_count > 0 && !confirmDrop[key];

          return (
            <div
              key={key}
              data-testid={`authority-card-${key}`}
              style={{
                padding: 14, borderRadius: 10, background: 'var(--color-bg)',
                border: '1px solid var(--color-border)', display: 'flex', flexDirection: 'column', gap: 10,
              }}
            >
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                  {key === 'Gold_Excel' ? t('lightLedger.cutover.goldTitle') : t('lightLedger.cutover.rsuTitle')}
                </div>
                <Pill tone={isWeb ? 'primary' : 'neutral'}>
                  {isWeb ? t('lightLedger.cutover.modeWeb') : t('lightLedger.cutover.modeExcel')}
                </Pill>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 8, fontSize: 11 }}>
                <div>
                  <div style={{ color: 'var(--color-fg-4)' }}>{t('lightLedger.cutover.historicalTx')}</div>
                  <div style={{ fontFamily: 'var(--font-mono)', fontWeight: 700 }}>{src.historical_tx_count}</div>
                </div>
                <div>
                  <div style={{ color: 'var(--color-fg-4)' }}>{t('lightLedger.cutover.webEntries')}</div>
                  <div style={{ fontFamily: 'var(--font-mono)', fontWeight: 700 }}>{src.web_entry_count}</div>
                </div>
                <div>
                  <div style={{ color: 'var(--color-fg-4)' }}>{t('lightLedger.cutover.ledgerQty')}</div>
                  <div className="money-value" style={{ fontFamily: 'var(--font-mono)', fontWeight: 700 }}>{src.ledger_qty}</div>
                </div>
                <div>
                  <div style={{ color: 'var(--color-fg-4)' }}>{t('lightLedger.cutover.holdingQty')}</div>
                  <div className="money-value" style={{ fontFamily: 'var(--font-mono)', fontWeight: 700 }}>{src.current_holding_qty}</div>
                </div>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', fontSize: 11 }}>
                <Pill tone={src.qty_mismatch ? 'warning' : 'success'}>
                  {src.qty_mismatch ? (
                    <Trans
                      t={t}
                      i18nKey="lightLedger.cutover.parityMismatch"
                      values={{ diff }}
                      components={{ money: <span className="money-value" data-testid={`parity-diff-${key}`} /> }}
                    />
                  ) : (
                    t('lightLedger.cutover.parityOk')
                  )}
                </Pill>
                {src.latest_historical_tx_date && (
                  <span style={{ color: 'var(--color-fg-4)', fontFamily: 'var(--font-mono)' }}>
                    {t('lightLedger.cutover.latestHistorical')}: {src.latest_historical_tx_date}
                  </span>
                )}
                {isWeb && src.cutover_date && (
                  <span style={{ color: 'var(--color-primary)', fontFamily: 'var(--font-mono)' }}>
                    {t('lightLedger.cutover.cutoverDateLabel')}: {src.cutover_date}
                  </span>
                )}
              </div>

              {mismatchedAssets.length > 0 && (
                <div
                  data-testid={`parity-asset-mismatches-${key}`}
                  style={{ display: 'flex', flexDirection: 'column', gap: 3, fontSize: 11, color: 'var(--zone-yellow-fg)' }}
                >
                  {mismatchedAssets.map((a) => (
                    <div key={a.asset_id} style={{ fontFamily: 'var(--font-mono)' }}>
                      <Trans
                        t={t}
                        i18nKey="lightLedger.cutover.parityAssetMismatch"
                        values={{
                          asset: a.asset_id,
                          ledger: a.ledger_qty,
                          holding: a.current_holding_qty,
                          diff: a.difference,
                        }}
                        components={{ money: <span className="money-value" /> }}
                      />
                    </div>
                  ))}
                </div>
              )}

              {!isWeb && src.unsynced_upload_exists && (
                <div data-testid={`unsynced-warning-${key}`}>
                  <Notice tone="danger">{t('lightLedger.cutover.unsyncedWarning')}</Notice>
                </div>
              )}

              <div style={{ display: 'grid', gridTemplateColumns: isWeb ? '1fr' : '180px 1fr', gap: 8 }}>
                {!isWeb && (
                  <div>
                    <FieldLabel htmlFor={`cutover-date-${key}`}>{t('lightLedger.cutover.cutoverDateLabel')}</FieldLabel>
                    <FormInput
                      id={`cutover-date-${key}`}
                      type="date"
                      value={dates[key] ?? ''}
                      onChange={(v) => { setDates((p) => ({ ...p, [key]: v })); setSourceError((p) => ({ ...p, [key]: null })); }}
                    />
                  </div>
                )}
                <div>
                  <FieldLabel htmlFor={`cutover-note-${key}`}>{t('lightLedger.cutover.noteLabel')}</FieldLabel>
                  <FormInput
                    id={`cutover-note-${key}`}
                    value={notes[key] ?? ''}
                    onChange={(v) => setNotes((p) => ({ ...p, [key]: v }))}
                    placeholder={t('lightLedger.cutover.notePlaceholder')}
                  />
                </div>
              </div>

              {!isWeb && src.qty_mismatch && (
                <label style={{ display: 'flex', alignItems: 'flex-start', gap: 8, fontSize: 12, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    data-testid={`cutover-ack-mismatch-${key}`}
                    checked={Boolean(ackMismatch[key])}
                    onChange={(e) => setAckMismatch((p) => ({ ...p, [key]: e.target.checked }))}
                  />
                  <span>{t('lightLedger.cutover.ackMismatchLabel')}</span>
                </label>
              )}

              {isWeb && src.web_entry_count > 0 && (
                <label style={{ display: 'flex', alignItems: 'flex-start', gap: 8, fontSize: 12, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    data-testid={`revert-confirm-drop-${key}`}
                    checked={Boolean(confirmDrop[key])}
                    onChange={(e) => setConfirmDrop((p) => ({ ...p, [key]: e.target.checked }))}
                  />
                  <span>{t('lightLedger.cutover.confirmDropLabel', { count: src.web_entry_count })}</span>
                </label>
              )}

              {sourceError[key] && (
                <div data-testid={`cutover-inline-error-${key}`}>
                  <Notice tone="danger">{sourceError[key]}</Notice>
                </div>
              )}

              <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                {!isWeb ? (
                  <ActionBtn
                    variant="primary"
                    icon={isBusy ? 'progress_activity' : 'swap_horiz'}
                    disabled={busySource !== null || cutoverBlocked}
                    onClick={() => void handleCutover(src)}
                  >
                    {isBusy ? t('lightLedger.cutover.switching') : t('lightLedger.cutover.switchToWeb')}
                  </ActionBtn>
                ) : (
                  <ActionBtn
                    danger
                    icon={isBusy ? 'progress_activity' : 'undo'}
                    disabled={busySource !== null || revertBlocked}
                    onClick={() => void handleRevert(src)}
                  >
                    {isBusy ? t('lightLedger.cutover.reverting') : t('lightLedger.cutover.revertToExcel')}
                  </ActionBtn>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </ModalShell>
  );
};
