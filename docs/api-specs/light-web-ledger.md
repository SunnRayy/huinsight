# Light Web Ledger API & Architecture Specification (`P3` Widened)

**Status**: Approved v3
**Roadmap Package**: Phase 1D (`P3` widened — bank wealth dated flows, Gold & RSU web-managed ledger, formula-free Excel archive export)
**Related Plan**: `docs/plans/2026-08-09-release3-manual-asset-flows.md`
**Privacy**: Zero personal amounts, account names, holdings, bank names, or memo text. All examples use synthetic values or public demo fixtures.

---

## 0. Goals, Scope & Non-Negotiable Authority Invariants (`Rules 2, 7, 12, 13, 18, 25, 26`)

1. **Part 1 — Bank Wealth / Fixed Income / Pension Dated Cash Flows (`manual_asset_flows`)**:
   - Upgrades static cumulative `manual_asset_pnl` (V86) to dated `opening` / `in` / `out` cash-flow entries (`manual_asset_flows`) for exact lifetime P&L, accurate period P&L (`1m / 12m / 36m`), native-first multi-currency reporting (`CNY` / `USD` / `HKD`), and monthly reconciliation anomaly detection.
   - **Never writes `transactions` or `holdings`** (zero phantom unrealized P&L, zero `position_lots` / `attribution` contamination).
   - Excludes flow-tracked assets from `fs_cash_flow_candidates()` **from the opening month onward only** (preserving historical tags prior to opening!) and feeds post-opening manual flows into attribution / cash-flow reporting with an owner-visible before/after summary.
