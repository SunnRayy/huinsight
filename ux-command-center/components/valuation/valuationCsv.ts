import type { D1PanelData, D1Reading } from './d1Types';
import { findCompanionCsiSnapshot, isD1CsiBenchmarkSnapshot } from './valuationShared';
import type { ValuationSnapshot, WatchlistEntry } from './valuationShared';

const CSV_HEADERS = [
  'Snapshot Date', 'Ticker', 'Name', 'Kind', 'Asset Class',
  'PE TTM', 'PE Forward', 'PB', 'PEG', 'FCF Yield', 'Dividend Yield',
  'EV/EBITDA', 'SEC Yield', 'Percentile', 'Percentile Metric', 'Years',
  'Signal', 'Signal Basis', 'Estimable', 'Data Source', 'Notes',
];

const escCsv = (v: unknown): string => {
  const s = v == null ? '' : String(v);
  return s.includes(',') || s.includes('"') || s.includes('\n') ? `"${s.replace(/"/g, '""')}"` : s;
};

function snapshotToCsvCells(r: ValuationSnapshot, entry?: WatchlistEntry): unknown[] {
  const name = r.display_name ?? entry?.display_name ?? '';
  const notes = r.notes ?? entry?.note ?? '';
  if (r.percentile_method === 'd1') {
    const hasPct = r.percentile_value != null;
    return [
      r.snapshot_date, r.ticker, name, r.row_kind, r.asset_class,
      r.pe_ttm != null ? r.pe_ttm.toFixed(2) : '', '',
      r.pb_ratio != null ? r.pb_ratio.toFixed(2) : '',
      '', '', '', '', '',
      hasPct ? r.percentile_value!.toFixed(2) : '',
      hasPct ? (r.percentile_metric ?? 'pe_ttm') : '',
      hasPct && r.pct_years != null ? r.pct_years : '',
      r.d1_veto_gate ?? r.valuation_signal ?? '',
      hasPct ? (r.signal_basis ?? '') : (r.d1_not_in_use_reason ?? 'no_value'),
      r.is_estimable, r.data_source ?? '', notes,
    ];
  }
  return [
    r.snapshot_date, r.ticker, name, r.row_kind, r.asset_class,
    r.pe_ttm ?? '', r.pe_forward ?? '', r.pb_ratio ?? '', r.peg_ratio ?? '',
    r.fcf_yield ?? '', r.dividend_yield ?? '', r.ev_ebitda ?? '', r.sec_yield ?? '',
    r.percentile_value ?? '', r.percentile_metric ?? '', r.pct_years ?? '',
    r.valuation_signal ?? '', r.signal_basis ?? '', r.is_estimable, r.data_source ?? '', notes,
  ];
}

export interface ValuationCsvInput {
  panel: D1PanelData | null;
  snapshots: ValuationSnapshot[];
  watchlistEntries: WatchlistEntry[];
  nameOf: (row: D1Reading) => string;
}

export function hasExportableRows(
  panel: D1PanelData | null,
  snapshots: ValuationSnapshot[],
  watchlistEntries: WatchlistEntry[],
): boolean {
  const hasD1 = Boolean(panel && (panel.csi.length > 0 || panel.hsi.sources.length > 0));
  if (hasD1 || watchlistEntries.length > 0) return true;
  return snapshots.some((s) => s.row_kind === 'holding' || s.row_kind === 'tracked_index');
}

