/** Commit bar & inline error banner for Month-End Intake Desk (P13). */
import React, { useId } from 'react';
import { useTranslation } from 'react-i18next';
import { ActionBtn, ChipBtn, Notice } from '../operations';
import type { IntakeBatch, PreflightReport } from './intakeTypes';

export interface IntakeDeskError {
  message: string;
  code?: string;
  expired?: boolean;
  rollbackIncomplete?: boolean;
  unrestoredFiles?: string[];
}

interface Props {
  batch: IntakeBatch | null;
  report: PreflightReport | null;
  ackWarnings: boolean;
  triggerSync: boolean;
  busy: boolean;
  committing: boolean;
  actionError: IntakeDeskError | null;
  onAckChange: (checked: boolean) => void;
  onSyncChange: (checked: boolean) => void;
  onCommit: () => void;
  onReset: () => void;
}

export function IntakeCommitBar({
  batch,
  report,
  ackWarnings,
  triggerSync,
  busy,
  committing,
  actionError,
  onAckChange,
  onSyncChange,
  onCommit,
  onReset,
}: Props) {
  const { t } = useTranslation('system');
  const ackCheckboxId = useId();
  const syncCheckboxId = useId();

  if (!batch && !actionError) return null;

  const stagedCount = batch?.files.length ?? 0;
  const hasBlocking = (report?.fail_count ?? 0) > 0;
  const needsAck = !!report && report.warn_count > 0 && report.fail_count === 0;
  const syncAllowed = batch?.sync_allowed ?? false;
  const commitDisabled = busy || stagedCount === 0 || !report || hasBlocking || (needsAck && !ackWarnings);

  return (
    <div
      data-testid="intake-commit-bar"
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: 10,
        paddingTop: 6,
        borderTop: '1px solid var(--color-border-soft)',
      }}
    >
      {needsAck && (
        <label
          htmlFor={ackCheckboxId}
          style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, color: 'var(--color-fg-1)', cursor: 'pointer' }}
        >
          <input
            id={ackCheckboxId}
            type="checkbox"
            checked={ackWarnings}
            onChange={e => onAckChange(e.target.checked)}
            data-testid="intake-ack-warnings"
          />
          <span>{t('intake.ackWarningsLabel', { count: report?.warn_count ?? 0 })}</span>
        </label>
      )}

      {batch && (
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
          <label
            htmlFor={syncCheckboxId}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              fontSize: 12,
              color: syncAllowed ? 'var(--color-fg-1)' : 'var(--color-fg-3)',
              cursor: syncAllowed ? 'pointer' : 'not-allowed',
            }}
          >
            <input
              id={syncCheckboxId}
              type="checkbox"
              checked={syncAllowed ? triggerSync : false}
              disabled={!syncAllowed || busy}
              onChange={e => onSyncChange(e.target.checked)}
              data-testid="intake-trigger-sync"
            />
            <span>{t('intake.triggerSyncLabel')}</span>
            {!syncAllowed && (
              <span style={{ fontSize: 11, color: 'var(--color-fg-4)' }}>
                {t('intake.localSyncDisabledHint')}
              </span>
            )}
          </label>

          <ActionBtn
            variant="primary"
            icon={committing ? 'progress_activity' : 'publish'}
            disabled={commitDisabled}
            onClick={onCommit}
          >
            {committing
              ? t('intake.committing')
              : syncAllowed && triggerSync
                ? t('intake.commitAndSync')
                : t('intake.commitFiles')}
          </ActionBtn>
        </div>
      )}

      {actionError && (
        <div data-testid="intake-inline-error">
          <Notice
            tone="danger"
            detail={
              actionError.rollbackIncomplete && actionError.unrestoredFiles?.length
                ? t('intake.errors.rollbackIncompleteDetail', { files: actionError.unrestoredFiles.join(', ') })
                : undefined
            }
            action={
              actionError.expired ? (
                <ChipBtn icon="restart_alt" onClick={onReset} data-testid="intake-expired-reset">
                  {t('intake.startFreshBatch')}
                </ChipBtn>
              ) : undefined
            }
          >
            {actionError.expired
              ? t('intake.errors.batchExpired')
              : actionError.rollbackIncomplete
                ? t('intake.errors.rollbackIncomplete', { message: actionError.message })
                : actionError.message}
          </Notice>
        </div>
      )}
    </div>
  );
}
