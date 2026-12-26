/** API client for Month-End Intake Desk (P13) and per-source freshness settings (A4). */
import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import { API_BASE } from './base';
import type { TypedNumber } from '../../../components/valuation/d1Types';
import {
  IntakeApiError,
  type IntakeBatch,
  type IntakeBatchRun,
  type IntakeCommitResult,
  type IntakeErrorPayload,
  type PreflightReport,
  type SourceFreshnessResult,
} from '../../../components/intake/intakeTypes';

async function parseIntakeError(res: Response, fallback: string): Promise<IntakeApiError> {
  try {
    const body = (await res.json()) as {
      error?: IntakeErrorPayload;
      detail?: string | { message?: string };
    };
    if (body?.error) {
      const msg = body.error.message || fallback;
      return new IntakeApiError(msg, res.status, body.error);
    }
    if (typeof body?.detail === 'string' && body.detail) {
      return new IntakeApiError(body.detail, res.status);
    }
    if (body?.detail && typeof body.detail === 'object' && body.detail.message) {
      return new IntakeApiError(body.detail.message, res.status);
    }
  } catch {
    // Non-JSON body
  }
  return new IntakeApiError(fallback, res.status);
}

export const intakeApi = {
  createIntakeBatch: async (target_month?: string | null): Promise<IntakeBatch> => {
    const body = target_month !== undefined ? JSON.stringify({ target_month }) : undefined;
    const res = await authFetch(`${API_BASE}/intake/batches`, {
      method: 'POST',
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body,
    });
    if (!res.ok) throw await parseIntakeError(res, i18n.t('errors:intake.createBatch'));
    return res.json();
  },

  uploadIntakeFile: async (batchId: string, file: File): Promise<IntakeBatch> => {
    const formData = new FormData();
    formData.append('file', file);
    const res = await authFetch(`${API_BASE}/intake/batches/${encodeURIComponent(batchId)}/files`, {
      method: 'POST',
      body: formData,
    });
    if (!res.ok) throw await parseIntakeError(res, i18n.t('errors:intake.uploadFile'));
    return res.json();
  },

  overrideIntakeFile: async (
    batchId: string,
    fileId: string,
    payload: { reader_key?: string; role?: string; commit_filename?: string },
  ): Promise<IntakeBatch> => {
    const res = await authFetch(
      `${API_BASE}/intake/batches/${encodeURIComponent(batchId)}/files/${encodeURIComponent(fileId)}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    );
    if (!res.ok) throw await parseIntakeError(res, i18n.t('errors:intake.overrideFile'));
    return res.json();
  },

  deleteIntakeFile: async (batchId: string, fileId: string): Promise<IntakeBatch> => {
    const res = await authFetch(
      `${API_BASE}/intake/batches/${encodeURIComponent(batchId)}/files/${encodeURIComponent(fileId)}`,
      { method: 'DELETE' },
    );
    if (!res.ok) throw await parseIntakeError(res, i18n.t('errors:intake.deleteFile'));
    return res.json();
  },

  validateIntakeBatch: async (
    batchId: string,
    target_month?: string | null,
  ): Promise<PreflightReport> => {
    const body = target_month !== undefined ? JSON.stringify({ target_month }) : undefined;
    const res = await authFetch(`${API_BASE}/intake/batches/${encodeURIComponent(batchId)}/validate`, {
      method: 'POST',
      headers: body ? { 'Content-Type': 'application/json' } : {},
      body,
    });
    if (!res.ok) throw await parseIntakeError(res, i18n.t('errors:intake.validateBatch'));
    return res.json();
  },

  commitIntakeBatch: async (
    batchId: string,
    payload: { acknowledge_warnings: boolean; trigger_sync: boolean; target_month?: string | null },
  ): Promise<IntakeCommitResult> => {
    const res = await authFetch(`${API_BASE}/intake/batches/${encodeURIComponent(batchId)}/commit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseIntakeError(res, i18n.t('errors:intake.commitBatch'));
    return res.json();
  },

  getLatestIntakeRun: async (): Promise<{ latest: IntakeBatchRun | null }> => {
    const res = await authFetch(`${API_BASE}/intake/latest`);
    if (!res.ok) throw await parseIntakeError(res, i18n.t('errors:intake.loadLatest'));
    return res.json();
  },

  updateSourceFreshness: async (
    reader: string,
    payload: { threshold_days: TypedNumber; exempt: boolean },
  ): Promise<SourceFreshnessResult> => {
    const res = await authFetch(`${API_BASE}/settings/sources/${encodeURIComponent(reader)}/freshness`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseIntakeError(res, i18n.t('errors:intake.saveFreshness'));
    return res.json();
  },
};
