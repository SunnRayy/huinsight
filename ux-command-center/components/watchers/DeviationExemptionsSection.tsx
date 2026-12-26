import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, Card, CardHeader, IconBtn, Notice, OpsSelect, Pill } from '../operations';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { api } from '../../src/services/api';
import { useLanguage } from '../../src/context/useLanguage';
import { formatDate, formatNumber } from '../../src/utils/formatMoney';
import { localizedClassName } from '../../src/utils/localizedClassName';
import {
  DeviationExemptionModal, emptyExemptionForm, exemptionToForm, type ExemptionFormState,
} from './DeviationExemptionModal';
import { WatchDeskEmptyState } from './WatchDeskParts';
import type {
  DeviationExemptionItem, DeviationExemptionsResponse, DeviationExemptionWriteRequest,
  ExemptionEffectiveState,
} from './watcherTypes';

const STATE_TONE: Record<ExemptionEffectiveState, 'success' | 'danger' | 'warning' | 'neutral'> = {
  active: 'success',
  expired: 'danger',
  lapsed_earmark: 'warning',
  disabled: 'neutral',
};

const ROW_STYLE: React.CSSProperties = {
  padding: '14px 20px',
  borderBottom: '1px solid var(--color-border-soft)',
  display: 'flex',
  flexWrap: 'wrap',
  justifyContent: 'space-between',
  gap: 12,
  alignItems: 'flex-start',
};

interface Props {
  onChanged?: () => void;
}

