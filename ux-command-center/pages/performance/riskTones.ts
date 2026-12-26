/** Colour and bar-width rules of the risk metric cards (moved out of Performance.tsx). */
export type RiskMetricKey = 'sharpe' | 'sortino' | 'drawdown' | 'calmar' | 'volatility' | 'return';
export type RiskTone = 'green' | 'amber' | 'red' | 'slate';

export const getRiskColor = (metric: RiskMetricKey, value: number | null | undefined): RiskTone => {
   if (value === null || value === undefined || !Number.isFinite(value)) return 'slate';
   const abs = Math.abs(value);

   switch (metric) {
      case 'sharpe':
         return value >= 1.0 ? 'green' : value >= 0.5 ? 'amber' : 'red';
      case 'sortino':
         return value >= 2.0 ? 'green' : value >= 1.0 ? 'amber' : 'red';
      case 'drawdown':
         return abs <= 15 ? 'green' : abs <= 30 ? 'amber' : 'red';
      case 'calmar':
         return value >= 1.5 ? 'green' : value >= 0.5 ? 'amber' : 'red';
      case 'volatility':
         return abs <= 15 ? 'green' : abs <= 30 ? 'amber' : 'red';
      case 'return':
         return value > 0 ? 'green' : 'red';
      default:
         return 'slate';
   }
};

export const getRiskBarWidth = (metric: RiskMetricKey, value: number | null | undefined): number => {
   if (value === null || value === undefined || !Number.isFinite(value)) return 0;
   const abs = Math.abs(value);

   switch (metric) {
      case 'sharpe':
         return Math.max(0, Math.min(100, (value / 2.0) * 100));
      case 'sortino':
         return Math.max(0, Math.min(100, (value / 4.0) * 100));
      case 'drawdown':
         return Math.max(0, Math.min(100, (abs / 50.0) * 100));
      case 'calmar':
         return Math.max(0, Math.min(100, (value / 3.0) * 100));
      case 'volatility':
         return Math.max(0, Math.min(100, (abs / 50.0) * 100));
      default:
         return 0;
   }
};

export const riskBorderClass: Record<RiskTone, string> = {
   green: 'border-green-200 dark:border-green-900/40',
   amber: 'border-amber-200 dark:border-amber-900/40',
   red: 'border-rose-200 dark:border-rose-900/40',
   slate: 'border-slate-200 dark:border-border-dark',
};

export const riskBarClass: Record<RiskTone, string> = {
   green: 'bg-green-500',
   amber: 'bg-amber-500',
   red: 'bg-rose-500',
   slate: 'bg-slate-400',
};

export const riskTextClass: Record<RiskTone, string> = {
   green: 'text-green-600 dark:text-green-400',
   amber: 'text-amber-600 dark:text-amber-400',
   red: 'text-rose-600 dark:text-rose-400',
   slate: 'text-slate-600 dark:text-slate-300',
};
