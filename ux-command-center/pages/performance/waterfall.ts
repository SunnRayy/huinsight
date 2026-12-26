/** Data and axis of the lifetime P&L waterfall (moved out of Performance.tsx). */
import type { TFunction } from 'i18next';
import type { PerformanceByClassResponse, PerformanceSummaryResponse } from '../../src/services/api';
import { localizedBilingualLabel, localizedClassName } from '../../src/utils/localizedClassName';

export const prepareWaterfallData = (
   byClass: PerformanceByClassResponse | null,
   summary: PerformanceSummaryResponse | null,
   lang: Parameters<typeof localizedClassName>[2],
   t: TFunction<'performance'>,
) => {
   if (!byClass || !summary) return [];

   let runningTotal = 0;
   // A class whose lifetime P&L is unknown in the served currency is left out, never drawn as a 0 bar.
   const data = byClass.top_classes.filter(c => c.lifetime_pl != null).map(c => {
      const previousTotal = runningTotal;
      runningTotal += c.lifetime_pl;
      // class_name is the backend's bilingual label ("Equity (股票)"); show one language.
      const nameEn = localizedBilingualLabel(c.class_name, 'en');
      const nameCn = c.class_name_cn || localizedBilingualLabel(c.class_name, 'zh-CN');
      return {
         name: localizedClassName(nameEn, nameCn, lang),
         value: c.lifetime_pl, // Raw value for tooltip
         range: [previousTotal, runningTotal], // Waterfall span
         isPositive: c.lifetime_pl >= 0,
         isZero: c.lifetime_pl === 0,
         isTotal: false
      };
   });

   // Add Total Column (only when the total itself is known)
   if (summary.total_lifetime_pl != null) {
      data.push({
         name: t('waterfall.total'),
         value: summary.total_lifetime_pl,
         range: [0, runningTotal],
         isPositive: runningTotal >= 0,
         isZero: false,
         isTotal: true
      });
   }
   return data;
};

// Room above and below the bars, so a label outside its bar never meets the class names.
// Whole steps (1, 2, 2.5 or 5 × 10ⁿ) from 0, so the axis reads ¥100K, ¥200K rather than ¥200.9K.
export const waterfallAxis = (data: { range: number[] }[]): { domain: [number, number]; ticks: number[] } => {
   const ends = data.flatMap(d => d.range).concat(0);
   const pad = (Math.max(...ends) - Math.min(...ends) || 1) * 0.08;
   const lo = Math.min(...ends) < 0 ? Math.min(...ends) - pad : 0;
   const hi = Math.max(...ends) > 0 ? Math.max(...ends) + pad : 0;
   const raw = (hi - lo) / 5, mag = Math.pow(10, Math.floor(Math.log10(raw)));
   const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw) as number;
   const from = Math.floor(lo / step) * step, to = Math.ceil(hi / step) * step;
   const ticks: number[] = [];
   for (let v = from; v <= to + step / 2; v += step) ticks.push(Math.round(v / step) * step);
   return { domain: [from, to], ticks };
};
