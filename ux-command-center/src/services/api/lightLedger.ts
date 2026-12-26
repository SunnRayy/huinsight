/** API client for Phase 1D Light Web Ledger (docs/api-specs/light-web-ledger.md §5). */
import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import { readServed } from '../servedCurrency';
import { API_BASE } from './base';
import {
  LightLedgerApiError,
  type ArchiveScope,
  type AuthorityStatusResponse,
  type LedgerSourceSystem,
  type LightLedgerErrorPayload,
  type ManualFlowDeleteResult,
  type ManualFlowsResponse,
  type ManualFlowWritePayload,
  type ManualFlowWriteResult,
  type SourceAuthorityStatus,
  type WebLedgerEntry,
  type WebLedgerEntryDeleteResult,
  type WebLedgerEntryPayload,
  type WebLedgerEntryWriteResult,
} from '../../../components/light-ledger/lightLedgerTypes';

function localizedLedgerCode(code: string | undefined): string | null {
  if (!code) return null;
  const key = `errors:lightLedger.codes.${code}`;
  return i18n.exists(key) ? i18n.t(key) : null;
}

async function parseLedgerError(res: Response, fallback: string): Promise<LightLedgerApiError> {
  try {
    const body = (await res.json()) as {
      error?: LightLedgerErrorPayload;
      detail?: string | { code?: string; message?: string };
    };
    if (body?.error) {
      const msg = localizedLedgerCode(body.error.code) || body.error.message || fallback;
      return new LightLedgerApiError(msg, res.status, body.error);
    }
    if (typeof body?.detail === 'string' && body.detail) {
      return new LightLedgerApiError(localizedLedgerCode(body.detail) || body.detail, res.status);
    }
    if (body?.detail && typeof body.detail === 'object') {
      const msg = localizedLedgerCode(body.detail.code) || body.detail.message;
      if (msg) return new LightLedgerApiError(msg, res.status);
    }
  } catch {
    // Non-JSON error body
  }
  return new LightLedgerApiError(fallback, res.status);
}

function filenameFromDisposition(header: string | null, scope: ArchiveScope): string {
  if (header) {
    const match = /filename\*?=(?:UTF-8'')?"?([^";\r\n]+)"?/i.exec(header);
    if (match?.[1]) {
      try {
        return decodeURIComponent(match[1].trim());
      } catch {
        return match[1].trim();
      }
    }
  }
  const stamp = new Date().toISOString().slice(0, 10).replace(/-/g, '');
  const prefix: Record<ArchiveScope, string> = {
    all: 'Huinsight_Ledger_Archive',
    gold: 'Gold_transactions_archive',
    rsu: 'RSU_transactions_archive',
    manual_flows: 'Manual_Asset_Flows_archive',
  };
  return `${prefix[scope]}_${stamp}.xlsx`;
}

