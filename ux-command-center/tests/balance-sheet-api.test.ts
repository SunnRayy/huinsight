import { afterEach, describe, expect, it, vi } from 'vitest';
import { BalanceSheetAPI } from '../src/services/api';

describe('BalanceSheetAPI', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('uses 72 months as default history limit', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ snapshots: [] }),
    });
    vi.stubGlobal('fetch', fetchMock);

    await BalanceSheetAPI.getHistory();

    // Requests go through authFetch, which always passes an init with headers.
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe('/api/balance-sheet/history?limit=72');
  });
});