export function toCsv({ panel, snapshots, watchlistEntries, nameOf }: ValuationCsvInput): string {
  const holdingRows = snapshots.filter((s) => s.row_kind === 'holding' && s.asset_class !== 'US_ETF');
  const etfBenchmarkRows = snapshots.filter((s) => s.row_kind === 'holding' && s.asset_class === 'US_ETF');
  const allTrackedRows = [...snapshots.filter((s) => s.row_kind === 'tracked_index'), ...etfBenchmarkRows];
  const otherBenchmarkRows = allTrackedRows.filter((s) => !isD1CsiBenchmarkSnapshot(s));
  const hasD1Rows = Boolean(panel && (panel.csi.length > 0 || panel.hsi.sources.length > 0));
  const rows: unknown[][] = [];

  if (hasD1Rows && panel) {
    for (const row of panel.csi) {
      const inUseVal = row.in_use ? row[row.in_use] : null;
      const companion = findCompanionCsiSnapshot(row, snapshots);
      const isManual = row.in_use === 'manual' || row.is_manual;
      rows.push([
        inUseVal?.as_of_date ?? panel.evaluated_for, row.code, nameOf(row), 'tracked_index', 'CN_INDEX',
        inUseVal ? inUseVal.pe_ttm.toFixed(2) : '', '',
        companion?.pb_ratio != null ? companion.pb_ratio.toFixed(2) : '',
        '', '', '', '', '',
        inUseVal ? inUseVal.percentile.toFixed(2) : '',
        inUseVal ? 'pe_ttm' : '',
        inUseVal && row.auto ? row.auto.actual_years.toFixed(1) : '',
        row.veto_gate,
        inUseVal ? (isManual ? 'd1_manual' : 'd1_auto') : (row.not_in_use_reason ?? 'no_value'),
        true,
        inUseVal ? (isManual ? (row.manual?.source_label ?? '') : (row.auto?.data_source ?? '')) : '',
        isManual ? (row.manual?.notes ?? '') : (companion?.notes ?? ''),
      ]);
    }
    for (const row of panel.hsi.sources) {
      const inUseVal = row.in_use ? row[row.in_use] : null;
      const isManual = row.in_use === 'manual' || row.is_manual;
      const signal = row.at_or_above_veto_line === null ? 'incomplete' : (row.at_or_above_veto_line ? 'vetoed' : 'pass');
      rows.push([
        inUseVal?.as_of_date ?? panel.evaluated_for, row.series_key, nameOf(row), 'tracked_index', 'HK_INDEX',
        inUseVal ? inUseVal.pe_ttm.toFixed(2) : '', '', '',
        '', '', '', '', '',
        inUseVal ? inUseVal.percentile.toFixed(2) : '',
        inUseVal ? 'pe_ttm' : '',
        inUseVal && row.auto ? row.auto.actual_years.toFixed(1) : '',
        signal,
        inUseVal ? (isManual ? 'd1_manual' : 'd1_auto') : (row.not_in_use_reason ?? 'no_value'),
        true,
        inUseVal ? (isManual ? (row.manual?.source_label ?? '') : (row.auto?.data_source ?? '')) : '',
        isManual ? (row.manual?.notes ?? '') : '',
      ]);
    }
    for (const snap of otherBenchmarkRows) rows.push(snapshotToCsvCells(snap));
  } else {
    for (const snap of allTrackedRows) rows.push(snapshotToCsvCells(snap));
  }

  for (const snap of holdingRows) rows.push(snapshotToCsvCells(snap));

  const watchSnapByTicker = Object.fromEntries(
    snapshots.filter((s) => s.row_kind === 'watchlist').map((s) => [s.ticker, s]),
  );
  for (const entry of watchlistEntries) {
    const snap = watchSnapByTicker[entry.ticker];
    if (snap) {
      rows.push(snapshotToCsvCells(snap, entry));
    } else {
      rows.push([
        '', entry.ticker, entry.display_name ?? '', 'watchlist', entry.asset_type,
        '', '', '', '', '', '', '', '', '', '', '', '', '', false, '', entry.note ?? '',
      ]);
    }
  }

  return [CSV_HEADERS.join(','), ...rows.map((cells) => cells.map(escCsv).join(','))].join('\n');
}

export function downloadValuationCsv(input: ValuationCsvInput): void {
  const blob = new Blob([toCsv(input)], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `valuation-${new Date().toISOString().slice(0, 10)}.csv`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
