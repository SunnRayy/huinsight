import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { api } from '../../src/services/api';
import {
  CARD, DataSourceCell, PEHist, PctText, ROW_BG, SectionCard, SignalPill,
  TD, TD_MONO, TD_R, TD_SM, TH, TH_R, signalOrDefault,
} from './valuationShared';
import type { ValuationSnapshot, WatchlistEntry } from './valuationShared';

const ADD_BTN_CLS = 'text-xs font-semibold text-primary hover:text-primary/80 px-3 py-1.5 rounded hover:bg-primary/10 transition-colors flex items-center gap-1.5';
const AWAITING_CLS = 'text-[10px] text-slate-400';
const INPUT_CLS = 'w-full text-sm px-3 py-2 rounded-lg border border-slate-200 dark:border-border-dark bg-white dark:bg-card-dark text-slate-800 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-primary/50';
const MODAL_CARD_CLS = `relative z-10 w-full max-w-md mx-4 p-6 ${CARD}`;

const getAssetTypeOptions = (t: TFunction) => [
  { value: 'US_STOCK', label: t('assetTypes.usStock') },
  { value: 'US_INDEX', label: t('assetTypes.usIndex') },
  { value: 'HK_INDEX', label: t('assetTypes.hkIndex') },
  { value: 'CN_INDEX', label: t('assetTypes.cnIndex') },
  { value: 'CN_MARKET', label: t('assetTypes.cnMarket') },
];

interface Props {
  entries: WatchlistEntry[];
  snapshots: ValuationSnapshot[];
  disabled?: boolean;
  onAddOpen: () => void;
  onDelete: (ticker: string) => void;
}

