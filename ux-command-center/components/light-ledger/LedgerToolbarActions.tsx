/** Compact toolbar controls hosted in TransactionBrowser header (Phase 1D). */
import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { lightLedgerApi } from '../../src/services/api/lightLedger';
import { ActionBtn, ChipBtn } from '../operations';
import { ArchiveExportMenu } from './ArchiveExportMenu';
import { CutoverManagerModal } from './CutoverManagerModal';
import { LightLedgerModal } from './LightLedgerModal';
import type { AuthorityStatusResponse } from './lightLedgerTypes';

interface Props {
  onLedgerChanged: () => void;
}

export const LedgerToolbarActions: React.FC<Props> = ({ onLedgerChanged }) => {
  const { t } = useTranslation('operations');
  const [authority, setAuthority] = useState<AuthorityStatusResponse | null>(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [authError, setAuthError] = useState(false);
  const [entryOpen, setEntryOpen] = useState(false);
  const [cutoverOpen, setCutoverOpen] = useState(false);

  const loadAuthority = useCallback(async () => {
    setAuthLoading(true);
    setAuthError(false);
    try {
      setAuthority(await lightLedgerApi.getAuthority());
    } catch {
      setAuthError(true);
    } finally {
      setAuthLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAuthority();
  }, [loadAuthority]);

  const modeLabel = (sourceSystem: 'Gold_Excel' | 'RSU_Excel') => {
    if (!authority) return '—';
    const src = authority.sources.find((s) => s.source_system === sourceSystem);
    if (!src) return '—';
    return src.mode === 'web' ? t('lightLedger.toolbar.modeWeb') : t('lightLedger.toolbar.modeExcel');
  };

  const showError = authError && !authority;
  const pillState = showError ? 'error' : authLoading && !authority ? 'loading' : 'ready';

  const handleChanged = () => {
    void loadAuthority();
    onLedgerChanged();
  };

  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
      <ChipBtn
        type="button"
        icon={showError ? 'warning' : 'swap_horiz'}
        data-testid="source-mode-pill"
        data-state={pillState}
        title={showError ? t('errors:lightLedger.loadAuthority') : t('lightLedger.toolbar.sourceModeTitle')}
        style={showError ? { color: 'var(--zone-yellow-fg)', borderColor: 'var(--zone-yellow-fg)' } : undefined}
        onClick={() => {
          if (showError) void loadAuthority();
          setCutoverOpen(true);
        }}
      >
        {showError
          ? t('lightLedger.toolbar.sourceModeError')
          : t('lightLedger.toolbar.sourceModeLabel', {
              gold: modeLabel('Gold_Excel'),
              rsu: modeLabel('RSU_Excel'),
            })}
      </ChipBtn>

      <ArchiveExportMenu />

      <span data-testid="log-entry-trigger">
        <ActionBtn variant="primary" onClick={() => setEntryOpen(true)}>
          {t('lightLedger.toolbar.logEntry')}
        </ActionBtn>
      </span>

      {entryOpen && (
        <LightLedgerModal
          onClose={() => setEntryOpen(false)}
          onChanged={handleChanged}
          onOpenCutover={() => { setEntryOpen(false); setCutoverOpen(true); }}
        />
      )}

      {cutoverOpen && (
        <CutoverManagerModal
          onClose={() => setCutoverOpen(false)}
          onChanged={handleChanged}
        />
      )}
    </div>
  );
};
