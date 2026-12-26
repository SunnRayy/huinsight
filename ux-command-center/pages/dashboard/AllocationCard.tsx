import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { UnknownPct } from '../../components/UnknownPct';
import { Donut, DriftBar } from './DashboardCharts';
import { DASH, fmtPct } from './HeroKpis';
import { AllocationRow } from '../../src/services/api';
import { useLanguage } from '../../src/context/useLanguage';
import { CNY_UNKNOWN, type Served } from '../../src/services/servedCurrency';
import { useMoney } from '../../src/utils/useMoney';
import { localizedBilingualLabel } from '../../src/utils/localizedClassName';
import type { RatioBandStatus, RatioManagementStatus } from '../../components/ratio/ratioTypes';

/** Mid-tone colours only: each must read on both the white day card and the
 *  #161B22 night card. (Near-black slate-800/900 entries vanished at night.) */
const ALLOC_COLORS = [
  '#94a3b8', '#6366f1', '#135bec', '#60a5fa', '#14b8a6',
  '#64748b', '#a855f7', '#0ea5e9', '#f59e0b', '#a3b8d4',
  '#059669', '#3b82f6', '#ec4899', '#dc2626',
];

/** Hoisted out of the row-render callback (which lives inside a JSX child-
 *  expression container) so these CSS custom-property names aren't scanned
 *  by the i18n literal ratchet as if they were prose. */
function getDriftColor(drift: number | null): string {
  if (drift == null) return 'var(--color-fg-4)';
  const overTol = Math.abs(drift) >= 5;
  if (overTol) return 'var(--color-danger)';
  return Math.abs(drift) >= 2 ? 'var(--color-warning)' : 'var(--color-fg-4)';
}

function ratioChipColors(status: RatioBandStatus): { bg: string; fg: string } {
  if (status === 'exception_low' || status === 'exception_high') return { bg: 'color-mix(in srgb, var(--color-danger) 14%, transparent)', fg: 'var(--color-danger)' };
  if (status === 'buy') return { bg: 'color-mix(in srgb, var(--color-primary) 14%, transparent)', fg: 'var(--color-primary)' };
  if (status === 'reduce') return { bg: 'color-mix(in srgb, var(--color-warning) 16%, transparent)', fg: 'var(--color-warning)' };
  if (status === 'hold') return { bg: 'color-mix(in srgb, var(--color-success) 14%, transparent)', fg: 'var(--color-success)' };
  return { bg: 'var(--color-border-soft)', fg: 'var(--color-fg-3)' };
}

interface Props {
  compassData: AllocationRow[];
  /** Served currency of the allocation response (the array itself carries no tag after repacking). */
  served?: Served;
  ratioStatus?: RatioManagementStatus | null;
  ratioError?: boolean;
}

