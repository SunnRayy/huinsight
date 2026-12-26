import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, Card, CardHeader, ChipBtn, IconBtn, Notice, OpsSelect, Pill } from '../operations';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { api } from '../../src/services/api';
import { useLanguage } from '../../src/context/useLanguage';
import { formatDate, formatNumber, formatPercent } from '../../src/utils/formatMoney';
import { localizedClassName } from '../../src/utils/localizedClassName';
import { AssetThesisFormModal, type ThesisFormState } from './EarmarkThesisModals';
import { WatchDeskEmptyState } from './WatchDeskParts';
import type {
  AssetThesesResponse, AssetThesisItem, AssetThesisWriteRequest, LinkedAnchorSummary, RuleBucket,
} from './watcherTypes';

const ANCHOR_TONE: Record<NonNullable<LinkedAnchorSummary['status']>, 'success' | 'neutral' | 'warning' | 'danger'> = {
  below_recovery: 'success',
  neutral: 'neutral',
  near_invalidation: 'warning',
  invalidated: 'danger',
};

const emptyForm = (): ThesisFormState => ({
  asset_id: '',
  thesis_summary: '',
  invalidation_criteria: '',
  exit_plan: '',
  rule_bucket: '',
  next_review_date: '',
  review_cadence_days: '90',
  anchor_ticker: '',
  status: 'active',
});

const itemToForm = (item: AssetThesisItem): ThesisFormState => ({
  asset_id: item.asset_id,
  thesis_summary: item.thesis_summary,
  invalidation_criteria: item.invalidation_criteria,
  exit_plan: item.exit_plan ?? '',
  rule_bucket: item.rule_bucket ?? '',
  next_review_date: item.next_review_date ?? '',
  review_cadence_days: item.review_cadence_days != null ? String(item.review_cadence_days) : '',
  anchor_ticker: item.anchor_ticker ?? '',
  status: item.status,
});

const STRIP_GRID: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))',
  gap: 12,
  padding: '14px 20px',
  borderBottom: '1px solid var(--color-border-soft)',
};
const KPI_BOX: React.CSSProperties = {
  padding: '10px 12px',
  borderRadius: 8,
  border: '1px solid var(--color-border-soft)',
  background: 'var(--color-bg)',
};
const KPI_LABEL: React.CSSProperties = {
  fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--color-fg-4)',
};
const KPI_VAL: React.CSSProperties = {
  fontFamily: 'var(--font-mono)', fontSize: 16, fontWeight: 700, color: 'var(--color-fg-1)', marginTop: 4,
};

interface Props {
  onChanged?: () => void;
}