export const lightLedgerApi = {
  getManualFlows: async (assetId?: string): Promise<ManualFlowsResponse> => {
    const qs = assetId ? `?asset_id=${encodeURIComponent(assetId)}` : '';
    const res = await authFetch(`${API_BASE}/light-ledger/manual-flows${qs}`);
    if (!res.ok) throw await parseLedgerError(res, i18n.t('errors:lightLedger.loadFlows'));
    return readServed<ManualFlowsResponse>(res);
  },

  createManualFlow: async (payload: ManualFlowWritePayload): Promise<ManualFlowWriteResult> => {
    const res = await authFetch(`${API_BASE}/light-ledger/manual-flows`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseLedgerError(res, i18n.t('errors:lightLedger.saveFlow'));
    return res.json();
  },

  updateManualFlow: async (flowId: number, payload: ManualFlowWritePayload): Promise<ManualFlowWriteResult> => {
    const res = await authFetch(`${API_BASE}/light-ledger/manual-flows/${encodeURIComponent(String(flowId))}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseLedgerError(res, i18n.t('errors:lightLedger.saveFlow'));
    return res.json();
  },

  deleteManualFlow: async (flowId: number): Promise<ManualFlowDeleteResult> => {
    const res = await authFetch(`${API_BASE}/light-ledger/manual-flows/${encodeURIComponent(String(flowId))}`, {
      method: 'DELETE',
    });
    if (!res.ok) throw await parseLedgerError(res, i18n.t('errors:lightLedger.deleteFlow'));
    return res.json();
  },

  getAuthority: async (): Promise<AuthorityStatusResponse> => {
    const res = await authFetch(`${API_BASE}/light-ledger/authority`);
    if (!res.ok) throw await parseLedgerError(res, i18n.t('errors:lightLedger.loadAuthority'));
    return res.json();
  },

  cutoverSource: async (
    sourceSystem: LedgerSourceSystem,
    payload: { cutover_date: string; note?: string | null; acknowledge_mismatch?: boolean },
  ): Promise<SourceAuthorityStatus> => {
    const res = await authFetch(`${API_BASE}/light-ledger/authority/${encodeURIComponent(sourceSystem)}/cutover`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseLedgerError(res, i18n.t('errors:lightLedger.cutover'));
    return res.json();
  },

  revertSource: async (
    sourceSystem: LedgerSourceSystem,
    payload: { confirm_drop_web_projection?: boolean; note?: string | null } = {},
  ): Promise<SourceAuthorityStatus> => {
    const res = await authFetch(`${API_BASE}/light-ledger/authority/${encodeURIComponent(sourceSystem)}/revert`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseLedgerError(res, i18n.t('errors:lightLedger.revert'));
    return res.json();
  },

  listEntries: async (params?: {
    source_system?: LedgerSourceSystem;
    asset_id?: string;
  }): Promise<{ entries: WebLedgerEntry[] }> => {
    const search = new URLSearchParams();
    if (params?.source_system) search.set('source_system', params.source_system);
    if (params?.asset_id) search.set('asset_id', params.asset_id);
    const qs = search.toString() ? `?${search.toString()}` : '';
    const res = await authFetch(`${API_BASE}/light-ledger/entries${qs}`);
    if (!res.ok) throw await parseLedgerError(res, i18n.t('errors:lightLedger.loadEntries'));
    return res.json();
  },

  createEntry: async (payload: WebLedgerEntryPayload): Promise<WebLedgerEntryWriteResult> => {
    const res = await authFetch(`${API_BASE}/light-ledger/entries`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseLedgerError(res, i18n.t('errors:lightLedger.saveEntry'));
    return res.json();
  },

  updateEntry: async (entryId: number, payload: WebLedgerEntryPayload): Promise<WebLedgerEntryWriteResult> => {
    const res = await authFetch(`${API_BASE}/light-ledger/entries/${encodeURIComponent(String(entryId))}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw await parseLedgerError(res, i18n.t('errors:lightLedger.saveEntry'));
    return res.json();
  },

  deleteEntry: async (entryId: number): Promise<WebLedgerEntryDeleteResult> => {
    const res = await authFetch(`${API_BASE}/light-ledger/entries/${encodeURIComponent(String(entryId))}`, {
      method: 'DELETE',
    });
    if (!res.ok) throw await parseLedgerError(res, i18n.t('errors:lightLedger.deleteEntry'));
    return res.json();
  },

  downloadArchiveWorkbook: async (scope: ArchiveScope = 'all'): Promise<string> => {
    const res = await authFetch(`${API_BASE}/light-ledger/export?scope=${encodeURIComponent(scope)}`);
    if (!res.ok) throw await parseLedgerError(res, i18n.t('errors:lightLedger.exportArchive'));
    const filename = filenameFromDisposition(res.headers?.get?.('Content-Disposition') ?? null, scope);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    try {
      document.body.appendChild(a);
      a.click();
    } finally {
      a.remove();
      URL.revokeObjectURL(url);
    }
    return filename;
  },
};
