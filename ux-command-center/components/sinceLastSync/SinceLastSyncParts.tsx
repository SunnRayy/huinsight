/**
 * The parts of the since-last-sync check (docs/api-specs/since-last-sync.md Section D), built from the
 * Operations primitives: cause rows with a fixed-width proportion bar, asset chips, and the By asset table.
 */
import React from 'react';
import { useTranslation } from 'react-i18next';
import type { SinceLastSyncAsset, SinceLastSyncCause, SinceLastSyncNetWorth } from '../../src/services/api';
import { ChipBtn, Disclosure, InfoTip, OpsTable, Pill } from '../operations';
import type { ColDef } from '../operations';
import { FxAmount } from '../performance/FxAmount';

export const ASSET_ROWS = 10;
const BAR_WIDTH = 180;
const CHIP_LIMIT = 6;

export const secondary: React.CSSProperties = { fontSize: 11, color: 'var(--color-fg-3)', lineHeight: 1.5 };
/** A pill holding a name: keep its case (Pill is uppercase for status words). */
const namePill: React.CSSProperties = { textTransform: 'none', letterSpacing: 0 };

/** Sign → the status colour of a bar (dot-and-fill colours, not text). */
function barColor(v: number): string {
  return v > 0 ? 'var(--color-success)' : v < 0 ? 'var(--color-danger)' : 'transparent';
}

interface CauseRowsProps {
  causes: SinceLastSyncCause[];
  symbol: string;
  note: (c: SinceLastSyncCause) => string | null;
  /** Shown as an info tip beside the Market label (QDII funds keep their currency inside Market). */
  marketTip: string | null;
}

/** One compact row per cause: label, a proportion bar at most 180px wide, the amount, a short note. */
export function CauseRows({ causes, symbol, note, marketTip }: CauseRowsProps) {
  const { t } = useTranslation('portfolio');
  const maxAbs = Math.max(1, ...causes.map((c) => Math.abs(c.amount)));
  return (
    <div data-testid="since-last-sync-causes" style={{ display: 'grid', gap: 2 }}>
      {causes.map((c) => (
        <div key={c.key} data-testid={`since-last-sync-cause-${c.key}`} className="uis-row-hover"
             style={{ display: 'grid', gridTemplateColumns: `minmax(120px, 200px) ${BAR_WIDTH}px 120px minmax(0, 1fr)`,
                      alignItems: 'center', gap: 12, padding: '6px 8px', borderRadius: 6 }}>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 12, color: 'var(--color-fg-2)' }}>
            {t(`sinceLastSync.causes.${c.key}`)}
            {c.key === 'market' && marketTip && (
              <span data-testid="since-last-sync-qdii"><InfoTip label={t('sinceLastSync.qdiiTip')}>{marketTip}</InfoTip></span>
            )}
          </span>
          <span aria-hidden="true" style={{ height: 4, borderRadius: 2, background: 'var(--fill-neutral-soft)', overflow: 'hidden' }}>
            <span style={{ display: 'block', height: '100%', width: `${(Math.abs(c.amount) / maxAbs) * 100}%`,
                           background: barColor(c.amount), opacity: 0.7 }} />
          </span>
          <span style={{ textAlign: 'right', fontFamily: 'var(--font-mono)', fontSize: 12, fontVariantNumeric: 'tabular-nums' }}>
            <FxAmount value={c.amount} symbol={symbol} />
          </span>
          <span style={secondary}>{note(c)}</span>
        </div>
      ))}
    </div>
  );
}

/** New / Removed / Reclassified as compact pills; an empty list says so in words. */
export function AssetChips({ nw, nameOf }: { nw: SinceLastSyncNetWorth; nameOf: (id: string) => string }) {
  const { t } = useTranslation('portfolio');
  const group = (label: string, items: string[] | null, emptyText: string) => (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
      <span className="uis-eyebrow">{label}</span>
      {items && items.length > 0
        ? <>
            {items.slice(0, CHIP_LIMIT).map((s) => <React.Fragment key={s}><Pill style={namePill}>{s}</Pill></React.Fragment>)}
            {items.length > CHIP_LIMIT && <Pill>+{items.length - CHIP_LIMIT}</Pill>}
          </>
        : <span style={secondary}>{emptyText}</span>}
    </span>
  );
  const reclassified = nw.reclassified == null ? null
    : nw.reclassified.map((r) => `${r.name} (${r.from_class} → ${r.to_class})`);
  return (
    <div data-testid="since-last-sync-chips" style={{ display: 'flex', flexWrap: 'wrap', gap: '8px 20px' }}>
      {group(t('sinceLastSync.newAssets'), nw.new_assets.map(nameOf), t('sinceLastSync.none'))}
      {group(t('sinceLastSync.removedAssets'), nw.removed_assets.map(nameOf), t('sinceLastSync.none'))}
      {group(t('sinceLastSync.reclassified'), reclassified,
             nw.reclassified == null ? t('sinceLastSync.classesNotRecorded') : t('sinceLastSync.none'))}
    </div>
  );
}

interface AssetTableProps {
  assets: SinceLastSyncAsset[];
  symbol: string;
  label: (a: SinceLastSyncAsset) => string;
  open: boolean;
  onToggle: () => void;
  showAll: boolean;
  onShowAll: () => void;
}

/** By asset: a Disclosure (collapsed by default) over an Operations table, the first 10 rows then all. */
export function AssetTable({ assets, symbol, label, open, onToggle, showAll, onShowAll }: AssetTableProps) {
  const { t } = useTranslation('portfolio');
  const money = (v: number | null) => (v == null ? '' : <FxAmount value={v} symbol={symbol} />);
  const num = { align: 'right' as const, mono: true, nowrap: true, padX: 10 };
  const cols: ColDef<SinceLastSyncAsset>[] = [
    { label: t('sinceLastSync.col.asset'), padX: 10, render: (a) => (
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
        <span style={{ color: 'var(--color-fg-1)' }}>{label(a)}</span>
        {a.status !== 'continuing' && <Pill tone={a.status === 'new' ? 'primary' : 'neutral'}>{t(`sinceLastSync.status.${a.status}`)}</Pill>}
      </span>
    ) },
    { ...num, label: t('sinceLastSync.col.change'), render: (a) => money(a.change) },
    { ...num, label: t('sinceLastSync.causes.market'), render: (a) => money(a.market) },
    { ...num, label: t('sinceLastSync.causes.currency'), render: (a) => money(a.currency) },
    { ...num, label: t('sinceLastSync.causes.trades'), render: (a) => money(a.trades) },
    { ...num, label: t('sinceLastSync.col.other'), render: (a) => money(a.balances ?? a.constant_value) },
  ];
  const rows = showAll ? assets : assets.slice(0, ASSET_ROWS);
  return (
    <div style={{ borderTop: '1px solid var(--color-border-soft)' }}>
      <Disclosure open={open} onToggle={onToggle} label={t('sinceLastSync.byAsset', { count: assets.length })}
                  testId="since-last-sync-assets-toggle" style={{ padding: '12px 20px 8px' }} />
      {open && (
        <div style={{ overflowX: 'auto', padding: '0 10px 12px' }} data-testid="since-last-sync-assets">
          <OpsTable cols={cols} rows={rows} density="compact" rowKey={(a) => a.asset_id} />
          {assets.length > ASSET_ROWS && (
            <div style={{ padding: '10px 10px 0' }}>
              <ChipBtn onClick={onShowAll}>
                {showAll ? t('sinceLastSync.showFewer') : t('sinceLastSync.showAll', { count: assets.length })}
              </ChipBtn>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
