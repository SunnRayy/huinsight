/** Phase 3B (P17): Unified Strategy Import Confirmation Desk Modal. */
import React, { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  MemoImportApiError,
  type MemoParseFileInput,
  type ProposalBatchDetail,
  type ProposalBatchSummary,
  type ProposalItemDetail,
  type ProposeJsonRequest,
  type UndoConflictItem,
} from '../../src/services/api/memoImport';
import { ActionErrorBanner } from '../ActionErrorBanner';
import { RunRecordStrip } from '../advisor/RunRecordStrip';
import { useLlmStatus } from '../ai-advisor/useLlmStatus';
import { ActionBtn, ChipBtn, ModalShell, Notice, Pill } from '../operations';
import { ImportQueueTab, type QueueFilter } from './ImportQueueTab';
import { ImportUploadTab } from './ImportUploadTab';
import { ProposalItemCard } from './ProposalItemCard';
import { changedPayloadFields, ENTITY_TYPE_ORDER, formatImportWarning, resolveMemoImportApi } from './memoImportTypes';

export interface StrategyImportDeskModalProps {
  open: boolean;
  onClose: () => void;
  onApplied?: () => void;
  onPendingCountChange?: (count: number) => void;
  initialTab?: 'upload' | 'queue';
}

const TAB_BAR_STYLE: React.CSSProperties = {
  display: 'flex', alignItems: 'center', gap: 8, marginBottom: 14,
  paddingBottom: 10, borderBottom: '1px solid var(--color-border-soft)',
};

const REVIEW_SECTION_STYLE: React.CSSProperties = {
  marginTop: 16, paddingTop: 14, borderTop: '1px solid var(--color-border)',
  display: 'flex', flexDirection: 'column', gap: 12,
};

const UNDO_CONFLICT_STYLE: React.CSSProperties = {
  padding: 12, borderRadius: 8, border: '1px solid var(--zone-yellow-fg)',
  background: 'var(--fill-warning-soft)', display: 'flex', flexDirection: 'column', gap: 8,
};

