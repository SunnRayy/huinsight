/** Allocation Lens (Current vs Target donuts + Drift Ladder) and Copyable Markdown Snapshot for Compass. */
import React from 'react';
import { useTranslation } from 'react-i18next';
import { PieChart, Pie, Cell, Tooltip, ResponsiveContainer } from 'recharts';
import { UnknownPct } from '../UnknownPct';
import type { AllocationRow, CompassSummary } from '../../src/services/api';

export function buildAllocationMarkdown(
  allocation: AllocationRow[],
  summary: CompassSummary | null,
  includeNonRebalanceable: boolean,
  summarySymbol: string,
  summaryCurrency: string,
  noTargets: boolean,
): string {
  const filterLabel = includeNonRebalanceable ? 'All assets' : 'Rebalanceable assets only';
  const lines: string[] = [
    '## Portfolio Allocation: Current vs Target',
    `*As of ${summary?.last_sync_date ?? new Date().toISOString().slice(0, 10)} | ${filterLabel} | Tolerance ±${allocation[0]?.tolerance_pct ?? 5}%*`,
    '',
    '| Asset Class | Current % | Target % | Drift | Status |',
    '|---|---|---|---|---|',
  ];
  for (const row of allocation) {
    const name = row.is_top_level ? `**${row.asset_class}**` : `└ ${row.asset_class}`;
    const untargeted = row.status === 'no_target';
    const unknownPct = row.current_pct == null;
    const unknownText = `unknown (${row.current_pct_reason ?? 'unknown'})`;
    const drift = untargeted ? '—' : row.drift_pct == null ? unknownText : (row.drift_pct >= 0 ? '+' : '') + row.drift_pct.toFixed(1) + '%';
    const target = untargeted ? '—' : row.target_pct.toFixed(1) + '%';
    const status = untargeted ? 'no target' : row.status === 'over' ? 'OVER ▲' : row.status === 'under' ? 'UNDER ▼' : row.status === 'unknown' ? 'unknown' : 'ok';
    lines.push(`| ${name} | ${unknownPct ? unknownText : row.current_pct!.toFixed(1) + '%'} | ${target} | ${drift} | ${status} |`);
  }
  lines.push('', `*Total Net Worth: ${summary?.total_net_worth != null ? `${summarySymbol}${summary.total_net_worth.toLocaleString()} ${summaryCurrency}` : 'unknown'} | Drift Index: ${summary?.drift_index != null ? summary.drift_index.toFixed(2) + '%' : noTargets ? 'no targets set' : 'unknown'}*`);
  return lines.join('\n');
}

export const DriftBar: React.FC<{ drift: number; tolerance?: number }> = ({ drift, tolerance = 2.5 }) => {
  const MAX_RANGE = 15;
  const clampedDrift = Math.max(-MAX_RANGE, Math.min(MAX_RANGE, drift));
  const fillColor = drift > tolerance ? 'bg-amber-500' : drift < -tolerance ? 'bg-red-500' : 'bg-slate-400 dark:bg-slate-500';
  const start = Math.min(0, clampedDrift);
  const leftPct = 50 + (start / MAX_RANGE) * 50;
  const widthPct = (Math.abs(clampedDrift) / MAX_RANGE) * 50;
  const tolWidthPct = (tolerance / MAX_RANGE) * 50 * 2;
  const tolLeftPct = 50 - (tolWidthPct / 2);

  return (
    <div className="relative w-16 h-1.5 bg-slate-200 dark:bg-slate-800 rounded-full mx-auto md:mx-0 md:ml-auto">
      <div className="absolute top-[-2px] bottom-[-2px] left-1/2 w-px bg-slate-400 dark:bg-slate-500"></div>
      <div className="absolute top-0 bottom-0 bg-green-500/15 rounded-full" style={{ left: `${tolLeftPct}%`, width: `${tolWidthPct}%` }}></div>
      <div className={`absolute top-0 bottom-0 rounded-full ${fillColor}`} style={{ left: `${leftPct}%`, width: `${widthPct}%` }}></div>
    </div>
  );
};

