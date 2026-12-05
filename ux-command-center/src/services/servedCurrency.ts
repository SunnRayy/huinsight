// Served currency of an API response (docs/api-specs/use-money.md U1). Plain module, no React.
// A response says which currency its money figures are in (headers first, body second);
// the API functions tag the data they return, a page reads `servedOf(data)` right after the await.
// Nothing here converts: the frontend never divides or multiplies by a rate.
import { getRequestCurrency } from './reportingCurrency';

export type ServedReason = null | 'endpoint_not_converted' | 'rate_unavailable' | 'cny_by_design';

export interface Served {
  currency: 'CNY' | 'USD';
  fxRate: number | null;
  fxAsOf: string | null;
  fxBasis: string | null;
  requested: 'CNY' | 'USD' | null;
  reason: ServedReason;
  known: boolean;
}

export const CNY_UNKNOWN: Served = {
  currency: 'CNY', fxRate: null, fxAsOf: null, fxBasis: null, requested: null, reason: null, known: false,
};
export const STORED_CNY: Served = {
  currency: 'CNY', fxRate: null, fxAsOf: null, fxBasis: null, requested: null, reason: 'cny_by_design', known: true,
};

// Tag by identity, never a property on the data: bodies keep their shape (JSON, toEqual unaffected).
// A copy ([...a], {...o}, .map) loses the tag; read servedOf() right after the await.
const viteEnv = (): { DEV?: boolean; MODE?: string } | undefined => (import.meta as unknown as { env?: { DEV?: boolean; MODE?: string } }).env;

const tags = new WeakMap<object, Served>();
const warned = new Set<string>();

const asCode = (v: unknown): 'CNY' | 'USD' | null => (v === 'CNY' || v === 'USD' ? v : null);
const asNum = (v: unknown): number | null => {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};
const asStr = (v: unknown): string | null => (typeof v === 'string' && v ? v : null);

function header(res: Response, name: string): string | null {
  try {
    return res?.headers?.get?.(name) ?? null;
  } catch {
    return null;
  }
}

/** Build the Served of a response: header first, body `reporting_currency` second, else CNY_UNKNOWN. */
function servedFrom(res: Response, data: unknown): Served {
  const body = data && typeof data === 'object' && !Array.isArray(data) ? (data as Record<string, any>) : null;
  const meta = body && typeof body.currency_meta === 'object' && body.currency_meta ? body.currency_meta : null;
  const currency = asCode(header(res, 'X-Reporting-Currency')) ?? asCode(body?.reporting_currency);
  if (!currency) return { ...CNY_UNKNOWN, requested: getRequestCurrency() };
  return {
    currency,
    fxRate: asNum(header(res, 'X-FX-Rate')) ?? asNum(body?.fx_rate),
    fxAsOf: asStr(header(res, 'X-FX-As-Of')) ?? asStr(body?.fx_as_of),
    fxBasis: asStr(meta?.fx_basis),
    requested: getRequestCurrency() ?? asCode(meta?.requested),
    reason: (asStr(meta?.reason) as ServedReason) ?? null,
    known: true,
  };
}

/** Tag `data` (object or array) with the served currency of `res`; returns `data` itself. */
export function withServed<T>(res: Response, data: T): T {
  if (data !== null && typeof data === 'object') tags.set(data as object, servedFrom(res, data));
  return data;
}

export async function readServed<T>(res: Response): Promise<T> {
  return withServed(res, (await res.json()) as T);
}

/** The tag of `data`, or CNY_UNKNOWN (one dev-only warning per call site when a tag is missing). */
export function servedOf(data: unknown): Served {
  const tag = data !== null && typeof data === 'object' ? tags.get(data as object) : undefined;
  if (tag) return tag;
  if (viteEnv()?.DEV && viteEnv()?.MODE !== 'test' && data !== null && data !== undefined && !(Array.isArray(data) && data.length === 0)) {
    const site = (new Error().stack ?? '').split('\n')[2]?.trim() ?? 'unknown';
    if (!warned.has(site)) {
      warned.add(site);
      console.warn(`servedOf: value has no served-currency tag (${site}); assuming CNY`);
    }
  }
  return CNY_UNKNOWN;
}

/** Both known and in the same currency: arithmetic across the two responses is allowed (U1.2). */
export function sameServed(a: Served, b: Served): boolean {
  return a.known && b.known && a.currency === b.currency;
}

/**
 * Same currency, an untagged response counting as CNY (what a test mock or a non-envelope route
 * carries). The stricter `sameServed` is for places that must know the envelope was seen.
 */
export function sameCurrency(a: Served, b: Served): boolean {
  return a.currency === b.currency;
}

// Months the history route left out because they have no figure in the served currency
// (`X-History-Points-Unknown`, use-money.md U8). Tagged on the array, like the served currency.
const unknownPoints = new WeakMap<object, number>();

export function withUnknownPoints<T extends object>(res: Response, data: T): T {
  const n = Number(header(res, 'X-History-Points-Unknown'));
  if (Number.isFinite(n) && n > 0) unknownPoints.set(data, n);
  return data;
}

export function unknownPointsOf(data: unknown): number {
  return data !== null && typeof data === 'object' ? unknownPoints.get(data as object) ?? 0 : 0;
}
