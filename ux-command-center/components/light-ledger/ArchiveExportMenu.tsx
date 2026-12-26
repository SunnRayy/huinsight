/** Compact dropdown button to export formula-free .xlsx ledger archives via authFetch. */
import React, { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { lightLedgerApi } from '../../src/services/api/lightLedger';
import { ChipBtn, Icon } from '../operations';
import type { ArchiveScope } from './lightLedgerTypes';

interface Props {
  /** Optional scope highlighted first in the menu. */
  defaultScope?: ArchiveScope;
}

const SCOPES: Array<{ scope: ArchiveScope; labelKey: string }> = [
  { scope: 'all', labelKey: 'lightLedger.export.scopeAll' },
  { scope: 'gold', labelKey: 'lightLedger.export.scopeGold' },
  { scope: 'rsu', labelKey: 'lightLedger.export.scopeRsu' },
  { scope: 'manual_flows', labelKey: 'lightLedger.export.scopeManualFlows' },
];

export const ArchiveExportMenu: React.FC<Props> = ({ defaultScope }) => {
  const { t } = useTranslation('operations');
  const [open, setOpen] = useState(false);
  const [busyScope, setBusyScope] = useState<ArchiveScope | null>(null);
  const [error, setError] = useState<string | null>(null);
  const wrapRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onDocClick = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onDocClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocClick);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const orderedScopes = defaultScope
    ? [...SCOPES.filter((s) => s.scope === defaultScope), ...SCOPES.filter((s) => s.scope !== defaultScope)]
    : SCOPES;

  const handleDownload = async (scope: ArchiveScope) => {
    setBusyScope(scope);
    setError(null);
    setOpen(false);
    try {
      await lightLedgerApi.downloadArchiveWorkbook(scope);
    } catch (err) {
      setError(err instanceof Error ? err.message : t('lightLedger.export.failed'));
    } finally {
      setBusyScope(null);
    }
  };

  return (
    <div ref={wrapRef} style={{ position: 'relative', display: 'inline-flex', alignItems: 'center', gap: 8 }}>
      <ChipBtn
        type="button"
        data-testid="archive-export-trigger"
        icon={busyScope ? 'progress_activity' : 'table_view'}
        disabled={busyScope !== null}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => { setError(null); setOpen((v) => !v); }}
      >
        {busyScope ? t('lightLedger.export.downloading') : t('lightLedger.export.button')}
      </ChipBtn>

      {open && (
        <div
          role="menu"
          aria-label={t('lightLedger.export.menuAria')}
          data-testid="archive-export-menu"
          style={{
            position: 'absolute', top: 'calc(100% + 6px)', right: 0, zIndex: 60,
            minWidth: 230, padding: 6, borderRadius: 10,
            background: 'var(--color-card)', border: '1px solid var(--color-border)',
            boxShadow: 'var(--shadow-xl)', display: 'flex', flexDirection: 'column', gap: 2,
          }}
        >
          {orderedScopes.map((item) => (
            <button
              key={item.scope}
              type="button"
              role="menuitem"
              data-testid={`archive-export-${item.scope}`}
              onClick={() => void handleDownload(item.scope)}
              style={{
                display: 'flex', alignItems: 'center', gap: 8, width: '100%',
                textAlign: 'left', padding: '7px 10px', borderRadius: 7,
                border: 'none', background: 'transparent',
                color: 'var(--color-fg-1)', fontSize: 12, cursor: 'pointer',
              }}
            >
              <Icon name="download" size={14} />
              <span>{t(item.labelKey)}</span>
            </button>
          ))}
        </div>
      )}

      {error && (
        <span
          role="alert"
          data-testid="archive-export-error"
          style={{ fontSize: 11, color: 'var(--color-danger)', maxWidth: 220 }}
        >
          {error}
        </span>
      )}
    </div>
  );
};
