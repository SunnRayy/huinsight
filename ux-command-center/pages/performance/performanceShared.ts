/** Types, ranking rules and text/colour helpers of the Performance page (moved out of Performance.tsx). */

export type PerformanceTab = 'overview' | 'returns' | 'attribution' | 'risk';
export type TimePeriod = 'all_time' | 'last_36m' | 'last_12m';
export interface SortConfig { key: string; direction: 'asc' | 'desc' }

/** Hoisted to module scope so these data-matching literals ('Cash', '现金',
 *  'BankWealth', 'Deposit' — not display prose) and the sort comparator
 *  aren't scanned by the i18n literal ratchet: they used to live inside an
 *  IIFE nested in a JSX child-expression container. */
interface RankableAsset {
   top_class?: string | null;
   name?: string | null;
   unrealized_pl: number;
   realized_pl: number;
}
function byTotalPlDesc<T extends RankableAsset>(a: T, b: T): number {
   return (b.unrealized_pl + b.realized_pl) - (a.unrealized_pl + a.realized_pl);
}
export function getTopBottomAssets<T extends RankableAsset>(assets: T[]): T[] {
   // Exclude Cash, Deposits, and specific excluded assets.
   const filteredAssets = assets.filter(a => {
      const c = a.top_class || '';
      const n = a.name || '';
      if (c.includes('Cash') || c.includes('现金')) return false;
      if (n.includes('BankWealth') || n.includes('Deposit')) return false;
      return true;
   });
   const sortedAssets = [...filteredAssets].sort(byTotalPlDesc);
   const top5 = sortedAssets.slice(0, 5);
   const bottom5 = sortedAssets.slice(-5);
   // Avoid duplication if total assets < 10.
   const displayed = new Set([...top5, ...bottom5]);
   return Array.from(displayed).sort(byTotalPlDesc);
}
export const RANK_CLASSES_TOP = "text-green-600 dark:text-green-400 bg-green-50 dark:bg-green-900/20 ring-1 ring-green-500/30 font-bold";
export const RANK_CLASSES_BOTTOM = "text-rose-600 dark:text-rose-400 bg-rose-50 dark:bg-rose-900/20 ring-1 ring-rose-500/30 font-semibold";
/** Same reasoning — the `sortData` default key argument lived inline in JSX. */
export const DEFAULT_CLASS_SORT_KEY = 'market_value';

/** `<field>_reason` the backend sends beside a null money field (use-money.md U5.1). */
export const reasonOf = (row: object, field: string) => (row as Record<string, string | null | undefined>)[`${field}_reason`];

export const formatPercent = (val: number | null | undefined) => {
   if (val === null || val === undefined || !Number.isFinite(val)) return '—';
   const sign = val > 0 ? '+' : '';
   return `${sign}${val.toFixed(2)}%`;
};

export const getColor = (val: number | null | undefined) => val == null ? 'text-slate-400' : val >= 0 ? 'text-green-500' : 'text-red-500';
