import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, Card, CardHeader, ChipBtn, IconBtn, Notice, OpsSelect, Pill } from '../operations';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { api } from '../../src/services/api';
import { useLanguage } from '../../src/context/useLanguage';
import { formatDate } from '../../src/utils/formatMoney';
import {
  addDaysIso, emptyObligationForm, ObligationCompleteModal, ObligationFormModal,
  ObligationSnoozeModal, obligationToForm, type ObligationFormState,
} from './ObligationModals';
import { WatchDeskEmptyState } from './WatchDeskParts';
import type {
  ObligationCategory, ObligationItem, ObligationsListResponse,
  ObligationUrgency, ObligationWriteRequest, RuleBucket,
} from './watcherTypes';

const CATEGORIES: ObligationCategory[] = [
  'hard_deadline', 'review_calendar', 'standing_order', 'compliance_window', 'system_task',
];

const URGENCY_TONE: Record<ObligationUrgency, 'danger' | 'warning' | 'primary' | 'neutral'> = {
  overdue: 'danger',
  due_soon: 'warning',
  upcoming: 'primary',
  snoozed: 'neutral',
  closed: 'neutral',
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
const META_STYLE: React.CSSProperties = {
  display: 'flex', flexWrap: 'wrap', gap: '6px 12px', fontSize: 11, color: 'var(--color-fg-3)', marginTop: 6,
};

interface Props {
  onChanged?: () => void;
}

export const ObligationsSection: React.FC<Props> = ({ onChanged }) => {
  const { t } = useTranslation('aiAdvisor');
  const { lang } = useLanguage();
  const [statusFilter, setStatusFilter] = useState<'active' | 'closed' | 'all'>('active');
  const [categoryFilter, setCategoryFilter] = useState<string>('');
  const [data, setData] = useState<ObligationsListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ObligationItem | null>(null);
  const [form, setForm] = useState<ObligationFormState>(() => emptyObligationForm(new Date().toISOString().slice(0, 10)));
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const [snoozeTarget, setSnoozeTarget] = useState<ObligationItem | null>(null);
  const [snoozeDate, setSnoozeDate] = useState('');
  const [snoozeError, setSnoozeError] = useState<string | null>(null);
  const [completeTarget, setCompleteTarget] = useState<ObligationItem | null>(null);
  const [advanceNext, setAdvanceNext] = useState(true);
  const [completeError, setCompleteError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await api.getObligations(statusFilter, categoryFilter || undefined);
      setData(res);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [statusFilter, categoryFilter]);

  useEffect(() => { load(); }, [load]);

  const openCreate = () => {
    setEditing(null);
    setForm(emptyObligationForm(data?.as_of ?? new Date().toISOString().slice(0, 10)));
    setFormError(null);
    setModalOpen(true);
  };

  const openEdit = (item: ObligationItem) => {
    setEditing(item);
    setForm(obligationToForm(item));
    setFormError(null);
    setModalOpen(true);
  };

  const handleSave = async () => {
    setSaving(true);
    setFormError(null);
    const payload: ObligationWriteRequest = {
      title: form.title.trim(),
      category: form.category,
      due_date: form.due_date,
      remind_days_before: form.remind_days_before === '' ? 14 : Number(form.remind_days_before),
      recurrence_months: form.recurrence_months === '' ? null : Number(form.recurrence_months),
      asset_id: form.asset_id.trim() || null,
      group_key: form.group_key.trim() || null,
      rule_bucket: (form.rule_bucket as RuleBucket) || null,
      target_quantity: form.target_quantity === '' ? null : Number(form.target_quantity),
      notes: form.notes.trim() || null,
    };
    try {
      if (editing) await api.updateObligation(editing.id, payload);
      else await api.createObligation(payload);
      setModalOpen(false);
      await load();
      onChanged?.();
    } catch (e) {
      setFormError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const handleCompleteClick = (item: ObligationItem) => {
    setCompleteTarget(item);
    setAdvanceNext(item.recurrence_months != null);
    setCompleteError(null);
  };

  const confirmComplete = async () => {
    if (!completeTarget) return;
    setBusyId(completeTarget.id);
    setCompleteError(null);
    try {
      await api.transitionObligation(completeTarget.id, {
        action: 'complete',
        advance_next: completeTarget.recurrence_months != null ? advanceNext : false,
      });
      setCompleteTarget(null);
      await load();
      onChanged?.();
    } catch (e) {
      setCompleteError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  const openSnooze = (item: ObligationItem) => {
    const today = data?.as_of ?? new Date().toISOString().slice(0, 10);
    const defaultDate =
      item.snoozed_until && item.snoozed_until > today
        ? item.snoozed_until
        : item.due_date > today
          ? item.due_date
          : addDaysIso(today, 7);
    setSnoozeTarget(item);
    setSnoozeDate(defaultDate);
    setSnoozeError(null);
  };

  const confirmSnooze = async () => {
    if (!snoozeTarget) return;
    setBusyId(snoozeTarget.id);
    setSnoozeError(null);
    try {
      await api.transitionObligation(snoozeTarget.id, { action: 'snooze', snoozed_until: snoozeDate });
      setSnoozeTarget(null);
      await load();
      onChanged?.();
    } catch (e) {
      setSnoozeError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  const handleSimpleTransition = async (item: ObligationItem, action: 'cancel' | 'reopen') => {
    setBusyId(item.id);
    setActionError(null);
    try {
      await api.transitionObligation(item.id, { action });
      await load();
      onChanged?.();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (item: ObligationItem) => {
    setBusyId(item.id);
    setActionError(null);
    try {
      await api.deleteObligation(item.id);
      setConfirmDeleteId(null);
      await load();
      onChanged?.();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  const daysLabel = (days: number) => {
    if (days < 0) return t('watchDesk.obligations.daysOverdue', { count: Math.abs(days) });
    if (days === 0) return t('watchDesk.obligations.dueToday');
    return t('watchDesk.obligations.daysLeft', { count: days });
  };

  return (
    <div data-testid="watch-desk-obligations" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <ActionErrorBanner message={actionError} onDismiss={() => setActionError(null)} />
      <Card padding={0}>
        <CardHeader
          icon="event_upcoming"
          title={t('watchDesk.obligations.title')}
          sub={data ? t('watchDesk.obligations.summaryLine', data.summary) : undefined}
          right={
            <>
              <OpsSelect
                label={t('watchDesk.obligations.filterStatus')}
                value={statusFilter}
                onChange={(v) => setStatusFilter(v as 'active' | 'closed' | 'all')}
                options={[
                  { value: 'active', label: t('watchDesk.obligations.statusFilter.active') },
                  { value: 'closed', label: t('watchDesk.obligations.statusFilter.closed') },
                  { value: 'all', label: t('watchDesk.obligations.statusFilter.all') },
                ]}
              />
              <OpsSelect
                label={t('watchDesk.obligations.filterCategory')}
                value={categoryFilter}
                onChange={setCategoryFilter}
                options={[
                  { value: '', label: t('watchDesk.obligations.allCategories') },
                  ...CATEGORIES.map((c) => ({ value: c, label: t(`watchDesk.obligations.category.${c}`) })),
                ]}
              />
              <ActionBtn variant="primary" icon="add" onClick={openCreate}>
                {t('watchDesk.obligations.add')}
              </ActionBtn>
            </>
          }
        />

        {loading ? (
          <div role="status" style={{ padding: 20, fontSize: 12, color: 'var(--color-fg-3)' }}>{t('watchDesk.loading')}</div>
        ) : loadError ? (
          <div style={{ padding: 16 }}>
            <Notice tone="danger" detail={loadError} action={<ActionBtn icon="refresh" onClick={load}>{t('watchDesk.retry')}</ActionBtn>}>
              {t('watchDesk.obligations.loadError')}
            </Notice>
          </div>
        ) : !data || data.obligations.length === 0 ? (
          <WatchDeskEmptyState
            testId="obligations-empty-state"
            title={t('watchDesk.obligations.empty')}
            example={t('watchDesk.obligations.emptyExample')}
            addLabel={t('watchDesk.obligations.add')}
            onAdd={openCreate}
          />
        ) : (
          <div>
            {data.obligations.map((item) => {
              const isOpen = item.status === 'active' || item.status === 'snoozed';
              const busy = busyId === item.id;
              return (
                <div key={item.id} data-testid={`obligation-row-${item.id}`} style={ROW_STYLE}>
                  <div style={{ flex: '1 1 320px', minWidth: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                      <Pill tone={URGENCY_TONE[item.urgency]}>{t(`watchDesk.obligations.urgency.${item.urgency}`)}</Pill>
                      <Pill tone="neutral">{t(`watchDesk.obligations.category.${item.category}`)}</Pill>
                      {item.snooze_expired && <Pill tone="warning">{t('watchDesk.obligations.snoozeExpired')}</Pill>}
                      {item.rule_bucket && <Pill tone="primary">{t(`watchDesk.buckets.${item.rule_bucket}`)}</Pill>}
                    </div>
                    <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)', marginTop: 6 }}>{item.title}</div>
                    <div style={META_STYLE}>
                      <span style={{ fontFamily: 'var(--font-mono)' }}>
                        {t('watchDesk.obligations.dueLabel', { date: formatDate(item.due_date, lang) })} · {daysLabel(item.days_until_due)}
                      </span>
                      {item.recurrence_months != null && <span>{t('watchDesk.obligations.everyMonths', { months: item.recurrence_months })}</span>}
                      {item.snoozed_until && item.status === 'snoozed' && <span>{t('watchDesk.obligations.snoozedUntil', { date: formatDate(item.snoozed_until, lang) })}</span>}
                      {item.asset_id && <span style={{ fontFamily: 'var(--font-mono)' }}>{item.asset_name ? `${item.asset_name} (${item.asset_id})` : item.asset_id}</span>}
                      {item.target_quantity != null && <span style={{ fontFamily: 'var(--font-mono)' }}>{t('watchDesk.obligations.targetQty', { qty: item.target_quantity })}</span>}
                    </div>
                    {item.notes && <div style={{ fontSize: 12, color: 'var(--color-fg-2)', marginTop: 6, whiteSpace: 'pre-wrap' }}>{item.notes}</div>}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                    {isOpen ? (
                      <>
                        <ChipBtn icon="check_circle" disabled={busy} onClick={() => handleCompleteClick(item)}>{t('watchDesk.obligations.complete')}</ChipBtn>
                        <ChipBtn icon="snooze" disabled={busy} onClick={() => openSnooze(item)}>{t('watchDesk.obligations.snooze')}</ChipBtn>
                        <ChipBtn icon="cancel" disabled={busy} onClick={() => handleSimpleTransition(item, 'cancel')}>{t('watchDesk.obligations.cancelItem')}</ChipBtn>
                      </>
                    ) : (
                      <ChipBtn icon="replay" disabled={busy} onClick={() => handleSimpleTransition(item, 'reopen')}>{t('watchDesk.obligations.reopen')}</ChipBtn>
                    )}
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
      </Card>

      {modalOpen && (
        <ObligationFormModal
          editing={editing}
          form={form}
          saving={saving}
          error={formError}
          onChange={setForm}
          onDismissError={() => setFormError(null)}
          onClose={() => setModalOpen(false)}
          onSave={handleSave}
        />
      )}
      {snoozeTarget && (
        <ObligationSnoozeModal
          target={snoozeTarget}
          snoozeDate={snoozeDate}
          busy={busyId != null}
          error={snoozeError}
          onChangeDate={setSnoozeDate}
          onDismissError={() => setSnoozeError(null)}
          onClose={() => setSnoozeTarget(null)}
          onConfirm={confirmSnooze}
        />
      )}
      {completeTarget && (
        <ObligationCompleteModal
          target={completeTarget}
          advanceNext={advanceNext}
          busy={busyId != null}
          error={completeError}
          onChangeAdvance={setAdvanceNext}
          onDismissError={() => setCompleteError(null)}
          onClose={() => setCompleteTarget(null)}
          onConfirm={confirmComplete}
        />
      )}
    </div>
  );
};
