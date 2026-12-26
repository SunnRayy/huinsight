import React from 'react';
import { useTranslation } from 'react-i18next';
import type { ValuationBandPosition } from '../ratio/ratioTypes';
import { Missing, pct2, useReason } from './d1Parts';
import type { D1CsiRow, D1SeriesKey, D1VetoGate } from './d1Types';
export { hasExportableRows, toCsv } from './valuationCsv';
export type { ValuationCsvInput } from './valuationCsv';

// ── Shared types ───────────────────────────────────────────────────────────

export interface WatchlistEntry {
  ticker: string;
  display_name: string;
  asset_type: string;
  note: string | null;
  added_at: string;
}

export interface ValuationSnapshot {
  id: number;
  snapshot_date: string;
  ticker: string;
  display_name: string | null;
  row_kind: 'holding' | 'tracked_index' | 'watchlist' | string;
  linked_ticker: string | null;
  asset_id: string | null;
  asset_class: string;
  pe_ttm: number | null;
  pe_forward: number | null;
  pb_ratio: number | null;
  peg_ratio?: number | null;
  fcf_yield?: number | null;
  dividend_yield?: number | null;
  ev_ebitda?: number | null;
  sec_yield?: number | null;
  pe_ttm_pct?: number | null;
  pe_fwd_pct?: number | null;
  pb_pct?: number | null;
  percentile_value: number | null;
  percentile_metric?: string | null;
  pct_years: number | null;
  valuation_signal: string | null;
  signal_basis: string | null;
  rate_adjustment_factor?: number | null;
  data_source: string | null;
  is_estimable: boolean;
  notes?: string | null;
  created_at?: string | null;
  is_stale?: boolean;
  display_mode?: string;
  band_position?: ValuationBandPosition | null;
  percentile_method?: 'd1' | string | null;
  d1_series_key?: D1SeriesKey | string | null;
  d1_in_use?: 'auto' | 'manual' | null;
  d1_as_of_date?: string | null;
  d1_veto_gate?: D1VetoGate | null;
  d1_dca_multiplier?: number | null;
  d1_not_in_use_reason?: string | null;
}

export interface MacroData {
  us10y: number;
  rate_adjustment_factor: number;
  source: string;
  fallback_used: boolean;
  usd_cny?: number | null;
}

// ── CSI D1 lookup & deduplication helpers ──────────────────────────────────

export const CSI_TICKER_TO_D1_KEY: Record<string, D1SeriesKey> = {
  '沪深300': 'csi_000300',
  '000300': 'csi_000300',
  '中证500': 'csi_000905',
  '000905': 'csi_000905',
  '上证50': 'csi_000016',
  '000016': 'csi_000016',
  '中证主要消费50': 'csi_931139',
  '中证消费50': 'csi_931139',
  '931139': 'csi_931139',
  '中证A500': 'csi_000510',
  '000510': 'csi_000510',
};

export const D1_INDEX_TICKERS = new Set<string>(Object.keys(CSI_TICKER_TO_D1_KEY));

export function isD1CsiBenchmarkSnapshot(snap: ValuationSnapshot): boolean {
  if (snap.d1_series_key) return true;
  if ((snap.row_kind === 'tracked_index' || snap.asset_class === 'CN_INDEX') && D1_INDEX_TICKERS.has(snap.ticker)) {
    return true;
  }
  return false;
}

export function findCompanionCsiSnapshot(
  row: D1CsiRow,
  snapshots: ValuationSnapshot[],
): ValuationSnapshot | undefined {
  return snapshots.find(
    (s) =>
      s.row_kind === 'tracked_index' &&
      (s.d1_series_key === row.series_key ||
        CSI_TICKER_TO_D1_KEY[s.ticker] === row.series_key ||
        s.ticker === row.code ||
        s.ticker === row.name_cn),
  );
}

// ── Shared styles & UI badges ──────────────────────────────────────────────