export function ValuationWatchlistSection({
  entries,
  snapshots,
  disabled = false,
  onAddOpen,
  onDelete,
}: Readonly<Props>) {
  const { t } = useTranslation('valuation');
  const snapByTicker = Object.fromEntries(
    snapshots.filter((s) => s.row_kind === 'watchlist').map((s) => [s.ticker, s]),
  );

  return (
    <div data-testid="valuation-watchlist-card">
      <SectionCard
        title={t('sections.watchlistTitle')}
        count={entries.length}
        hint={t('sections.watchlistHint')}
        action={
          <button type="button" onClick={onAddOpen} disabled={disabled} className={ADD_BTN_CLS}>
            <span className="material-symbols-outlined text-[16px]">add</span>
            {t('sections.addWatchItem')}
          </button>
        }
      >
      {entries.length === 0 ? (
        <div className="px-5 py-10 text-center text-sm text-slate-400 dark:text-slate-500">
          {t('watchlist.empty')}
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="min-w-full">
            <thead>
              <tr className="border-b border-slate-100 dark:border-slate-800">
                <th className={TH}>{t('watchlist.cols.name')}</th>
                <th className={TH}>{t('watchlist.cols.type')}</th>
                <th className={TH_R}>{t('watchlist.cols.currentValuation')}</th>
                <th className={TH_R}>{t('watchlist.cols.percentile')}</th>
                <th className={TH}>{t('watchlist.cols.signal')}</th>
                <th className={TH}>{t('watchlist.cols.source')}</th>
                <th className={TH}></th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => {
                const snap = snapByTicker[entry.ticker];
                const sig = signalOrDefault(snap?.valuation_signal);
                const rowCls = `border-t border-slate-50 dark:border-slate-800/50 ${ROW_BG[sig] ?? ''}`;
                return (
                  <tr key={entry.ticker} className={rowCls}>
                    <td className={TD_MONO}>{entry.display_name || entry.ticker}</td>
                    <td className={TD_SM}>{entry.asset_type}</td>
                    <td className={TD_R}>{snap ? <PEHist snap={snap} /> : '—'}</td>
                    <td className={TD_R}>
                      {snap ? <PctText snap={snap} /> : <span className={AWAITING_CLS}>{t('watchlist.awaitingRefresh')}</span>}
                    </td>
                    <td className={TD}>
                      {snap ? <SignalPill signal={snap.valuation_signal} signalBasis={snap.signal_basis} /> : <SignalPill signal={null} />}
                    </td>
                    <td className={TD_SM}><DataSourceCell source={snap?.data_source} /></td>
                    <td className="px-4 py-2.5 text-right">
                      <button
                        type="button"
                        onClick={() => onDelete(entry.ticker)}
                        disabled={disabled}
                        className="text-xs font-semibold text-rose-500 hover:text-rose-700 dark:text-rose-400 dark:hover:text-rose-300 disabled:opacity-50 transition-colors"
                      >
                        {t('watchlist.remove')}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      </SectionCard>
    </div>
  );
}

interface AddWatchlistForm {
  ticker: string;
  display_name: string;
  asset_type: string;
  note: string;
}

export function AddWatchlistModal({ onClose, onAdded }: Readonly<{
  onClose: () => void;
  onAdded: () => void;
}>) {
  const { t } = useTranslation('valuation');
  const [form, setForm] = useState<AddWatchlistForm>({
    ticker: '', display_name: '', asset_type: 'US_INDEX', note: '',
  });
  const [submitting, setSubmitting] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!form.ticker.trim() || !form.display_name.trim()) return;
    setSubmitting(true);
    setErr(null);
    try {
      const res = await api.addValuationWatchlist({
        ticker: form.ticker.trim(),
        display_name: form.display_name.trim(),
        asset_type: form.asset_type,
        note: form.note.trim() || undefined,
      });
      const msg = res.backfill_status === 'seeded'
        ? t('addModal.resultSeeded')
        : t('addModal.resultDailyRefresh');
      setResult(msg);
      setTimeout(() => { onAdded(); onClose(); }, 1400);
    } catch (error: unknown) {
      setErr(error instanceof Error ? error.message : t('addModal.addFailed'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
      <div className="absolute inset-0 bg-black/40 dark:bg-black/60" onClick={onClose} />
      <div className={MODAL_CARD_CLS}>
        <h2 className="text-sm font-bold text-slate-800 dark:text-slate-100 mb-5">{t('addModal.title')}</h2>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">{t('addModal.ticker')}</label>
            <input
              type="text"
              value={form.ticker}
              onChange={(e) => setForm((f) => ({ ...f, ticker: e.target.value }))}
              placeholder={t('addModal.tickerPlaceholder')}
              className={INPUT_CLS}
              required
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">{t('addModal.name')}</label>
            <input
              type="text"
              value={form.display_name}
              onChange={(e) => setForm((f) => ({ ...f, display_name: e.target.value }))}
              placeholder={t('addModal.namePlaceholder')}
              className={INPUT_CLS}
              required
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">{t('addModal.type')}</label>
            <select
              value={form.asset_type}
              onChange={(e) => setForm((f) => ({ ...f, asset_type: e.target.value }))}
              className={INPUT_CLS}
            >
              {getAssetTypeOptions(t).map((o) => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-500 dark:text-slate-400 mb-1">{t('addModal.note')}</label>
            <input
              type="text"
              value={form.note}
              onChange={(e) => setForm((f) => ({ ...f, note: e.target.value }))}
              placeholder={t('addModal.notePlaceholder')}
              className={INPUT_CLS}
            />
          </div>

          {result && <p className="text-sm text-emerald-600 dark:text-emerald-400">{result}</p>}
          {err && <p className="text-sm text-rose-600 dark:text-rose-400">{err}</p>}

          <div className="flex justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-sm text-slate-600 dark:text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800 rounded-lg transition-colors"
            >
              {t('addModal.cancel')}
            </button>
            <button
              type="submit"
              disabled={submitting || Boolean(result)}
              className="px-4 py-2 text-sm bg-primary text-white rounded-lg hover:bg-primary/90 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {submitting ? t('addModal.adding') : t('addModal.add')}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
