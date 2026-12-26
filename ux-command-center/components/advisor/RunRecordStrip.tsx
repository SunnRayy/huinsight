/** Phase 3B (P4): Compact honest AI Run Record strip for Brief, Review & Memo Import cards. */
import React from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { AIRunMeta } from '../../src/services/api';
import { Icon, Pill } from '../operations';

export interface RunRecordStripProps {
  runMeta?: AIRunMeta | null;
  modelUsed?: string | null;
  compact?: boolean;
}

const KNOWN_SECTIONS = new Set([
  'rule_exceptions',
  'identity',
  'portfolio',
  'market',
  'strategy',
  'transactions',
  'valuation',
  'technical',
  'realtime',
  'owner_edited',
  'candidate_assets',
  'candidate_classes',
  'existing_rules',
]);

const STRIP_STYLE: React.CSSProperties = {
  display: 'flex',
  flexWrap: 'wrap',
  alignItems: 'center',
  gap: 8,
  padding: '8px 12px',
  borderRadius: 8,
  border: '1px solid var(--color-border-soft)',
  background: 'var(--color-bg)',
  fontSize: 11,
  color: 'var(--color-fg-3)',
  marginBottom: 12,
};

const CHIP_STYLE: React.CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  padding: '1px 7px',
  borderRadius: 4,
  border: '1px solid var(--color-border)',
  background: 'var(--color-card)',
  fontSize: 10,
  fontWeight: 600,
  color: 'var(--color-fg-2)',
};

const MONO_MODEL_STYLE: React.CSSProperties = {
  fontFamily: 'var(--font-mono)',
  fontWeight: 600,
  color: 'var(--color-fg-1)',
};

/** Formats duration in ms cleanly (`450ms`, `1.8s`); returns null for null/legacy unmeasured values (never `0ms`). */
export function formatRunDuration(
  durationMs: number | null | undefined,
  hasProvenance = true,
): string | null {
  if (typeof durationMs !== 'number' || !Number.isFinite(durationMs) || durationMs < 0) {
    return null;
  }
  if (durationMs === 0 && !hasProvenance) {
    return null;
  }
  if (durationMs === 0) {
    return null;
  }
  if (durationMs < 1000) {
    return `${Math.round(durationMs)}ms`;
  }
  return `${(durationMs / 1000).toFixed(1)}s`;
}

function formatContextChip(raw: string, t: TFunction<'aiAdvisor'>): string {
  if (raw.startsWith('chunks:')) {
    const num = Number(raw.slice('chunks:'.length));
    if (Number.isFinite(num) && num > 0) {
      return t('runRecord.sections.chunks', { count: num });
    }
  }
  if (KNOWN_SECTIONS.has(raw)) {
    return t(`runRecord.sections.${raw}`);
  }
  return raw;
}

export const RunRecordStrip: React.FC<RunRecordStripProps> = ({
  runMeta,
  modelUsed,
  compact = false,
}) => {
  const { t } = useTranslation('aiAdvisor');
  const actualModel = runMeta?.model_used || modelUsed || null;
  if (!actualModel || actualModel === 'demo-sample') {
    return null;
  }

  const hasProvenance = Boolean(
    runMeta && (runMeta.primary_model != null || runMeta.fallback_used != null),
  );
  const fallbackTriggered = runMeta?.fallback_used === true;
  const durationText = formatRunDuration(runMeta?.duration_ms, hasProvenance);
  const sections = Array.isArray(runMeta?.context_sections) ? runMeta!.context_sections : [];
  const totalTokens =
    typeof runMeta?.usage?.total_tokens === 'number' && runMeta.usage.total_tokens > 0
      ? runMeta.usage.total_tokens
      : null;
  const chunkCount =
    typeof runMeta?.chunk_count === 'number' && runMeta.chunk_count > 0 && !sections.some((s) => s.startsWith('chunks:'))
      ? runMeta.chunk_count
      : null;
  const failedChunks =
    typeof runMeta?.failed_chunks === 'number' && runMeta.failed_chunks > 0
      ? runMeta.failed_chunks
      : null;

  const fallbackText =
    fallbackTriggered && runMeta?.primary_model && runMeta.primary_model !== actualModel
      ? t('runRecord.fallbackChain', { primary: runMeta.primary_model, actual: actualModel })
      : t('runRecord.fallbackTriggered');

  return (
    <div data-testid="run-record-strip" style={STRIP_STYLE}>
      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
        <Icon name="memory" size={14} color="var(--color-fg-3)" />
        <span>{t('runRecord.modelLabel')}</span>
        <span data-testid="run-record-model" style={MONO_MODEL_STYLE}>
          {actualModel}
        </span>
      </span>

      {fallbackTriggered && (
        <span data-testid="run-record-fallback-badge">
          <Pill tone="warning">{compact ? t('runRecord.fallbackShort') : fallbackText}</Pill>
        </span>
      )}

      {durationText && (
        <span data-testid="run-record-duration" style={{ fontFamily: 'var(--font-mono)' }}>
          {durationText}
        </span>
      )}

      {totalTokens !== null && !compact && (
        <span data-testid="run-record-tokens">
          {t('runRecord.tokensCount', { count: totalTokens.toLocaleString() })}
        </span>
      )}

      {chunkCount !== null && !compact && (
        <span>{t('runRecord.chunksSummary', { count: chunkCount })}</span>
      )}

      {failedChunks !== null && (
        <Pill tone="warning">{t('runRecord.failedChunks', { count: failedChunks })}</Pill>
      )}

      {!compact && sections.length > 0 && (
        <span style={{ display: 'inline-flex', flexWrap: 'wrap', alignItems: 'center', gap: 4 }}>
          <span>{t('runRecord.contextLabel')}</span>
          {sections.map((sec) => (
            <span key={sec} data-testid="run-record-context-chip" style={CHIP_STYLE}>
              {formatContextChip(sec, t)}
            </span>
          ))}
        </span>
      )}
    </div>
  );
};