export const AssetThesesSection: React.FC<Props> = ({ onChanged }) => {
  const { t } = useTranslation('aiAdvisor');
  const { lang } = useLanguage();
  const [statusFilter, setStatusFilter] = useState<'active' | 'all'>('active');
  const [data, setData] = useState<AssetThesesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<AssetThesisItem | null>(null);
  const [form, setForm] = useState<ThesisFormState>(() => emptyForm());
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await api.getAssetTheses(statusFilter);
      setData(res);
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => { load(); }, [load]);

  const openCreate = () => {
    setEditing(null);
    setForm(emptyForm());
    setFormError(null);
    setModalOpen(true);
  };

  const openEdit = (item: AssetThesisItem) => {
    setEditing(item);
    setForm(itemToForm(item));
    setFormError(null);
    setModalOpen(true);
  };

  const handleSave = async () => {
    const assetId = form.asset_id.trim();
    if (!assetId) return;
    setSaving(true);
    setFormError(null);
    const payload: AssetThesisWriteRequest = {
      thesis_summary: form.thesis_summary.trim(),
      invalidation_criteria: form.invalidation_criteria.trim(),
      exit_plan: form.exit_plan.trim() || null,
      rule_bucket: (form.rule_bucket as RuleBucket) || null,
      next_review_date: form.next_review_date || null,
      review_cadence_days: form.review_cadence_days === '' ? null : Number(form.review_cadence_days),
      anchor_ticker: form.anchor_ticker.trim() || null,
      source_memo_id: editing ? editing.source_memo_id : null,
      status: form.status,
    };
    try {
      await api.upsertAssetThesis(assetId, payload);
      setModalOpen(false);
      await load();
      onChanged?.();
    } catch (e) {
      setFormError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const handleReview = async (item: AssetThesisItem) => {
    setBusyId(item.asset_id);
    setActionError(null);
    try {
      await api.reviewAssetThesis(item.asset_id, {});
      await load();
      onChanged?.();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (item: AssetThesisItem) => {
    setBusyId(item.asset_id);
    setActionError(null);
    try {
      await api.deleteAssetThesis(item.asset_id);
      setConfirmDeleteId(null);
      await load();
      onChanged?.();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div data-testid="watch-desk-theses" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <ActionErrorBanner message={actionError} onDismiss={() => setActionError(null)} />
      <Card padding={0}>
        <CardHeader
          icon="menu_book"
          title={t('watchDesk.theses.title')}
          sub={t('watchDesk.theses.subtitle')}
          right={
            <>
              <OpsSelect
                label={t('watchDesk.theses.filterStatus')}
                value={statusFilter}
                onChange={(v) => setStatusFilter(v as 'active' | 'all')}
                options={[
                  { value: 'active', label: t('watchDesk.theses.statusFilter.active') },
                  { value: 'all', label: t('watchDesk.theses.statusFilter.all') },
                ]}
              />
              <ActionBtn variant="primary" icon="add" onClick={openCreate}>{t('watchDesk.theses.add')}</ActionBtn>
            </>
          }
        />

        {loading ? (
          <div role="status" style={{ padding: 20, fontSize: 12, color: 'var(--color-fg-3)' }}>{t('watchDesk.loading')}</div>
        ) : loadError ? (
          <div style={{ padding: 16 }}>
            <Notice tone="danger" detail={loadError} action={<ActionBtn icon="refresh" onClick={load}>{t('watchDesk.retry')}</ActionBtn>}>
              {t('watchDesk.theses.loadError')}
            </Notice>
          </div>
        ) : data ? (
          <>
            <div data-testid="theses-summary-strip" style={STRIP_GRID}>
              <div style={KPI_BOX}>
                <div style={KPI_LABEL}>{t('watchDesk.theses.kpi.coverage')}</div>
                <div style={KPI_VAL}>{`${data.summary.held_with_thesis} / ${data.summary.held_rebalanceable_non_cash_total}`}</div>
              </div>
              <div style={KPI_BOX}>
                <div style={KPI_LABEL}>{t('watchDesk.theses.kpi.reviewDue')}</div>
                <div style={{ ...KPI_VAL, color: data.summary.review_due_count > 0 ? 'var(--zone-yellow-fg)' : 'var(--color-fg-1)' }}>
                  {data.summary.review_due_count}
                </div>
              </div>
              <div style={KPI_BOX}>
                <div style={KPI_LABEL}>{t('watchDesk.theses.kpi.anchorInvalidated')}</div>
                <div style={{ ...KPI_VAL, color: data.summary.anchor_invalidated_count > 0 ? 'var(--color-danger)' : 'var(--color-fg-1)' }}>
                  {data.summary.anchor_invalidated_count}
                </div>
              </div>
            </div>

            {data.theses.length === 0 ? (
              <WatchDeskEmptyState
                testId="theses-empty-state"
                title={t('watchDesk.theses.empty')}
                example={t('watchDesk.theses.emptyExample')}
                addLabel={t('watchDesk.theses.add')}
                onAdd={openCreate}
              />
            ) : (
              <div>
                {data.theses.map((item) => {
                  const busy = busyId === item.asset_id;
                  const anchor = item.linked_anchor;
                  return (
                    <div
                      key={item.asset_id}
                      data-testid={`thesis-card-${item.asset_id}`}
                      style={{ padding: '16px 20px', borderBottom: '1px solid var(--color-border-soft)' }}
                    >
                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', alignItems: 'flex-start' }}>
                        <div style={{ minWidth: 0 }}>
                          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                            <span style={{ fontSize: 14, fontWeight: 700, color: 'var(--color-fg-1)' }}>{item.asset_name || item.asset_id}</span>
                            <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--color-fg-4)' }}>{item.asset_id}</span>
                            {item.asset_class && <Pill tone="neutral">{localizedClassName(item.asset_class, item.asset_class_cn, lang)}</Pill>}
                            <Pill tone="primary">{t(`watchDesk.buckets.${item.effective_bucket}`)}</Pill>
                            {item.review_due && <Pill tone="warning">{t('watchDesk.theses.reviewDueBadge')}</Pill>}
                            {item.status === 'archived' && <Pill tone="neutral">{t('watchDesk.theses.archivedBadge')}</Pill>}
                            {!item.is_held && <Pill tone="neutral">{t('watchDesk.theses.notHeldBadge')}</Pill>}
                          </div>
                        </div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                          <ChipBtn icon="task_alt" disabled={busy} onClick={() => handleReview(item)}>{t('watchDesk.theses.markReviewed')}</ChipBtn>
                          <IconBtn icon="edit" title={t('watchDesk.edit')} disabled={busy} onClick={() => openEdit(item)} />
                          {confirmDeleteId === item.asset_id ? (
                            <>
                              <ActionBtn danger disabled={busy} onClick={() => handleDelete(item)}>{t('watchDesk.confirmDelete')}</ActionBtn>
                              <ActionBtn disabled={busy} onClick={() => setConfirmDeleteId(null)}>{t('watchDesk.cancel')}</ActionBtn>
                            </>
                          ) : (
                            <IconBtn icon="delete" title={t('watchDesk.delete')} danger disabled={busy} onClick={() => setConfirmDeleteId(item.asset_id)} />
                          )}
                        </div>
                      </div>

                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 12, marginTop: 10 }}>
                        <div>
                          <div style={KPI_LABEL}>{t('watchDesk.theses.fields.summary')}</div>
                          <div style={{ fontSize: 12, color: 'var(--color-fg-1)', marginTop: 4, whiteSpace: 'pre-wrap' }}>{item.thesis_summary}</div>
                        </div>
                        <div>
                          <div style={KPI_LABEL}>{t('watchDesk.theses.fields.invalidation')}</div>
                          <div style={{ fontSize: 12, color: 'var(--color-fg-2)', marginTop: 4, whiteSpace: 'pre-wrap' }}>{item.invalidation_criteria}</div>
                        </div>
                        {item.exit_plan && (
                          <div>
                            <div style={KPI_LABEL}>{t('watchDesk.theses.fields.exitPlan')}</div>
                            <div style={{ fontSize: 12, color: 'var(--color-fg-2)', marginTop: 4, whiteSpace: 'pre-wrap' }}>{item.exit_plan}</div>
                          </div>
                        )}
                      </div>

                      {anchor && (
                        <div
                          data-testid={`thesis-anchor-${item.asset_id}`}
                          style={{
                            marginTop: 10, padding: '8px 12px', borderRadius: 8,
                            border: '1px solid var(--color-border-soft)', background: 'var(--color-bg)',
                            display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', fontSize: 11,
                          }}
                        >
                          <span style={{ fontWeight: 700, color: 'var(--color-fg-2)' }}>
                            {t('watchDesk.theses.linkedAnchor', { ticker: anchor.ticker, metric: anchor.metric })}
                          </span>
                          <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--color-fg-1)' }}>
                            {formatNumber(anchor.current_value, lang, { decimals: 2 })}
                          </span>
                          {anchor.status && <Pill tone={ANCHOR_TONE[anchor.status]}>{t(`watchDesk.theses.anchorStatus.${anchor.status}`)}</Pill>}
                          {anchor.invalidation_distance_pct != null && (
                            <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--color-fg-3)' }}>
                              {t('watchDesk.theses.distanceToInvalidation', { pct: formatPercent(anchor.invalidation_distance_pct, { signed: true, digits: 1 }) })}
                            </span>
                          )}
                          {(anchor.price_is_stale || anchor.denominator_is_stale) && <Pill tone="warning">{t('watchDesk.theses.anchorStale')}</Pill>}
                        </div>
                      )}

                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 14px', fontSize: 11, color: 'var(--color-fg-3)', marginTop: 10, fontFamily: 'var(--font-mono)' }}>
                        {item.next_review_date && <span>{t('watchDesk.theses.nextReview', { date: formatDate(item.next_review_date, lang) })}</span>}
                        {item.last_reviewed_at && <span>{t('watchDesk.theses.lastReviewed', { date: formatDate(item.last_reviewed_at, lang) })}</span>}
                        <span>{t('watchDesk.theses.recentDecisions', { count: item.recent_decision_count })}</span>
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
        <AssetThesisFormModal
          editing={editing}
          form={form}
          candidates={data?.candidate_assets ?? []}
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
