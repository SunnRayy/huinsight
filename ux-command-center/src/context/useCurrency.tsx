/**
 * CurrencyContext — the reporting-currency switch (Program DCY WS-6, docs/api-specs/use-money.md U3).
 *
 * The choice lives on the server (`user_profile.reporting_currency`); the context reads it with
 * GET /settings/reporting-currency and writes it with PUT. Money figures arrive already in the
 * served currency; pages format them with `useMoney` and never convert.
 *
 * After the GET and after each successful PUT the context calls `setRequestCurrency`, so every later request
 * carries `currency=` (reporting-currency.md A4). There is no divide-by-rate helper left (U4).
 *
 * The rate comes from GET /market/fx-rate on provider mount, for the rate note only. There is NO
 * fallback rate (fx-rate.md): when the rate is unknown, `usdCnyRate` is null and USD is disabled.
 */
import React, { createContext, useContext, useState, useEffect, useCallback, useMemo, useRef, ReactNode } from 'react';
import { authFetch } from '../services/authFetch';
import { API_BASE } from '../services/api/base';
import { SettingsAPI } from '../services/api/settings';
import { setRequestCurrency } from '../services/reportingCurrency';

export type ReportingCurrency = 'CNY' | 'USD';

const STORAGE_KEY = 'uis-reporting-currency';

export type RateStatus = 'loading' | 'ok' | 'unavailable';

export interface CurrencyContextType {
  /**
   * The reporting currency of the profile (CNY until the settings GET answers; NULL profile → CNY).
   */
  currency: ReportingCurrency;
  /** Write the choice to the profile (PUT); on success the pages remount (`switchEpoch`). Ignored for USD without a rate. */
  setCurrency: (c: ReportingCurrency) => Promise<void>;
  /** Bumped by every successful switch; `App.tsx` keys the routes on it so every page fetches again. */
  switchEpoch: number;
  /** Message of the last failed switch (state unchanged), else null. */
  switchError: string | null;
  /** `usd_rate_available` of the settings GET; false while no USD/CNY rate is stored. */
  usdAvailable: boolean;
  /** Latest USD→CNY rate from /market/fx-rate, or null when unknown (never a default). */
  usdCnyRate: number | null;
  /** 'loading' until the first answer; 'unavailable' when the rate is null or the call failed. */
  rateStatus: RateStatus;
  /** Why the rate is unknown ('no_rate_stored' | 'request_failed'), else null. */
  rateUnavailableReason: string | null;
  /** True when the stored rate is older than the API's staleness limit. */
  rateIsStale: boolean;
  /** YYYY-MM-DD observation date of the rate from the API, or null. */
  rateAsOf: string | null;
}

const CurrencyContext = createContext<CurrencyContextType | undefined>(undefined);

interface FxRatePayload {
  rate: number | null;
  as_of: string | null;
  stale?: boolean;
  reason?: string | null;
}

export const CurrencyProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const [currency, setCurrencyState] = useState<ReportingCurrency>('CNY');
  const [usdAvailable, setUsdAvailable] = useState<boolean>(true);
  const [switchEpoch, setSwitchEpoch] = useState(0);
  const [switchError, setSwitchError] = useState<string | null>(null);
  const [usdCnyRate, setUsdCnyRate] = useState<number | null>(null);
  const [rateStatus, setRateStatus] = useState<RateStatus>('loading');
  const [rateUnavailableReason, setRateUnavailableReason] = useState<string | null>(null);
  const [rateIsStale, setRateIsStale] = useState<boolean>(false);
  const [rateAsOf, setRateAsOf] = useState<string | null>(null);

  useEffect(() => {
    authFetch(`${API_BASE}/market/fx-rate`)
      .then(r => (r.ok ? r.json() : null))
      .then((data: FxRatePayload | null) => {
        if (data && typeof data.rate === 'number' && data.rate > 0) {
          setUsdCnyRate(data.rate);
          setRateStatus('ok');
          setRateIsStale(Boolean(data.stale));
          setRateAsOf(data.as_of ?? null);
        } else {
          setRateStatus('unavailable');
          setRateUnavailableReason(data?.reason ?? 'request_failed');
        }
      })
      .catch(() => {
        setRateStatus('unavailable');
        setRateUnavailableReason('request_failed');
      });
  }, []);

  // Start-up: read the stored choice. One-time carry-over (reporting-currency.md A1): an empty profile and a
  // localStorage 'USD' from the old display-only toggle write USD once; the key is removed whatever happens.
  const startedRef = useRef(false); // StrictMode runs effects twice: the carry-over must write once
  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;
    (async () => {
      try {
        let setting = await SettingsAPI.getReportingCurrency();
        let legacy: string | null = null;
        try { legacy = localStorage.getItem(STORAGE_KEY); } catch { /* storage blocked */ }
        // Pages mounted before this resolution fetched with no `currency=`, so the backend served the profile
        // as it was then (empty -> CNY). Only the carry-over PUT changes that profile afterwards, so only it
        // remounts the pages; a plain start-up (GET already says USD) matches what they were served.
        let profileChanged = false;
        if (setting.stored === null && legacy === 'USD') {
          try { setting = await SettingsAPI.putReportingCurrency('USD'); profileChanged = true; } catch { /* keep the GET answer */ }
        }
        const resolved: ReportingCurrency = setting.reporting_currency === 'USD' ? 'USD' : 'CNY';
        setRequestCurrency(resolved);
        setCurrencyState(resolved);
        setUsdAvailable(setting.usd_rate_available !== false);
        if (profileChanged) setSwitchEpoch(n => n + 1);
      } catch {
        setUsdAvailable(false);
      } finally {
        try { localStorage.removeItem(STORAGE_KEY); } catch { /* storage blocked */ }
      }
    })();
  }, []);

  const usdBlocked = !usdAvailable || rateStatus === 'unavailable';

  const setCurrency = useCallback(async (c: ReportingCurrency) => {
    if (c === 'USD' && usdBlocked) return;
    setSwitchError(null);
    try {
      const setting = await SettingsAPI.putReportingCurrency(c);
      const resolved: ReportingCurrency = setting?.reporting_currency === 'USD' || (setting?.reporting_currency == null && c === 'USD') ? 'USD' : 'CNY';
      setRequestCurrency(resolved);
      setCurrencyState(resolved);
      setSwitchEpoch(n => n + 1);
    } catch (e) {
      setSwitchError(e instanceof Error ? e.message : String(e));
    }
  }, [usdBlocked]);

  const value = useMemo<CurrencyContextType>(() => ({
    currency, setCurrency, switchEpoch, switchError, usdAvailable, usdCnyRate, rateStatus, rateUnavailableReason,
    rateIsStale, rateAsOf,
  }), [currency, setCurrency, switchEpoch, switchError, usdAvailable, usdCnyRate, rateStatus, rateUnavailableReason,
    rateIsStale, rateAsOf]);

  return <CurrencyContext.Provider value={value}>{children}</CurrencyContext.Provider>;
};

/** CNY-mode no-op fallback used when the hook is called outside a CurrencyProvider (e.g. in tests). */
const CNY_ONLY: CurrencyContextType = {
  currency: 'CNY',
  setCurrency: async () => {},
  switchEpoch: 0,
  switchError: null,
  usdAvailable: false,
  usdCnyRate: null,
  rateStatus: 'unavailable',
  rateUnavailableReason: null,
  rateIsStale: false,
  rateAsOf: null,
};

export function useCurrency(): CurrencyContextType {
  const ctx = useContext(CurrencyContext);
  // Outside a provider → return CNY passthrough so existing tests don't break.
  return ctx ?? CNY_ONLY;
}
