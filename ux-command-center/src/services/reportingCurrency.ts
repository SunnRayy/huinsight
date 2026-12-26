// Reporting-currency request parameter (docs/api-specs/reporting-currency.md A4).
// Plain module, no React. CurrencyProvider calls setRequestCurrency after the settings GET and after each
// successful PUT (use-money.md U3.1), so every /api/ request carries `currency=`. Before the GET answers
// the store is null and the backend resolves the stored profile (NULL -> CNY).
export type ReportingCurrency = 'CNY' | 'USD';

let _requestCurrency: ReportingCurrency | null = null;

export function getRequestCurrency(): ReportingCurrency | null {
  return _requestCurrency;
}

export function setRequestCurrency(c: ReportingCurrency | null): void {
  _requestCurrency = c;
}

function currentOrigin(): string {
  try {
    return window.location.origin;
  } catch {
    return '';
  }
}

/** Append `currency=<code>` to an /api/ URL of this origin. Pure given the store. */
export function withCurrencyParam<T extends RequestInfo | URL>(input: T): T | string | URL {
  const code = getRequestCurrency();
  if (code === null) return input;
  const isUrl = typeof URL !== 'undefined' && input instanceof URL;
  if (typeof input !== 'string' && !isUrl) return input; // Request objects stay untouched
  const raw = isUrl ? (input as URL).toString() : (input as string);

  let relative = raw.startsWith('/') && !raw.startsWith('//');
  let rest = raw;
  if (!relative) {
    const origin = currentOrigin();
    if (!origin || !raw.startsWith(`${origin}/`)) return input; // another origin
    rest = raw.slice(origin.length);
    relative = true;
  }
  if (!rest.startsWith('/api/')) return input;

  const hashAt = rest.indexOf('#');
  const hash = hashAt >= 0 ? rest.slice(hashAt) : '';
  const beforeHash = hashAt >= 0 ? rest.slice(0, hashAt) : rest;
  const queryAt = beforeHash.indexOf('?');
  const query = queryAt >= 0 ? beforeHash.slice(queryAt + 1) : '';
  if (new URLSearchParams(query).has('currency')) return input; // explicit caller wins

  const joined = `${beforeHash}${queryAt >= 0 ? '&' : '?'}currency=${code}${hash}`;
  if (isUrl) return new URL(joined, currentOrigin() || undefined);
  return raw.startsWith('/') ? joined : `${currentOrigin()}${joined}`;
}
