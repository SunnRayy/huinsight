import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { ActionBtn, Card, CardHeader, IconBtn, Notice, OpsSelect, Pill } from '../operations';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { api } from '../../src/services/api';
import { CNY_UNKNOWN, servedOf, type Served } from '../../src/services/servedCurrency';
import { useMoney, useNativeMoney } from '../../src/utils/useMoney';
import { useLanguage } from '../../src/context/useLanguage';
import { formatDate, formatNumber } from '../../src/utils/formatMoney';
import { CashEarmarkFormModal, type EarmarkFormState } from './EarmarkThesisModals';
import { WatchDeskEmptyState } from './WatchDeskParts';
import type { CashEarmarkItem, CashEarmarksResponse, CashEarmarkWriteRequest } from './watcherTypes';

const emptyForm = (): EarmarkFormState => ({
  name: '',
  purpose: '',
  category: 'other',
  allocation_mode: 'fixed_amount',
  asset_id: '',
  account_label: '',
  amount: '',
  currency: 'CNY',
  shares: '',
  status: 'active',
  deadline_date: '',
  notes: '',
});

const itemToForm = (item: CashEarmarkItem): EarmarkFormState => ({
  name: item.name,
  purpose: item.purpose,
  category: item.category,
  allocation_mode: item.allocation_mode,
  asset_id: item.asset_id ?? '',
  account_label: item.account_label ?? '',
  amount: item.amount != null ? String(item.amount) : '',
  currency: item.currency ?? 'CNY',
  shares: item.shares != null ? String(item.shares) : '',
  status: item.status,
  deadline_date: item.deadline_date ?? '',
  notes: item.notes ?? '',
});

const STRIP_GRID: React.CSSProperties = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))',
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