export const StrategyImportDeskModal: React.FC<StrategyImportDeskModalProps> = ({
  open, onClose, onApplied, onPendingCountChange, initialTab = 'upload',
}) => {
  const { t } = useTranslation('aiAdvisor');
  const llmOff = useLlmStatus() === false;

  const [tab, setTab] = useState<'upload' | 'queue'>(initialTab);
  const [autoExpandJson, setAutoExpandJson] = useState(false);
  const [filter, setFilter] = useState<QueueFilter>('pending_review');
  const [batches, setBatches] = useState<ProposalBatchSummary[]>([]);
  const [pendingCount, setPendingCount] = useState(0);
  const [activeBatch, setActiveBatch] = useState<ProposalBatchDetail | null>(null);

  const [loadingQueue, setLoadingQueue] = useState(false);
  const [parsing, setParsing] = useState(false);
  const [stagingJson, setStagingJson] = useState(false);
  const [mutating, setMutating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [infoBanner, setInfoBanner] = useState<string | null>(null);
  const [staleDiffNotice, setStaleDiffNotice] = useState(false);
  const [undoConflicts, setUndoConflicts] = useState<UndoConflictItem[]>([]);

  const loadBatchDetail = useCallback(async (batchId: number) => {
    try { setActiveBatch(await resolveMemoImportApi().getProposalBatch(batchId)); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  }, []);

  const refreshQueue = useCallback(async (statusFilter: QueueFilter, selectFirst = false) => {
    const api = resolveMemoImportApi();
    setLoadingQueue(true);
    try {
      const res = await api.listProposalBatches(statusFilter);
      const list = Array.isArray(res?.batches) ? res.batches : [];
      const nextPending = typeof res?.pending_count === 'number' ? res.pending_count : 0;
      setBatches(list);
      setPendingCount(nextPending);
      onPendingCountChange?.(nextPending);
      if (selectFirst && list.length > 0) {
        setActiveBatch(await api.getProposalBatch(list[0].batch_id));
      }
    } catch (e) {
      if (!(e instanceof MemoImportApiError && e.status === 0)) {
        setError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setLoadingQueue(false);
    }
  }, [onPendingCountChange]);

  useEffect(() => {
    if (!open) return;
    setTab(initialTab);
    setAutoExpandJson(false);
    setError(null); setInfoBanner(null); setStaleDiffNotice(false); setUndoConflicts([]);
    void refreshQueue(filter, false);
  }, [open, initialTab]);

  if (!open) return null;

  const handleParseMemos = async (files: MemoParseFileInput[], archiveMemos: boolean) => {
    setParsing(true); setError(null); setInfoBanner(null); setStaleDiffNotice(false); setUndoConflicts([]);
    try {
      const res = await resolveMemoImportApi().parseMemos({ files, archive_memos: archiveMemos });
      setActiveBatch(res);
      const parts = [t('memoImport.upload.parseSummary', { total: res.items?.length ?? res.counts?.total ?? 0, files: res.files_processed?.length ?? files.length })];
      if (Array.isArray(res.archived_memos) && res.archived_memos.length > 0) {
        parts.push(t('memoImport.upload.archivedSummary', { count: res.archived_memos.length }));
        onApplied?.();
      }
      if ((res.superseded_count ?? 0) > 0) parts.push(t('memoImport.upload.supersededSummary', { count: res.superseded_count }));
      setInfoBanner(parts.join(' '));
      await refreshQueue(filter, false);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setParsing(false);
    }
  };

  const handleProposeJson = async (req: ProposeJsonRequest): Promise<boolean> => {
    setStagingJson(true); setError(null); setInfoBanner(null); setStaleDiffNotice(false); setUndoConflicts([]);
    try {
      setActiveBatch(await resolveMemoImportApi().proposeJson(req));
      await refreshQueue(filter, false);
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return false;
    } finally {
      setStagingJson(false);
    }
  };

  const runItemMutation = async (fn: () => Promise<ProposalBatchDetail>, rethrow = false) => {
    setMutating(true);
    setError(null);
    try {
      setActiveBatch(await fn());
      setStaleDiffNotice(false);
      await refreshQueue(filter, false);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      if (rethrow) throw e;
    } finally {
      setMutating(false);
    }
  };

  const handleToggleItem = async (item: ProposalItemDetail, selected: boolean) => {
    if (!activeBatch) return;
    await runItemMutation(async () => {
      const res = await resolveMemoImportApi().patchProposalItem(activeBatch.batch_id, item.id, { selected });
      return res.batch ?? { ...activeBatch, counts: res.counts };
    });
  };

  const handleSaveItemPayload = async (item: ProposalItemDetail, payload: Record<string, unknown>) => {
    if (!activeBatch) return;
    const edited_fields = changedPayloadFields(item.payload, payload);
    await runItemMutation(async () => (await resolveMemoImportApi().patchProposalItem(activeBatch.batch_id, item.id, { payload, edited_fields })).batch, true);
  };

  const handleDiscardItem = async (item: ProposalItemDetail) => {
    if (!activeBatch) return;
    await runItemMutation(async () => (await resolveMemoImportApi().deleteProposalItem(activeBatch.batch_id, item.id)).batch);
  };

  const handleBulkSelect = async (selected: boolean) => {
    if (!activeBatch) return;
    await runItemMutation(() => resolveMemoImportApi().bulkSelectProposalItems(activeBatch.batch_id, selected));
  };

  // Exactly what is ticked on this screen; another tab may have changed the ticks stored on the server.
  const selectedItemIds = (activeBatch?.items ?? [])
    .filter((i) => i.selected && i.diff_action !== 'conflict' && i.validation_errors.length === 0)
    .map((i) => i.id);
  const selectedCount = selectedItemIds.length;

  const handleApply = async () => {
    if (!activeBatch) return;
    setMutating(true);
    setError(null);
    setInfoBanner(null);
    setStaleDiffNotice(false);
    try {
      const res = await resolveMemoImportApi().applyProposalBatch(activeBatch.batch_id, { review_token: activeBatch.review_token, item_ids: selectedItemIds });
      setActiveBatch(res.batch);
      setInfoBanner(t('memoImport.review.applySuccess', { applied: res.applied_count, skipped: res.skipped_count }));
      await refreshQueue(filter, false);
      onApplied?.();
    } catch (e) {
      if (e instanceof MemoImportApiError && (e.code === 'ERR_APPLY_STALE_DIFF' || e.status === 409)) {
        setStaleDiffNotice(true);
        await loadBatchDetail(activeBatch.batch_id);
      } else {
        setError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setMutating(false);
    }
  };

  const handleUndo = async (force = false) => {
    if (!activeBatch) return;
    setMutating(true);
    setError(null);
    setInfoBanner(null);
    try {
      const res = await resolveMemoImportApi().undoProposalBatch(activeBatch.batch_id, { force });
      setActiveBatch(res.batch);
      setUndoConflicts([]);
      setInfoBanner(t('memoImport.review.undoSuccess', { reverted: res.reverted_count }));
      await refreshQueue(filter, false);
      onApplied?.();
    } catch (e) {
      if (e instanceof MemoImportApiError && (e.code === 'ERR_UNDO_CONCURRENT_EDIT' || e.conflicts.length > 0)) {
        setUndoConflicts(e.conflicts);
      } else {
        setError(e instanceof Error ? e.message : String(e));
      }
    } finally {
      setMutating(false);
    }
  };

  const handleDiscardBatch = async () => {
    if (!activeBatch) return;
    setMutating(true);
    setError(null);
    try {
      setActiveBatch(await resolveMemoImportApi().discardProposalBatch(activeBatch.batch_id));
      setInfoBanner(t('memoImport.review.discardSuccess', { id: activeBatch.batch_id }));
      await refreshQueue(filter, false);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setMutating(false);
    }
  };

  const isPending = activeBatch?.status === 'pending_review';

  const footer = (
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', width: '100%', gap: 8 }}>
      <div>
        {activeBatch && isPending && (
          <ChipBtn type="button" data-testid="discard-proposal-batch-btn" onClick={() => void handleDiscardBatch()} disabled={mutating}>
            {mutating ? t('memoImport.review.discarding') : t('memoImport.review.discardBatchCta')}
          </ChipBtn>
        )}
        {activeBatch && activeBatch.can_undo && (
          <ChipBtn type="button" data-testid="undo-proposal-batch-btn" icon="undo" onClick={() => void handleUndo(false)} disabled={mutating}>
            {mutating ? t('memoImport.review.undoing') : t('memoImport.review.undoBatchCta')}
          </ChipBtn>
        )}
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <ChipBtn type="button" onClick={onClose} disabled={mutating}>{t('memoImport.review.closeCta')}</ChipBtn>
        {activeBatch && isPending && (
          <ChipBtn type="button" primary data-testid="apply-proposal-batch-btn" icon="check_circle" onClick={() => void handleApply()} disabled={mutating || selectedCount === 0}>
            {mutating ? t('memoImport.review.applying') : t('memoImport.review.confirmApplyCta', { count: selectedCount })}
          </ChipBtn>
        )}
      </div>
    </div>
  );

  return (
    <ModalShell title={t('memoImport.modalTitle')} subtitle={t('memoImport.modalSubtitle')} closeLabel={t('memoImport.closeAria')} width={860} onClose={onClose} footer={footer}>
      <div role="tablist" style={TAB_BAR_STYLE}>
        <ChipBtn type="button" data-testid="import-desk-tab-upload" primary={tab === 'upload'} onClick={() => setTab('upload')}>
          {t('memoImport.tabs.upload')}
        </ChipBtn>
        <ChipBtn type="button" data-testid="import-desk-tab-queue" primary={tab === 'queue'} onClick={() => { setTab('queue'); void refreshQueue(filter, !activeBatch); }}>
          {pendingCount > 0 ? `${t('memoImport.tabs.queue')} (${pendingCount})` : t('memoImport.tabs.queue')}
        </ChipBtn>
      </div>

      {error && <ActionErrorBanner message={error} onDismiss={() => setError(null)} />}
      {infoBanner && <div style={{ marginBottom: 12 }}><Notice tone="info">{infoBanner}</Notice></div>}

      {tab === 'upload' ? (
        <ImportUploadTab
          llmOff={llmOff}
          parsing={parsing}
          onParse={handleParseMemos}
          onSwitchToQueueTab={() => { setAutoExpandJson(true); setTab('queue'); void refreshQueue(filter, !activeBatch); }}
        />
      ) : (
        <ImportQueueTab
          batches={batches}
          pendingCount={pendingCount}
          selectedBatchId={activeBatch?.batch_id ?? null}
          filter={filter}
          loading={loadingQueue}
          stagingJson={stagingJson}
          autoExpandJson={autoExpandJson}
          onFilterChange={(next) => { setFilter(next); void refreshQueue(next, false); }}
          onRefresh={() => void refreshQueue(filter, false)}
          onSelectBatch={(id) => { setStaleDiffNotice(false); setUndoConflicts([]); void loadBatchDetail(id); }}
          onProposeJson={handleProposeJson}
        />
      )}

      {activeBatch && (
        <div data-testid="active-proposal-batch-review" style={REVIEW_SECTION_STYLE}>
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
              <h4 style={{ margin: 0, fontSize: 13, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                {t('memoImport.review.batchHeading', { id: activeBatch.batch_id, label: activeBatch.source_label })}
              </h4>
              <Pill tone={isPending ? 'warning' : 'success'}>{t(`memoImport.queue.batchStatus.${activeBatch.status}`)}</Pill>
            </div>
            {isPending && activeBatch.items.length > 0 && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <ChipBtn onClick={() => void handleBulkSelect(true)} disabled={mutating}>{t('memoImport.review.selectAllValid')}</ChipBtn>
                <ChipBtn onClick={() => void handleBulkSelect(false)} disabled={mutating}>{t('memoImport.review.clearSelection')}</ChipBtn>
              </div>
            )}
          </div>

          {activeBatch.run_meta && <RunRecordStrip runMeta={activeBatch.run_meta} />}
          {Array.isArray(activeBatch.warnings) && activeBatch.warnings.length > 0 && (
            <div data-testid="batch-import-warnings">
              <Notice tone="warning">
                <ul style={{ margin: 0, paddingLeft: 18 }}>
                  {Array.from(new Set<string>(activeBatch.warnings)).map((w) => (
                    <li key={w}>{formatImportWarning(w, t)}</li>
                  ))}
                </ul>
              </Notice>
            </div>
          )}
          {staleDiffNotice && <div data-testid="stale-diff-refresh-notice"><Notice tone="warning">{t('memoImport.review.staleDiffNotice')}</Notice></div>}

          {undoConflicts.length > 0 && (
            <div data-testid="undo-conflict-banner" style={UNDO_CONFLICT_STYLE}>
              <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                {t('memoImport.review.undoConflictTitle', { count: undoConflicts.length })}
              </div>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: 'var(--color-fg-2)' }}>
                {undoConflicts.map((c) => (
                  <li key={`${c.item_id}-${c.conflict_kind}`}>
                    <span style={{ fontWeight: 600 }}>{`${t(`memoImport.entityGroups.${c.entity_type}`)}${c.target_key ? ` (${c.target_key})` : ''}: `}</span>
                    <span>{t(`memoImport.review.undoConflictReason.${c.conflict_kind}`, { refs: (c.referencing_entities ?? []).join(', ') })}</span>
                  </li>
                ))}
              </ul>
              <div style={{ display: 'flex', gap: 8 }}>
                <ChipBtn type="button" data-testid="force-undo-confirm-btn" onClick={() => void handleUndo(true)} disabled={mutating} style={{ color: 'var(--zone-red-fg)', borderColor: 'var(--zone-red-fg)' }}>
                  {t('memoImport.review.forceUndoCta')}
                </ChipBtn>
                <ChipBtn type="button" onClick={() => setUndoConflicts([])} disabled={mutating}>{t('memoImport.review.cancelForceUndo')}</ChipBtn>
              </div>
            </div>
          )}

          {activeBatch.items.length === 0 ? (
            <div style={{ fontSize: 12, color: 'var(--color-fg-3)' }}>{t('memoImport.review.noItems')}</div>
          ) : (
            ENTITY_TYPE_ORDER.map((entityType) => {
              const groupItems = activeBatch.items.filter((i) => i.entity_type === entityType);
              if (groupItems.length === 0) return null;
              return (
                <div key={entityType} data-testid={`proposal-group-${entityType}`} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  <div style={{ fontSize: 11, fontWeight: 700, textTransform: 'uppercase', color: 'var(--color-fg-3)' }}>
                    {`${t(`memoImport.entityGroups.${entityType}`)} (${groupItems.length})`}
                  </div>
                  {groupItems.map((item) => (
                    <React.Fragment key={item.id}>
                      <ProposalItemCard
                        item={item}
                        candidateAssets={activeBatch.candidate_assets ?? []}
                        isBatchPending={Boolean(isPending)}
                        busy={mutating}
                        onToggleSelect={handleToggleItem}
                        onSavePayload={handleSaveItemPayload}
                        onDiscardItem={handleDiscardItem}
                      />
                    </React.Fragment>
                  ))}
                </div>
              );
            })
          )}
        </div>
      )}
    </ModalShell>
  );
};