export const DeviationExemptionsSection: React.FC<Props> = ({ onChanged }) => {
  const { t } = useTranslation('aiAdvisor');
  const { lang } = useLanguage();
  const [activeOnly, setActiveOnly] = useState(false);
  const [data, setData] = useState<DeviationExemptionsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<DeviationExemptionItem | null>(null);
  const [form, setForm] = useState<ExemptionFormState>(() => emptyExemptionForm());
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await api.getDeviationExemptions(activeOnly);
      setData(res);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [activeOnly]);

  useEffect(() => { load(); }, [load]);

  const openCreate = () => {
    setEditing(null);
    setForm(emptyExemptionForm(data?.candidate_classes[0]?.name ?? ''));
    setFormError(null);
    setModalOpen(true);
  };

  const openEdit = (item: DeviationExemptionItem) => {
    setEditing(item);
    setForm(exemptionToForm(item));
    setFormError(null);
    setModalOpen(true);
  };

  const handleSave = async () => {
    setSaving(true);
    setFormError(null);
    const payload: DeviationExemptionWriteRequest = {
      asset_class: form.asset_class,
      direction: form.direction,
      max_exempt_drift_pp: form.max_exempt_drift_pp === '' ? null : Number(form.max_exempt_drift_pp),
      reason_code: form.reason_code,
      reason_note: form.reason_note.trim(),
      expires_on: form.expires_on || null,
      earmark_id: form.earmark_id === '' ? null : Number(form.earmark_id),
      obligation_id: form.obligation_id === '' ? null : Number(form.obligation_id),
      is_active: form.is_active,
    };
    try {
      if (editing) await api.updateDeviationExemption(editing.id, payload);
      else await api.createDeviationExemption(payload);
      setModalOpen(false);
      await load();
      onChanged?.();
    } catch (e) {
      setFormError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (item: DeviationExemptionItem) => {
    setBusyId(item.id);
    setActionError(null);
    try {
      await api.deleteDeviationExemption(item.id);
      setConfirmDeleteId(null);
      await load();
      onChanged?.();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  const lapsedOrExpired = (data?.exemptions ?? []).filter(
    (e) => e.is_active && (e.effective_state === 'expired' || e.effective_state === 'lapsed_earmark'),
  );

  return (
    <div data-testid="watch-desk-exemptions" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <ActionErrorBanner message={actionError} onDismiss={() => setActionError(null)} />
      <Card padding={0}>
        <CardHeader
          icon="verified_user"
          title={t('watchDesk.exemptions.title')}
          sub={t('watchDesk.exemptions.subtitle')}
          right={
            <>
              <OpsSelect
                label={t('watchDesk.exemptions.filterScope')}
                value={activeOnly ? 'active' : 'all'}
                onChange={(v) => setActiveOnly(v === 'active')}
                options={[
                  { value: 'all', label: t('watchDesk.exemptions.scope.all') },
                  { value: 'active', label: t('watchDesk.exemptions.scope.activeOnly') },
                ]}
              />
              <ActionBtn variant="primary" icon="add" onClick={openCreate}>
                {t('watchDesk.exemptions.add')}
              </ActionBtn>
            </>
          }
        />

        {loading ? (
          <div role="status" style={{ padding: 20, fontSize: 12, color: 'var(--color-fg-3)' }}>
            {t('watchDesk.loading')}
          </div>
        ) : loadError ? (
          <div style={{ padding: 16 }}>
            <Notice tone="danger" detail={loadError} action={<ActionBtn icon="refresh" onClick={load}>{t('watchDesk.retry')}</ActionBtn>}>
              {t('watchDesk.exemptions.loadError')}
            </Notice>
          </div>
        ) : data ? (
          <>
            {lapsedOrExpired.length > 0 && (
              <div style={{ padding: '12px 20px', borderBottom: '1px solid var(--color-border-soft)' }}>
                <Notice tone="warning">
                  {t('watchDesk.exemptions.needsAttentionNotice', { count: lapsedOrExpired.length })}
                </Notice>
              </div>
            )}

            {data.exemptions.length === 0 ? (
              <WatchDeskEmptyState
                testId="exemptions-empty-state"
                title={t('watchDesk.exemptions.empty')}
                example={t('watchDesk.exemptions.emptyExample')}
                addLabel={t('watchDesk.exemptions.add')}
                onAdd={openCreate}
              />
            ) : (
              <div>
                {data.exemptions.map((item) => {
                  const busy = busyId === item.id;
                  return (
                    <div key={item.id} data-testid={`exemption-row-${item.id}`} style={ROW_STYLE}>
                      <div style={{ flex: '1 1 320px', minWidth: 0 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                          <Pill tone={STATE_TONE[item.effective_state]}>
                            {t(`watchDesk.exemptions.state.${item.effective_state}`)}
                          </Pill>
                          <Pill tone="primary">
                            {localizedClassName(item.asset_class, item.asset_class_cn, lang)}
                          </Pill>
                          <Pill tone="neutral">{t(`watchDesk.exemptions.direction.${item.direction}`)}</Pill>
                          <Pill tone="neutral">{t(`watchDesk.exemptions.reason.${item.reason_code}`)}</Pill>
                        </div>
                        <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-fg-1)', marginTop: 6 }}>
                          {item.reason_note}
                        </div>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 14px', fontSize: 11, color: 'var(--color-fg-3)', marginTop: 6, fontFamily: 'var(--font-mono)' }}>
                          <span>
                            {item.max_exempt_drift_pp != null
                              ? t('watchDesk.exemptions.capLabel', { pp: formatNumber(item.max_exempt_drift_pp, lang, { decimals: 1 }) })
                              : t('watchDesk.exemptions.noCap')}
                          </span>
                          <span>
                            {item.expires_on
                              ? t('watchDesk.exemptions.expiresLabel', { date: formatDate(item.expires_on, lang) })
                              : t('watchDesk.exemptions.noExpiry')}
                          </span>
                          {item.earmark_id != null && (
                            <span>{t('watchDesk.exemptions.linkedEarmark', { id: item.earmark_id })}</span>
                          )}
                          {item.obligation_id != null && (
                            <span>{t('watchDesk.exemptions.linkedObligation', { id: item.obligation_id })}</span>
                          )}
                        </div>
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                        <IconBtn icon="edit" title={t('watchDesk.edit')} disabled={busy} onClick={() => openEdit(item)} />
                        {confirmDeleteId === item.id ? (
                          <>
                            <ActionBtn danger disabled={busy} onClick={() => handleDelete(item)}>{t('watchDesk.confirmDelete')}</ActionBtn>
                            <ActionBtn disabled={busy} onClick={() => setConfirmDeleteId(null)}>{t('watchDesk.cancel')}</ActionBtn>
                          </>
                        ) : (
                          <IconBtn icon="delete" title={t('watchDesk.delete')} danger disabled={busy} onClick={() => setConfirmDeleteId(item.id)} />
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </>
        ) : null}
      </Card>

      {modalOpen && (
        <DeviationExemptionModal
          editing={editing}
          form={form}
          candidateClasses={data?.candidate_classes ?? []}
          saving={saving}
          error={formError}
          onChange={setForm}
          onDismissError={() => setFormError(null)}
          onClose={() => setModalOpen(false)}
          onSave={handleSave}
        />
      )}
    </div>
  );
};