const CLASS_HEX: Record<string, string> = {
  equity: '#2563eb',
  'fixed income': '#6366f1',
  cash: '#64748b',
  commodities: '#f59e0b',
  alternatives: '#14b8a6',
};

const getClassHex = (name: string): string => {
  const lower = name.toLowerCase();
  for (const [key, color] of Object.entries(CLASS_HEX)) {
    if (lower.includes(key)) return color;
  }
  return '#a855f7';
};

function getLadderStyle(status: string) {
  const isOver = status === 'over';
  const isUnder = status === 'under';
  return {
    markerColor: isOver ? 'bg-amber-500' : isUnder ? 'bg-red-500' : 'bg-slate-400',
    valColor: isOver ? 'text-amber-500 font-semibold' : isUnder ? 'text-red-500 font-semibold' : 'text-slate-500',
    icon: isOver ? 'warning' : isUnder ? 'arrow_downward' : status === 'unknown' || status === 'no_target' ? 'remove' : 'check_circle',
    iconColor: isOver ? 'text-amber-500' : isUnder ? 'text-red-500' : status === 'unknown' || status === 'no_target' ? 'text-slate-400' : 'text-green-500',
  };
}

const TOOLTIP_STYLE: React.CSSProperties = {
  fontSize: 11,
  fontFamily: 'monospace',
  border: '1px solid #e2e8f0',
  borderRadius: 8,
  padding: '4px 10px',
};

const LADDER_ROW_CLASS =
  'grid grid-cols-[90px_1fr_60px_50px] items-center gap-3 py-1.5 border-b border-dashed border-slate-200 dark:border-border-dark last:border-0';
const LADDER_TOL_CLASS = 'absolute top-0 bottom-0 left-[40%] w-[20%] bg-green-500/15 rounded-full';
const LADDER_ZERO_CLASS = 'absolute top-[-2px] bottom-[-2px] left-1/2 w-px bg-slate-400 dark:bg-slate-500';
const LADDER_MARKER_BASE = 'absolute top-[-3px] bottom-[-3px] w-[3px] rounded-sm';
const LADDER_VAL_BASE = 'font-mono text-[11px] text-right tabular-nums';
const LADDER_ICON_BASE = 'material-symbols-outlined !text-[14px] text-center';
const LEGEND_DOT_CLASS = 'w-1.5 h-1.5 rounded-[2px] flex-shrink-0';
const LEGEND_ROW_CLASS = 'flex items-center justify-between text-[10px] font-mono';

export type TopLevelAllocationRow = AllocationRow & { label: string };

interface Props {
  topLevelAlloc: TopLevelAllocationRow[];
  className: (row: AllocationRow) => string;
  markdownText: string;
  copied: boolean;
  onCopyMarkdown: () => void;
}

