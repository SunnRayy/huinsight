/** Phase 3B (P17): Pending Queue & Zero-LLM-Key Structured JSON Proposal tab. */
import React, { useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type {
  ProposalBatchStatus,
  ProposalBatchSummary,
  ProposalEntityType,
  ProposeJsonRequest,
} from '../../src/services/api/memoImport';
import { useLanguage } from '../../src/context/useLanguage';
import { formatDate } from '../../src/utils/formatMoney';
import { ActionBtn, ChipBtn, FieldLabel, FormInput, FormTextarea, Icon, Notice, Pill } from '../operations';
import { JSON_PROPOSAL_TEMPLATE } from './memoImportTypes';

export type QueueFilter = 'pending_review' | 'applied' | 'all';

export interface ImportQueueTabProps {
  batches: ProposalBatchSummary[];
  pendingCount: number;
  selectedBatchId: number | null;
  filter: QueueFilter;
  loading: boolean;
  stagingJson: boolean;
  autoExpandJson?: boolean;
  onFilterChange: (filter: QueueFilter) => void;
  onRefresh: () => void;
  onSelectBatch: (batchId: number) => void;
  onProposeJson: (req: ProposeJsonRequest) => Promise<boolean | void>;
}

const JSON_PANEL_STYLE: React.CSSProperties = {
  padding: 12,
  borderRadius: 10,
  border: '1px solid var(--color-border)',
  background: 'var(--color-bg)',
  display: 'flex',
  flexDirection: 'column',
  gap: 10,
};

function batchRowStyle(selected: boolean): React.CSSProperties {
  return {
    width: '100%',
    textAlign: 'left',
    padding: '10px 12px',
    borderRadius: 8,
    cursor: 'pointer',
    border: selected ? '1.5px solid var(--color-primary)' : '1px solid var(--color-border)',
    background: selected ? 'var(--fill-primary-soft)' : 'var(--color-card)',
    display: 'flex',
    flexWrap: 'wrap',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 8,
  };
}

function batchStatusTone(status: ProposalBatchStatus) {
  if (status === 'pending_review') return 'warning' as const;
  if (status === 'applied' || status === 'partially_applied') return 'success' as const;
  return 'neutral' as const;
}

export const ImportQueueTab: React.FC<ImportQueueTabProps> = ({
  batches,
  pendingCount,
  selectedBatchId,
  filter,
  loading,
  stagingJson,
  autoExpandJson = false,
  onFilterChange,
  onRefresh,
  onSelectBatch,
  onProposeJson,
}) => {
  const { t } = useTranslation('aiAdvisor');
  const { lang } = useLanguage();
  const sourceLabelId = useId();
  const jsonTextId = useId();

  const [jsonOpen, setJsonOpen] = useState(autoExpandJson);
  const [sourceLabel, setSourceLabel] = useState('');
  const [jsonText, setJsonText] = useState('');
  const [copiedTemplate, setCopiedTemplate] = useState(false);
  const [jsonError, setJsonError] = useState<string | null>(null);

  useEffect(() => {
    if (autoExpandJson) setJsonOpen(true);
  }, [autoExpandJson]);

  const handleCopyTemplate = async () => {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(JSON_PROPOSAL_TEMPLATE);
      } else {
        setJsonText(JSON_PROPOSAL_TEMPLATE);
      }
      setCopiedTemplate(true);
      setTimeout(() => setCopiedTemplate(false), 2000);
    } catch {
      setJsonText(JSON_PROPOSAL_TEMPLATE);
      setCopiedTemplate(true);
      setTimeout(() => setCopiedTemplate(false), 2000);
    }
  };

  const handleStageJson = async () => {
    setJsonError(null);
    let parsed: unknown;
    try {
      parsed = JSON.parse(jsonText);
    } catch {
      setJsonError(t('memoImport.queue.jsonSyntaxError'));
      return;
    }

    let req: ProposeJsonRequest;
    if (Array.isArray(parsed)) {
      if (parsed.length === 0) {
        setJsonError(t('memoImport.queue.jsonItemsEmpty'));
        return;
      }
      req = {
        source_label: sourceLabel.trim() || undefined,
        items: parsed as ProposeJsonRequest['items'],
      };
    } else if (parsed && typeof parsed === 'object' && Array.isArray((parsed as { items?: unknown }).items)) {
      const obj = parsed as {
        source_label?: string;
        summary?: string;
        source_memo_id?: number;
        items: { entity_type: ProposalEntityType; payload: Record<string, unknown>; target_id?: number; source_excerpt?: string }[];
      };
      if (obj.items.length === 0) {
        setJsonError(t('memoImport.queue.jsonItemsEmpty'));
        return;
      }
      req = {
        source_label: sourceLabel.trim() || obj.source_label || undefined,
        summary: obj.summary ?? null,
        source_memo_id: obj.source_memo_id ?? null,
        items: obj.items,
      };
    } else {
      setJsonError(t('memoImport.queue.jsonItemsEmpty'));
      return;
    }

    try {
      const ok = await onProposeJson(req);
      if (ok !== false) {
        setJsonText('');
        setSourceLabel('');
        setJsonOpen(false);
      }
    } catch (e) {
      setJsonError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div data-testid="memo-import-queue-tab" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6 }}>
          <ChipBtn
            type="button"
            primary={filter === 'pending_review'}
            onClick={() => onFilterChange('pending_review')}
          >
            {`${t('memoImport.queue.filterPending')} (${pendingCount})`}
          </ChipBtn>
          <ChipBtn
            type="button"
            primary={filter === 'applied'}
            onClick={() => onFilterChange('applied')}
          >
            {t('memoImport.queue.filterApplied')}
          </ChipBtn>
          <ChipBtn
            type="button"
            primary={filter === 'all'}
            onClick={() => onFilterChange('all')}
          >
            {t('memoImport.queue.filterAll')}
          </ChipBtn>
          <ChipBtn type="button" onClick={onRefresh} disabled={loading}>
            {t('memoImport.queue.refresh')}
          </ChipBtn>
        </div>

        <ChipBtn
          type="button"
          data-testid="toggle-json-paste-btn"
          primary={jsonOpen}
          onClick={() => setJsonOpen((v) => !v)}
        >
          {t('memoImport.queue.jsonPanelToggle')}
        </ChipBtn>
      </div>

      {jsonOpen && (
        <div data-testid="json-proposal-panel" style={JSON_PANEL_STYLE}>
          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <span style={{ fontSize: 12, color: 'var(--color-fg-2)' }}>
              {t('memoImport.queue.jsonPanelHint')}
            </span>
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <ChipBtn data-testid="copy-json-template-btn" onClick={() => void handleCopyTemplate()}>
                {copiedTemplate ? t('memoImport.queue.templateCopied') : t('memoImport.queue.copyTemplate')}
              </ChipBtn>
              <ChipBtn
                data-testid="insert-json-template-btn"
                onClick={() => {
                  setJsonText(JSON_PROPOSAL_TEMPLATE);
                  setJsonError(null);
                }}
              >
                {t('memoImport.queue.insertTemplate')}
              </ChipBtn>
            </div>
          </div>

          {jsonError && <Notice tone="danger">{jsonError}</Notice>}

          <div style={{ maxWidth: 340 }}>
            <FieldLabel htmlFor={sourceLabelId}>{t('memoImport.queue.sourceLabelField')}</FieldLabel>
            <FormInput
              id={sourceLabelId}
              value={sourceLabel}
              onChange={setSourceLabel}
              placeholder={t('memoImport.queue.sourceLabelPlaceholder')}
              disabled={stagingJson}
            />
          </div>

          <div>
            <FieldLabel htmlFor={jsonTextId}>{t('memoImport.queue.jsonTextareaLabel')}</FieldLabel>
            <FormTextarea
              id={jsonTextId}
              rows={6}
              value={jsonText}
              onChange={setJsonText}
              placeholder={t('memoImport.queue.jsonPlaceholder')}
            />
          </div>

          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
            <ChipBtn
              type="button"
              primary
              data-testid="propose-json-submit-btn"
              icon="playlist_add_check"
              onClick={() => void handleStageJson()}
              disabled={stagingJson || !jsonText.trim()}
            >
              {stagingJson ? t('memoImport.queue.stagingJson') : t('memoImport.queue.stageJsonCta')}
            </ChipBtn>
          </div>
        </div>
      )}

      {loading && batches.length === 0 ? (
        <div style={{ fontSize: 12, color: 'var(--color-fg-3)', padding: '12px 0' }}>
          {t('memoImport.queue.loading')}
        </div>
      ) : batches.length === 0 ? (
        <div style={{ fontSize: 12, color: 'var(--color-fg-3)', padding: '12px 0' }}>
          {t('memoImport.queue.empty')}
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 190, overflowY: 'auto' }}>
          {batches.map((b) => {
            const fixCount = (b.counts?.conflict ?? 0) + (b.counts?.invalid ?? 0);
            return (
              <button
                key={b.batch_id}
                type="button"
                data-testid={`proposal-batch-row-${b.batch_id}`}
                onClick={() => onSelectBatch(b.batch_id)}
                style={batchRowStyle(selectedBatchId === b.batch_id)}
              >
                <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
                  <span style={{ fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--color-fg-3)' }}>
                    {`#${b.batch_id}`}
                  </span>
                  <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-fg-1)' }}>
                    {b.source_label}
                  </span>
                  <Pill tone="neutral">{t(`memoImport.queue.sourceType.${b.source_type}`)}</Pill>
                  <Pill tone={batchStatusTone(b.status)}>
                    {t(`memoImport.queue.batchStatus.${b.status}`)}
                  </Pill>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 11, color: 'var(--color-fg-3)' }}>
                  <span>
                    {t('memoImport.queue.batchCounts', {
                      create: b.counts?.create ?? 0,
                      update: b.counts?.update ?? 0,
                      conflict: fixCount,
                    })}
                  </span>
                  <Icon name="schedule" size={13} color="var(--color-fg-4)" />
                  <span>{formatDate(b.created_at, lang)}</span>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
};