export const AllocationCard: React.FC<Props> = ({ compassData, served = CNY_UNKNOWN, ratioStatus = null, ratioError = false }) => {
  const { t } = useTranslation(['portfolio', 'reports']);
  const { lang } = useLanguage();
  const money = useMoney(served);
  const fmt = (n: number) => money.str(n, DASH);
  const [view, setView] = useState<'top' | 'sub'>('top');
  const rows = compassData.filter(r => view === 'top' ? r.is_top_level : !r.is_top_level);
  const unitLabel = view === 'top' ? t('dashboard.allocation.classesUnit') : t('dashboard.allocation.subClassesUnit');
  const viewOptions = [
    { k: 'top' as const, l: t('dashboard.allocation.topClass') },
    { k: 'sub' as const, l: t('dashboard.allocation.subClass') },
  ];

  const donutData = rows.map((r, i) => ({
    cur: r.current_value,
    color: ALLOC_COLORS[i % ALLOC_COLORS.length],
    name: localizedBilingualLabel(r.asset_class, lang),
  }));
  const total = rows.reduce((s, r) => s + r.current_value, 0);

  return (
    <div style={{
      background: 'var(--color-card)', border: '1px solid var(--color-border)',
      borderRadius: 12, boxShadow: 'var(--shadow-sm)', padding: 20,
      display: 'flex', flexDirection: 'column', minHeight: 320,
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 12, gap: 12 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 14, fontWeight: 700 }}>{t('dashboard.allocation.title')}</h3>
          <div style={{ fontSize: 11, color: 'var(--color-fg-4)', marginTop: 2 }}>
            {t('dashboard.allocation.summary', { count: rows.length, unit: unitLabel })}
          </div>
        </div>
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          <div style={{ display: 'inline-flex', gap: 2, padding: 3, background: 'var(--color-border-soft)', borderRadius: 6 }}>
            {viewOptions.map((o) => (
              <button key={o.k} onClick={() => setView(o.k)} style={{
                border: 'none',
                background: view === o.k ? 'var(--color-card)' : 'transparent',
                boxShadow: view === o.k ? 'var(--shadow-sm)' : 'none',
                padding: '3px 10px', borderRadius: 4, fontSize: 10,
                fontWeight: 600, color: view === o.k ? 'var(--color-fg-1)' : 'var(--color-fg-4)',
                cursor: 'pointer', letterSpacing: '0.02em',
              }}>{o.l}</button>
            ))}
          </div>
          <a href="/compass" style={{ fontSize: 11, color: 'var(--color-primary)', textDecoration: 'none', fontWeight: 500 }}>{t('dashboard.allocation.openCompass')}</a>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: 20, alignItems: 'center', flex: 1 }}>
        <div style={{ position: 'relative', width: 180, height: 180 }}>
          <Donut data={donutData} size={180} thickness={20} />
          <div style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', textAlign: 'center' }}>
            <div>
              <div style={{ fontSize: 10, color: 'var(--color-fg-4)', fontWeight: 700, letterSpacing: '0.06em' }}>{t('dashboard.allocation.total')}</div>
              <div className="money-value" style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, fontSize: 16 }}>
                {compassData.length > 0 ? fmt(total) : '—'}
              </div>
              <div style={{ fontFamily: 'var(--font-mono)', fontSize: 10, color: 'var(--color-fg-4)', marginTop: 2 }}>
                {rows.length} {unitLabel}
              </div>
            </div>
          </div>
        </div>

        <div style={{ display: 'grid', gap: 5, fontSize: 11, maxHeight: 340, overflowY: 'auto' }}>
          {rows.map((a, i) => {
            const drift = a.drift_pct;
            const driftColor = getDriftColor(drift);
            const color = ALLOC_COLORS[i % ALLOC_COLORS.length];
            return (
              <div key={a.asset_class} style={{
                display: 'grid', gridTemplateColumns: '10px 1fr 50px 120px 60px',
                alignItems: 'center', gap: 10, padding: '3px 6px', borderRadius: 4,
                fontFamily: 'var(--font-mono)',
              }}>
                <span style={{ width: 8, height: 8, borderRadius: 2, background: color }} />
                <span style={{ fontFamily: 'var(--font-sans)', color: 'var(--color-fg-2)', fontSize: 12 }}>{localizedBilingualLabel(a.asset_class, lang)}</span>
                <span style={{ textAlign: 'right', color: 'var(--color-fg-3)', fontSize: 11 }}><UnknownPct value={a.current_pct} reason={a.current_pct_reason} /></span>
                {a.current_pct == null ? <span /> : <DriftBar pct={a.current_pct} target={a.target_pct} color={color} />}
                <span style={{ textAlign: 'right', color: driftColor, fontSize: 11, fontWeight: 600 }}>{drift == null ? <UnknownPct value={null} reason={a.current_pct_reason} /> : fmtPct(drift, { digits: 1 })}</span>
              </div>
            );
          })}
        </div>
      </div>

      <div style={{
        display: 'flex', gap: 16, marginTop: 'auto', paddingTop: 12,
        borderTop: '1px solid var(--color-border-soft)',
        fontSize: 11, color: 'var(--color-fg-3)', fontFamily: 'var(--font-mono)',
      }}>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
          <span style={{ width: 8, height: 2, background: 'var(--color-fg-2)' }} /> {t('dashboard.allocation.legendTarget')}
        </span>
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
          <span style={{ width: 8, height: 4, background: 'var(--color-primary)' }} /> {t('dashboard.allocation.legendCurrent')}
        </span>
        <span style={{ marginLeft: 'auto', color: 'var(--color-fg-4)' }}>{t('dashboard.allocation.tolerance')}</span>
      </div>

      {ratioError ? (
        <div
          data-testid="dashboard-ratio-error"
          role="alert"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 8,
            marginTop: 10,
            paddingTop: 10,
            borderTop: '1px solid var(--color-border-soft)',
            fontSize: 11,
            color: 'var(--color-danger)',
          }}
        >
          <span>{t('reports:ratio.errors.loadStatus')}</span>
          <a href="/compass" style={{ color: 'var(--color-primary)', textDecoration: 'none', fontWeight: 500 }}>
            {t('reports:ratio.openDetails')}
          </a>
        </div>
      ) : ratioStatus && ratioStatus.groups.length > 0 && (
        <div
          data-testid="dashboard-ratio-strip"
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            gap: 8,
            marginTop: 10,
            paddingTop: 10,
            borderTop: '1px solid var(--color-border-soft)',
            fontSize: 11,
          }}
        >
          <span style={{ fontWeight: 600, color: 'var(--color-fg-2)' }}>{t('reports:ratio.title')}</span>
          {ratioStatus.groups.map((g) => {
            const colors = ratioChipColors(g.status);
            const label = lang === 'zh-CN' && g.name_cn ? g.name_cn : g.name;
            return (
              <span
                key={g.group_key}
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 4,
                  padding: '2px 8px',
                  borderRadius: 999,
                  background: colors.bg,
                  color: colors.fg,
                  fontFamily: 'var(--font-mono)',
                  fontWeight: 600,
                }}
              >
                <span>{label}</span>
                <span>{g.current_pct != null ? `${g.current_pct.toFixed(2)}%` : '—'}</span>
                <span>· {t(`reports:ratio.status.${g.status}`)}</span>
              </span>
            );
          })}
          <a href="/compass" style={{ marginLeft: 'auto', color: 'var(--color-primary)', textDecoration: 'none', fontWeight: 500 }}>
            {t('reports:ratio.openDetails')}
          </a>
        </div>
      )}
    </div>
  );
};
