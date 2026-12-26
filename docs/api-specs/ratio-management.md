# API Spec: Emergency Fund Denominator & Asset-Group Ratio Management (Phase 1B)

> Feature: Configure an emergency-fund carve-out and asset-group ratio bands once, then compute one
> authoritative investable denominator, group share, band state (buy / hold / reduce / exception),
> and exact floored top-up or trim amount across Compass (Allocation Report), Dashboard, Valuation,
> and future MCP tools.
> Status: **Ready — Approved after Opus review** (roadmap 1B, BACKLOG P12).
> Last Updated: 2026-12-23

**One source per number.** Every investable denominator, group share, band status, and action amount
comes from `src/services/ratio_management.py`. `GET /ratio-management/status`,
`GET /valuation/snapshot/latest` (`bucket_suppression.py`), the Compass ratio bar, the Dashboard
allocation strip, the Phase 2 monthly-check cockpit, and the Phase 3 MCP server all call the same
domain service. None of them recalculates.

**Honest absence.** An unconfigured emergency fund is `emergency_fund_status: "not_set"` with
`emergency_fund_amount: null`, never `0`. A group whose share cannot be computed returns `null` with
a `*_reason`, never `0`.

**Privacy.** All examples and test fixtures use invented figures (`Metal Basket`, `Alt Sleeve`,
`target 7.00%`, `buy < 6.00%`, `sell > 8.00%`, `¥1,000,000`). No personal balances, account names,
or real thresholds appear in code, migrations, or docs. Migration V232 seeds no default groups and
no emergency-fund amount.

---

## Decisions