export const TH = 'px-4 py-2.5 text-left text-[10px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider';
export const TH_R = 'px-4 py-2.5 text-right text-[10px] font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider';
export const TD = 'px-4 py-2.5 text-sm text-slate-700 dark:text-slate-300';
export const TD_MONO = 'px-4 py-2.5 text-sm font-mono font-semibold text-slate-800 dark:text-slate-200';
export const TD_R = 'px-4 py-2.5 text-sm text-right font-mono text-slate-800 dark:text-slate-200';
export const TD_SM = 'px-4 py-2.5 text-xs text-slate-500 dark:text-slate-400';
export const CARD = 'rounded-xl border border-slate-200 dark:border-border-dark bg-white dark:bg-card-dark shadow-sm overflow-hidden';

const SIGNAL_PILL_BASE = 'inline-flex px-2 py-0.5 rounded text-[10px] font-bold tracking-wide';
const FALLBACK_ICON_CLS = 'text-slate-400 dark:text-slate-500 text-[11px] cursor-help';
const DATA_UNAVAILABLE_CLS = 'inline-flex px-1.5 py-0.5 rounded text-[10px] font-semibold bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400';
const VAL_HIST_TEXT_CLS = 'font-mono text-[11px] font-medium text-slate-600 dark:text-slate-400';
const VAL_HIST_NUM_CLS = 'font-mono text-[11px] font-medium min-w-[3ch] text-right';
const PCT_HIGH_CLS = 'font-mono text-[11px] whitespace-nowrap text-rose-600 dark:text-rose-400 font-semibold';
const PCT_NORMAL_CLS = 'font-mono text-[11px] whitespace-nowrap text-slate-600 dark:text-slate-400';
const ACCUMULATING_CLS = 'text-[10px] text-slate-400 dark:text-slate-500 whitespace-nowrap';
const SECTION_TITLE_CLS = 'text-[15px] font-bold text-slate-800 dark:text-slate-100';
const SECTION_COUNT_CLS = 'text-[11px] font-mono font-medium text-slate-500 dark:text-slate-400 bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 rounded';
const SECTION_HINT_CLS = 'text-[11px] text-slate-400 dark:text-slate-500 ml-1';

export const SIGNAL_PILL: Record<string, string> = {
  LOW: 'bg-blue-100 text-blue-700 dark:bg-blue-900/40 dark:text-blue-300',
  FAIR: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300',
  ELEVATED: 'bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300',
  HIGH: 'bg-rose-100 text-rose-700 dark:bg-rose-900/40 dark:text-rose-300',
  'N/A': 'bg-slate-100 text-slate-400 dark:bg-slate-800 dark:text-slate-500',
};

export const ROW_BG: Record<string, string> = {
  LOW: '',
  FAIR: '',
  ELEVATED: 'bg-amber-50/40 dark:bg-amber-950/10',
  HIGH: 'bg-rose-50/60 dark:bg-rose-950/10',
  'N/A': '',
};

export function signalOrDefault(signal: string | null | undefined): string {
  return signal || 'N/A';
}

export function SignalPill({ signal, signalBasis }: Readonly<{ signal: string | null; signalBasis?: string | null }>) {
  const { t } = useTranslation('valuation');
  const s = signal || 'N/A';
  const cls = SIGNAL_PILL[s] ?? SIGNAL_PILL['N/A'];
  const noConfig = s === 'N/A' && signalBasis === 'no_reference_config';
  const isFallback = signalBasis?.includes('降级判断') ?? false;
  const pillCls = `${SIGNAL_PILL_BASE} ${cls} ${noConfig ? 'cursor-help' : ''}`;
  return (
    <span className="inline-flex items-center gap-1">
      <span className={pillCls} title={noConfig ? t('signalPill.missingThreshold') : undefined}>
        {s}
      </span>
      {isFallback && (
        <span className={FALLBACK_ICON_CLS} title={signalBasis ?? t('signalPill.percentileMissingFallback')}>
          ⓘ
        </span>
      )}
    </span>
  );
}

export function DataSourceCell({ source }: Readonly<{ source: string | null | undefined }>) {
  const { t } = useTranslation('valuation');
  if (!source || source === 'none') {
    return <span className={DATA_UNAVAILABLE_CLS}>{t('dataUnavailable')}</span>;
  }
  return <span className="text-xs text-slate-500 dark:text-slate-400">{source}</span>;
}

