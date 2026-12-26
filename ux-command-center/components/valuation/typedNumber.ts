import type { TypedNumber } from './d1Types';

/**
 * A number as the owner typed it. Empty means "not set". Text that is not a number is returned as typed, and
 * the server refuses it. The inputs are text fields for the same reason: a browser's number field reports
 * "2,10" as empty, which would save as "not set" without a word.
 */
export function typedNumber(text: string): TypedNumber {
  const trimmed = text.trim();
  if (trimmed === '') return null;
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : trimmed;
}
