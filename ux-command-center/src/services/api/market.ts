import i18n from '../../i18n';
import { authFetch } from '../authFetch';
import { readServed } from '../servedCurrency';
import { API_BASE, safeReadError } from './base';
import type {
    SentimentResponse,
    SyncAuditSummary, SyncAuditDetail, IntegrityStatus, OnDemandAuditResult,
} from './types';

export type FxPair = 'USDCNY' | 'HKDCNY';
export type FxChangeBasis = '1m' | 'ytd' | '1y';

export interface FxRateChange {
    /** YYYY-MM-DD of the earlier row actually used. */
    from_date: string;
    from_rate: number;
    change: number;
    /** (rate / from_rate − 1) × 100; negative = the foreign currency fell. */
    change_pct: number;
}

/** GET /market/fx-rate — docs/api-specs/fx-rate.md A6. */
export interface FxRateResponse {
    /** Display form: "USD/CNY" or "HKD/CNY". */
    pair: string;
    pair_code: FxPair;
    /** CNY per unit, newest stored row; null when no row exists (never a fallback). */
    rate: number | null;
    /** YYYY-MM-DD of the row used, or null. */
    as_of: string | null;
    source: string | null;
    is_live: boolean | null;
    age_days: number | null;
    /** rate is null or age_days > 5. */
    stale: boolean;
    reason: 'no_rate_stored' | null;
    changes: Record<FxChangeBasis, FxRateChange | null>;
}

export const FxRateAPI = {
    /** Fetch today's stored USD/CNY rate (display-only conversion in Phase 1). */
    get: async (): Promise<FxRateResponse> => {
        const res = await authFetch(`${API_BASE}/market/fx-rate`);
        if (!res.ok) throw new Error(i18n.t('errors:market.fxRate'));
        return res.json();
    },
};

export const SentimentAPI = {
    getCached: async (): Promise<SentimentResponse> => {
        const res = await authFetch(`${API_BASE}/market/sentiment`);
        if (!res.ok) throw new Error(i18n.t('errors:market.fetchSentiment'));
        return res.json();
    },
    refresh: async (): Promise<SentimentResponse> => {
        const res = await authFetch(`${API_BASE}/market/sentiment/refresh`, { method: 'POST' });
        if (!res.ok) throw new Error(i18n.t('errors:market.refreshSentiment'));
        return res.json();
    },
    /** Diagnostics: which external keys are configured (server-side names only, no values). */
    diagnostics: async (): Promise<{ keys_configured: string[]; keys_missing: string[] }> => {
        const res = await authFetch(`${API_BASE}/market/sentiment/diagnostics`);
        if (!res.ok) return { keys_configured: [], keys_missing: [] };
        return res.json();
    }
};

export type ScenarioPackId =
    | 'monthly_check'
    | 'quarterly_north_star'
    | 'single_asset_decision'
    | 'risk_verification'
    | 'full';

export type ExportLanguage = 'en' | 'zh-CN';

export interface ScenarioPackDescriptor {
    id: ScenarioPackId;
    requires_asset_id: boolean;
    default_filename_prefix: string;
    section_keys: string[];
}

export interface ScenarioCandidateAsset {
    asset_id: string;
    display_name: string;
    asset_class: string | null;
    asset_class_cn: string | null;
    is_held: boolean;
    has_thesis: boolean;
    has_anchor: boolean;
}

export interface ScenarioPackCatalogResponse {
    packs: ScenarioPackDescriptor[];
    candidate_assets: ScenarioCandidateAsset[];
}

export interface ExportAiContextOptions {
    pack?: ScenarioPackId;
    assetId?: string;
    language?: ExportLanguage;
}

export interface FetchedScenarioPack {
    markdown: string;
    filename: string;
    pack: ScenarioPackId;
    reportingCurrency: string | null;
    contentLanguage: string | null;
}

const VALID_PACK_IDS: ReadonlySet<string> = new Set<ScenarioPackId>([
    'monthly_check',
    'quarterly_north_star',
    'single_asset_decision',
    'risk_verification',
    'full',
]);

function isScenarioPackId(value: string | null | undefined): value is ScenarioPackId {
    return typeof value === 'string' && VALID_PACK_IDS.has(value);
}

function safeAssetFilenameSlug(assetId: string | undefined): string {
    const slug = (assetId ?? '')
        .replace(/[^A-Za-z0-9._-]+/g, '_')
        .replace(/^[._-]+|[._-]+$/g, '')
        .slice(0, 64);
    return slug || 'asset';
}

function buildFallbackFilename(options?: ExportAiContextOptions): string {
    const ymd = new Date().toISOString().slice(0, 10).replace(/-/g, '');
    const pack = options?.pack ?? 'full';
    switch (pack) {
        case 'monthly_check':
            return `Huinsight_Monthly_Check_Pack_${ymd}.md`;
        case 'quarterly_north_star':
            return `Huinsight_Quarterly_North_Star_Pack_${ymd}.md`;
        case 'single_asset_decision':
            return `Huinsight_Single_Asset_${safeAssetFilenameSlug(options?.assetId)}_${ymd}.md`;
        case 'risk_verification':
            return `Huinsight_Risk_Verification_Pack_${ymd}.md`;
        case 'full':
        default:
            return `Personal_Investment_Analysis_Context_${ymd}.md`;
    }
}

