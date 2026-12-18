import { describe, it, expect } from 'vitest';
import {
  formatFxAmount, formatFxRate, formatRateChange, formatRateDate, fxRateBasis, fxReasonKey, fxTone,
} from '../src/utils/fxEffect';

describe('fxEffect formatters', () => {
  it('signs a loss with U+2212 and keeps the CNY symbol (synthetic values)', () => {
    expect(formatFxAmount(-7000, 'en')).toBe('−¥7,000');
    expect(formatFxAmount(1234.5, 'en', { decimals: 2 })).toBe('+¥1,234.50');
    expect(formatFxAmount(0, 'en')).toBe('¥0');
  });

  it('can omit the plus sign', () => {
    expect(formatFxAmount(500, 'en', { signed: false })).toBe('¥500');
  });

  it('compacts with 万 in zh-CN and K in en', () => {
    expect(formatFxAmount(-25000, 'zh-CN', { compact: true })).toBe('−¥2.50万');
    expect(formatFxAmount(-25000, 'en', { compact: true })).toBe('−¥25.00K');
  });

  it('renders null and NaN as the em dash, never 0', () => {
    expect(formatFxAmount(null, 'en')).toBe('—');
    expect(formatFxAmount(undefined, 'zh-CN')).toBe('—');
    expect(formatFxAmount(Number.NaN, 'en')).toBe('—');
  });

  it('classifies tone; unknown is its own tone, not zero', () => {
    expect(fxTone(5)).toBe('gain');
    expect(fxTone(-5)).toBe('loss');
    expect(fxTone(0)).toBe('zero');
    expect(fxTone(null)).toBe('unknown');
  });

  it('maps reasons to a catalog key and falls back to unknown', () => {
    expect(fxReasonKey('missing_rate')).toBe('missing_rate');
    expect(fxReasonKey('request_failed')).toBe('request_failed');
    expect(fxReasonKey('start_before_history')).toBe('start_before_history');
    expect(fxReasonKey('constant_value')).toBe('constant_value');
    expect(fxReasonKey('something_new')).toBe('unknown');
    expect(fxReasonKey(null)).toBe('unknown');
  });

  it('names the rate basis: live, official, stale or unknown', () => {
    expect(fxRateBasis({ rate: 6.5, is_live: true, stale: false })).toBe('live');
    expect(fxRateBasis({ rate: 6.5, is_live: false, stale: false })).toBe('official');
    expect(fxRateBasis({ rate: 6.5, is_live: false, stale: true })).toBe('stale');
    expect(fxRateBasis({ rate: null, is_live: null, stale: true })).toBe('unknown');
  });

  it('formats a rate to four decimals, a date, and a change', () => {
    expect(formatFxRate(6.671)).toBe('6.6710');
    expect(formatFxRate(null)).toBe('—');
    expect(formatRateDate('2026-11-13', 'en')).toBe('Nov 13');
    expect(formatRateDate(null, 'en')).toBe('—');
    expect(formatRateChange(-0.73)).toBe('−0.73%');
    expect(formatRateChange(null)).toBe('—');
  });
});