export const CompassAllocationLens: React.FC<Props> = ({
  topLevelAlloc,
  className,
  markdownText,
  copied,
  onCopyMarkdown,
}) => {
  const { t } = useTranslation('reports');

  return (
    <>
      {/* ALLOCATION LENS */}
      <section className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark rounded-xl shadow-sm overflow-hidden">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 dark:border-border-dark bg-slate-50/50 dark:bg-surface-dark/30">
          <div className="text-[13px] font-bold text-slate-900 dark:text-white flex items-center gap-2">
            <span className="material-symbols-outlined !text-[16px] text-primary">tune</span>
            {t('compass.allocationLens')}
          </div>
          <div className="flex items-center gap-3.5 text-[10px] text-slate-500 font-mono uppercase tracking-widest font-medium">
            <span className="inline-flex items-center gap-1.5"><span className="w-1.5 h-1.5 rounded-full bg-green-500"></span>{t('compass.withinTolerance')}</span>
            <span className="inline-flex items-center gap-1.5"><span className="w-1.5 h-1.5 rounded-full bg-amber-500"></span>{t('compass.overTarget')}</span>
            <span className="inline-flex items-center gap-1.5"><span className="w-1.5 h-1.5 rounded-full bg-red-500"></span>{t('compass.underTarget')}</span>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-[1.1fr_1fr]">
          {/* LEFT: Two side-by-side donuts */}
          <div className="p-5 flex flex-col border-b md:border-b-0 md:border-r border-slate-200 dark:border-border-dark">
            <div className="flex items-center justify-between mb-3">
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">{t('compass.currentVsTargetMix')}</span>
              <span className="font-mono text-[10px] text-slate-400 font-medium">{t('compass.pctOfNetWorth')}</span>
            </div>

            <div className="grid grid-cols-2 gap-2 flex-1">
              {/* Current donut */}
              <div className="flex flex-col items-center gap-1">
                <span className="text-[10px] font-mono font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-widest">{t('compass.current')}</span>
                <div className="relative w-full" style={{ height: 150 }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={topLevelAlloc}
                        dataKey="current_pct"
                        nameKey="label"
                        cx="50%"
                        cy="50%"
                        innerRadius="42%"
                        outerRadius="72%"
                        paddingAngle={2}
                        startAngle={90}
                        endAngle={-270}
                        strokeWidth={0}
                      >
                        {topLevelAlloc.map((r, i) => (
                          <Cell key={i} fill={getClassHex(r.asset_class)} />
                        ))}
                      </Pie>
                      <Tooltip
                        formatter={(v: number, n: string) => [`${v.toFixed(1)}%`, n]}
                        contentStyle={TOOLTIP_STYLE}
                      />
                    </PieChart>
                  </ResponsiveContainer>
                  <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
                    <span className="text-[9px] font-mono text-slate-400 uppercase tracking-widest leading-tight">{t('compass.now')}</span>
                  </div>
                </div>
                <div className="flex flex-col gap-0.5 w-full px-1">
                  {topLevelAlloc.map((r, i) => (
                    <div key={i} className={LEGEND_ROW_CLASS}>
                      <span className="flex items-center gap-1 text-slate-500 uppercase tracking-wider">
                        <span className={LEGEND_DOT_CLASS} style={{ backgroundColor: getClassHex(r.asset_class) }}></span>
                        {r.label}
                      </span>
                      <span className="font-semibold text-slate-800 dark:text-slate-200 tabular-nums">
                        <UnknownPct value={r.current_pct} reason={r.current_pct_reason} />
                      </span>
                    </div>
                  ))}
                </div>
              </div>

              {/* Target donut */}
              <div className="flex flex-col items-center gap-1">
                <span className="text-[10px] font-mono font-semibold text-slate-600 dark:text-slate-300 uppercase tracking-widest">{t('compass.target')}</span>
                <div className="relative w-full" style={{ height: 150 }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={topLevelAlloc}
                        dataKey="target_pct"
                        nameKey="label"
                        cx="50%"
                        cy="50%"
                        innerRadius="42%"
                        outerRadius="72%"
                        paddingAngle={2}
                        startAngle={90}
                        endAngle={-270}
                        strokeWidth={0}
                      >
                        {topLevelAlloc.map((r, i) => (
                          <Cell key={i} fill={getClassHex(r.asset_class)} />
                        ))}
                      </Pie>
                      <Tooltip
                        formatter={(v: number, n: string) => [`${v.toFixed(1)}%`, n]}
                        contentStyle={TOOLTIP_STYLE}
                      />
                    </PieChart>
                  </ResponsiveContainer>
                  <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
                    <span className="text-[9px] font-mono text-slate-400 uppercase tracking-widest leading-tight">{t('compass.goal')}</span>
                  </div>
                </div>
                <div className="flex flex-col gap-0.5 w-full px-1">
                  {topLevelAlloc.map((r, i) => (
                    <div key={i} className={LEGEND_ROW_CLASS}>
                      <span className="flex items-center gap-1 text-slate-500 uppercase tracking-wider">
                        <span className={LEGEND_DOT_CLASS} style={{ backgroundColor: getClassHex(r.asset_class) }}></span>
                        {r.label}
                      </span>
                      <span className="font-semibold text-slate-800 dark:text-slate-200 tabular-nums">
                        {r.status === 'no_target' ? '—' : `${r.target_pct.toFixed(1)}%`}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>

          {/* RIGHT: Drift Ladder */}
          <div className="p-4.5 md:p-5">
            <div className="flex items-center justify-between mb-3">
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">{t('compass.driftVsTarget')}</span>
              <span className="font-mono text-[10px] text-slate-400 font-medium">{t('compass.tolerance25')}</span>
            </div>

            <div className="grid grid-cols-[90px_1fr_60px_50px] gap-3 font-mono text-[9px] text-slate-400 tracking-wider mb-1">
              <span></span>
              <div className="flex justify-between px-0.5"><span>−10%</span><span>−5%</span><span>0</span><span>+5%</span><span>+10%</span></div>
              <span className="text-right">{t('compass.driftAxisLabel')}</span>
              <span></span>
            </div>

            <div className="flex flex-col gap-2">
              {topLevelAlloc.map((r) => {
                const { markerColor, valColor, icon, iconColor } = getLadderStyle(r.status);
                const untargeted = r.status === 'no_target';
                const driftKnown = r.drift_pct != null && !untargeted;
                const clamped = driftKnown ? Math.max(-12.5, Math.min(12.5, r.drift_pct!)) : 0;
                const markerPct = 50 + (clamped / 25) * 100;

                return (
                  <div key={r.asset_class} className={LADDER_ROW_CLASS}>
                    <span className="text-xs text-slate-700 dark:text-slate-300 font-medium truncate">{className(r)}</span>
                    <div className="relative h-2 bg-slate-100 dark:bg-slate-800 rounded-full">
                      <div className={LADDER_TOL_CLASS}></div>
                      <div className={LADDER_ZERO_CLASS}></div>
                      {driftKnown && (
                        <div className={`${LADDER_MARKER_BASE} ${markerColor}`} style={{ left: `calc(${markerPct}% - 1.5px)` }}></div>
                      )}
                    </div>
                    <span className={`${LADDER_VAL_BASE} ${valColor}`}>
                      {untargeted
                        ? <span className="text-slate-400">—</span>
                        : <UnknownPct value={r.drift_pct} reason={r.current_pct_reason} digits={2} signed />}
                    </span>
                    <span className={`${LADDER_ICON_BASE} ${iconColor}`}>{icon}</span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </section>

      {/* ALLOCATION SNAPSHOT — copyable markdown for LLM paste */}
      <section className="bg-white dark:bg-card-dark border border-slate-200 dark:border-border-dark rounded-xl shadow-sm overflow-hidden">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-slate-200 dark:border-border-dark bg-slate-50/50 dark:bg-surface-dark/30">
          <div className="text-[13px] font-bold text-slate-900 dark:text-white flex items-center gap-2">
            <span className="material-symbols-outlined !text-[16px] text-primary">content_copy</span>
            {t('compass.allocationSnapshot')}
          </div>
          <button
            type="button"
            onClick={onCopyMarkdown}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[11px] font-semibold border border-slate-200 dark:border-border-dark bg-white dark:bg-card-dark text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-surface-dark transition-colors shadow-sm"
          >
            <span className="material-symbols-outlined !text-[14px]">{copied ? 'check' : 'content_copy'}</span>
            {copied ? t('compass.copied') : t('compass.copyMarkdown')}
          </button>
        </div>

        <div className="p-5">
          <div className="text-[10px] font-mono text-slate-400 mb-2 uppercase tracking-widest">
            {t('compass.pasteHint')}
          </div>
          <pre className="text-[11px] font-mono text-slate-700 dark:text-slate-300 bg-slate-50 dark:bg-surface-dark border border-slate-200 dark:border-border-dark rounded-lg p-4 overflow-x-auto whitespace-pre leading-relaxed select-all">
            {markdownText}
          </pre>
        </div>
      </section>
    </>
  );
};