| # | Decision | Ruling |
|---|---|---|
| R1 | Service first | Pure `Decimal` math in `src/services/ratio_engine.py` (no I/O); SQL in `ratio_store.py`; shared active-holdings helper in `rebalanceable_holdings.py`; public service in `ratio_management.py` (no FastAPI/UI imports, JSON-ready dicts with currency envelope for Phase 2 & Phase 3 MCP). |
| R2 | Single denominator | `effective_denominator = investable_net_worth − emergency_fund` using the exact shared active-rebalanceable holdings helper used by `build_compass_allocation(include_non_rebalanceable=False)`. Pending trades are excluded (noted in UI so users never double-count). |
| R3 | Emergency fund modes | `unset` (default; `not_set` warning, uses gross investable net worth labelled `gross_investable_ef_unset`), `fixed_amount` (amount + `CNY|USD`), or `linked_assets` (sum of selected active rebalanceable holdings). Stored solely in `portfolio_denominator_settings` (Phase 2 `cash_earmarks` references it, never duplicates it). |
| R4 | CNY-authoritative status | Percentages, drift, band status, and action direction are always computed from **CNY** values so toggling USD never flips a buy/hold/reduce verdict or disagrees with Valuation. Money amounts convert to served reporting currency `R` via `ReportingContext` (native-first). |
| R5 | Exact `Decimal` rounding | `current_pct` uses `Decimal` `ROUND_HALF_UP` to 2 decimals; the displayed 2-decimal percentage IS the decision value (`6.00%` is `hold`, `5.99%` is `buy`). Gap is computed from unrounded CNY values, converted to `R`, quantized to 2 decimals, then floored to `rounding_step` in `R` (`¥100` in CNY, `$100` in USD). |
| R6 | Below one step & exceptions | When in `buy`/`reduce` but `raw_action_amount < rounding_step`: keep `status`, set `action_direction: "none"`, `action_amount: 0`, `action_reason: "below_rounding_step"` (UI never prints "Top up ¥0"). On `exception_low`/`exception_high`, UI leads with "Exception review required first" and labels the gap as reference only. |
| R7 | Asset groups | Up to 20 user-defined groups matching by `match_asset_ids` and/or `match_classes` (union, deduplicated by `asset_id`, rebalanceable scope only). Linked emergency-fund assets are excluded from group numerators. |
| R8 | Dual-currency (`R`) | `GET /ratio-management/status` uses `reporting_context(usd=True)`, applies `with_envelope` inside the service (`reporting_currency`, `fx_rate`, `fx_as_of`, `currency_meta`), joins `MONEY_ENDPOINTS` (Tier A), zero `*_cny` wire names. |
| R9 | Valuation parity | `bucket_suppression.py` populates `band_position` from `ratio_management.py` (degrading gracefully if the service fails). `Valuation.tsx` adds a dedicated "Ratio-Managed Holdings" subsection inside `HoldingsTable` to render `band_position` rows (which assets belong to the ratio bucket stays governed by `config/verification.yaml`'s `bucket_map`). |
| R10 | Placement & Schema | No new top-level navigation item (Rule 25). Ratio bar on `/compass`, compact summary on Dashboard `AllocationCard`, configuration in `/settings` (`RatioRulesCard`) + inline modal from Compass. Additive migration V232 (`portfolio_denominator_settings`, `ratio_groups`). |

---

## Section A: API Contract

### A1. Endpoints

New router `src/api/routes/ratio_management.py`, `APIRouter(prefix="/ratio-management", tags=["Ratio Management"])`,
registered in `ALL_ROUTERS` in `src/api/main.py` (mounted bare and under `/api`).

| Method | Path | Purpose | Writes |
|---|---|---|---|
| GET | `/ratio-management/status` | Full denominator breakdown + all ratio groups evaluated in served currency `R` | no |
| GET | `/ratio-management/settings` | Denominator config, ratio group definitions, and selectable candidate assets/classes | no |
| PUT | `/ratio-management/denominator` | Update emergency-fund configuration | yes |
| POST | `/ratio-management/groups` | Create a new ratio group (409 if `group_key` exists) | yes |
| PUT | `/ratio-management/groups/{group_key}` | Replace an existing ratio group (404 if absent) | yes |
| DELETE | `/ratio-management/groups/{group_key}` | Delete one ratio group (404 if absent) | yes |

- Every write route uses a shared write helper (`src/api/routes/_db_write.py`, extracted from
  `valuation_d1.py::_write`): closes the request's read connection first, executes the write in
  `asyncio.to_thread` via `connect_writable_with_retry(db_path)`, and calls `mark_dirty()` in that
  thread after success or an unexpected failure (A8.9). Never uses `Depends(get_writable_db)` and never blocks the event loop.
- Request models accept `Any` on validated fields; `ratio_engine.py` validates and raises
  `RatioValidationError(code)` so every 422 carries a stable code from A7.
- `GET /ratio-management/status` joins `MONEY_ENDPOINTS` in `tests/api/money_endpoints.py` (Tier A,
  `usd_ready=True`).

### A2. `GET /ratio-management/status`

Supports `?currency=CNY|USD` via `reporting_context(usd=True)`. `get_ratio_management_status(db, ctx=ctx)`
attaches the standard reporting-currency envelope via `with_envelope(payload, ctx)` — the four keys
are `reporting_currency`, `fx_rate`, `fx_as_of`, and `currency_meta` (containing `fx_basis`). The
service never writes a manual `fx_rate` key outside `with_envelope`.

```typescript
type DenominatorMode = "unset" | "fixed_amount" | "linked_assets";
type DenominatorBasis = "net_of_emergency_fund" | "gross_investable_ef_unset" | "unavailable";
type EmergencyFundStatus = "configured" | "partial" | "not_set" | "unknown";
type RatioBandStatus =
  | "exception_low"
  | "buy"
  | "hold"
  | "reduce"
  | "exception_high"
  | "unknown";

interface RatioManagementStatusResponse {
  // Standard with_envelope keys:
  reporting_currency: "CNY" | "USD";
  fx_rate: number | null;
  fx_as_of: string | null;
  currency_meta: {
    requested: "CNY" | "USD";
    requested_from: "query" | "profile" | "default";
    fx_pair: "USDCNY";
    fx_source: string | null;
    fx_basis: "stored" | "stale" | "config_fallback" | "none";
    reason: string | null;                       // e.g. "rate_unavailable" when USD was asked for and CNY is served
  };
  as_of_date: string | null;                     // newest holdings snapshot_date among rebalanceable assets
  oldest_snapshot_date: string | null;           // oldest holdings snapshot_date among rebalanceable assets
  excludes_pending_trades: true;
  denominator: {
    mode: DenominatorMode;
    basis: DenominatorBasis;
    investable_net_worth: number | null;         // in served currency R
    investable_net_worth_reason: string | null;
    total_net_worth: number | null;              // all active holdings in R
    total_net_worth_reason: string | null;
    emergency_fund_status: EmergencyFundStatus;
    emergency_fund_amount: number | null;        // in R; null when not_set or unknown
    emergency_fund_reason: string | null;        // "not_set" | "missing_rate" | "missing_native" | "no_matching_assets" | "partial_unmatched_assets"
    emergency_fund_fixed_amount: number | null;
    emergency_fund_fixed_currency: "CNY" | "USD" | null;
    emergency_fund_linked_asset_ids: string[];
    emergency_fund_unmatched_asset_ids: string[];
    emergency_fund_notes: string | null;
    effective_denominator: number | null;        // in R; null when unavailable or <= 0
    effective_denominator_reason: string | null; // "investable_net_worth_zero" | "emergency_fund_exceeds_portfolio" | upstream reason
  };
  groups: RatioGroupEvaluation[];
  overlap_warnings: {
    asset_id: string;
    group_keys: string[];
  }[];
}

interface RatioGroupEvaluation {
  group_key: string;
  name: string;                                  // owner-typed, never translated
  name_cn: string | null;
  target_pct: number;
  buy_below_pct: number;
  sell_above_pct: number;
  exception_low_pct: number | null;
  exception_high_pct: number | null;
  rounding_step: number;                         // applied in served reporting currency R
  funding_source_note: string | null;
  notes: string | null;
  match_asset_ids: string[];
  match_classes: string[];
  matched_assets: {
    asset_id: string;
    asset_name: string;
    asset_class: string | null;
    snapshot_date: string | null;
    market_value: number | null;                 // in R
    market_value_reason: string | null;
    share_pct: number | null;                    // CNY-authoritative % of effective_denominator (2 decimals)
  }[];
  oldest_snapshot_date: string | null;
  excluded_emergency_fund_asset_ids: string[];   // assets matched by group but excluded because linked as emergency fund
  excluded_non_rebalanceable_asset_ids: string[];// assets matched by group but outside rebalanceable scope
  invalid_match_references: string[];            // configured asset_ids/classes absent from registry/taxonomy
  group_value: number | null;                    // sum of matched_assets in R
  group_value_reason: string | null;
  current_pct: number | null;                    // CNY-authoritative, Decimal ROUND_HALF_UP 2 decimals
  current_pct_reason: string | null;
  drift_from_target_pct: number | null;          // current_pct - target_pct (2 decimals)
  status: RatioBandStatus;
  status_reason: string | null;                  // set when status === "unknown"
  action_direction: "buy" | "reduce" | "none";
  action_reason: "below_rounding_step" | null;   // set when buy/reduce gap < rounding_step
  action_target_pct: number | null;
  raw_action_amount: number | null;              // unrounded gap converted to R (2 decimals)
  action_amount: number | null;                  // floored to rounding_step in R (0 when below_rounding_step; null when hold/unknown)
  requires_exception_review: boolean;
}
```

#### Example Response (Synthetic)

```json
{
  "reporting_currency": "CNY",
  "fx_rate": 7.0,
  "fx_as_of": "2026-12-22",
  "currency_meta": {
    "requested": "CNY",
    "requested_from": "default",
    "fx_pair": "USDCNY",
    "fx_source": "FRED:DEXCHUS",
    "fx_basis": "stored",
    "reason": null
  },
  "as_of_date": "2026-12-22",
  "oldest_snapshot_date": "2026-12-18",
  "excludes_pending_trades": true,
  "denominator": {
    "mode": "fixed_amount",
    "basis": "net_of_emergency_fund",
    "investable_net_worth": 1100000.00,
    "investable_net_worth_reason": null,
    "total_net_worth": 1350000.00,
    "total_net_worth_reason": null,
    "emergency_fund_status": "configured",
    "emergency_fund_amount": 100000.00,
    "emergency_fund_reason": null,
    "emergency_fund_fixed_amount": 100000.00,
    "emergency_fund_fixed_currency": "CNY",
    "emergency_fund_linked_asset_ids": [],
    "emergency_fund_unmatched_asset_ids": [],
    "emergency_fund_notes": "Reserve buffer",
    "effective_denominator": 1000000.00,
    "effective_denominator_reason": null
  },
  "groups": [
    {
      "group_key": "metal_basket",
      "name": "Metal Basket",
      "name_cn": "贵金属篮子",
      "target_pct": 7.00,
      "buy_below_pct": 6.00,
      "sell_above_pct": 8.00,
      "exception_low_pct": 4.00,
      "exception_high_pct": 11.00,
      "rounding_step": 100.00,
      "funding_source_note": "Cash reserve account",
      "notes": null,
      "match_asset_ids": [],
      "match_classes": ["Gold"],
      "matched_assets": [
        {
          "asset_id": "DEMO_METAL_01",
          "asset_name": "Sample Metal Trust",
          "asset_class": "Gold",
          "snapshot_date": "2026-12-22",
          "market_value": 68500.00,
          "market_value_reason": null,
          "share_pct": 6.85
        }
      ],
      "oldest_snapshot_date": "2026-12-22",
      "excluded_emergency_fund_asset_ids": [],
      "excluded_non_rebalanceable_asset_ids": [],
      "invalid_match_references": [],
      "group_value": 68500.00,
      "group_value_reason": null,
      "current_pct": 6.85,
      "current_pct_reason": null,
      "drift_from_target_pct": -0.15,
      "status": "hold",
      "status_reason": null,
      "action_direction": "none",
      "action_reason": null,
      "action_target_pct": null,
      "raw_action_amount": null,
      "action_amount": null,
      "requires_exception_review": false
    },
    {
      "group_key": "alt_sleeve",
      "name": "Alt Sleeve",
      "name_cn": "另类组合",
      "target_pct": 3.00,
      "buy_below_pct": 2.00,
      "sell_above_pct": 4.00,
      "exception_low_pct": 1.00,
      "exception_high_pct": 6.50,
      "rounding_step": 100.00,
      "funding_source_note": "Unallocated short-term bond ETF",
      "notes": null,
      "match_asset_ids": ["DEMO_ALT_A", "DEMO_ALT_B"],
      "match_classes": [],
      "matched_assets": [
        {
          "asset_id": "DEMO_ALT_A",
          "asset_name": "Sample Alt Fund A",
          "asset_class": "Alternative",
          "snapshot_date": "2026-12-22",
          "market_value": 10000.00,
          "market_value_reason": null,
          "share_pct": 1.00
        },
        {
          "asset_id": "DEMO_ALT_B",
          "asset_name": "Sample Alt Fund B",
          "asset_class": "Alternative",
          "snapshot_date": "2026-12-22",
          "market_value": 6000.00,
          "market_value_reason": null,
          "share_pct": 0.60
        }
      ],
      "oldest_snapshot_date": "2026-12-22",
      "excluded_emergency_fund_asset_ids": [],
      "excluded_non_rebalanceable_asset_ids": [],
      "invalid_match_references": [],
      "group_value": 16000.00,
      "group_value_reason": null,
      "current_pct": 1.60,
      "current_pct_reason": null,
      "drift_from_target_pct": -1.40,
      "status": "buy",
      "status_reason": null,
      "action_direction": "buy",
      "action_reason": null,
      "action_target_pct": 2.00,
      "raw_action_amount": 4000.00,
      "action_amount": 4000.00,
      "requires_exception_review": false
    }
  ],
  "overlap_warnings": []
}
```

### A3. `GET /ratio-management/settings`

Returns current persisted settings plus selectable candidates:
- `candidate_assets`: active rebalanceable holdings (`asset_id`, `asset_name`, `asset_class`,
  `asset_class_cn`, `is_cash_like` derived from `src/services/freshness.py::is_cash_like`).
- `candidate_classes`: rebalanceable `taxonomy_classes` (`name`, `name_cn`, `parent_name`).
- `max_groups`: `20`.

```typescript
interface RatioSettingsResponse {
  denominator: DenominatorSettings;
  groups: RatioGroupSettings[];                  // in the order they were added
  candidate_assets: { asset_id: string; asset_name: string; asset_class: string | null;
                      asset_class_cn: string | null; is_cash_like: boolean }[];
  candidate_classes: { name: string; name_cn: string | null; parent_name: string | null }[];
  max_groups: number;
}
interface DenominatorSettings {                  // also the answer of PUT /denominator
  mode: DenominatorMode;
  fixed_amount: number | null;                   // in fixed_currency, as typed; never converted
  fixed_currency: "CNY" | "USD" | null;
  linked_asset_ids: string[];
  notes: string | null;
  updated_at: string | null;                     // UTC ISO 8601; null when never saved
}
interface RatioGroupSettings {                   // also the answer of POST and PUT /groups
  group_key: string; name: string; name_cn: string | null;
  target_pct: number; buy_below_pct: number; sell_above_pct: number;
  exception_low_pct: number | null; exception_high_pct: number | null; rounding_step: number;
  funding_source_note: string | null; notes: string | null;
  match_asset_ids: string[]; match_classes: string[];
  sort_order: number; created_at: string; updated_at: string;
}
```

### A4. `PUT /ratio-management/denominator`

Request fields (accepted as `Any`, validated in `ratio_engine.py` after `Decimal` quantize to 2 decimals):
- `mode`: `"unset"` | `"fixed_amount"` | `"linked_assets"`
- `fixed_amount`: finite number; after quantizing to 2 decimals must be `> 0` when `mode == "fixed_amount"`
- `fixed_currency`: `"CNY"` | `"USD"` when `mode == "fixed_amount"`
- `linked_asset_ids`: non-empty list of strings when `mode == "linked_assets"`
- `notes`: optional string, max 500 chars

### A5. `POST /ratio-management/groups`, `PUT /ratio-management/groups/{group_key}`, `DELETE`

- `group_key`: lowercase ASCII slug matching `^[a-z0-9][a-z0-9_-]{0,39}$`. For non-ASCII names, the
  frontend generates `group_<8-hex>` automatically.
- Max 20 groups (`ratio_group_limit_reached`, 422).
- `POST /ratio-management/groups` answers `201`. It takes `group_key` in body; returns `409 {"detail": "ratio_group_exists"}`
  if key already exists.
- `PUT /ratio-management/groups/{group_key}` replaces an existing group; returns `404 {"detail": "ratio_group_not_found"}` if absent.
- `DELETE /ratio-management/groups/{group_key}` returns `{"group_key": "...", "deleted": true}` or `404`.
- Validation (all numeric inputs checked finite, quantized to 2 decimals BEFORE ordering checks):
  - `name`: 1–60 chars trimmed; `name_cn`: optional, max 60 chars.
  - `match_asset_ids` or `match_classes` non-empty.
  - `0 < buy_below_pct <= target_pct <= sell_above_pct <= 100` AND `buy_below_pct < sell_above_pct`.
  - If `exception_low_pct` set: `0 < exception_low_pct <= buy_below_pct`.
  - If `exception_high_pct` set: `sell_above_pct <= exception_high_pct <= 100`.
  - `rounding_step`: after quantizing to 2 decimals must be `>= 0.01` (default `100.00`).
  - `funding_source_note`: max 200 chars; `notes`: max 500 chars.

### A6. Valuation `band_position` Extension (`GET /valuation/snapshot/latest`)

In `src/services/valuation/bucket_suppression.py`, for rows with `display_mode = "band_position"`:
- Semantic change (explicit): previously `current_pct` was the single asset's share of total assets
  and `target_band` was always `None`. Now `current_pct` is the covering ratio group's CNY-authoritative
  share of `effective_denominator` (investable net worth minus emergency fund), and `asset_pct` is the
  single asset's share of `effective_denominator`. When no ratio group covers the asset, `group_key`
  and `target_band` are `None` and `current_pct` equals `asset_pct`.
- Which assets carry `display_mode = "band_position"` continues to be governed by
  `config/verification.yaml`'s `bucket_map` (not by `ratio_groups`).
- Failure isolation: `bucket_suppression.py` catches exceptions from `get_ratio_management_status(db)`,
  logs with `logger.exception`, and populates `status: "unknown"`, `status_reason: "ratio_service_error"`,
  `current_pct: None`, `target_band: None` — never 500-ing the entire Valuation snapshot list.

```typescript
interface ValuationBandPosition {
  group_key: string | null;
  group_name: string | null;
  current_pct: number | null;
  asset_pct: number | null;
  denominator_basis: DenominatorBasis;
  target_band: {
    target_pct: number;
    buy_below_pct: number;
    sell_above_pct: number;
    exception_low_pct: number | null;
    exception_high_pct: number | null;
  } | null;
  status: RatioBandStatus | null;
  status_reason: string | null;
}
```

### A7. Errors

| Status | Body | When |
|---|---|---|
| 404 | `{"detail": "ratio_group_not_found"}` | PUT or DELETE on unknown `group_key` |
| 409 | `{"detail": "ratio_group_exists"}` | POST with an existing `group_key` |
| 422 | `{"detail": "<code>"}` | `denominator_mode_invalid`, `denominator_amount_invalid`, `denominator_currency_invalid`, `denominator_assets_empty`, `ratio_group_key_invalid`, `ratio_group_name_invalid`, `ratio_group_match_empty`, `ratio_group_bands_invalid`, `ratio_group_rounding_invalid`, `ratio_group_limit_reached`, `notes_too_long` |
| 500 / 503 | `{"error": {"code": "ERR_RATIO_MANAGEMENT", "message"}}` | Any unhandled DB/service error (`api_error_response`, never `str(e)`) |

### A8. Behaviour fixed while building 1B-1

1. **Sold assets.** A sold asset keeps an active holdings row at value 0. Such rows are left out of
   `matched_assets`, `candidate_assets`, `as_of_date` and `oldest_snapshot_date` (their old date would
   pass for the oldest snapshot). Totals are unchanged by this.
2. **`match_classes`** matches the asset's own class or its parent (`Alternative` covers `Crypto`). An
   asset without a class is matched by its id only. An id that is held but not registered is valid.
3. **A NULL `market_value`** on a current holding makes the totals that contain it unknown
   (`missing_value`), never 0.
4. **USD view with a missing native amount**: the money fields are `null` with `missing_native`, while
   percentages, `status` and `basis` stay (CNY decides). `emergency_fund_status` stays `configured` or
   `partial`, and `emergency_fund_reason` then says `missing_native`.
5. **`basis` is `unavailable`** whenever the effective denominator is unknown, for any reason.
6. **`below_rounding_step`** keeps `status`, `action_target_pct`, `raw_action_amount` and
   `requires_exception_review`.
7. **`band_position` of an asset no group covers**: `status` is `null` and `status_reason` is
   `no_ratio_group`, or `not_investable` (linked as emergency fund, outside the rebalanceable scope or
   no longer held; both percentages are `null`), or the reason the denominator is unknown.
8. **Request bodies**: numbers must be JSON numbers (`"7"` is refused). Only the fields of the chosen
   `mode` are stored. PUT on a group ignores a `group_key` in the body. An unknown key is 404 before
   the body is checked.
9. **Refusals (404, 409, 422) write nothing** and do not call `mark_dirty()`; every other failure does.
10. **Writes run one at a time** (`_db_write.py`, one lock for the process; the cloud runs one process).
    Parallel saves all succeed, a duplicate key is always 409 and the 20-group limit cannot be passed. The last
    save wins; there is no version check.

---

## Section B: Data Binding Map

| # | UI Element | Location | API Field | Format |
|---|---|---|---|---|
| 1 | Denominator summary strip | Compass `RatioManagementBar` | `denominator.*`, `excludes_pending_trades` | reporting currency `useMoney`, explicit basis label |
| 2 | Emergency fund unset / partial warning | Compass `RatioManagementBar` | `denominator.emergency_fund_status`, `emergency_fund_unmatched_asset_ids` | warning notice + Configure button |
| 3 | Group name & matched count | Group card header | `groups[].name` / `name_cn`, `matched_assets.length` | verbatim text + count pill |
| 4 | Current share % | Group card KPI | `groups[].current_pct`, `current_pct_reason` | `pct2` (`1.60%`) or `—` with reason |
| 5 | Target & band range | Group card subtitle | `target_pct`, `buy_below_pct`, `sell_above_pct` | `Target 3.00% · Hold 2.00–4.00%` |
| 6 | Visual band bar | Group card middle | `current_pct`, `exception_low_pct`, `buy_below_pct`, `sell_above_pct`, `exception_high_pct` | proportional marker bar |
| 7 | Band status pill | Group card header | `groups[].status`, `status_reason` | Buy / Hold / Reduce / Exception / Unknown |
| 8 | Action recommendation | Group card footer | `action_direction`, `action_reason`, `action_amount`, `raw_action_amount`, `action_target_pct`, `requires_exception_review`, `funding_source_note` | Exception leads with review warning; `below_rounding_step` says no action; shows floored + exact gap + "rounded in display currency" |
| 9 | Matched assets & exclusions | Group card disclosure | `matched_assets[]`, `oldest_snapshot_date`, `excluded_*`, `invalid_match_references` | list + warning captions |
| 10 | Overlap warning banner | Compass `RatioManagementBar` | `overlap_warnings` | warning notice when non-empty |
| 11 | Dashboard ratio strip | Dashboard `AllocationCard` footer (loaded in `Dashboard.tsx::loadStaticData`) | `ratioStatus.groups[]` | compact status pills + link to `/compass` |
| 12 | Valuation ratio holdings | `Valuation.tsx` `HoldingsTable` new "Ratio-Managed" subsection | `row.display_mode === "band_position"`, `row.band_position.*` | group share %, band range, status pill (no PE/signal) |
| 13 | Settings card | `/settings` `RatioRulesCard` inside `GeneralSettings.tsx` | `GET /ratio-management/settings` | denominator form + group CRUD |

---

## Section C: Demo Data Markers

Mockups and tests use only invented values (`Metal Basket`, `Alt Sleeve`, `DEMO_ALT_A`, `DEMO_ALT_B`,
`¥1,000,000`, `7% / 6–8%`, `3% / 2–4%`). Static UI copy lives in i18n JSON files.

---

## Section D: Component Reference

### D.1 Files (New & Modified)

| File | Change | Role |
|---|---|---|
| `ux-command-center/components/ratio/RatioManagementBar.tsx` | new | Compass ratio bar: denominator strip (clearly distinguishing net-of-EF vs gross allocation table), warnings, group cards, configure modal trigger |
| `ux-command-center/components/ratio/RatioBandVisual.tsx` | new | Pure zone bar (exception / buy / hold / reduce / exception + marker) |
| `ux-command-center/components/ratio/RatioConfigModal.tsx` | new | Modal for denominator & group CRUD |
| `ux-command-center/components/ratio/RatioEditorBody.tsx` | new | Shared editor body used by both `RatioConfigModal` and `RatioRulesCard` |
| `ux-command-center/components/ratio/ratioTypes.ts` | new | Section A TypeScript types |
| `ux-command-center/components/settings/RatioRulesCard.tsx` | new | Settings card rendered in `GeneralSettings.tsx` |
| `ux-command-center/src/services/api/ratio.ts` | new | 6 API methods using `authFetch` + error code translation |
| `ux-command-center/pages/Compass.tsx` | edit | Mount `<RatioManagementBar />` below KPI row; note gross-vs-net denominator distinction |
| `ux-command-center/pages/Dashboard.tsx` | edit | Fetch `api.getRatioManagementStatus()` inside `loadStaticData` (isolated catch) and pass to `<AllocationCard ratioStatus={...} />` |
| `ux-command-center/pages/dashboard/AllocationCard.tsx` | edit | Optional `ratioStatus` prop; render compact ratio strip in footer when groups exist (existing `dcy-null-share.test.tsx` unaffected when prop omitted) |
| `ux-command-center/pages/Valuation.tsx` | edit | Render rows with `display_mode === "band_position"` in a dedicated "Ratio-Managed Holdings" subsection inside `HoldingsTable` (instead of dropping them into Untracked Holdings) |
| `ux-command-center/components/settings/GeneralSettings.tsx` | edit | Mount `<RatioRulesCard />` |

All new files stay under 400 lines, use `components/operations/` primitives + `ActionErrorBanner`,
hoist bracketed Tailwind classes out of JSX, and register in `i18n-converted-files.json`.

### D.2 Interactive Controls (Rule 19)

Every button has an explicit handler or `disabled` state: Configure, Retry, Expand matched assets,
Save Denominator, Add Group, Edit Group, Save Group, Delete Group (with inline confirmation), Dismiss
error. All action buttons disable while saving. Failed saves retain user input inside the form.

---

## Section E: Data Quality Requirements

### E1. Language & Glossary

New keys in `ux-command-center/src/i18n/locales/{en,zh-CN}/reports.json` (under `ratio`),
`valuation.json` (under `ratioManaged`), and `errors.json` (under `ratio`), plus matching rows in
`docs/i18n-glossary.md` marked `⚠ needs owner ruling`:
Ratio Management (`比例管理`), Investable denominator (`可投资分母`), Emergency fund (`应急金`),
Emergency fund not set (`应急金未设置`), Buy zone / Hold zone / Reduce zone (`买入区 / 持有区 / 减仓区`),
Exception review (`例外评估`), Below rounding step (`差额不足一个取整步长，无需操作`), Rounding step
(`取整步长`), Designated funding source (`指定资金来源`), Ratio-managed holdings (`比例管理持仓`).

### E2. Currency & Rounding

- Status & percentages: CNY-authoritative.
- Money amounts: served reporting currency `R` via `ReportingContext`.
- `rounding_step`: applied directly in served currency `R` (`100` → `¥100` in CNY, `$100` in USD).
  UI notes "Rounded down in display currency" and shows the exact unrounded gap beside the floored
  action amount.

---

## Section F: Data Model Reference

### F1. Modules

| File | Role |
|---|---|
| `src/services/rebalanceable_holdings.py` | Shared active-rebalanceable holdings query & filter used by BOTH `build_compass_allocation` and `ratio_management.py` |
| `src/services/ratio_engine.py` | Pure `Decimal` math, validation (`RatioValidationError`), band status, floored action amounts. Zero I/O |
| `src/services/ratio_store.py` | SQL for `portfolio_denominator_settings` and `ratio_groups` |
| `src/services/ratio_management.py` | Public domain service (`get_ratio_management_status`, `get_ratio_settings`, `update_denominator_settings`, `create_ratio_group`, `update_ratio_group`, `delete_ratio_group`). Attaches `with_envelope` inside the service |
| `src/api/routes/_db_write.py` | Shared safe write helper (close read conn → thread + `connect_writable_with_retry` → `mark_dirty()` in `finally`), used by `valuation_d1.py` and `ratio_management.py` |
| `src/api/routes/ratio_management.py` | Thin HTTP layer |

### F2. Migration V232 (`src/database/migrations/232_ratio_management.sql`)

```sql
-- V232: Emergency fund denominator and asset-group ratio management (docs/api-specs/ratio-management.md).
-- Retention (AGENTS.md Rule 25): single settings row plus up to 20 group rows. Bounded.
-- Reversal: drop the two tables, remove V232 from connector.py, schema.sql and schema_version row 232.
CREATE TABLE IF NOT EXISTS portfolio_denominator_settings (
    id                    INTEGER PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    mode                  VARCHAR NOT NULL,
    fixed_amount          DECIMAL(18,2),
    fixed_currency        VARCHAR(8),
    linked_asset_ids_json VARCHAR,
    notes                 VARCHAR,
    updated_at            TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS ratio_groups (
    group_key             VARCHAR PRIMARY KEY,
    name                  VARCHAR NOT NULL,
    name_cn               VARCHAR,
    match_asset_ids_json  VARCHAR NOT NULL,
    match_classes_json    VARCHAR NOT NULL,
    target_pct            DECIMAL(6,2) NOT NULL,
    buy_below_pct         DECIMAL(6,2) NOT NULL,
    sell_above_pct        DECIMAL(6,2) NOT NULL,
    exception_low_pct     DECIMAL(6,2),
    exception_high_pct    DECIMAL(6,2),
    rounding_step         DECIMAL(12,2) NOT NULL DEFAULT 100.00,
    funding_source_note   VARCHAR,
    sort_order            INTEGER NOT NULL DEFAULT 0,
    notes                 VARCHAR,
    created_at            TIMESTAMP NOT NULL,
    updated_at            TIMESTAMP NOT NULL
);
```

Note: Inline comments contain no semicolons (safe for `_apply_sql_file`). Stop dev servers (check
port 8008 via `lsof`, not only `./dev.sh status`) before adding V232 to `connector.py`.

### F3. Complete Boundary & Edge-Case Rules

1. **Zero/negative investable net worth**: if `investable_net_worth_cny <= 0`, `effective_denominator`
   is `None` (`effective_denominator_reason = "investable_net_worth_zero"`) and every group gets
   `status = "unknown"`. Never call `share_pct` (which returns `0.0` on non-positive totals).
2. **`linked_assets` mode**:
   - Only active rebalanceable holdings are counted; linked IDs missing or zero-value are listed in
     `emergency_fund_unmatched_asset_ids`.
   - If ALL linked IDs are unmatched OR matched sum `<= 0` → `emergency_fund_status = "unknown"`,
     `emergency_fund_amount = None`, `effective_denominator = None`, `basis = "unavailable"`.
   - If SOME linked IDs are unmatched while matched sum `> 0` → `emergency_fund_status = "partial"`,
     `emergency_fund_reason = "partial_unmatched_assets"`, subtraction proceeds with prominent UI warning.
3. **`fixed_amount` mode**:
   - Converted to CNY for status calculation and to `R` for display via `ctx.to_r(fixed_amount, fixed_currency)`
     (and CNY conversion via `fx.latest(db, "USDCNY")` when `fixed_currency == "USD"`). Missing FX rate
     → `emergency_fund_status = "unknown"`, `effective_denominator = None` (never silent fallback).
   - If `emergency_fund_cny >= investable_net_worth_cny` → `effective_denominator = None`,
     `effective_denominator_reason = "emergency_fund_exceeds_portfolio"`.
4. **Group matching & exclusions**:
   - Only active rebalanceable holdings participate. Matched holdings outside rebalanceable scope are
     excluded and listed in `excluded_non_rebalanceable_asset_ids`.
   - Active holdings designated as `linked_assets` emergency fund are excluded from group numerators
     and listed in `excluded_emergency_fund_asset_ids`.
   - Configured `match_asset_ids` / `match_classes` not present in `asset_registry` / `taxonomy_classes`
     are listed in `invalid_match_references`. If a group has zero valid references → `status = "unknown"`,
     `status_reason = "invalid_match_references"`. If references are valid and currently have 0 active
     holdings → `group_value = 0`, `current_pct = 0.00`.
   - Holdings matching >1 group are surfaced in `overlap_warnings`.
5. **Exact `Decimal` status & action math**:
   - `pct_dec = (group_cny / denom_cny * Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`
   - Status evaluated against `pct_dec` (first match wins):
     `exception_low` (`< exception_low_pct`) → `exception_high` (`> exception_high_pct`) →
     `buy` (`< buy_below_pct`) → `reduce` (`> sell_above_pct`) → `hold`.
   - Raw gap in CNY computed from unrounded `Decimal` values:
     - `buy` / `exception_low`: `max(Decimal("0"), buy_below_pct / Decimal("100") * denom_cny - group_cny)`
     - `reduce` / `exception_high`: `max(Decimal("0"), group_cny - sell_above_pct / Decimal("100") * denom_cny)`
   - Convert `raw_cny` to `R` (`raw_r`, quantized to 2 decimals `ROUND_HALF_UP`).
   - `floored_r = (raw_r // step_dec) * step_dec`. If `floored_r == 0` (i.e. `raw_r < step_dec`):
     `action_direction = "none"`, `action_amount = 0.0`, `action_reason = "below_rounding_step"`.

---

## Section G: Tests & Gates

### G1. Backend Tests
- `tests/services/test_ratio_engine.py`: all 6 statuses at exact boundaries (`0.99`, `1.00`, `1.99`,
  `2.00`, `4.00`, `4.01`, `6.50`, `6.51`), `Decimal` floor rounding (including cases where float
  `math.floor` would under-count), `below_rounding_step`, `NaN`/`Inf`, pre-quantize validation
  (`4.996`/`5.004`, `0.001` step/amount), `group_key` slug & 20-group limit.
- `tests/services/test_ratio_management.py`: shared-query parity test asserting identical CNY & USD
  totals vs `build_compass_allocation(include_non_rebalanceable=False)`; all denominator modes
  (`unset`, `fixed_amount` CNY/USD, `linked_assets` full/partial/all-unmatched/zero); linked EF asset
  excluded from group numerator; non-rebalanceable asset excluded; invalid match references → `unknown`
  vs valid zero holdings → `0.00%`; multi-asset aggregation, deduplication, overlap warnings; CNY-status
  invariance under USD view with differing row/today FX rates; missing FX rate → `unknown`.
- `tests/api/test_valuation_routes.py`: update `test_ratio_bucket_rows_show_band_position_only` to
  use temp DB; test `band_position` populated from `ratio_management.py` and graceful degradation when
  ratio service raises.
- `tests/api/test_ratio_management_routes.py`: all 6 endpoints, every 404/409/422/503 code,
  `mark_dirty()`, USD envelope.
- `tests/api/money_endpoints.py` + `tests/api/test_money_registry_complete.py` (`46→47`, `32→33`) +
  `tests/api/test_tier_a_usd_values.py` (`32→33`) + golden capture (seeded with emergency fund & groups;
  verify ONLY the single new golden file is added!).
- `tests/api/test_no_200_on_failure.py` & `tests/api/test_rule12_error_contract.py` extended for new
  tables and GET routes.
- `tests/database/test_v232_ratio_management.py`: fresh vs upgraded schema parity, `CHECK (id = 1)`,
  idempotent re-run.

### G2. Frontend Tests
- `ux-command-center/tests/ratio-management.test.tsx`: unset EF notice (never `¥0`), partial EF
  warning, denominator strip, buy/hold/reduce/exception/below_rounding_step cards, EN & zh-CN copy,
  config modal create (409 handling)/edit/delete, Compass isolation on API error, Dashboard
  `AllocationCard` footer strip, Valuation `HoldingsTable` Ratio-Managed subsection, Settings
  `RatioRulesCard`.

### G3. Gates
- Prerequisite: Phase 1A committed cleanly on private `main` first; dev server stopped before V232.
- `./dev.sh verify --full`, `python main.py --check-integrity` (24/24), frontend `npm test` +
  `npm run build`, `./dev.sh smoke` (visual check of `/compass`, `/`, `/valuation`, `/settings` in EN
  & zh-CN), public export privacy scan (0 hits), Rule 6 DB change checklist before any production
  deploy, and independent Opus diff review before committing to private `main`.
