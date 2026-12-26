import i18n from '../../i18n';

export const API_BASE = '/api';

/** Error code the AI-advisor routes return when no LLM API key is configured. */
export const LLM_NOT_CONFIGURED = 'llm_not_configured';

/**
 * The response itself when it succeeded; an Error with the server's reason when it did not (B60).
 * `fetch` resolves on HTTP 4xx/5xx, so without this check an error body is handed to the page as data
 * and the page's `catch` never runs.
 */
export async function ensureOk(res: Response): Promise<Response> {
  if (res.ok === false) throw new Error(await safeReadError(res, `HTTP ${res.status}`));
  return res;
}

export async function safeReadError(res: Response, fallback: string): Promise<string> {
  try {
    const data = await res.json();
    // Rule 12 envelope: {"error": {"code", "message"}}; FastAPI default: {"detail"}.
    const envelope = (data as { error?: { code?: string; message?: string } }).error;
    if (envelope?.code === LLM_NOT_CONFIGURED) return i18n.t('errors:aiAdvisor.llmNotConfigured');
    const detail = (data as { detail?: unknown }).detail;
    if (typeof detail === 'string' && detail) return detail;
    return envelope?.message || fallback;
  } catch {
    return fallback;
  }
}
