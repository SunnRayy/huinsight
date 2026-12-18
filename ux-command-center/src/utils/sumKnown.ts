/**
 * Sum of money figures that must not hide an unknown (failure class #7, use-money.md U5.4):
 * when any value is null/undefined/NaN the total is unknown (`null`) and carries the first
 * unknown figure's reason, never a partial sum with the unknown counted as 0.
 */
export interface KnownSum {
  total: number | null;
  /** Reason of the first unknown value (undefined when the total is known or no reason was given). */
  reason?: string;
}

export function sumKnown<T>(
  items: T[],
  value: (item: T) => number | null | undefined,
  reason?: (item: T) => string | null | undefined,
): KnownSum {
  let total = 0;
  for (const item of items) {
    const v = value(item);
    if (v == null || Number.isNaN(v)) return { total: null, reason: reason?.(item) ?? undefined };
    total += v;
  }
  return { total };
}
