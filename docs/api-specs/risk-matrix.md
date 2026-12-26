# Risk Matrix API Specification (`GET /risk/metrics`, `GET /risk/correlation`)

**Status**: Approved v3 companion spec for Phase 1C (`P10 F2`, `B68 #1`)
**Parent spec**: `docs/api-specs/month-end-intake.md`
**Privacy**: Synthetic values only.

---

## 1. `GET /api/risk/metrics`

Returns portfolio risk metrics with honest provenance (`measured` vs `model` rule-of-thumb) and server computation timestamp.

### Response Schema (Tier B in `tests/api/money_endpoints.py:59`)

```json
{
  "volatility": 14.2,
  "volatility_status": "measured",
  "sharpe": 0.85,
  "sharpe_status": "measured",
  "var_95": 2.1,
  "var_95_status": "measured",
  "beta": 1.04,
  "div_score": 7,
  "data_points": 42,
  "computed_at": "2026-12-23T12:00:00Z",
  "field_basis": {
    "volatility": "measured",
    "sharpe": "measured",
    "var_95": "measured",
    "beta": "model",
    "div_score": "model"
  }
}
```

### Rules
1. **Units & Types (unchanged from live API)**:
   - `volatility` and `var_95` are positive percentage numbers (e.g. `14.2`, `2.1`, NOT decimals or negatives).
   - `div_score` is an integer (`int`).
   - Existing `volatility_status`, `sharpe_status`, `var_95_status` fields remain intact.
2. **`computed_at`**: ISO-8601 UTC string from the server on **every** return path (historical, model-fallback, and empty-portfolio paths). Replaces client `new Date()` in `RiskMatrix.tsx`. Normalized in `test_returns_golden.py` and added to `ADDITIVE_KEYS`.
3. **`field_basis`**: Present on **every** return path. Keys: `volatility`, `sharpe`, `var_95`, `beta`, `div_score`.
   - Values: `"measured"` (**when the historical portfolio figures from `calculate_portfolio_metrics()` were actually used** — note that 2 snapshots yield only 1 return and still fall back to model!), `"model"` (heuristic rule of thumb in `risk_calculator.py`), or `null` whenever the corresponding metric value is `null` (never label a `null` value as `"measured"` or `"model"`!).
   - `beta` (`0.8 + 0.4 × equity_weight`) and `div_score` (integer class count >5%) are always `"model"` when non-null.
4. **Fail-Closed Error Contract (`B68 #1`)**:
   - `calculate_portfolio_metrics()` MUST NOT catch and swallow database/query exceptions (the unused optional Calmar calculation at `metrics.py:241` logs and yields `None` with reason rather than failing `/risk/metrics`).
   - Legitimate insufficient history returns the insufficient-data state so `/risk/metrics` falls back honestly with `field_basis.* = "model"`.
   - Any unexpected DB/calculation exception propagates and returns **HTTP 500** via `api_error_response` (never silent 200 model fallback).

---

## 2. `GET /api/risk/correlation`

Returns the weekly asset-class correlation matrix plus honest pair coverage and stale-class-to-reader hints.

### Added Fields (Additive to Existing Payload)

```json
{
  "assets": ["Equity", "Fixed Income", "Cash", "Commodities", "Alternatives"],
  "matrix": [
    {
      "asset": "Equity",
      "correlations": {
        "Equity": { "value": 1.0, "overlap": 24, "low_confidence": false },
        "Fixed Income": { "value": 0.12, "overlap": 24, "low_confidence": false },
        "Alternatives": { "value": null, "overlap": 4, "low_confidence": true }
      }
    }
  ],
  "total_pairs": 10,
  "insufficient_pairs": 7,
  "measured_pairs": 3,
  "stale_threshold_days": 30,
  "stale_class_readers": {
    "Alternatives": {
      "reader_key": "schwab",
      "reader_label": "Schwab CSV",
      "last_observed": "2026-10-19",
      "age_days": 65
    }
  }
}
```

### Rules
1. **`measured_pairs`**: Exact count of unique unordered asset pairs `{a, b}` (`a < b`) in `matrix` whose `correlations[b]["value"]` is **not `null`** and finite. Do NOT compute as `total_pairs - insufficient_pairs`, because a flat series with sufficient overlap still produces `value: null` (`"–"`).
2. **`stale_threshold_days`**: Canonical backend constant `30` (moved out of `RiskMatrix.tsx:100-115`).
3. **`stale_class_readers`**: For every asset class in `assets` whose latest observed snapshot date is more than `stale_threshold_days` behind the window end date, look up the `source_system` of its latest non-shadow holdings snapshot and map it to `{reader_key, reader_label, last_observed, age_days}`:
   - Direct reader `source_system` maps via canonical source-to-reader map (`Schwab_CSV` → `schwab`, `Broker_IBKR` → `ibkr`, `CN_Fund_Excel` → `cn_fund`, `Gold_Excel` → `gold`, `RSU_Excel` → `rsu`, `Insurance_Excel` → `insurance`, `Financial_Summary_Excel` → `financial_summary`).
   - If the latest row's `source_system` is `"Consolidated"`, resolve the underlying non-consolidated reader row for that class/date (or fall back to `financial_summary` if no reader row exists; `reader_key: null` only if completely unmapped).
4. **Frontend rendering (`P10 F1`)**:
   - Every stale class label gets a tooltip naming `reader_label` and linking to `/data-sources` (even when the class has 0 measured cells).
   - A visual clock `<Icon>` is shown next to the class label only when that class has at least 1 measured cell.