export function parseContentDispositionFilename(
    disposition: string | null | undefined,
    options?: ExportAiContextOptions,
): string {
    if (disposition) {
        const starMatch = /filename\*\s*=\s*UTF-8''([^;\r\n]+)/i.exec(disposition);
        if (starMatch?.[1]) {
            try {
                const decoded = decodeURIComponent(starMatch[1].trim()).replace(/^.*[/\\]/, '').trim();
                if (decoded) return decoded;
            } catch {
                // Fall through to standard filename parameter
            }
        }
        const match = /filename\s*=\s*"?([^";\r\n]+)"?/i.exec(disposition);
        const candidate = match?.[1]?.trim().replace(/^.*[/\\]/, '').trim();
        if (candidate) return candidate;
    }
    return buildFallbackFilename(options);
}

function buildExportAiContextUrl(options?: ExportAiContextOptions): string {
    if (!options) return `${API_BASE}/export/ai-context`;
    const params = new URLSearchParams();
    if (options.pack) params.set('pack', options.pack);
    if (options.assetId) params.set('asset_id', options.assetId);
    if (options.language) params.set('language', options.language);
    const qs = params.toString();
    return qs ? `${API_BASE}/export/ai-context?${qs}` : `${API_BASE}/export/ai-context`;
}

function triggerBlobDownload(blob: Blob, filename: string): void {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
}

export const ExportAPI = {
    listScenarioPacks: async (): Promise<ScenarioPackCatalogResponse> => {
        const res = await authFetch(`${API_BASE}/export/scenario-packs`);
        if (!res.ok) throw new Error(await safeReadError(res, i18n.t('errors:market.scenarioPacksLoad')));
        return res.json();
    },
    getScenarioPacks: async (): Promise<ScenarioPackCatalogResponse> => {
        return ExportAPI.listScenarioPacks();
    },
    fetchScenarioPack: async (options?: ExportAiContextOptions): Promise<FetchedScenarioPack> => {
        const response = await authFetch(buildExportAiContextUrl(options));
        if (!response.ok) throw new Error(await safeReadError(response, i18n.t('errors:market.exportAiContext')));
        const markdown = await response.text();
        const disposition = response.headers?.get?.('Content-Disposition') ?? null;
        const filename = parseContentDispositionFilename(disposition, options);
        const rawPack = response.headers?.get?.('X-Scenario-Pack');
        const pack: ScenarioPackId = isScenarioPackId(rawPack) ? rawPack : (options?.pack ?? 'full');
        const reportingCurrency = response.headers?.get?.('X-Reporting-Currency') ?? null;
        const contentLanguage = response.headers?.get?.('X-Content-Language') ?? null;
        return { markdown, filename, pack, reportingCurrency, contentLanguage };
    },
    fetchAiContextMarkdown: async (options?: ExportAiContextOptions): Promise<string> => {
        const res = await ExportAPI.fetchScenarioPack(options);
        return res.markdown;
    },
    downloadScenarioPack: async (options?: ExportAiContextOptions): Promise<string> => {
        const response = await authFetch(buildExportAiContextUrl(options));
        if (!response.ok) throw new Error(await safeReadError(response, i18n.t('errors:market.exportAiContext')));
        const filename = parseContentDispositionFilename(response.headers?.get?.('Content-Disposition'), options);
        const blob = await response.blob();
        triggerBlobDownload(blob, filename);
        return filename;
    },
    downloadAiContext: async (options?: ExportAiContextOptions): Promise<void> => {
        await ExportAPI.downloadScenarioPack(options);
    },
};

export const AuditAPI = {
    getReports: async (limit = 20): Promise<{ reports: SyncAuditSummary[]; total: number }> => {
        const res = await authFetch(`${API_BASE}/audit/v2/reports?limit=${limit}`);
        if (!res.ok) throw new Error(i18n.t('errors:market.auditReports'));
        return readServed(res);
    },
    getReportDetail: async (id: string): Promise<SyncAuditDetail> => {
        const res = await authFetch(`${API_BASE}/audit/v2/reports/${id}`);
        if (!res.ok) throw new Error(i18n.t('errors:market.auditReportDetail'));
        return readServed(res);
    },
    getIntegrity: async (): Promise<IntegrityStatus> => {
        const res = await authFetch(`${API_BASE}/audit/v2/integrity`);
        if (!res.ok) throw new Error(i18n.t('errors:market.integrityChecks'));
        return readServed(res);
    },
    runOnDemandAudit: async (): Promise<OnDemandAuditResult> => {
        const res = await authFetch(`${API_BASE}/audit/v2/on-demand`, { method: 'POST' });
        if (!res.ok) throw new Error(i18n.t('errors:market.onDemandAudit'));
        return readServed(res);
    },
    getLatest: async (): Promise<SyncAuditSummary | null> => {
        const res = await authFetch(`${API_BASE}/audit/v2/latest`);
        if (!res.ok) return null;
        return readServed(res);
    },
};
