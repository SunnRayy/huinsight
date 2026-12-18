/**
 * servedCurrency (use-money.md U1): how a page learns the currency a response was served in.
 * Synthetic bodies and headers only; no network.
 */
import { afterEach, describe, expect, it } from 'vitest';
import {
  CNY_UNKNOWN, STORED_CNY, readServed, sameCurrency, sameServed, servedOf, unknownPointsOf, withServed, withUnknownPoints,
} from '../src/services/servedCurrency';
import { setRequestCurrency } from '../src/services/reportingCurrency';

const res = (body: unknown, headers: Record<string, string> = {}): Response =>
  ({ headers: new Headers(headers), json: async () => body }) as unknown as Response;

afterEach(() => setRequestCurrency(null));

describe('servedOf', () => {
  it('reads the header first, the body second', () => {
    const data = withServed(res({ reporting_currency: 'CNY', fx_rate: 7 }, { 'X-Reporting-Currency': 'USD', 'X-FX-Rate': '6.9', 'X-FX-As-Of': '2026-11-20' }), { reporting_currency: 'CNY', fx_rate: 7 });
    const s = servedOf(data);
    expect(s.currency).toBe('USD');
    expect(s.fxRate).toBe(6.9);
    expect(s.fxAsOf).toBe('2026-11-20');
    expect(s.known).toBe(true);
  });

  it('falls back to the body envelope, with reason and fx_basis from currency_meta', async () => {
    const body = { reporting_currency: 'CNY', fx_rate: null, currency_meta: { reason: 'rate_unavailable', fx_basis: 'config_fallback', requested: 'USD' } };
    const s = servedOf(await readServed(res(body)));
    expect(s).toMatchObject({ currency: 'CNY', reason: 'rate_unavailable', fxBasis: 'config_fallback', requested: 'USD', known: true });
  });

  it('tags an array body from the headers alone (arrays carry no envelope)', async () => {
    const rows = await readServed<number[]>(res([1, 2], { 'X-Reporting-Currency': 'USD' }));
    expect(servedOf(rows).currency).toBe('USD');
    expect(rows).toEqual([1, 2]); // the data keeps its shape: a WeakMap tag, not a property
    expect(Object.keys(rows)).toEqual(['0', '1']);
  });

  it('an untagged value, null and a primitive are CNY_UNKNOWN', () => {
    expect(servedOf({ a: 1 })).toBe(CNY_UNKNOWN);
    expect(servedOf(null)).toBe(CNY_UNKNOWN);
    expect(servedOf(5)).toBe(CNY_UNKNOWN);
    expect(withServed(res(null, { 'X-Reporting-Currency': 'USD' }), null)).toBeNull();
  });

  it('a response without any envelope is unknown', async () => {
    expect(servedOf(await readServed(res({ net_worth: 1 }))).known).toBe(false);
  });

  it('a copy loses the tag; a repacked object tagged by the API function keeps it', async () => {
    const rows = await readServed<number[]>(res([3, 1], { 'X-Reporting-Currency': 'USD' }));
    expect(servedOf([...rows]).known).toBe(false);
    expect(servedOf(rows.map((v) => v)).known).toBe(false);
    const repacked = withServed(res([], { 'X-Reporting-Currency': 'USD' }), { rows: [...rows], meta: null });
    expect(servedOf(repacked).currency).toBe('USD');
  });

  it('records the requested currency of the request', async () => {
    setRequestCurrency('USD');
    const s = servedOf(await readServed(res({ reporting_currency: 'CNY' }, { 'X-Reporting-Currency': 'CNY' })));
    expect(s.requested).toBe('USD');
    expect(s.currency).toBe('CNY');
  });

  it('ignores a bad header value', async () => {
    expect(servedOf(await readServed(res({}, { 'X-Reporting-Currency': 'EUR' }))).known).toBe(false);
  });
});

describe('comparisons and counts', () => {
  const usd = servedOf(withServed(res({}, { 'X-Reporting-Currency': 'USD' }), {}));
  const cny = servedOf(withServed(res({}, { 'X-Reporting-Currency': 'CNY' }), {}));

  it('sameServed needs both known and equal', () => {
    expect(sameServed(usd, usd)).toBe(true);
    expect(sameServed(usd, cny)).toBe(false);
    expect(sameServed(cny, CNY_UNKNOWN)).toBe(false);
  });

  it('sameCurrency treats an untagged response as CNY', () => {
    expect(sameCurrency(cny, CNY_UNKNOWN)).toBe(true);
    expect(sameCurrency(usd, CNY_UNKNOWN)).toBe(false);
  });

  it('STORED_CNY is CNY by design', () => {
    expect(STORED_CNY).toMatchObject({ currency: 'CNY', reason: 'cny_by_design', known: true });
  });

  it('counts the months the history route left out', () => {
    const rows = withUnknownPoints(res([], { 'X-History-Points-Unknown': '2' }), [{ a: 1 }]);
    expect(unknownPointsOf(rows)).toBe(2);
    expect(unknownPointsOf([])).toBe(0);
    expect(unknownPointsOf(withUnknownPoints(res([]), []))).toBe(0);
  });
});
