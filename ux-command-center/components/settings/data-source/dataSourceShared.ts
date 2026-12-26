/** Constants and text helpers of the Data Sources page (moved out of DataSourceManager.tsx). */
import type { SourceStaleStatus } from '../../../src/services/api';

// ADR-023/ADR-023 (docs/plans/2026-07-18-reader-mapping-management.md).
// Check against source.key (the settings-registry key used as the
// reader-mappings API path param), NOT source.reader (a code-module label,
// e.g. "financial_summary_reader").
//   WS-A: financial_summary (fs_column)
//   WS-B: gold, insurance, rsu (id_field_map)
//   WS-C: schwab (known_etf/symbol_norm/action_map), cn_fund (type_map)
// ibkr deliberately excluded — it shares schwab's symbol-normalization
// vocabulary (co-authority) rather than owning its own; see the muted note
// rendered on its row (SourceRowActions) instead of a "Manage assets" toggle.
export const MAPPING_MANAGED_SOURCE_KEYS = new Set<string>([
  'financial_summary', 'gold', 'insurance', 'rsu', 'schwab', 'cn_fund',
]);

// Accepted upload extensions derived from format — NOT per-source-key.
// Adding a new source needs zero changes here; the backend format field drives it.
export const FORMAT_ACCEPT: Record<string, string> = {
  csv: '.csv',
  flex_csv: '.csv',
  xlsx: '.xlsx,.xls',
};

// Authority chip colors per spec Section D.
// authoritative=slate, co-authority=indigo, non-authoritative=amber, historical-shadow=zinc
export const AUTHORITY_CHIP: Record<string, string> = {
  authoritative:       'bg-slate-100 dark:bg-slate-700/50 text-slate-700 dark:text-slate-300 border border-slate-300 dark:border-slate-600',
  'co-authority':      'bg-indigo-100 dark:bg-indigo-900/30 text-indigo-700 dark:text-indigo-300 border border-indigo-300 dark:border-indigo-600',
  'non-authoritative': 'bg-amber-100 dark:bg-amber-900/30 text-amber-700 dark:text-amber-400 border border-amber-300 dark:border-amber-600',
  'historical-shadow': 'bg-zinc-100 dark:bg-zinc-700/50 text-zinc-600 dark:text-zinc-400 border border-zinc-300 dark:border-zinc-600',
};

export const FRESHNESS_PILL_TONE: Record<SourceStaleStatus, 'success' | 'warning' | 'danger' | 'neutral'> = {
  fresh: 'success',
  aging: 'warning',
  stale: 'danger',
  exempt: 'neutral',
  disabled: 'neutral',
  unknown: 'neutral',
};

export type Tx = (key: string, opts?: Record<string, unknown>) => string;

/** Result line of one per-source action (upload, fetch). */
export interface ActionStatus { loading: boolean; message: string; ok: boolean }

export function authorityLabel(t: Tx, authority: string): string {
  const map: Record<string, string> = {
    authoritative: t('dataSourceManager.authority.authoritative'),
    'co-authority': t('dataSourceManager.authority.coAuthority'),
    'non-authoritative': t('dataSourceManager.authority.nonAuthoritative'),
    'historical-shadow': t('dataSourceManager.authority.historicalShadow'),
  };
  return map[authority] ?? authority.replace(/-/g, '‑');
}

export function fetcherDisplay(t: Tx): Record<string, { name: string; coverage: string }> {
  return {
    yfinance: { name: t('dataSourceManager.fetcher.yfinance.name'), coverage: t('dataSourceManager.fetcher.yfinance.coverage') },
    akshare: { name: t('dataSourceManager.fetcher.akshare.name'), coverage: t('dataSourceManager.fetcher.akshare.coverage') },
    gold: { name: t('dataSourceManager.fetcher.gold.name'), coverage: t('dataSourceManager.fetcher.gold.coverage') },
  };
}

export function stalenessLabelText(t: Tx, staleness: string): string {
  const map: Record<string, string> = {
    fresh: t('dataSourceManager.stalenessLabel.fresh'),
    aging: t('dataSourceManager.stalenessLabel.aging'),
    stale: t('dataSourceManager.stalenessLabel.stale'),
    never: t('dataSourceManager.stalenessLabel.never'),
  };
  return map[staleness] ?? staleness.toUpperCase();
}

export function marketDisplay(t: Tx): Record<string, string> {
  return {
    us: t('dataSourceManager.marketDisplay.us'),
    cn_fund: t('dataSourceManager.marketDisplay.cnFund'),
    gold: t('dataSourceManager.marketDisplay.gold'),
  };
}

export function relativeTime(t: Tx, iso: string | null): { rel: string; abs: string } {
  if (!iso) return { rel: '–', abs: '–' };
  const date = new Date(iso);
  const diffMs = Date.now() - date.getTime();
  const diffDays = Math.floor(diffMs / 86400000);
  const diffHours = Math.floor(diffMs / 3600000);
  const diffMins = Math.floor(diffMs / 60000);

  let rel: string;
  if (diffMins < 2) rel = t('dataSourceManager.justNow');
  else if (diffMins < 60) rel = t('dataSourceManager.minutesAgo', { count: diffMins });
  else if (diffHours < 24) rel = t('dataSourceManager.hoursAgo', { count: diffHours });
  else rel = t('dataSourceManager.daysAgo', { count: diffDays });

  const abs = date.toLocaleString('en-US', {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false,
  });
  return { rel, abs };
}

export function shortenPath(fullPath: string | null, fallbackDir: string | null): string {
  if (!fullPath) return '–';
  if (fallbackDir && fullPath.startsWith(fallbackDir)) {
    return '../Finance' + fullPath.slice(fallbackDir.length);
  }
  const parts = fullPath.split('/');
  return '../' + parts.slice(-2).join('/');
}
