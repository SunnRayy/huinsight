/** Month-End Intake Desk (P13): unified drag-and-drop batch pre-flight & atomic commit. */
import React, { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useLanguage } from '../../src/context/useLanguage';
import { api } from '../../src/services/api';
import { ActionBtn, ChipBtn, FieldLabel, FormInput, Icon, Notice, SectionTitle } from '../operations';
import { IntakeCommitBar, type IntakeDeskError } from './IntakeCommitBar';
import { INTAKE_ROLE_OPTIONS, IntakeStagedList } from './IntakeStagedList';
import { PreflightReportPanel } from './PreflightReportPanel';
import {
  IntakeApiError,
  type IntakeBatch,
  type IntakeBatchRun,
  type IntakeCommitResult,
  type PreflightReport,
  type StagedFile,
} from './intakeTypes';

const DROP_ZONE_BASE: React.CSSProperties = {
  border: '1.5px dashed var(--color-border)', borderRadius: 10, padding: '16px 20px', background: 'var(--color-bg)',
  display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap',
  transition: 'border-color 120ms ease, background 120ms ease',
};

const LOCAL_TS_OPTS: Intl.DateTimeFormatOptions = {
  year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false, timeZoneName: 'short',
};

function formatLocalTimestamp(iso: string, lang: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso.slice(0, 16).replace('T', ' ');
  return parsed.toLocaleString(lang || undefined, LOCAL_TS_OPTS);
}

function toDeskError(err: unknown, fallback: string): IntakeDeskError {
  if (err instanceof IntakeApiError) {
    return {
      message: err.message || fallback,
      code: err.code,
      expired: err.status === 410 || err.code === 'ERR_INTAKE_BATCH_EXPIRED',
      rollbackIncomplete: Boolean(err.rollback_incomplete),
      unrestoredFiles: err.unrestored_files,
    };
  }
  return { message: err instanceof Error ? err.message : fallback };
}