export const CashEarmarksSection: React.FC<Props> = ({ onChanged }) => {
  const { t } = useTranslation('aiAdvisor');
  const { lang } = useLanguage();
  const [statusFilter, setStatusFilter] = useState<'active' | 'all'>('active');
  const [data, setData] = useState<CashEarmarksResponse | null>(null);
  const [served, setServed] = useState<Served>(CNY_UNKNOWN);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<CashEarmarkItem | null>(null);
  const [form, setForm] = useState<EarmarkFormState>(() => emptyForm());
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const money = useMoney(served);
  const nativeMoney = useNativeMoney();

  const load = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await api.getCashEarmarks(statusFilter);
      setServed(servedOf(res));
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

  const openEdit = (item: CashEarmarkItem) => {
    setEditing(item);
    setForm(itemToForm(item));
    setFormError(null);
    setModalOpen(true);
  };

  const handleSave = async () => {
    setSaving(true);
    setFormError(null);
    const isFixed = form.allocation_mode === 'fixed_amount';
    const isShares = form.allocation_mode === 'linked_asset_shares';
    const payload: CashEarmarkWriteRequest = {
      name: form.name.trim(),
      purpose: form.purpose.trim(),
      category: form.category,
      allocation_mode: form.allocation_mode,
      asset_id: isFixed ? null : (form.asset_id.trim() || null),
      account_label: form.account_label.trim() || null,
      amount: isShares ? null : (form.amount === '' ? null : Number(form.amount)),
      currency: isShares ? null : form.currency,
      shares: isShares ? (form.shares === '' ? null : Number(form.shares)) : null,
      status: form.status,
      deadline_date: form.deadline_date || null,
      obligation_id: editing ? editing.obligation_id : null,
      notes: form.notes.trim() || null,
    };
    try {
      if (editing) await api.updateCashEarmark(editing.id, payload);
      else await api.createCashEarmark(payload);
      setModalOpen(false);
      await load();
      onChanged?.();
    } catch (e) {
      setFormError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (item: CashEarmarkItem) => {
    setBusyId(item.id);
    setActionError(null);
    try {
      await api.deleteCashEarmark(item.id);
      setConfirmDeleteId(null);
      await load();
      onChanged?.();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  };

  const rec = data?.reconciliation ?? null;
  const efUnset = rec?.emergency_fund_mode === 'unset' || rec?.emergency_fund_in_liquid_reason === 'not_set';
  const unencNeg = rec?.unencumbered_cash != null && rec.unencumbered_cash < 0;

  return (
    <div data-testid="watch-desk-earmarks" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <ActionErrorBanner message={actionError} onDismiss={() => setActionError(null)} />
      <Card padding={0}>
        <CardHeader
          icon="savings"
          title={t('watchDesk.earmarks.title')}
          sub={t('watchDesk.earmarks.subtitle')}
          right={
            <>
              <OpsSelect
                label={t('watchDesk.earmarks.filterStatus')}
                value={statusFilter}
                onChange={(v) => setStatusFilter(v as 'active' | 'all')}
                options={[
                  { value: 'active', label: t('watchDesk.earmarks.statusFilter.active') },
                  { value: 'all', label: t('watchDesk.earmarks.statusFilter.all') },
                ]}
              />
              <ActionBtn variant="primary" icon="add" onClick={openCreate}>{t('watchDesk.earmarks.add')}</ActionBtn>
            </>
          }
        />

        {loading ? (
          <div role="status" style={{ padding: 20, fontSize: 12, color: 'var(--color-fg-3)' }}>{t('watchDesk.loading')}</div>
        ) : loadError ? (
          <div style={{ padding: 16 }}>
            <Notice tone="danger" detail={loadError} action={<ActionBtn icon="refresh" onClick={load}>{t('watchDesk.retry')}</ActionBtn>}>
              {t('watchDesk.earmarks.loadError')}
            </Notice>
          </div>
        ) : data && rec ? (
          <>
            <div data-testid="earmarks-reconciliation-strip" style={STRIP_GRID}>
              <div style={KPI_BOX}>
                <div style={KPI_LABEL}>{t('watchDesk.earmarks.kpi.liquidCash')}</div>
                <div style={KPI_VAL}>{money.node(rec.liquid_cash_total, rec.liquid_cash_reason, { decimals: 0 })}</div>
              </div>
              <div style={KPI_BOX} data-testid="earmarks-ef-kpi">
                <div style={KPI_LABEL}>{t('watchDesk.earmarks.kpi.emergencyFund')}</div>
                <div style={KPI_VAL}>
                  {efUnset
                    ? (
                      <Link
                        to="/settings"
                        data-testid="earmarks-ef-settings-link"
                        title={t('watchDesk.earmarks.setEfLink')}
                        style={{ textDecoration: 'none', display: 'inline-flex', alignItems: 'center' }}
                      >
                        <Pill tone="warning">{t('watchDesk.earmarks.efNotSet')}</Pill>
                      </Link>
                    )
                    : money.node(rec.emergency_fund_in_liquid, rec.emergency_fund_in_liquid_reason, { decimals: 0 })}
                </div>
              </div>
              <div style={KPI_BOX}>
                <div style={KPI_LABEL}>{t('watchDesk.earmarks.kpi.liquidEarmarks')}</div>
                <div style={KPI_VAL}>{money.node(rec.liquid_earmarks_total, rec.liquid_earmarks_reason, { decimals: 0 })}</div>
              </div>
              <div style={KPI_BOX} data-testid="earmarks-unencumbered-kpi">
                <div style={KPI_LABEL}>{t('watchDesk.earmarks.kpi.unencumbered')}</div>
                <div style={{ ...KPI_VAL, color: unencNeg ? 'var(--color-danger)' : 'var(--color-fg-1)' }}>
                  {money.node(rec.unencumbered_cash, rec.unencumbered_cash_reason === 'gross_ef_unset' ? null : rec.unencumbered_cash_reason, { decimals: 0 })}
                </div>
                {rec.unencumbered_cash_reason === 'gross_ef_unset' && (
                  <div style={{ fontSize: 10, color: 'var(--zone-yellow-fg)', marginTop: 4 }}>{t('watchDesk.earmarks.grossEfUnset')}</div>
                )}
              </div>
            </div>

            {(rec.overlap_warnings.length > 0 || rec.over_allocated_assets.length > 0 || rec.emergency_fund_non_liquid_asset_ids.length > 0 || (rec.non_liquid_earmarks_total != null && rec.non_liquid_earmarks_total > 0)) && (
              <div style={{ padding: '12px 20px', display: 'flex', flexDirection: 'column', gap: 8, borderBottom: '1px solid var(--color-border-soft)' }}>
                {rec.overlap_warnings.map((w) => (
                  <React.Fragment key={`${w.earmark_id}-${w.asset_id}`}>
                    <Notice tone="warning">
                      {t('watchDesk.earmarks.overlapWarning', { name: w.earmark_name, assetId: w.asset_id })}
                    </Notice>
                  </React.Fragment>
                ))}
                {rec.over_allocated_assets.map((o) => (
                  <React.Fragment key={o.asset_id}>
                    <Notice tone="warning">
                      {t('watchDesk.earmarks.overAllocatedWarning', {
                        assetId: o.asset_id,
                        earmarked: money.str(o.earmarked_total, { decimals: 0 }),
                        holding: money.str(o.holding_value, { decimals: 0 }),
                      })}
                    </Notice>
                  </React.Fragment>
                ))}
                {rec.emergency_fund_non_liquid_asset_ids.length > 0 && (
                  <Notice tone="info">
                    {t('watchDesk.earmarks.efNonLiquidInfo', { assets: rec.emergency_fund_non_liquid_asset_ids.join(', ') })}
                  </Notice>
                )}
                {rec.non_liquid_earmarks_total != null && rec.non_liquid_earmarks_total > 0 && (
                  <Notice tone="info">
                    {t('watchDesk.earmarks.nonLiquidEarmarksInfo', { amount: money.str(rec.non_liquid_earmarks_total, { decimals: 0 }) })}
                  </Notice>
                )}
              </div>
            )}

            {data.earmarks.length === 0 ? (
              <WatchDeskEmptyState
                testId="earmarks-empty-state"
                title={t('watchDesk.earmarks.empty')}
                example={t('watchDesk.earmarks.emptyExample')}
                addLabel={t('watchDesk.earmarks.add')}
                onAdd={openCreate}
              />
            ) : (
              <div>
                {data.earmarks.map((item) => {
                  const busy = busyId === item.id;
                  const specText = item.allocation_mode === 'linked_asset_shares'
                    ? t('watchDesk.earmarks.sharesSpec', { shares: formatNumber(item.shares, lang, { decimals: 2 }) })
                    : nativeMoney(item.amount, item.currency, { decimals: 2 });
                  return (
                    <div key={item.id} data-testid={`earmark-row-${item.id}`} style={ROW_STYLE}>
                      <div style={{ flex: '1 1 320px', minWidth: 0 }}>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                          <Pill tone={item.status === 'active' ? 'success' : 'neutral'}>{t(`watchDesk.earmarks.status.${item.status}`)}</Pill>
                          <Pill tone="primary">{t(`watchDesk.earmarks.category.${item.category}`)}</Pill>
                          <Pill tone="neutral">{t(`watchDesk.earmarks.mode.${item.allocation_mode}`)}</Pill>
                          {item.overlaps_emergency_fund && <Pill tone="warning">{t('watchDesk.earmarks.overlapBadge')}</Pill>}
                          {item.exceeds_holding_value === true && <Pill tone="danger">{t('watchDesk.earmarks.exceedsHoldingBadge')}</Pill>}
                          {!item.in_liquid_set && <Pill tone="neutral">{t('watchDesk.earmarks.nonLiquidBadge')}</Pill>}
                        </div>
                        <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)', marginTop: 6 }}>{item.name}</div>
                        <div style={{ fontSize: 12, color: 'var(--color-fg-2)', marginTop: 2 }}>{item.purpose}</div>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 12px', fontSize: 11, color: 'var(--color-fg-3)', marginTop: 6, fontFamily: 'var(--font-mono)' }}>
                          <span>{t('watchDesk.earmarks.specLabel', { spec: specText })}</span>
                          {item.asset_id && <span>{item.asset_name ? `${item.asset_name} (${item.asset_id})` : item.asset_id}</span>}
                          {item.account_label && <span>{item.account_label}</span>}
                          {item.deadline_date && <span>{t('watchDesk.earmarks.deadlineLabel', { date: formatDate(item.deadline_date, lang) })}</span>}
                        </div>
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                        <div style={{ textAlign: 'right' }}>
                          <div style={{ fontFamily: 'var(--font-mono)', fontSize: 14, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                            {money.node(item.resolved_value, item.resolved_value_reason, { decimals: 0 })}
                          </div>
                          {item.resolved_value_reason === 'asset_not_held' && (
                            <div style={{ fontSize: 10, color: 'var(--color-danger)' }}>{t('watchDesk.earmarks.assetNotHeld')}</div>
                          )}
                        </div>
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
        <CashEarmarkFormModal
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