export function ValHist({ val, pct, invert = false }: Readonly<{ val: string; pct: number | null; invert?: boolean }>) {
  if (val === '—') return <span className="text-slate-400">—</span>;
  if (pct == null) return <span className={VAL_HIST_TEXT_CLS}>{val}</span>;

  let colorClass = 'bg-blue-500';
  if (invert) {
    if (pct > 80) colorClass = 'bg-emerald-500';
    else if (pct < 20) colorClass = 'bg-rose-500';
    else if (pct < 40) colorClass = 'bg-amber-400';
  } else {
    if (pct > 80) colorClass = 'bg-rose-500';
    else if (pct > 60) colorClass = 'bg-amber-400';
    else if (pct < 20) colorClass = 'bg-blue-500';
    else colorClass = 'bg-emerald-500';
  }
  const barCls = `h-full ${colorClass}`;

  return (
    <div className="inline-flex items-center justify-end gap-2.5 w-full">
      <div className="w-12 h-1.5 rounded-full bg-slate-100 dark:bg-slate-800 overflow-hidden flex-shrink-0">
        <div className={barCls} style={{ width: `${Math.max(0, Math.min(100, pct))}%` }} />
      </div>
      <span className={VAL_HIST_NUM_CLS}>{val}</span>
    </div>
  );
}

export function PEHist({ snap }: Readonly<{ snap: ValuationSnapshot }>) {
  const isD1 = snap.percentile_method === 'd1';
  const hasHistory = isD1 ? snap.percentile_value != null : (snap.pct_years ?? 0) >= 1;
  if (snap.asset_class === 'US_BOND_ETF') {
    const val = snap.sec_yield != null ? `${snap.sec_yield.toFixed(2)}%` : '—';
    return <ValHist val={val} pct={hasHistory ? snap.percentile_value : null} invert={true} />;
  }
  const decimals = isD1 ? 2 : 1;
  const val = snap.pe_ttm != null
    ? snap.pe_ttm.toFixed(decimals)
    : (snap.pe_forward != null ? `Fwd ${snap.pe_forward.toFixed(decimals)}` : '—');
  return <ValHist val={val} pct={hasHistory ? snap.percentile_value : null} invert={false} />;
}

export function PctText({ snap }: Readonly<{ snap: ValuationSnapshot }>) {
  const { t } = useTranslation('valuation');
  const reason = useReason();
  const pct = snap.percentile_value;

  if (snap.percentile_method === 'd1') {
    if (pct != null) {
      const cls = pct > 80 ? PCT_HIGH_CLS : PCT_NORMAL_CLS;
      const label = snap.pct_years != null && snap.pct_years > 0
        ? t('percentileYears', { pct: pct2(pct), years: Math.round(snap.pct_years) })
        : pct2(pct);
      return <span className={cls}>{label}</span>;
    }
    return <Missing why={reason(snap.d1_not_in_use_reason)} />;
  }

  const years = snap.pct_years ?? 0;
  if (pct == null || years < 1) {
    const days = Math.round(years * 365);
    return (
      <span className={ACCUMULATING_CLS}>
        {days > 0 ? t('accumulatingDays', { days }) : t('accumulating')}
      </span>
    );
  }

  const cls = pct > 80 ? PCT_HIGH_CLS : PCT_NORMAL_CLS;
  return (
    <span className={cls}>
      {t('percentileYears', { pct: pct2(pct), years: Math.round(years) })}
    </span>
  );
}

export function SectionCard({ title, count, hint, action, children }: Readonly<{
  title: string;
  count?: number;
  hint?: string;
  action?: React.ReactNode;
  children: React.ReactNode;
}>) {
  return (
    <div className={CARD}>
      <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-4 border-b border-slate-100 dark:border-slate-800">
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className={SECTION_TITLE_CLS}>{title}</h2>
          {count != null && <span className={SECTION_COUNT_CLS}>{count}</span>}
          {hint && <span className={SECTION_HINT_CLS}>{hint}</span>}
        </div>
        {action && <div className="flex items-center gap-2">{action}</div>}
      </div>
      {children}
    </div>
  );
}