export function MonthEndIntakeDesk({ onCommitted }: { onCommitted?: () => void }) {
  const { t } = useTranslation('system');
  const { lang } = useLanguage();
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const monthInputId = useId();

  const [batch, setBatch] = useState<IntakeBatch | null>(null);
  const [report, setReport] = useState<PreflightReport | null>(null);
  const [latestRun, setLatestRun] = useState<IntakeBatchRun | null>(null);
  const [targetMonth, setTargetMonth] = useState('');
  const [ackWarnings, setAckWarnings] = useState(false);
  const [triggerSync, setTriggerSync] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [uploadingProgress, setUploadingProgress] = useState<{ current: number; total: number } | null>(null);
  const [validating, setValidating] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [actionError, setActionError] = useState<IntakeDeskError | null>(null);
  const [commitSuccess, setCommitSuccess] = useState<IntakeCommitResult | null>(null);

  const loadLatest = useCallback(() => {
    if (typeof api.getLatestIntakeRun !== 'function') return;
    api.getLatestIntakeRun()
      .then(res => setLatestRun(res?.latest ?? null))
      .catch(() => { /* Quietly keep null when latest run cannot be loaded */ });
  }, []);

  useEffect(() => { loadLatest(); }, [loadLatest]);

  const runValidate = useCallback(async (batchId: string, monthOverride?: string) => {
    setValidating(true);
    setActionError(null);
    setAckWarnings(false);
    try {
      const m = (monthOverride ?? targetMonth).trim();
      const rep = await api.validateIntakeBatch(batchId, m || null);
      setReport(rep);
    } catch (err) {
      setActionError(toDeskError(err, t('intake.errors.validateFailed')));
    } finally {
      setValidating(false);
    }
  }, [targetMonth, t]);

  const handleReset = () => {
    setBatch(null);
    setReport(null);
    setAckWarnings(false);
    setTriggerSync(false);
    setActionError(null);
    setCommitSuccess(null);
  };

  const busy = uploadingProgress !== null || validating || committing;
  const stagedFiles = batch?.files ?? [];

  const handleTargetMonthChange = (value: string) => {
    if (busy) return;
    setTargetMonth(value);
    setReport(null);
    setAckWarnings(false);
  };

  const handleFilesSelected = async (files: File[]) => {
    if (busy || files.length === 0) return;
    setActionError(null);
    setCommitSuccess(null);
    setReport(null);
    setAckWarnings(false);
    setUploadingProgress({ current: 0, total: files.length });

    try {
      let currentBatch = batch;
      if (!currentBatch) {
        const m = targetMonth.trim();
        currentBatch = await api.createIntakeBatch(m || null);
        setBatch(currentBatch);
        setTriggerSync(currentBatch.sync_allowed);
      }
      // Sequential 1-file-per-request upload to stay under Cloud Run 32 MiB limit
      for (let i = 0; i < files.length; i += 1) {
        setUploadingProgress({ current: i + 1, total: files.length });
        currentBatch = await api.uploadIntakeFile(currentBatch.batch_id, files[i]);
        setBatch(currentBatch);
      }
      setUploadingProgress(null);
      await runValidate(currentBatch.batch_id);
    } catch (err) {
      setUploadingProgress(null);
      setActionError(toDeskError(err, t('intake.errors.uploadFailed')));
    }
  };

  const handleOverride = async (file: StagedFile, comboValue: string) => {
    if (!batch) return;
    const opt = INTAKE_ROLE_OPTIONS.find(o => o.value === comboValue);
    if (!opt || opt.reader_key === 'unknown') return;
    setActionError(null);
    setReport(null);
    setAckWarnings(false);
    try {
      const updated = await api.overrideIntakeFile(batch.batch_id, file.file_id, {
        reader_key: opt.reader_key,
        role: opt.role,
      });
      setBatch(updated);
      await runValidate(updated.batch_id);
    } catch (err) {
      setActionError(toDeskError(err, t('intake.errors.overrideFailed')));
    }
  };

  const handleApplyRename = async (fileId: string, suggestedFilename: string) => {
    if (!batch) return;
    setActionError(null);
    setReport(null);
    setAckWarnings(false);
    try {
      const updated = await api.overrideIntakeFile(batch.batch_id, fileId, {
        commit_filename: suggestedFilename,
      });
      setBatch(updated);
      await runValidate(updated.batch_id);
    } catch (err) {
      setActionError(toDeskError(err, t('intake.errors.overrideFailed')));
    }
  };

  const handleRemoveFile = async (fileId: string) => {
    if (!batch) return;
    setActionError(null);
    setReport(null);
    setAckWarnings(false);
    try {
      const updated = await api.deleteIntakeFile(batch.batch_id, fileId);
      setBatch(updated);
      if (updated.files.length > 0) {
        await runValidate(updated.batch_id);
      }
    } catch (err) {
      setActionError(toDeskError(err, t('intake.errors.removeFailed')));
    }
  };

  const handleCommit = async () => {
    if (!batch || busy) return;
    setCommitting(true);
    setActionError(null);
    try {
      const m = targetMonth.trim();
      const res = await api.commitIntakeBatch(batch.batch_id, {
        acknowledge_warnings: ackWarnings,
        trigger_sync: batch.sync_allowed ? triggerSync : false,
        target_month: report?.target_month ?? (m || null),
      });
      setCommitSuccess(res);
      setBatch(null);
      setReport(null);
      setAckWarnings(false);
      loadLatest();
      onCommitted?.();
    } catch (err) {
      if (err instanceof IntakeApiError && err.preflight) {
        setReport(err.preflight);
      }
      setActionError(toDeskError(err, t('intake.errors.commitFailed')));
    } finally {
      setCommitting(false);
    }
  };

  return (
    <div
      data-testid="month-end-intake-desk"
      style={{
        padding: '16px 20px',
        borderBottom: '1px solid var(--color-border-soft)',
        display: 'flex',
        flexDirection: 'column',
        gap: 12,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }}>
        <div>
          <SectionTitle icon="inventory_2" title={t('intake.title')} style={{ marginBottom: 2 }} />
          <p className="uis-body" style={{ margin: 0, fontSize: 12, color: 'var(--color-fg-3)' }}>
            {t('intake.subtitle')}
          </p>
        </div>
        <div style={{ display: 'flex', alignItems: 'flex-end', gap: 8, flexWrap: 'wrap' }}>
          <div style={{ width: 132 }}>
            <FieldLabel htmlFor={monthInputId}>{t('intake.targetMonth')}</FieldLabel>
            <FormInput
              id={monthInputId}
              mono
              disabled={busy}
              value={targetMonth}
              onChange={handleTargetMonthChange}
              placeholder={t('intake.targetMonthPlaceholder')}
            />
          </div>
          {batch && (
            <>
              <ChipBtn
                icon="fact_check"
                disabled={busy || stagedFiles.length === 0}
                onClick={() => void runValidate(batch.batch_id)}
                data-testid="intake-recheck-btn"
              >
                {validating ? t('intake.checking') : t('intake.recheck')}
              </ChipBtn>
              <ChipBtn icon="restart_alt" disabled={busy} onClick={handleReset} data-testid="intake-reset-btn">
                {t('intake.resetBatch')}
              </ChipBtn>
            </>
          )}
        </div>
      </div>

      {/* Drop zone */}
      <div
        data-testid="intake-dropzone"
        onDragOver={e => { e.preventDefault(); if (!busy) setDragActive(true); }}
        onDragLeave={() => setDragActive(false)}
        onDrop={e => {
          e.preventDefault();
          setDragActive(false);
          if (busy) return;
          const dropped: File[] = e.dataTransfer.files ? Array.from(e.dataTransfer.files) : [];
          void handleFilesSelected(dropped);
        }}
        style={{
          ...DROP_ZONE_BASE,
          borderColor: dragActive ? 'var(--color-primary)' : 'var(--color-border)',
          background: dragActive ? 'var(--fill-primary-soft)' : 'var(--color-bg)',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <Icon name="upload_file" size={20} color="var(--color-primary)" />
          <div>
            <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-fg-1)' }}>
              {uploadingProgress
                ? t('intake.uploadingProgress', { current: uploadingProgress.current, total: uploadingProgress.total })
                : t('intake.dropPrompt')}
            </div>
            <div style={{ fontSize: 11, color: 'var(--color-fg-3)' }}>{t('intake.dropHint')}</div>
          </div>
        </div>
        <div>
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".xlsx,.csv,.json"
            style={{ display: 'none' }}
            data-testid="intake-file-input"
            aria-label={t('intake.chooseFiles')}
            onChange={e => {
              if (busy) { e.target.value = ''; return; }
              const picked: File[] = e.target.files ? Array.from(e.target.files) : [];
              e.target.value = '';
              void handleFilesSelected(picked);
            }}
          />
          <ActionBtn
            variant="secondary"
            icon={uploadingProgress ? 'progress_activity' : 'folder_open'}
            disabled={busy}
            onClick={() => fileInputRef.current?.click()}
          >
            {t('intake.chooseFiles')}
          </ActionBtn>
        </div>
      </div>

      {/* Quiet latest committed run summary when idle */}
      {!batch && latestRun && !commitSuccess && (
        <div
          data-testid="intake-latest-run"
          style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', fontSize: 11, color: 'var(--color-fg-3)' }}
        >
          <Icon name="history" size={14} color="var(--color-fg-4)" />
          <span>
            {t('intake.latestRunSummary', {
              month: latestRun.target_month,
              count: latestRun.file_count,
              passed: latestRun.pass_count,
              warned: latestRun.warn_count,
              date: formatLocalTimestamp(latestRun.committed_at, lang),
            })}
          </span>
        </div>
      )}

      {/* Commit success notice */}
      {commitSuccess && (
        <Notice
          tone="success"
          action={(
            <Link
              to="/compass?tab=monthly-check"
              data-testid="intake-open-monthly-check-link"
              style={{ fontSize: 11, fontWeight: 700, color: 'var(--color-primary)', textDecoration: 'none', whiteSpace: 'nowrap' }}
            >
              {t('intake.openMonthlyCheck')}
            </Link>
          )}
        >
          {commitSuccess.sync_started_at
            ? t('intake.commitSuccessWithSync', { count: commitSuccess.committed_files.length, month: commitSuccess.target_month })
            : commitSuccess.sync_skipped_reason === 'sync_in_progress'
              ? t('intake.commitSuccessSyncSkipped', { count: commitSuccess.committed_files.length, month: commitSuccess.target_month })
              : t('intake.commitSuccess', { count: commitSuccess.committed_files.length, month: commitSuccess.target_month })}
        </Notice>
      )}

      <IntakeStagedList
        files={stagedFiles}
        idPrefix={monthInputId}
        disabled={busy}
        onOverride={(f, v) => void handleOverride(f, v)}
        onRemove={id => void handleRemoveFile(id)}
      />

      {report && (
        <PreflightReportPanel
          report={report}
          stagedFiles={stagedFiles}
          busy={busy}
          onApplyRename={(fileId, suggested) => void handleApplyRename(fileId, suggested)}
        />
      )}

      <IntakeCommitBar
        batch={batch}
        report={report}
        ackWarnings={ackWarnings}
        triggerSync={triggerSync}
        busy={busy}
        committing={committing}
        actionError={actionError}
        onAckChange={setAckWarnings}
        onSyncChange={setTriggerSync}
        onCommit={() => void handleCommit()}
        onReset={handleReset}
      />
    </div>
  );
}
