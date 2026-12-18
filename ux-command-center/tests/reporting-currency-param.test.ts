import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setRequestCurrency, withCurrencyParam } from '../src/services/reportingCurrency';
import { authFetch, createAuthSSE } from '../src/services/authFetch';

describe('withCurrencyParam', () => {
  afterEach(() => setRequestCurrency(null));

  it('leaves the URL unchanged when the store is null', () => {
    expect(withCurrencyParam('/api/x')).toBe('/api/x');
  });

  it('appends currency to /api/ paths', () => {
    setRequestCurrency('USD');
    expect(withCurrencyParam('/api/x')).toBe('/api/x?currency=USD');
    expect(withCurrencyParam('/api/x?y=1')).toBe('/api/x?y=1&currency=USD');
  });

  it('keeps the hash', () => {
    setRequestCurrency('USD');
    expect(withCurrencyParam('/api/x?a=1#h')).toBe('/api/x?a=1&currency=USD#h');
  });

  it('an explicit currency parameter wins', () => {
    setRequestCurrency('USD');
    expect(withCurrencyParam('/api/x?currency=CNY')).toBe('/api/x?currency=CNY');
  });

  it('ignores other origins, non-api paths and Request objects', () => {
    setRequestCurrency('USD');
    expect(withCurrencyParam('https://other.example/api/x')).toBe('https://other.example/api/x');
    expect(withCurrencyParam('/assets/x')).toBe('/assets/x');
    const req = new Request('http://localhost/api/x');
    expect(withCurrencyParam(req)).toBe(req);
  });

  it('rewrites a same-origin absolute URL and a URL object', () => {
    setRequestCurrency('USD');
    const o = window.location.origin;
    expect(withCurrencyParam(`${o}/api/x`)).toBe(`${o}/api/x?currency=USD`);
    expect(String(withCurrencyParam(new URL(`${o}/api/x`)))).toBe(`${o}/api/x?currency=USD`);
  });
});

describe('authFetch and createAuthSSE', () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    fetchMock.mockReset();
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ ticket: 'T' }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    window.fetch = fetchMock as unknown as typeof window.fetch;
    setRequestCurrency('USD');
  });
  afterEach(() => {
    setRequestCurrency(null);
    vi.unstubAllGlobals();
  });

  it('passes the rewritten URL and the original init (FormData intact)', async () => {
    const body = new FormData();
    body.append('f', 'v');
    await authFetch('/api/upload', { method: 'POST', body });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/upload?currency=USD');
    expect(init.method).toBe('POST');
    expect(init.body).toBe(body);
  });

  it('createAuthSSE opens ?ticket=T&currency=USD', async () => {
    const urls: string[] = [];
    class FakeES {
      constructor(u: string) { urls.push(u); }
    }
    vi.stubGlobal('EventSource', FakeES);
    await createAuthSSE('/api/sync/stream');
    expect(urls[0]).toBe('/api/sync/stream?ticket=T&currency=USD');
    expect(fetchMock.mock.calls[0][0]).toBe('/api/sync/stream-ticket?currency=USD');
  });
});
