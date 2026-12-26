-- V213: backfill holdings.market_value_native and fx_rate on existing rows
-- (Program DCY WS-2, docs/api-specs/native-values.md A2). Data only:
-- market_value is never rewritten, fx_date stays NULL on every backfilled row
-- (the rate behind an old market_value is known only as a ratio, not as a dated row).
-- Only rows with market_value_native IS NULL are read, so a re-run is a no-op.
-- Ratios are DOUBLE with bands, never exact-DECIMAL equality (DECIMAL no-op lesson).
-- With q = quantity, p = market_price_unit, mv = market_value, k = mv / (q * p),
-- first match wins:
--   CNY row (currency NULL counts as CNY, Rule 2)      native = mv,              rate = 1
--   foreign row with q = 0 or mv = 0 (zero position)   native = 0,               rate = NULL
--   foreign, q > 0, p > 0, k in band                   native = ROUND(q * p, 2), rate = ROUND(mv / native, 10)
--       bands: USD [5.5, 8.5], HKD [0.7, 1.1]
--   foreign, q > 0, p > 0, |k - 1| < 0.001             native = ROUND(q * p, 2), rate = NULL
--       (mv holds the native amount, a Rule 2 breach: listed by the A6 check, not repaired)
--   any other row                                      untouched (native and rate stay NULL)
-- The connector checks the post-condition in Python before recording V213
-- (src/services/money/native.py).
UPDATE holdings
SET market_value_native = b.native,
    fx_rate = b.rate
FROM (
    SELECT id,
           CASE
               WHEN cur = 'CNY' THEN market_value
               WHEN cur NOT IN ('USD', 'HKD') THEN NULL
               WHEN quantity = 0 OR market_value = 0 THEN 0
               WHEN in_band THEN qp
               WHEN ABS(k - 1) < 0.001 THEN qp
               ELSE NULL
           END AS native,
           CASE
               WHEN cur = 'CNY' THEN 1
               WHEN cur NOT IN ('USD', 'HKD') THEN NULL
               WHEN quantity = 0 OR market_value = 0 THEN NULL
               WHEN in_band THEN ROUND(CAST(market_value AS DOUBLE) / NULLIF(CAST(qp AS DOUBLE), 0), 10)
               ELSE NULL
           END AS rate
    FROM (
        SELECT id, quantity, market_value, cur, k, qp,
               COALESCE((cur = 'USD' AND k BETWEEN 5.5 AND 8.5)
                        OR (cur = 'HKD' AND k BETWEEN 0.7 AND 1.1), FALSE) AS in_band
        FROM (
            SELECT id, quantity, market_value,
                   UPPER(COALESCE(currency, 'CNY')) AS cur,
                   CASE WHEN quantity > 0 AND market_price_unit > 0
                        THEN ROUND(quantity * market_price_unit, 2) END AS qp,
                   CASE WHEN quantity > 0 AND market_price_unit > 0
                        THEN CAST(market_value AS DOUBLE)
                             / (CAST(quantity AS DOUBLE) * CAST(market_price_unit AS DOUBLE)) END AS k
            FROM holdings
            WHERE market_value_native IS NULL
        ) raw
    ) banded
) b
WHERE holdings.id = b.id
  AND holdings.market_value_native IS NULL
  AND (b.native IS NOT NULL OR b.rate IS NOT NULL);