2. **Part 2 — Gold & RSU Web-Managed Ledger with Explicit Single-Writer Cut-Over (Closes `R17`)**:
   - Eliminates RSU upload race (`snapshot_date = read_timestamp`) and Gold two-sheet drift (`黄金持仓` vs `黄金交易记录`).
   - **Single-Writer Authority Guarantee (`Rules 13 & 18`)**: For each of `Gold_Excel` and `RSU_Excel`, **exactly ONE writer** is authoritative at any time (`ledger_source_authority.mode`: `'excel'` default vs `'web'` after audited cut-over).
   - **Canonical `source_system` Preservation**: Durable owner tables `web_ledger_entries` + `web_ledger_audit` project cleanly into `transactions` + `holdings` under canonical `source_system` (`'Gold_Excel'` / `'RSU_Excel'`), obeying DuckDB 1.4.3 FK-safe update/unlink rules, Rule 26 signs, acquisition-first FIFO cost, stored-only FX conversion, and all 24 integrity checks (including Blocking Check #6 on same-day Gold liquidation!).
   - When `mode == 'web'`: Excel readers (`orchestrator.py` and `main.py`) skip file read (`status='skipped'`, `reason='web_ledger_authoritative'`), `POST /settings/sources/upload/{reader}` returns **409 `ERR_SOURCE_IN_WEB_MODE`**, and Phase 1C Intake Desk blocks dropped Gold/RSU workbooks (`PF-00c`) while skipping stale committed disk Gold/RSU workbooks during pre-flight.
3. **Part 3 — Excel Archive & Reconciliation Export**:
   - One-click `.xlsx` download (`scope=all|gold|rsu|manual_flows`) writing **concrete pre-computed Python values ONLY (zero Excel formulas, per Rule 7 & `workbook_formulas.py`)**, passing `validate_gold_format()`, `validate_rsu_format()`, `PF-05a/b`, and `PF-06` round-trip for `scope=gold` and `scope=rsu`.
4. **Phase 3 MCP Readiness & Code Hygiene**:
   - Pure domain services under `src/services/light_ledger/` (`manual_flows.py`, `web_ledger.py`, `projection.py`, `archive_export.py`) with **zero** imports from `src/api/` or `fastapi`, `from __future__ import annotations` on every module, and **zero `*_cny` string literals or dict keys** anywhere in `src/services/light_ledger/` or `src/api/routes/light_ledger.py` (`tests/api/test_field_renames_clean.py:15`).
   - **Pre-V234 table-existence guard**: Every query touching `manual_asset_flows` or `ledger_source_authority` inside existing pipeline/service modules (`pnl/engine.py`, `north_star_flows.py`, `orchestrator.py`, `main.py`, `flow_rules.py`, `source_freshness.py`, `intake/preflight.py`) MUST guard with `information_schema.tables` existence checks (matching `src/services/pnl/manual.py:71-75`).

---

## 1. Database Schema (`V234` — `src/database/migrations/234_light_web_ledger.sql`)

Additive-only migration (mirrored verbatim in `src/database/schema.sql` and registered in `connector.py`).
**Migration runner rule**: ZERO semicolons (`;`) inside SQL comments!
**Retention policy (Rule 25)**: Owner-action bounded (human-entered rows only, matching `manual_asset_pnl` & `manual_asset_pnl_audit`; audit tables are append-only).
**Sync-safety structural guard**: Extend `tests/database/test_v86_manual_asset_pnl_migration.py` to assert ZERO writers in `src/sync`, `src/sources`, `src/fetchers` for all 5 tables below.

```sql
-- Sequences for light web ledger owner tables (owner-action bounded, human-entered only)
CREATE SEQUENCE IF NOT EXISTS seq_manual_asset_flows_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_manual_asset_flow_audit_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_web_ledger_entries_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_web_ledger_audit_id START 1;

-- Part 1: Dated cash flows for non-broker assets (Bank Wealth, Fixed Income, Pension)
CREATE TABLE IF NOT EXISTS manual_asset_flows (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_manual_asset_flows_id'),
    asset_id VARCHAR NOT NULL,
    flow_date DATE NOT NULL,
    direction VARCHAR NOT NULL CHECK (direction IN ('in', 'out', 'opening')),
    amount DECIMAL(20, 2) NOT NULL CHECK (amount > 0),
    currency VARCHAR NOT NULL DEFAULT 'CNY' CHECK (currency IN ('CNY', 'USD', 'HKD')),
    memo VARCHAR,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Enforce at most one opening flow per asset at the database layer
CREATE UNIQUE INDEX IF NOT EXISTS idx_manual_asset_flows_one_opening
    ON manual_asset_flows (asset_id)
    WHERE direction = 'opening';

-- Append-only audit log for manual_asset_flows (owner-action bounded)
CREATE TABLE IF NOT EXISTS manual_asset_flow_audit (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_manual_asset_flow_audit_id'),
    flow_id INTEGER NOT NULL,
    asset_id VARCHAR NOT NULL,
    action VARCHAR NOT NULL CHECK (action IN ('create', 'update', 'delete')),
    old_value VARCHAR,
    new_value VARCHAR,
    changed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Part 2: Single-writer authority switch for Gold_Excel and RSU_Excel
CREATE TABLE IF NOT EXISTS ledger_source_authority (
    source_system VARCHAR PRIMARY KEY CHECK (source_system IN ('Gold_Excel', 'RSU_Excel')),
    mode VARCHAR NOT NULL DEFAULT 'excel' CHECK (mode IN ('excel', 'web')),
    cutover_date DATE,
    cutover_at TIMESTAMP,
    note VARCHAR,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (mode = 'excel' OR cutover_date IS NOT NULL)
);

-- Part 2: Owner-authoritative web ledger entries for Gold and RSU (precision matches transactions)
CREATE TABLE IF NOT EXISTS web_ledger_entries (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_web_ledger_entries_id'),
    source_system VARCHAR NOT NULL CHECK (source_system IN ('Gold_Excel', 'RSU_Excel')),
    asset_id VARCHAR NOT NULL,
    transaction_date DATE NOT NULL,
    transaction_type VARCHAR NOT NULL CHECK (transaction_type IN ('buy', 'sell', 'interest', 'vest')),
    quantity DECIMAL(20, 8) NOT NULL CHECK (quantity > 0),
    unit_price DECIMAL(20, 8) NOT NULL CHECK (unit_price >= 0),
    gross_amount DECIMAL(20, 2) NOT NULL CHECK (gross_amount >= 0),
    commission_fee DECIMAL(20, 4) NOT NULL DEFAULT 0 CHECK (commission_fee >= 0),
    currency VARCHAR NOT NULL CHECK (currency IN ('CNY', 'USD')),
    account VARCHAR,
    tax_withheld_shares DECIMAL(20, 8) CHECK (tax_withheld_shares IS NULL OR tax_withheld_shares >= 0),
    bank_receipt DECIMAL(20, 2) CHECK (bank_receipt IS NULL OR bank_receipt >= 0),
    memo VARCHAR,
    archived_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (
        (source_system = 'Gold_Excel' AND currency = 'CNY' AND transaction_type IN ('buy', 'sell', 'interest'))
        OR
        (source_system = 'RSU_Excel' AND currency = 'USD' AND transaction_type IN ('vest', 'sell'))
    )
);

-- Append-only audit log for web_ledger_entries and authority transitions (owner-action bounded)
CREATE TABLE IF NOT EXISTS web_ledger_audit (
    id INTEGER PRIMARY KEY DEFAULT nextval('seq_web_ledger_audit_id'),
    entry_id INTEGER,
    source_system VARCHAR NOT NULL,
    action VARCHAR NOT NULL CHECK (action IN ('create', 'update', 'delete', 'cutover_to_web', 'revert_to_excel')),
    old_value VARCHAR,
    new_value VARCHAR,
    changed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

- `archived_at TIMESTAMP` prevents re-cutover double-counting: `/revert` sets `archived_at = CURRENT_TIMESTAMP` on active rows for that `source_system`, and all active queries (`GET /entries`, `project_source_to_pipeline`) filter `archived_at IS NULL`.
- Owner input & stored `web_ledger_entries.quantity`, `gross_amount`, `commission_fee` are ALWAYS **positive magnitudes**; projection deterministically applies canonical Rule 26 `transactions` signs.

---

## 2. Part 1 — Bank Wealth / Fixed Income / Pension Flows (`manual_flows.py`)

### 2.1 Scope, Eligibility, Future-Date Guard & Opening Constraints
- Return **404 `ERR_ASSET_NOT_FOUND`** if `asset_id` does not exist in `holdings` / `asset_registry` (matching `manual_pnl.py:229-233`).
- Reuse **`src/services/pnl/manual.py::is_manually_loggable(asset_id, has_reader_transactions=...)`** (`manual.py:44`). Ineligible assets return **422 `ERR_ASSET_NOT_ELIGIBLE`**.
- **Future-date guard**: Reject `flow_date > app_today()` (computed in configured owner timezone, default `Asia/Shanghai`, NOT UTC!) with **422 `ERR_FUTURE_DATE`**.
- At most ONE `opening` row per `asset_id` (enforced by DB partial unique index + **409 `ERR_OPENING_ALREADY_EXISTS`**).
- **Date boundary**: Reject any `in` or `out` flow with `flow_date <= opening_date` with **422 `ERR_FLOW_BEFORE_OPENING`**.
- **Delete guard**: Refuse `DELETE` on an asset's sole `opening` row (**409 `ERR_OPENING_REQUIRED_FOR_FLOWS`**) if post-opening `in`/`out` rows still exist AND no valid V86 cost-basis bridge (`cost_basis_cny IS NOT NULL AND cost_basis_cny > 0`) exists underneath it.

### 2.2 Balance-Date Normalization, Pending Flows, Period P&L & Multi-Currency (`pnl/models.py`, `pnl/engine.py`, `pnl/in_r.py`, `pnl/wealthos.py`, `routes/performance.py`)

1. **Financial Summary Month-End Normalization (CRITICAL)**:
   - Financial Summary balance snapshots are stored with `snapshot_date = YYYY-MM-01` but hold **calendar month-end** values (`docs/architecture/data-pipeline-v6.md:505-506`).
   - Before comparing ANY balance snapshot against `flow_date`, convert every `Financial_Summary_Excel` / `Consolidated` month-start label `YYYY-MM-01` to its calendar month-end date (`calendar.monthrange(y, m)[1]`, reusing `flow_rules.py:378` logic!).
   - **Single source per asset in balance walk**: Pick ONE canonical holdings source per asset (e.g., prefer `Financial_Summary_Excel` / `Consolidated` for FS-backed assets and exclude duplicate secondary rows such as PIS rows for `Pension_Personal`) so consecutive monthly balances never oscillate between two sources.
2. **Zero-Loss V86 Opening Bridge**:
   - Synthesize an implicit `opening` baseline from `manual_asset_pnl` **ONLY when `cost_basis_cny IS NOT NULL AND cost_basis_cny > 0`**.
   - Realized-only V86 rows (`cost_basis_cny IS NULL`) do **NOT** synthesize `opening = 0`; adding an `in`/`out` flow requires an explicit `opening` row first (**422 `ERR_OPENING_REQUIRED`**).
   - While an implicit V86 bridge is active (no explicit `opening` row in `manual_asset_flows`), carry `opening_realized = COALESCE(manual_asset_pnl.realized_pnl_cny, 0)` additively into `lifetime_return`. Once an explicit `opening` row exists, `manual_asset_flows` takes full precedence and suppresses V7.9.0 stale-cost warnings.
3. **Pending Flows Newer Than Latest Balance (Prevents Instant Phantom Loss!)**:
   - Let `latest_balance_effective_date` be the month-end-normalized date of the asset's latest balance snapshot.
   - If NO balance snapshot exists with `effective_date >= opening_date`: return `lifetime_return = None`, `unrealized = None`, `realized = None` with explicit reason `"no_balance_since_opening"`.
   - Count ONLY flows with `flow_date <= latest_balance_effective_date` in `net_in` and `lifetime_return`!
   - Any flows with `flow_date > latest_balance_effective_date` are excluded from the return equation and returned separately as `pending_flows` (`pending_flow_count`, `pending_inflow`, `pending_outflow`), so a deposit logged today NEVER shows as an instant loss while waiting for month-end!
4. **Lifetime P&L (Principal-First Withdrawal Convention)**:
   - Over counted flows (`flow_date <= latest_balance_effective_date`):
     - `net_in = opening + Σ(in) - Σ(out)`
     - `lifetime_return = market_value + Σ(out) - Σ(in) - opening (+ opening_realized if implicit bridge)`
     - `cost_basis = max(0, net_in)`
     - If `cost_affects_unrealized == False` (cash-equivalent wealth): `unrealized = 0`, `realized = lifetime_return`. Else: `unrealized = market_value - cost_basis`, `realized = lifetime_return - unrealized`.
5. **Period P&L (`scope.mode == "period"`, Fixing Both Opening-Inside-Window & `performance.py` Double-Count!)**:
   - Walk single-source monthly balances **without filtering `is_shadow = FALSE`**, with every FS label normalized to calendar month-end (`effective_date`).
   - **Opening inside the period window (`opening_date > start_date`)**:
     - Do NOT read a pre-opening `B[start]` (which predates unlogged history!).
     - Instead, if an opening balance `B[open]` exists at `opening_date` (explicit `opening` balance or snapshot at `opening_date`'s month-end, or V86 `market_value_at_log`), clamp period start to `opening_date` and compute `R[period] = B[end] - B[open] - Σ(in in (opening_date, end_eff_date]) + Σ(out in (opening_date, end_eff_date])`.
     - If no balance exists at `opening_date` or `end_eff_date < opening_date`: return `None` with explicit reason `"opened_within_period"`.
   - **Normal case (`opening_date <= start_date`)**:
     - `B[start]` = latest normalized snapshot with `effective_date <= start_date`; `B[end]` = latest normalized snapshot with `effective_date <= end_date`.
     - Sum flows strictly inside `(start_eff_date, end_eff_date]`: `R[period] = B[end] - B[start] - Σ(in) + Σ(out)`.
   - **Preventing `performance.py:282-299, 440-457` & `in_r.py:188-189` Double-Count**:
     - Add explicit `flow_tracked_period: bool = False` on `AssetPnL` (`src/services/pnl/models.py`).
     - In `scope.mode == "period"` for flow-tracked assets: set `flow_tracked_period = True`, `unrealized = 0.0`, `realized = R[period]`, `lifetime = R[period]`, `cost_basis = None`, `has_known_cost = False` (or keep `cost_basis` informational only).
     - Update `src/services/pnl/in_r.py:188-189` and `src/api/routes/performance.py:282-299, 440-457` so when `flow_tracked_period` is `True`, they NEVER recompute `unrealized = value - cost` and instead preserve `unrealized = 0.0, realized = R[period], total = R[period]`.
6. **Native-First Multi-Currency (`pnl/in_r.py` & `pnl/wealthos.py:186`, Rule 2 items 1 & 2)**:
   - Sum each flow natively when `flow.currency == R`; convert each non-`R` flow at its own `flow_date` via `ctx.to_r(amount, flow.currency, flow_date)` (propagating `None` + `missing_rate` when any required dated FX rate is missing).
   - For holdings stored in CNY whose flows are denominated in USD (e.g., a USD bank bond product stored as a CNY balance in Financial Summary): convert the CNY balance to USD at `latest_balance_effective_date` via `ctx.to_r(..., "CNY", ...)` when computing `lifetime_pl_native` in USD, and update `src/services/pnl/wealthos.py:186` accordingly.
7. **Month-Scoped `fs_cash_delta` Exclusion & Attribution Replacement Feed (`north_star_flows.py`, `attribution.py`)**:
   - In `src/services/north_star_flows.py::fs_cash_flow_candidates()`: exclude an asset **ONLY for months `YYYY-MM >= opening_date.strftime("%Y-%m")`** — NEVER drop pre-opening historical `fs_cash_delta` candidates or erase existing historical tags!
   - Feed post-opening `manual_asset_flows` (`in` → external contribution, `out` → external withdrawal) into `north_star_flows` / `attribution.py` so post-opening months are accounted for cleanly instead of staying "untagged" with unclickable prompts.
   - **Internal transfers (owner ruling 2026-12-24 + B74)**: either a whole-month tag (`cash_flow_tags`, `source_table = 'fs_cash_delta'`, key `fscash:{asset_id}|{YYYY-MM}`, which remains taggable, visible, and removable in Cash Flow Classification after the opening, whatever the month's net balance change (B76: below ¥1,000, 0, or before the candidate floor month; never shown as orphaned)) **or** a per-dated-flow tag (`source_table = 'manual_asset_flows'`, key `{flow_id}`, `classification = 'internal_transfer'` only) excludes the affected flow(s) from contributions and withdrawals in `/north-star/contributions`, the Monthly Attribution summary, and `before_after_impact`, while `by_classification` counts them under `internal_transfer`. They stay in the asset's return, its cost, and its transfer effect. Deleting a dated flow removes any matching `manual_asset_flows` tag in the same transaction; neither dated flows nor covered post-opening months enter `list_unclassified_flows()`. One rule for every reader: `FlowFeed.external_flows` / `is_flow_internal` / `internal_tag_source` / `contribution_reason`.
   - Return a `before_after_impact` preview (`historical_tags_preserved`, `replaced_months`, `prior_contribution_total`, `projected_contribution_total`) when recording the first `opening` flow for an asset that previously had `fs_cash_delta` tags.
8. **Reconciliation Anomaly Detector (Advisory Only — NOT a 25th integrity check)**:
   - Using month-end-normalized balances `B[m-1], B[m]` (for `m > opening_month`), compute `R[m] = B[m] - B[m-1] - I[m] + W[m]`.
   - Flag advisory anomaly if `|R[m]| / max(B[m-1], 1) > 0.15` AND `|R[m]| >= 1000` (CNY equivalent): negative → `likely_unlogged_out`, positive → `likely_unlogged_in`.

---

## 3. Part 2 — Gold & RSU Web-Managed Ledger & Single-Writer Cut-Over (`web_ledger.py`, `projection.py`)

### 3.1 Validation Guards (Run ALL Checks BEFORE Tx 1!)
**Atomicity Rule**: Every validation, oversell, FIFO-non-null, cut-over, and sync-running check MUST execute **before** Tx 1 writes anything so a `refused` exception (409/422) NEVER occurs after an unlink transaction has committed (`db_write.py:28-30`)!
- **Future-date guard**: Reject `transaction_date > app_today()` (`Asia/Shanghai` / configured app tz) with **422 `ERR_FUTURE_DATE`**.
- **Immutable identity on `PUT`**: Forbid changing `asset_id` or `source_system` on `PUT /entries/{id}` (**422 `ERR_IMMUTABLE_FIELD`**).
- **`Gold_Excel`**:
  - `asset_id == 'ALTS_Paper_Gold'`, `currency == 'CNY'`, `transaction_type in ('buy', 'sell', 'interest')`.
  - For `'buy'`/`'sell'`: `unit_price > 0`, `gross_amount > 0`, `abs(gross_amount - quantity * unit_price) <= max(Decimal('0.05'), gross_amount * Decimal('0.01'))` (`ERR_AMOUNT_PRICE_MISMATCH`), and `commission_fee <= gross_amount` on `'sell'`. For `'interest'`: `unit_price = 0`, `gross_amount = 0`, `commission_fee = 0`.
- **`RSU_Excel`**:
  - `asset_id` matches `^RSU_[A-Z0-9.-]+$`, `currency == 'USD'`, `transaction_type in ('vest', 'sell')`.
  - `unit_price > 0`, `gross_amount > 0`, `abs(gross_amount - quantity * unit_price) <= max(Decimal('0.05'), gross_amount * Decimal('0.01'))`.
  - On `'vest'`: optional `tax_withheld_shares` MUST satisfy `0 <= tax_withheld_shares <= quantity`.
  - On `'sell'`: `tax_withheld_shares` must be `None`; `commission_fee <= gross_amount`.
- **Same-day acquisition-first running balance & FIFO guard**:
  - Order transactions by `(transaction_date ASC, acquisition_priority ASC, id ASC)` where acquisitions (`buy`, `vest`, `interest`) have priority `0` and `sell` has priority `1`!
  - Verify cumulative running balance stays `>= -1e-6` at EVERY step (422 `ERR_INSUFFICIENT_QUANTITY`).
  - Verify acquisition-first FIFO cost computation yields a valid non-`None` remaining cost when final quantity `> 0`; if it returns `None`, refuse the write with **422 `ERR_FIFO_COST_UNRESOLVABLE`**.

### 3.2 Audited Cut-Over Lifecycle (`excel` ↔ `web`)
- **`GET /light-ledger/authority`**: Returns per-source `{source_system, mode, cutover_date, cutover_at, historical_tx_count, web_entry_count, latest_historical_tx_date, ledger_qty, current_holding_qty, qty_mismatch, unsynced_upload_exists, current_holding_asset_ids}`.
- **`POST /light-ledger/authority/{source_system}/cutover`**:
  - Re-checks `is_sync_running_fn()` INSIDE the write lock → **409 `ERR_SYNC_IN_PROGRESS`** if true.
  - Validates `latest_historical_tx_date <= cutover_date <= app_today()` (**422 `ERR_INVALID_CUTOVER_DATE`**).
  - Refuses with **409 `ERR_UNSYNCED_UPLOAD_EXISTS`** if `source_upload_history` has an upload newer than the last completed sync for that reader.
  - Compares ledger cumulative quantity vs current active `holdings.quantity`: if mismatch `>= 0.01` (Gold) or `>= 1e-6` (RSU), returns **422 `ERR_CUTOVER_QTY_MISMATCH`** (with both quantities in error detail) unless `acknowledge_mismatch: true`!
  - Sets `mode='web'`, `cutover_date`, `cutover_at` + appends `cutover_to_web` audit row. All new web entries MUST have `transaction_date > cutover_date` (**422 `ERR_BEFORE_CUTOVER_DATE`**).
- **`POST /light-ledger/authority/{source_system}/revert`**:
  - Re-checks `is_sync_running_fn()` INSIDE the write lock → **409 `ERR_SYNC_IN_PROGRESS`**.
  - Refuses **409 `ERR_WEB_ENTRIES_EXIST`** if active (`archived_at IS NULL`) web entries exist unless `confirm_drop_web_projection: true`.
  - Runs V200 two-transaction unlink → delete projected `web:%` rows + set `archived_at = CURRENT_TIMESTAMP` on active `web_ledger_entries` + set `mode = 'excel'` + append `revert_to_excel` audit row + re-derive today's `holdings` from remaining frozen historical transactions.

### 3.3 DuckDB-1.4.3 FK-Safe Projection, Trade-Log Rules & Integrity-Safe Holdings (`projection.py`)

1. **Sync-Race Guard on ALL Writes**: Pass `is_sync_running_fn: Callable[[], bool]` from the route (`bool(current_sync().get("running"))`) into `POST`/`PUT`/`DELETE`/cutover/revert and re-check INSIDE `write_in_thread` before any mutation (**409 `ERR_SYNC_IN_PROGRESS`**).
2. **DuckDB 1.4.3 Secondary-Index FK-Safe `transactions` Projection (Verified Live!)**:
   - Because `transactions` has secondary indexes on `transaction_date` and `asset_id` (`schema.sql:474, 984`), **even `SET transaction_date = transaction_date` throws a DuckDB FK error on a row referenced by `trade_logs.linked_transaction_id`!**
   - **`POST /entries`**: `INSERT` ONLY the single new projected row (`source_event_key = f"web:{entry.id}"`, canonical `source_system`, Rule 26 signs).
   - **`PUT /entries/{id}` (same `transaction_date`)**: `UPDATE transactions SET transaction_type=?, quantity=?, price_unit=?, amount_gross=?, amount_net=?, commission_fee=?, memo=? ... WHERE source_system = ? AND source_event_key = ?` — **explicitly OMITTING `transaction_date` and `asset_id` from `SET`!** Preserves `transactions.id` and existing `trade_logs` links cleanly.
   - **`PUT /entries/{id}` (`transaction_date` changed)**: Use two-transaction pattern (all validation already passed beforehand!):
     - **Tx 1 (committed)**: record linked `trade_logs.id`s, then `UPDATE trade_logs SET linked_transaction_id = NULL WHERE linked_transaction_id = ?` and `UPDATE holdings SET derived_from_transaction_id = NULL WHERE derived_from_transaction_id = ?`.
     - **Tx 2 (committed)**: `UPDATE transactions SET transaction_date = ?, ... WHERE id = ?`, update `web_ledger_entries` + `web_ledger_audit`, re-link the previously linked `trade_logs` row(s) (`UPDATE trade_logs SET linked_transaction_id = ? WHERE id = ?`, also updating `log_date` if auto-backfilled), and re-derive `holdings`.
   - **`DELETE /entries/{id}` & `/revert`**: Two-transaction V200 pattern (all validation passed beforehand!):
     - **Tx 1 (committed)**: unlink `trade_logs.linked_transaction_id = NULL` and `holdings.derived_from_transaction_id = NULL`.
     - **Tx 2 (committed)**: delete `transactions` row, delete/archive `web_ledger_entries`, append `web_ledger_audit`, handle unlinked `trade_logs` explicitly (delete auto-backfilled `trade_logs` rows whose `origin`/`source` is backfill so sync doesn't leave stale duplicates; keep owner-authored decision logs, and backfilled ones the owner judged (`owner_verdict_sql`), with `linked_transaction_id = NULL` and `verification_status` = `'verified'` when `verdict` is set, else `'pending'`), and re-derive `holdings`.
   - **During Sync (`project_source_to_pipeline`)**: Reconcile diffs per `source_event_key` using the exact same non-destructive `INSERT` / non-indexed `UPDATE` / two-tx rules (never delete-all-and-reinsert!).
3. **Holdings Re-Derivation, Same-Day Liquidation Check #6, FIFO Cost & Restatement**:
   - **Auto-register new assets**: Insert into `asset_registry` + `asset_source_mappings` if missing (`orchestrator.py:143-170`).
   - **Acquisition-first FIFO unit cost for BOTH Gold & RSU**: Extend `src/services/portfolio_helpers.py::fifo_remaining_position` with deterministic same-day ordering (`buy`/`vest`/`interest` before `sell`), divide returned remaining total cost by remaining quantity to set `cost_price_unit` (refusing write if `None` when qty > 0).
   - **Stored-only FX on request paths (`Rule 2 item 4`)**: Build `RunRates` from stored `fx.latest(db, "USDCNY")` (zero live network I/O inside `_WRITING`; fallback `fallback_run_rates()` only if `fx_daily` is empty); during Sync P2 pass `result.run_rates`. Convert via `fx.convert_row(...)` so Check #18 always passes.
   - **Price lookup & `price_freshness.py:20`**: Add `'web_ledger'` to the not-live price-source list in `src/services/price_freshness.py:20`. Use latest `market_daily` close (`price_source = 'market_daily'`, `price_updated_at = min(md.date, app_today())`) or fallback to latest tx `unit_price` (`price_source = 'web_ledger'`, `price_updated_at = latest_tx.transaction_date`).
   - **Shadow & Same-Day Liquidation Fix (Fixes Blocking Check #6!)**:
     - Extend `src/sync/phases/_shadow.py:154` and `:355` from `z.source_system = 'RSU_Excel'` to **`z.source_system IN ('RSU_Excel', 'Gold_Excel')`**.
     - When derived `quantity > 0`: upsert row at `snapshot_date = app_today()` (`is_shadow = FALSE`) AND shadow strictly older active rows for `(source_system, asset_id)`.
     - When liquidated (`quantity == 0`): upsert zero row at `snapshot_date = app_today()` (`quantity = 0, market_value = 0, market_value_native = 0, fx_rate = (1.0 if CNY else NULL), fx_date = NULL, price_updated_at = NULL, is_shadow = FALSE`) AND **explicitly un-shadow that asset's newest strictly-prior row with `COALESCE(quantity, 0) != 0`** (fixing same-day liquidation when yesterday's row was already shadowed by an earlier today write!).
   - **Back-dated Entry Restatement (Both RSU AND Gold!)**:
     - Add optional `*, commit: bool = True, min_date: Optional[date] = None` to `src/sync/phases/rsu_restate.py::restate_rsu_holdings` / `plan_restatement` (and generalize or add sibling `restate_gold_holdings(db, *, commit=False, min_date=...)`) scoped strictly to `snapshot_date >= min_affected_web_date` (`> cutover_date`) so back-dated post-cutover edits keep daily rows accurate for BOTH RSU and Gold without nested transaction crashes!
4. **Pipeline, Freshness, TWR & Intake Desk Integrations (all with `information_schema.tables` guards!)**:
   - **Excel reader skip (`orchestrator.py:483, 602` AND `main.py:218, 311`)**: Check `ledger_source_authority.mode == 'web'` **BEFORE** the `enabled` gate! Record `status="skipped"`, `error="web_ledger_authoritative"` (NEVER add to `empty_verified_sources`!), and reconcile web projection idempotently — **WITHOUT advancing `holdings.snapshot_date` to today during sync when no new web entry exists** (so `source_completeness` stays honest!). Update `docs/architecture/data-pipeline-v6.md` in same PR (Rule 13).
   - **Direct upload guard (`src/api/routes/settings.py:1344`)**: Return **409 `ERR_SOURCE_IN_WEB_MODE`** when uploading to `gold`/`rsu` in `'web'` mode.
   - **Phase 1C Intake Desk (`src/services/intake/preflight.py`)**: Pass `db` into `_resolve_merged_context`: (a) emit blocking **`PF-00c`** if a `gold`/`rsu` workbook is staged while `mode == 'web'`; (b) skip loading stale committed disk Gold/RSU workbooks when `mode == 'web'`, and read web-managed Gold grams & RSU cumulative shares directly from DB for `PF-06` and `PF-08`!
   - **Source Freshness (`src/services/source_freshness.py`)**: When `mode == 'web'` for `gold` or `rsu`, return `stale_status = "exempt"`, `file_stale = False`, `web_managed = True`, `data_through = max(last_tx_date, cutover_date)` (prevents false 46-day upload alerts for quarterly RSUs).
   - **TWR Completeness (`src/financial_analysis/flow_rules.py::source_completeness`)**: Do NOT silently auto-complete TWR when `mode == 'web'`. Because sync no longer stamps `holdings.snapshot_date = today` without an entry, `source_completeness` honestly requires either a transaction in/after the month OR the existing owner `"no-activity:{source}:{YYYY-MM}"` confirmation (ensuring a forgotten Gold trade or RSU vest never silently completes TWR!).

---

## 4. Part 3 — Excel Archive & Reconciliation Export (`archive_export.py`)

Pure function: `build_archive_workbook(db, *, scope: Literal["all", "gold", "rsu", "manual_flows"] = "all") -> tuple[bytes, str]`

- Uses `openpyxl.Workbook()` writing **concrete Python values ONLY (ZERO Excel formulas!)**.
- **Exact Round-Trip Compatible Schemas** (round-trip reader validation applies to `scope="gold"` and `scope="rsu"`):
  1. **`scope="gold"`** (`Gold_transactions_archive_YYYYMMDD.xlsx`) — MUST pass `validate_gold_format()`, `PF-06`, and `workbook_formulas.uncached_formula_cells() == 0`:
     - Sheet `黄金持仓`: `标的名称` (`"纸黄金"`), `持有数量`, `单位` (`"克"`), `平均成本价`, `单价`, `当前市值`, `未实现盈亏`, `交易账户` (non-empty e.g. `"汇总"`; writes a 0-gram row when liquidated so sheet is never empty).
     - Sheet `黄金交易记录`: `交易日期`, `标的名称` (`"纸黄金"`), `交易类型` (`买入`/`卖出`/`结息`), `金额`, `数量` (ALWAYS positive), `价格`, `手续费`, `交易账户`, `来源`.
  2. **`scope="rsu"`** (`RSU_transactions_archive_YYYYMMDD.xlsx`) — MUST pass `validate_rsu_format()`, `PF-05a/b`, and `workbook_formulas.uncached_formula_cells() == 0`:
     - Sheet `Transactions`: `交易日期`, `资产名称` (reverse-mapped via `load_id_field_maps(db, "rsu")`, fallback `asset_id.removeprefix("RSU_")`, NEVER raw `RSU_*`!), `交易类型` (`"RSU Vest"` for `vest`, `"Sell"` for `sell` / `sell_to_cover`), `单位` (`"股"`), `数量` (`+` vest / `−` sell), `单位价格_USD`, `总金额_USD` (`+` vest / `−` sell), `手续费_USD` (`>= 0`), `备注`, `到账金额`, `代扣税股数`, `来源`.
  3. **`scope="manual_flows"`** (`Manual_Asset_Flows_archive_YYYYMMDD.xlsx`):
     - Sheets `资金流水` (`流水日期 | 资产ID | 资产名称 | 方向 | 金额 | 币种 | 备注 | 记录时间`) and `汇总核对` (`资产ID | 资产名称 | 期初本金 | 累计转入 | 累计转出 | 净投入 | 当前市值 | 累计收益 | 月度核对状态`).
  4. **`scope="all"`** (`Huinsight_Ledger_Archive_YYYYMMDD.xlsx`): combines all sheets in one workbook.
- Served via read-only `Depends(get_db)` as `StreamingResponse`; frontend downloads via `authFetch` (`src/services/authFetch.ts`).

---

## 5. API Endpoints (`src/api/routes/light_ledger.py`, prefix `/light-ledger`, mounted in `ALL_ROUTERS` → `/api/light-ledger/*`)

- **Zero `*_cny` string literals or dict keys** anywhere in `src/services/light_ledger/` or `src/api/routes/light_ledger.py` (`test_field_renames_clean.py`).
- **Reporting-currency registry**:
  - `GET /light-ledger/manual-flows`: `Depends(reporting_context(usd=True))` + `with_envelope(payload, ctx)` sharing single `get_db`; derived per-asset P&L summaries in `ctx.currency`, individual flow rows in native `amount` + `currency`, plus `pending_flows` and `before_after_impact` preview.
    - Each flow row has `counted` (is it in the asset's return?) and, separately, `contribution_counted: boolean` with `contribution_reason: null | "internal_transfer_tag" | "opening_balance" | "opening_required" | "superseded_by_reader_ledger"` (is it new money or a withdrawal?) plus `internal_tag_source: "flow" | "month" | null` (provenance of an active `internal_transfer` tag: per-dated-flow, whole-month, or none). `false` always has a reason.
    - Each asset has `currency: "CNY" | "USD" | "HKD" | null`, the asset's own currency: the exposure currency (`ExposureConfig.exposure_currency`, `native-values.md` A4) before `holdings.currency`, because the Financial Summary stores a dollar product as a CNY balance. `null` when neither knows it or a flow cannot be entered in it; never a guess.
    - Without `asset_id` the body also has `eligible_assets: [{asset_id, asset_name, currency}]`, by name: every asset `POST` accepts that is held now or already has a flow or a logged cost (`flow_assets.py`).
    - **Registered in `MONEY_ENDPOINTS` (Tier A)** with captured golden fixture and updated counts in `tests/api/test_money_registry_complete.py`.
  - `GET /light-ledger/entries`, `GET /light-ledger/authority`, `GET /light-ledger/export`: non-envelope / binary (NOT in `MONEY_ENDPOINTS`).
- All write endpoints pass domain validation/conflict exceptions via `write_in_thread(..., refused=(...))` (raising BEFORE Tx 1!).

| Method & Route Path | Purpose | Status Codes |
|---|---|---|
| `GET /light-ledger/manual-flows` | List `manual_asset_flows` (`?asset_id=...`) + derived P&L summary (in reporting currency `R`) + `pending_flows` + V86 bridge + advisory anomalies. | 200, 404, 500 |
| `POST /light-ledger/manual-flows` | Record dated flow (`{asset_id, flow_date, direction, amount, currency, memo?}`); returns `before_after_impact` on first opening. | 201, 404, 409, 422, 500 |
| `PUT /light-ledger/manual-flows/{flow_id}` | Update flow + write `manual_asset_flow_audit`. | 200, 404, 409, 422, 500 |
| `DELETE /light-ledger/manual-flows/{flow_id}` | Delete flow (guards sole opening when post-opening flows remain without V86 bridge) + audit. | 200, 404, 409, 500 |
| `GET /light-ledger/authority` | Get single-writer cut-over status, qty parity check, and unsynced-upload status for `Gold_Excel` & `RSU_Excel`. | 200, 500 |
| `POST /light-ledger/authority/{source_system}/cutover` | Activate `'web'` mode (`{cutover_date, note?, acknowledge_mismatch?}`); checks sync, unsynced upload, date bounds, qty parity. | 200, 404, 409, 422, 500 |
| `POST /light-ledger/authority/{source_system}/revert` | Revert `'web'` → `'excel'` (V200 FK unlink, archives `web_ledger_entries`, re-derives `holdings`). | 200, 404, 409, 422, 500 |
| `GET /light-ledger/entries` | List active (`archived_at IS NULL`) `web_ledger_entries` (`?source_system=...&asset_id=...`). | 200, 500 |
| `POST /light-ledger/entries` | Record Gold/RSU web entry → FK-safe `INSERT` + acquisition-first FIFO cost + stored-FX `holdings` update + restatement. | 201, 409, 422, 500 |
| `PUT /light-ledger/entries/{entry_id}` | Update Gold/RSU web entry → non-indexed in-place `UPDATE` (or two-tx on date change) + `holdings` re-derivation + restatement. | 200, 404, 409, 422, 500 |
| `DELETE /light-ledger/entries/{entry_id}` | Delete Gold/RSU web entry → V200 FK-safe delete + `trade_logs` cleanup + `holdings` re-derivation + restatement. | 200, 404, 409, 422, 500 |
| `GET /light-ledger/export` | Download `.xlsx` archive (`?scope=all|gold|rsu|manual_flows`, concrete values only, zero formulas). | 200, 422, 500 |

---

## 6. Frontend UX (`Rule 25` — Zero New Top-Level Menu; All New Files ≤ 400 Lines)

All new components under `ux-command-center/components/light-ledger/` (registered in `i18n-converted-files.json`, Demo Mode `.money-value` compliant, `typedNumber.ts` for numeric inputs, inline errors next to Save/Delete buttons, scrollable `ModalShell` within 900px viewport, `authFetch` for `.xlsx` downloads):

1. **`ux-command-center/pages/WealthOS.tsx`** (keep page diff tiny — delegate to `components/light-ledger/` & `components/wealthos/LogPnlDialog.tsx`):
   - Upgrade `components/wealthos/LogPnlDialog.tsx` into tabbed **Cash Flows & P&L** modal (Cash Flows tab default showing V86 opening bridge, dated flows, `pending_flows` badge, `before_after_impact` preview on first opening, Add/Edit/Delete, advisory anomalies; Legacy Cumulative V86 tab marked "Superseded by cash flows" when flows exist).
   - Add **"Export Archive (.xlsx)"** action in header toolbar using `authFetch`.
   - **Currency default**: the form starts in the asset's own `currency` and follows the selected asset until the owner picks a currency by hand; saving or cancelling an edit returns to following. With `currency: null` the select is empty and saving asks for a choice.
   - An `internal_transfer_tag` row shows an "Internal transfer" pill beside its return status, with one line of explanation under the table.
2. **`ux-command-center/pages/TransactionBrowser.tsx`** (keep page diff minimal — delegate to `components/light-ledger/`):
   - The Bank Wealth tab lists `eligible_assets` as soon as it opens (`ManualFlowAssetPicker.tsx`), with an ID field for an asset not listed, a retry after a failed load and a line for an empty list.
   - Add **"+ Log Entry"** primary button opening `LightLedgerModal` (3 tabs: **Bank Wealth / Fixed Income**, **Paper Gold**, **RSU** with live resulting grams/shares preview) + compact **Source Mode Pill** (`Gold: Excel/Web`, `RSU: Excel/Web`) with 1-click **Cut-Over Manager** dialog (showing qty parity & unsynced-upload guard) + **"Export Archive (.xlsx)"** menu.
3. **`MonthEndIntakeDesk.tsx`** (Phase 1C integration): surfaces `PF-00c` blocking alert when a Gold/RSU workbook is dropped while web-managed.

---

## 7. Implementation Scope & Verification Gates

- **Backend**: `V234` + `schema.sql` + `connector.py` + `src/services/light_ledger/{manual_flows,web_ledger,projection,archive_export}.py` + `src/services/pnl/{models,engine,in_r,wealthos}.py` + `src/api/routes/performance.py` + `src/services/north_star_flows.py` + `src/services/attribution.py` + `src/services/portfolio_helpers.py` + `src/sync/phases/{_shadow,rsu_restate}.py` + `src/sync/orchestrator.py` + `main.py` + `src/financial_analysis/flow_rules.py` + `src/services/price_freshness.py` + `src/services/source_freshness.py` + `src/services/intake/preflight.py` + `src/api/routes/settings.py` + `src/api/routes/light_ledger.py` + `docs/architecture/data-pipeline-v6.md`.
- **Tests & Gates**:
  - `tests/api/money_endpoints.py` + `tests/api/test_money_registry_complete.py` + golden fixture for `GET /light-ledger/manual-flows`
  - Extended V86 sync-safety guard test (all 5 V234 tables)
  - DuckDB 1.4.3 FK tests: `PUT` non-indexed, `PUT` date-change two-tx relink, `DELETE` & `/revert` V200 two-tx unlink, re-cutover no-double-count
  - Same-day Gold liquidation Blocking Check #6 test + same-day buy/vest + sell acquisition-first FIFO test + back-dated Gold/RSU restatement test
  - Month-end FS balance normalization + pending-flow + opening-inside-period + `performance.py` period-mode no-double-count + month-scoped `fs_cash_delta` preservation tests
  - Round-trip `.xlsx` export tests (`validate_gold_format`, `validate_rsu_format`, `PF-05a/b`, `PF-06`, zero formulas)
  - Full `pytest`, `vitest`, `npm run build`, `verify.sh`, `test_financial_integrity.py`, `--check-integrity --json` (24/24), EN + zh-CN `./dev.sh smoke`, `leak_gate.py --strict` (0 hits)
  - **Explicit Owner Rule 18 Human Review**: Because this package modifies shadow logic (`_shadow.py`) and cost-basis/P&L paths (`pnl/`, `portfolio_helpers.py`), owner sign-off is required before deploying to production (`AGENTS.md` Rule 18).
