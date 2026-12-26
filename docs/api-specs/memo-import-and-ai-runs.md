# API & Architecture Spec: Historical Memo Import Confirmation Desk, Narrower Built-in AI & AI Run Records (Phase 3B · `P17` + `P4`)

> Feature: Deliver a unified **Strategy Import Confirmation Desk** (`P17`) that turns finalized
> Markdown memos (single or multi-file, up to handbook scale) AND external-AI MCP / JSON proposals
> into live-diffed V236 drafts with inline quick-edit, single-item discard, atomic confirmation
> apply, and lossless batch undo; narrow built-in AI into a **Rule-Exception Inspector** (Brief)
> and a **3-Question Process Coach** (Review); and ship **AI Run Records + Model Chain Health
> Check** (`P4`, `V237`).
> Status: **Approved v2.2 — Approved by Claude Opus after Final Spec Re-Check** (roadmap 3B, BACKLOG `P17`, `P4`, `P8(6)`).
> Last Updated: 2026-12-24
>
> *Builds directly on shipped Phase 3A* (`docs/api-specs/mcp-and-scenario-packs.md`,
> `src/database/migrations/236_strategy_proposals.sql`, `src/mcp/proposals.py`): reuses the exact
> V236 `strategy_proposal_batches` + `strategy_proposal_items` tables (which already ship with
> `'undone'` in their `CHECK` constraints and `PRUNABLE_BATCH_STATUSES`), the 7-entity
> validation/diff service, and Phase 1A/1B/2A domain writers without inventing a second staging queue
> or duplicating any domain validation rule.

**Zero blind writes.** Neither Markdown parsing nor JSON/MCP staging ever mutates a live strategy
table. Live tables (`portfolio_denominator_settings`, `ratio_groups`, `valuation_anchors`,
`obligations`, `cash_earmarks`, `asset_theses`, `deviation_exemptions`) change ONLY when the owner
explicitly confirms checked valid items in the Confirmation Desk, inside a single atomic
`BEGIN/COMMIT` transaction with stale-diff protection, fresh 100%-column pre-change snapshots,
and post-apply hashes saved for lossless, concurrent-edit-guarded batch undo.

**Rule 21 & Rule 25 discipline.** Every LLM call — including memo chunk extraction and chain
connectivity probing — goes strictly through `LLMClient` (`src/services/llm_client.py`). Zero new
top-level sidebar navigation items or standalone pages: the Confirmation Desk embeds directly inside
**Strategy › Rules & Reminders** (`/advisor/strategy?tab=watch-desk`) and **Strategy › Memos**
(`/advisor/strategy?tab=memos`), Run Records embed into Brief/Review/Import cards, and Chain Health
Check embeds into **System › AI Models** (`/ai-models`). All new files stay strictly `≤ 400` lines,
and existing baseline-pinned files (`src/api/routes/settings.py`, `src/services/llm_client.py`,
`ux-command-center/src/services/api/settings.ts`) respect every `verify.sh [e]/[f]` ceiling.

**Privacy & hygiene.** All examples, fixtures, and documentation snippets use round synthetic
figures (`¥100,000`, `¥500,000`, `7.00%`, `10.00%`, `1.50`) and synthetic identifiers
(`DEMO_EQ_A`, `DEMO_CASH_A`, `DEMO_METAL_A`, `ACME`, `Metal Basket`). Zero `*_cny` output field
names anywhere in `src/api/routes/memo_import.py`, `src/services/memo_import/`, `llm_health.py`,
or `run_meta`.

---

## Architecture Decisions

| # | Decision | Ruling |
|---|---|---|
| R1 | One unified V236 queue + single non-nested staging transaction + FastAPI-free memo helpers | Markdown Memo Parse (`memo_markdown`), External AI MCP (`mcp_agent`), and direct Structured JSON Paste (`json_import`) all stage into the exact same V236 `strategy_proposal_batches` + `strategy_proposal_items` tables. Edit `src/mcp/proposals.py` to split out a transactionless helper `stage_proposal_batch_in_txn(db, ..., run_meta_json=None, source_memo_ids_json=None, item_source_files=None)` (called by `create_proposal_batch` inside `with transaction(db):`) that also applies the shared **live-row partial-update overlay** so ALL THREE channels (`memo_markdown`, `mcp_agent`, `json_import`) share identical omission/clear semantics, and so `memo_import/parser.py` executes ONE single non-nested transaction: `BEGIN` → optional `strategy_memos` archive → inject `source_memo_id` → overlay & validate/diff → insert batch/items → `_prune_terminal_batches` → `COMMIT`. Update `_PROPOSAL_PAYLOAD_DOC` in `src/mcp/_schemas.py` to document `"omitted = keep live value, explicit null = clear"`. Extract `_extract_bias`, `_extract_directives`, and `_extract_memo_title` out of `src/api/routes/strategy.py` into a FastAPI-free service module `src/services/memo_metadata.py` imported by both `strategy.py` and `memo_import/parser.py` so `(memo_date, title)` deduplication matches stored memos identically. |
| R2 | Dedicated routers (`memo_import.py` & `settings_llm_health.py`); `settings.py` UNTOUCHED | Put all Phase 3B import/queue/apply/undo/item-discard routes in `src/api/routes/memo_import.py` (`APIRouter(prefix="/memo-import", tags=["Memo Import"])`) and put `GET`/`POST /settings/llm/health-check` in a dedicated thin router `src/api/routes/settings_llm_health.py` (`APIRouter(prefix="/settings", tags=["settings"])`), registering both in `ALL_ROUTERS` (`src/api/main.py`). **Leave `src/api/routes/settings.py` completely untouched** because lines `:995` and `:996` are pinned by exact line number in `scripts/.baseline-llmclient.txt` (`verify.sh [f]`). `POST /memo-import/parse` accepts JSON `{files: [{filename, content, memo_date?}], archive_memos?}` (React reads dropped `.md` files via `File.text()`), avoiding `python-multipart` coupling while supporting multi-file 35–75 KB handbooks cleanly (caps: 10 files, 150 KB/file, 512 KB total Markdown, 36 chunks max). |
| R3 | Purely additive `V237` migration (no table swap!) + verbatim V236 `schema.sql` mirror | Shipped Phase 3A `src/database/migrations/236_strategy_proposals.sql` ALREADY includes `'undone'` in both `CHECK` constraints (`batches.status`, `items.status`) and `PRUNABLE_BATCH_STATUSES` from birth. **No DuckDB table swap is needed or built.** Register V237 cleanly via `self._apply_sql_file(237, "237_ai_run_metadata.sql", "V237 AI run metadata and memo import provenance")` in `connector.py`. Keep the V236 `CREATE TABLE` blocks in `src/database/schema.sql` **100% verbatim** (preserving `tests/database/test_v236_strategy_proposals.py::test_schema_sql_mirrors_migration_verbatim`) and place the 5 additive V237 `ALTER TABLE strategy_proposal_* ADD COLUMN IF NOT EXISTS` statements AFTER them (exact pattern of `schema.sql:542–561`). Because `ai_reports` and `llm_usage` are created by V4 (`008_ai_advisor_tables.sql`) AFTER `schema.sql`, their `ALTER TABLE` statements stay in `237_ai_run_metadata.sql` ONLY (matching V71 `014_insight_governance.sql`). |
| R4 | Shared partial-update overlay + bounded concurrent LLM execution with zero DB lock held | Never let a partial update (e.g. `"target 7%, trim above 9%"`) wipe unmentioned fields (`exception_low_pct`, `rounding_step`, `funding_source_note`, `notes`, etc.) on an existing row: merge extracted memo fields **field-by-field** from older memo → newer memo (letting a newer memo win when two memos match the same live obligation row even with a different `due_date`), THEN apply the shared live-row partial-update overlay inside `stage_proposal_batch_in_txn` (used by `memo_markdown`, `mcp_agent`, AND `json_import`) so an **absent key preserves the live value** and an **explicit `null` clears it** (emitting `clears_live_value:<field>` warning when an LLM clears a live non-null field, and clearing incompatible old-mode fields when switching `cash_earmark.allocation_mode`). Truncate/clamp `source_label` (≤120), `summary` (≤500), and `source_excerpt` (≤500) before staging so overlong LLM text never fails after spend. Preflight pending-queue cap and chunk count (`<= 36`) BEFORE any LLM call. Close `db.close()` BEFORE invoking `LLMClient` via bounded concurrency (`ThreadPoolExecutor(max_workers=3)` shut down with `executor.shutdown(wait=False, cancel_futures=True)`) and a hard per-parse wall-clock budget (`PARSE_TIMEOUT_SECONDS = 360`s), then enter `write_in_thread(db, ...)` strictly for staging. Likewise, `POST /settings/llm/health-check` runs `live_probe=True` in `asyncio.to_thread(...)` without holding `Depends(get_db)`. |
| R5 | Re-diff pin/checkbox preservation, `review_token`-guarded atomic apply & lossless SQL undo for all 7 types | For surrogate-key entities (`obligation`, `cash_earmark`, `deviation_exemption`), rebuild `target_id` from stored `target_key` (`id:<N>`) whenever re-diffing stored items (`GET`, `PATCH`, `apply`). On `PATCH`, omitted `target_id` keeps the existing pin while explicit `null` clears it, and `PATCH` replaces the item payload with the one sent, except that a field no caller ever submitted follows the live row (C2.0). Re-diffing may turn `selected` **OFF** (on `duplicate_skip`/`conflict`/`invalid`), **NEVER ON** (preserving owner unchecks). Every `ProposalBatchDetail` response includes a live `review_token` (canonical SHA-256 hash of each pending item's `id`, `payload`, live `diff_action`, live `existing_snapshot`, and `selected`). On `apply` (which requires `review_token`): verify `live_ratio_groups + selected_creates <= 20`, recompute the live `review_token` and return `409 ERR_APPLY_STALE_DIFF` ONLY if it differs from the request's `review_token` (so `live row changes → 409 → GET refresh → retry apply succeeds`), mark any `duplicate_skip` items `status = 'skipped'`, capture a fresh 100%-column pre-change snapshot (Decimals serialized as strings) and `applied_entity_ref_json` (`applied_updated_at`, `post_apply_hash` — hashing ONLY `ANCHOR_SETTING_COLUMNS` for `valuation_anchor` — and `post_apply_snapshot`). On `undo`: check timestamp + hash mismatch AND external live cross-references (`deviation_exemptions.earmark_id`, `deviation_exemptions.obligation_id`, `cash_earmarks.obligation_id`, `obligations.parent_obligation_id`, `obligations.group_key`) AND links that a restore would point at a deleted row (`restores_missing_reference`); restore ALL 7 entity types on `action="update"` via lossless direct parameterized SQL updates (never re-validating historical exemptions against today's taxonomy or letting setters recompute fields); never invoke nested-`BEGIN` writers (`transition_obligation`); on `partially_applied` batches revert ONLY `status = 'applied'` items. |
| R6 | Non-overrideable Brief & 3-Question Review enforcement + golden-safe `include_rule_exceptions` wiring | Place BOTH the core **Rule-Exception Inspector** role AND the active **by-design exemption** guardrail inside **non-overrideable** `_BRIEF_REMINDERS_BY_LANG` (both `en` and `zh-CN`, matching bullet counts), and remove the stale `prompts.brief_instructions` override from `config/settings.example.yaml`. Place the **3 Process-Coach Pillars** inside **non-overrideable** `_QUESTION_SCAFFOLD` (both `en` and `zh-CN`). Leave `useAdvisorContextConfig` **UNCHANGED** (shared by Brief & Reviews); force `"include_rule_exceptions": False` in `review_context_config()`; default `True` strictly at the Brief boundary (`BriefGenerator.generate()` and `POST /ai-advisor/context/render` when `report_type == "brief"`). In `render_context()`, default `include_rule_exceptions` to `False`, wrap `context_builder.build_rule_exceptions_context()` in `try/except Exception:`, and check `isinstance(block, str) and block` (protecting all 12 CNY goldens, `MagicMock` stubs, and fake builders in `test_ai_advisor_routes.py:273,402`). |
| R7 | `llm_client.py` ≤ 400 lines (move `_parse_json`), `llm_health.py` split & pre-V237 route guards | Move `_parse_json` (~40 lines) out of `src/services/llm_client.py` into `src/services/llm_truncation.py` and re-export `_parse_json` from `llm_client.py` (preserving existing test imports and keeping `llm_client.py` well under 400 lines with room for `LLMResponse` fields, optional `db_path`, `_log_usage` V237 columns appended LAST with defaults for positional caller compatibility, and `probe_model`). Put chain evaluation (with `_PROVIDER_API_KEY_VARS` fallback when `llm.channels` is absent) and recent-runs queries (excluding `report_type = 'health_check'`) in `src/services/llm_health.py` (0 `litellm` imports). Put frontend `getLLMHealthCheck()` / `runLLMHealthCheck()` in `memoImport.ts` (leaving `settings.ts` untouched at 390 lines). Guard ALL 7 read/update routes in `src/api/routes/ai_advisor.py` with `_table_has_column(conn, "ai_reports", "primary_model")`, strictly type-check `LLMResponse` attributes in `run_meta.py`, and add `"run_meta"`, `"primary_model"`, `"fallback_used"`, `"duration_ms"`, `"include_rule_exceptions"` to `NEW_KEYS` in `tests/services/ai_advisor/test_written_currency.py:22`. |

---

## Section A: API Contract

### A1. Endpoint Inventory

| Method | Path | Router File | Purpose | Writes | Currency Registry |
|---|---|---|---|---|---|
| POST | `/memo-import/parse` | `src/api/routes/memo_import.py` | Preflight queue/chunk caps, parse 1–10 Markdown memos via `LLMClient` (bounded concurrency + timeout) into a staged V236 draft batch (optional archive into `strategy_memos` in same txn) | `strategy_proposal_*`, optional `strategy_memos`, `llm_usage` | Non-money (user-authored rule drafts) |
| POST | `/memo-import/propose-json` | `src/api/routes/memo_import.py` | Stage structured JSON proposal payload directly into V236 queue (zero-LLM-key path; lenient item validation, strict envelope/entity_type check) | `strategy_proposal_*` | Non-money |
| GET | `/memo-import/batches` | `src/api/routes/memo_import.py` | List proposal batches across `mcp_agent`, `memo_markdown`, `json_import` with status filter & pending count | None | Non-money |
| GET | `/memo-import/batches/{batch_id}` | `src/api/routes/memo_import.py` | Inspect one batch with live-refreshed diffs (rebuilding `target_id` from `id:<N>`, never turning `selected` ON), snapshots, `run_meta`, and `can_undo` | None | Non-money |
| PATCH | `/memo-import/batches/{batch_id}/items/{item_id}` | `src/api/routes/memo_import.py` | Toggle `selected` and/or inline-edit `payload` / `target_id` (omitted `target_id` keeps pin; explicit `null` clears pin) with instant **batch-wide** live re-diff | `strategy_proposal_items` | Non-money |
| DELETE | `/memo-import/batches/{batch_id}/items/{item_id}` | `src/api/routes/memo_import.py` | Discard/remove a single item inside a `pending_review` batch (resolving duplicate conflicts cleanly), re-running batch-wide re-diff on remaining pending items | `strategy_proposal_items`, `strategy_proposal_batches` | Non-money |
| PATCH | `/memo-import/batches/{batch_id}/selection` | `src/api/routes/memo_import.py` | Bulk select/deselect valid items in a pending batch | `strategy_proposal_items` | Non-money |
| POST | `/memo-import/batches/{batch_id}/apply` | `src/api/routes/memo_import.py` | Atomically apply checked valid items to live Phase 1A/1B/2A tables inside `BEGIN/COMMIT` (verifies `review_token` against live state & captures fresh snapshots) | Live strategy tables + `strategy_proposal_*` | Non-money |
| POST | `/memo-import/batches/{batch_id}/undo` | `src/api/routes/memo_import.py` | Safely revert an `applied` / `partially_applied` batch (checks hash/timestamp conflicts & live cross-references unless `force=true`) via lossless direct SQL | Live strategy tables + `strategy_proposal_*` | Non-money |
| POST | `/memo-import/batches/{batch_id}/discard` | `src/api/routes/memo_import.py` | Discard a `pending_review` batch without touching live tables | `strategy_proposal_*` | Non-money |
| GET | `/settings/llm/health-check` | `src/api/routes/settings_llm_health.py` | Static readiness check of configured Primary → Fallbacks chain + last 5 non-probe `llm_usage` runs | None | Non-money |
| POST | `/settings/llm/health-check` | `src/api/routes/settings_llm_health.py` | Run live connectivity probe across ready models in active chain (`{live_probe: true}`) in worker thread (no `Depends(get_db)` held) | `llm_usage` (probe records) + `mark_dirty()` | Non-money |
| GET/POST/PUT | `/ai-advisor/brief/*` & `/ai-advisor/review/*` | `src/api/routes/ai_advisor.py` | **Additive** `run_meta: AIRunMeta` on generate/latest/by-id/update + compact run fields on history rows (pre-V237 guarded) | `ai_reports`, `llm_usage` | Existing (`written_currency` unchanged) |

*Mount note*: Both `memo_import.py` and `settings_llm_health.py` join `ALL_ROUTERS` in `src/api/main.py` — mounted at `/api/memo-import/*` and `/api/settings/llm/health-check` in Cloud Run / auth mode (zero additions to `NON_API_ALLOWLIST`), and at both prefixed and unprefixed paths locally.

---

### A2. Shared TypeScript Interfaces (`ux-command-center/src/services/api/memoImport.ts` & `types.ts`)

```typescript
export type ProposalEntityType =
  | "emergency_fund"
  | "ratio_group"
  | "valuation_anchor"
  | "obligation"
  | "cash_earmark"
  | "asset_thesis"
  | "deviation_exemption";

export type ProposalSourceType = "mcp_agent" | "memo_markdown" | "json_import";

export type ProposalBatchStatus =
  | "pending_review"
  | "partially_applied"
  | "applied"
  | "discarded"
  | "undone";

export type ProposalDiffAction = "create" | "update" | "duplicate_skip" | "conflict";

export type ProposalItemStatus =
  | "pending_review"
  | "applied"
  | "skipped"
  | "discarded"
  | "failed"
  | "undone";

export interface AIRunUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
}

export interface AIRunMeta {
  model_used: string | null;
  primary_model: string | null;       // null on pre-V237 legacy rows or unattributed mocks
  fallback_used: boolean | null;      // null on pre-V237 legacy rows; true iff model_used !== primary_model
  attempted_models: string[];         // [] on pre-V237 legacy rows
  context_sections: string[];         // e.g. ["rule_exceptions", "identity", "portfolio", "valuation", "owner_edited"]
  duration_ms: number | null;         // integer ms; null on pre-V237 legacy rows (never 0 when unknown)
  usage: AIRunUsage | null;
  chunk_count?: number | null;        // present on memo_markdown parse batches
  failed_chunks?: number | null;      // present on memo_markdown parse batches
}

export interface ProposalFieldDiff {
  field: string;
  before: unknown;
  after: unknown;
}

export interface AppliedEntityRef {
  entity_type: ProposalEntityType;
  action: "create" | "update";
  primary_key: Record<string, string | number>;
  applied_updated_at: string | null;
  post_apply_hash: string;                        // SHA-256 of canonical mutable columns (ANCHOR_SETTING_COLUMNS only for anchors)
  post_apply_snapshot: Record<string, unknown>;   // full mutable-column snapshot right after apply (Decimals as strings)
}

export interface ProposalItemDetail {
  id: number;
  item_index: number;
  entity_type: ProposalEntityType;
  target_key: string | null;
  diff_action: ProposalDiffAction;
  existing_snapshot: Record<string, unknown> | null;
  field_diffs: ProposalFieldDiff[];   // computed for diff_action === "update"; [] otherwise
  payload: Record<string, unknown>;
  validation_errors: string[];
  warnings: string[];                 // e.g. ["clears_live_value:notes"] when LLM explicit null clears a live non-null field
  source_excerpt: string | null;
  source_file: string | null;
  selected: boolean;
  status: ProposalItemStatus;
  applied_entity_ref: AppliedEntityRef | null;
  error_code: string | null;
  applied_at: string | null;
  undone_at: string | null;
}

export interface ProposalBatchCounts {
  total: number;
  create: number;
  update: number;
  duplicate_skip: number;
  conflict: number;
  invalid: number;
  selected: number;
}

export interface ProposalBatchSummary {
  batch_id: number;
  batch_key: string;
  source_type: ProposalSourceType;
  source_label: string;
  source_memo_id: number | null;
  source_memo_ids: number[];
  summary: string | null;
  status: ProposalBatchStatus;
  counts: ProposalBatchCounts;
  run_meta: AIRunMeta | null;
  can_undo: boolean;
  created_at: string;
  updated_at: string;
  reviewed_at: string | null;
  applied_at: string | null;
  undone_at: string | null;
  discard_reason: string | null;
}

export interface ProposalBatchDetail extends ProposalBatchSummary {
  /** Canonical SHA-256 hash of each pending item's (id, payload, live diff_action, live existing_snapshot, selected).
   *  Returned on GET /batches/{id}, POST /parse, POST /propose-json, PATCH /items/{id}, DELETE /items/{id}. */
  review_token: string;
  items: ProposalItemDetail[];
  warnings: string[];
}

export interface ProposalBatchListResponse {
  pending_count: number;
  batches: ProposalBatchSummary[];
}

export interface MemoParseFileInput {
  filename: string;                   // e.g. "2026-10-15-strategy-update.md"
  content: string;                    // raw UTF-8 Markdown, <= 150 KB
  memo_date?: string | null;          // optional YYYY-MM-DD override
}

export interface MemoParseRequest {
  files: MemoParseFileInput[];        // 1..10 files, <= 512 KB combined, <= 36 chunks
  source_label?: string | null;       // optional <= 120 chars; defaults to first filename or "N strategy memos"
  archive_memos?: boolean;            // default false; also save uploaded files into strategy_memos (rolled back if 0 items extracted)
  language?: "en" | "zh-CN" | null;
}

export interface MemoParseResponse extends ProposalBatchDetail {
  archived_memos: { filename: string; memo_id: number; memo_date: string; title: string; reused_existing: boolean }[];
  files_processed: { filename: string; memo_date: string; title: string; chunk_count: number; extracted_count: number }[];
  superseded_count: number;           // older-memo field merges cleanly superseded by newer memos in same upload
}

export interface ProposeJsonRequest {
  source_label?: string | null;       // defaults to "Structured JSON Import"
  summary?: string | null;
  source_memo_id?: number | null;
  items: {
    entity_type: ProposalEntityType;
    payload: Record<string, unknown>;
    target_id?: number | null;
    source_excerpt?: string | null;
    source_file?: string | null;
  }[];                                // 1..50 items
}

export interface PatchProposalItemRequest {
  selected?: boolean;
  payload?: Record<string, unknown>;
  /** Omitted = keep existing target_key pin; explicit null = clear pin; positive int = pin to id:<N>. */
  target_id?: number | null;
  /** Payload fields the owner changed on screen. They count as submitted from now on (C2.0). */
  edited_fields?: string[];
}

/** Returns both the edited item and the full batch after batch-wide intra-batch re-diff
 *  so sibling conflict/duplicate transitions reflect immediately in the UI. */
export interface PatchProposalItemResponse {
  batch_id: number;
  counts: ProposalBatchCounts;
  item: ProposalItemDetail;
  batch: ProposalBatchDetail;
}

export interface DeleteProposalItemResponse {
  batch_id: number;
  removed_item_id: number;
  batch: ProposalBatchDetail;
}

export interface ApplyBatchRequest {
  /** Required for pending_review apply: must match the batch's live-recomputed review_token, else 409 ERR_APPLY_STALE_DIFF. */
  review_token: string;
  item_ids?: number[] | null;         // null = apply currently selected items; the UI always sends the ids ticked on its screen
}

export interface ApplyBatchResponse {
  batch: ProposalBatchDetail;
  applied_count: number;
  skipped_count: number;
  applied_refs: AppliedEntityRef[];
}

export interface UndoConflictItem {
  item_id: number;
  entity_type: ProposalEntityType;
  target_key: string | null;
  conflict_kind: "modified_since_apply" | "deleted_since_apply" | "referenced_by_live_rule" | "restores_missing_reference";
  applied_updated_at: string | null;
  live_updated_at: string | null;
  referencing_entities?: string[];    // e.g. ["deviation_exemption:12", "obligation:48"]; for restores_missing_reference: the missing rows
}

export interface UndoBatchRequest {
  force?: boolean;                    // default false
  reason?: string | null;             // optional <= 200 chars
}

export interface UndoBatchResponse {
  batch: ProposalBatchDetail;
  reverted_count: number;
  skipped_deleted_count: number;
  warnings: string[];
}

export interface ChainModelHealthStep {
  index: number;
  role: "primary" | "fallback";
  model: string;                      // e.g. "gemini/gemini-2.5-flash"
  provider: string;
  model_name: string;
  channel_found: boolean;
  channel_name: string | null;
  channel_enabled: boolean;
  model_listed_on_channel: boolean;
  api_key_env: string | null;
  key_configured: boolean;            // presence only — NEVER returns key values
  config_status: "ready" | "missing_key" | "channel_disabled" | "unlisted_model";
  probe_status: "not_run" | "ok" | "error" | "skipped";
  probe_latency_ms: number | null;
  probe_error_type: string | null;    // curated type/code — never raw key/path strings
}

export interface RecentLLMUsageRun {
  id: number;
  report_type: string | null;         // excludes 'health_check' probes so real runs stay visible
  model_used: string;
  primary_model: string | null;
  fallback_used: boolean | null;
  total_tokens: number;
  duration_ms: number | null;
  success: boolean;
  created_at: string;
}

export interface LLMChainHealthResponse {
  checked_at: string;                 // ISO-8601 UTC
  live_probe: boolean;
  overall_status: "healthy" | "degraded" | "unavailable";
  ready_count: number;
  total_chain_count: number;
  primary_model: string;
  chain: ChainModelHealthStep[];
  recent_runs: RecentLLMUsageRun[];   // newest 5 non-health_check rows from llm_usage
  warnings: string[];
}
```

---

### A3. Example JSON Responses (Synthetic Data Only)

#### `POST /memo-import/parse` (HTTP `201 Created`)
```json
{
  "batch_id": 14,
  "batch_key": "memo-20261224-a1b2c3d4",
  "source_type": "memo_markdown",
  "source_label": "2026-10-15-q4-strategy.md (+1 more)",
  "source_memo_id": 19,
  "source_memo_ids": [18, 19],
  "summary": "Extracted 3 strategy updates from 2 memos (2026-10-15 to 2026-12-20).",
  "status": "pending_review",
  "counts": {
    "total": 3,
    "create": 2,
    "update": 1,
    "duplicate_skip": 0,
    "conflict": 0,
    "invalid": 0,
    "selected": 3
  },
  "run_meta": {
    "model_used": "gemini/gemini-2.5-flash",
    "primary_model": "gemini/gemini-2.5-flash",
    "fallback_used": false,
    "attempted_models": ["gemini/gemini-2.5-flash"],
    "context_sections": ["candidate_assets", "candidate_classes", "existing_rules", "chunks:3"],
    "duration_ms": 3420,
    "usage": { "prompt_tokens": 5200, "completion_tokens": 980, "total_tokens": 6180 },
    "chunk_count": 3,
    "failed_chunks": 0
  },
  "can_undo": false,
  "review_token": "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
  "created_at": "2026-12-24T15:30:00+00:00",
  "updated_at": "2026-12-24T15:30:00+00:00",
  "reviewed_at": null,
  "applied_at": null,
  "undone_at": null,
  "discard_reason": null,
  "warnings": [],
  "archived_memos": [
    {
      "filename": "2026-10-15-q4-strategy.md",
      "memo_id": 18,
      "memo_date": "2026-10-15",
      "title": "Q4 Portfolio Discipline Plan",
      "reused_existing": false
    },
    {
      "filename": "2026-12-20-year-end-checklist.md",
      "memo_id": 19,
      "memo_date": "2026-12-20",
      "title": "Year-End Execution Calendar",
      "reused_existing": false
    }
  ],
  "files_processed": [
    { "filename": "2026-10-15-q4-strategy.md", "memo_date": "2026-10-15", "title": "Q4 Portfolio Discipline Plan", "chunk_count": 2, "extracted_count": 2 },
    { "filename": "2026-12-20-year-end-checklist.md", "memo_date": "2026-12-20", "title": "Year-End Execution Calendar", "chunk_count": 1, "extracted_count": 2 }
  ],
  "superseded_count": 1,
  "items": [
    {
      "id": 41,
      "item_index": 0,
      "entity_type": "ratio_group",
      "target_key": "metal_basket",
      "diff_action": "update",
      "existing_snapshot": {
        "group_key": "metal_basket",
        "name": "Metal Basket",
        "target_pct": 6.0,
        "buy_below_pct": 5.0,
        "sell_above_pct": 8.0,
        "exception_low_pct": 3.0,
        "rounding_step": 100.0,
        "match_asset_ids": ["DEMO_METAL_A"],
        "match_classes": []
      },
      "field_diffs": [
        { "field": "target_pct", "before": 6.0, "after": 7.0 },
        { "field": "sell_above_pct", "before": 8.0, "after": 9.0 }
      ],
      "payload": {
        "group_key": "metal_basket",
        "name": "Metal Basket",
        "name_cn": "贵金属篮子",
        "target_pct": 7.0,
        "buy_below_pct": 5.0,
        "sell_above_pct": 9.0,
        "exception_low_pct": 3.0,
        "rounding_step": 100.0,
        "match_asset_ids": ["DEMO_METAL_A"],
        "match_classes": []
      },
      "validation_errors": [],
      "source_excerpt": "Raise Metal Basket target to 7% (buy below 5%, trim above 9%).",
      "source_file": "2026-12-20-year-end-checklist.md",
      "selected": true,
      "status": "pending_review",
      "applied_entity_ref": null,
      "error_code": null,
      "applied_at": null,
      "undone_at": null
    },
    {
      "id": 42,
      "item_index": 1,
      "entity_type": "obligation",
      "target_key": null,
      "diff_action": "create",
      "existing_snapshot": null,
      "field_diffs": [],
      "payload": {
        "title": "Annual standing-order review",
        "category": "review_calendar",
        "due_date": "2027-01-28",
        "remind_days_before": 14,
        "recurrence_months": 12,
        "notes": "Resolved 01-28 relative to memo date 2026-12-20."
      },
      "validation_errors": [],
      "source_excerpt": "01-28: Complete annual standing-order review and check cash reserves.",
      "source_file": "2026-12-20-year-end-checklist.md",
      "selected": true,
      "status": "pending_review",
      "applied_entity_ref": null,
      "error_code": null,
      "applied_at": null,
      "undone_at": null
    },
    {
      "id": 43,
      "item_index": 2,
      "entity_type": "cash_earmark",
      "target_key": null,
      "diff_action": "create",
      "existing_snapshot": null,
      "field_diffs": [],
      "payload": {
        "name": "Q1 Equity Deployment Pool",
        "purpose": "Staged deployment on valuation gate triggers",
        "category": "deployment_pool",
        "allocation_mode": "fixed_amount",
        "amount": 100000.0,
        "currency": "CNY",
        "deadline_date": "2027-04-06"
      },
      "validation_errors": [],
      "source_excerpt": "Keep ¥100,000 earmarked in cash for Q1 staged deployment through 04-06.",
      "source_file": "2026-12-20-year-end-checklist.md",
      "selected": true,
      "status": "pending_review",
      "applied_entity_ref": null,
      "error_code": null,
      "applied_at": null,
      "undone_at": null
    }
  ]
}
```

#### `POST /settings/llm/health-check` (HTTP `200 OK`)
```json
{
  "checked_at": "2026-12-24T15:35:00+00:00",
  "live_probe": true,
  "overall_status": "degraded",
  "ready_count": 2,
  "total_chain_count": 2,
  "primary_model": "gemini/gemini-2.5-flash",
  "chain": [
    {
      "index": 0,
      "role": "primary",
      "model": "gemini/gemini-2.5-flash",
      "provider": "gemini",
      "model_name": "gemini-2.5-flash",
      "channel_found": true,
      "channel_name": "Google Gemini",
      "channel_enabled": true,
      "model_listed_on_channel": true,
      "api_key_env": "GEMINI_API_KEY",
      "key_configured": true,
      "config_status": "ready",
      "probe_status": "error",
      "probe_latency_ms": 840,
      "probe_error_type": "RateLimitError"
    },
    {
      "index": 1,
      "role": "fallback",
      "model": "deepseek/deepseek-chat",
      "provider": "deepseek",
      "model_name": "deepseek-chat",
      "channel_found": true,
      "channel_name": "DeepSeek",
      "channel_enabled": true,
      "model_listed_on_channel": true,
      "api_key_env": "DEEPSEEK_API_KEY",
      "key_configured": true,
      "config_status": "ready",
      "probe_status": "ok",
      "probe_latency_ms": 610,
      "probe_error_type": null
    }
  ],
  "recent_runs": [
    {
      "id": 88,
      "report_type": "brief",
      "model_used": "deepseek/deepseek-chat",
      "primary_model": "gemini/gemini-2.5-flash",
      "fallback_used": true,
      "total_tokens": 2410,
      "duration_ms": 3890,
      "success": true,
      "created_at": "2026-12-24T15:10:00+00:00"
    }
  ],
  "warnings": ["primary_model_probe_failed_fallback_available"]
}
```

### A4. Rule 12 Curated Error Contract (Never Echo Raw `str(exc)`)

| HTTP | Error Code | Trigger |
|---|---|---|
| `404` | `ERR_BATCH_NOT_FOUND` / `ERR_PROPOSAL_ITEM_NOT_FOUND` | Unknown `batch_id` or `item_id` |
| `409` | `ERR_BATCH_NOT_PENDING` | Attempt to edit, delete item, apply, or discard a non-`pending_review` batch |
| `409` | `ERR_APPLY_STALE_DIFF` | Request `review_token` does not match the batch's live-recomputed `review_token` (a live row or a tick changed since the batch was viewed); 0 live rows written, UI refreshes `GET /batches/{id}` and retries cleanly |
| `409` | `ERR_BATCH_NOT_APPLIED` / `ERR_BATCH_ALREADY_UNDONE` | Attempt to undo a batch not in `applied` / `partially_applied` |
| `409` | `ERR_UNDO_CONCURRENT_EDIT` | Live row modified/deleted after apply OR external live rule references a created earmark/obligation (incl. child `obligations.parent_obligation_id`) or a created ratio group (`obligations.group_key`), OR the undo would restore a link to a deleted row, and `force=false` (payload includes `conflicts[]`) |
| `413` | `ERR_MEMO_PAYLOAD_TOO_LARGE` | Single file `> 150 KB`, combined Markdown `> 512 KB`, or JSON payload `> 256 KiB` |
| `413` | `PAYLOAD_TOO_LARGE` | Request body over the route's byte limit (2 MiB for `/parse`, 512 KiB for `/propose-json`), refused while it streams in (`docs/api-specs/auth.md`, "Request guard") |
| `429` | `ERR_MEMO_PARSE_BUSY` | Another `POST /parse` is still running in this process; `Retry-After: 30` |
| `422` | `ERR_MEMO_FILES_EMPTY` / `ERR_MEMO_FILE_LIMIT` / `ERR_MEMO_TOO_MANY_CHUNKS` | 0 files, blank content, `> 10` files, or preflight chunk count `> 36` (rejected BEFORE any LLM call!) |
| `422` | `ERR_MEMO_NO_PROPOSALS_EXTRACTED` | LLM extracted 0 valid strategy items across all chunks (0 rows written; `archive_memos` rolled back/not committed; response includes `run_meta` + `warnings`) |
| `422` | `ERR_PROPOSAL_QUEUE_FULL` | V236 pending queue already at `MAX_PENDING_PROPOSAL_BATCHES = 50` (checked BEFORE any LLM call!) |
| `422` | `ERR_PROPOSAL_ITEMS_EMPTY` / `ERR_PROPOSAL_ITEMS_INVALID` | `propose-json` received 0 items, `> 50` items, malformed top-level structure, or an unknown `entity_type` (0 rows written) |
| `422` | `ERR_PROPOSAL_ITEM_INVALID` | Selecting an item with `validation_errors` or `conflict`, or invalid inline edit |
| `422` | `ERR_NO_ITEMS_SELECTED` | Apply called with 0 selected items |
| `422` | `ERR_APPLY_PREFLIGHT_FAILED` | Live re-validation, `MAX_GROUPS=20` cap overflow, or conflict on ≥1 selected item at commit time, or an unconfirmed old draft sent by id (`validation_errors: ["draft_fields_unrecorded"]`, C2.0) (0 live rows written; returns `failed_items[]`) |
| `503` | `llm_not_configured` | `POST /memo-import/parse` called when `llm_keys_configured()` is False |
| `503` | `llm_unavailable` | All configured LLM models failed on all parse chunks |
| `503` | `database_temporarily_busy` | Transient DuckDB write conflict (`is_transient_conflict`) |

---

## Section B: Database Migration `V237` & Data Model Reference

### B1. Purely Additive Migration `V237` (`src/database/migrations/237_ai_run_metadata.sql`)

- Registered in `src/database/connector.py` immediately after `V236`:
  `self._apply_sql_file(237, "237_ai_run_metadata.sql", "V237 AI run metadata and memo import provenance")`
- **Zero table swaps**: shipped Phase 3A `236_strategy_proposals.sql` ALREADY includes `'undone'` in both `CHECK` constraints (`strategy_proposal_batches.status`, `strategy_proposal_items.status`) and `PRUNABLE_BATCH_STATUSES`.
- Zero semicolons inside `--` comments.
- All columns are **nullable** so 100% of historical `ai_reports`, `llm_usage`, and V236 rows remain valid without backfilling or rewriting.
- **Verified against DuckDB `1.4.3`**: `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` is idempotent.

```sql
-- V237: AI run record metadata (P4) and memo-import run/undo metadata on V236 proposal tables (P17)
-- All added columns are nullable so historical rows remain untouched
-- Reversal: drop the added columns below and remove V237 from connector.py, schema.sql and schema_version 237

-- P4: ai_reports run provenance (table created by V4 008_ai_advisor_tables.sql)
ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS primary_model VARCHAR;
ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS fallback_used BOOLEAN;
ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS attempted_models_json VARCHAR;
ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS context_sections_json VARCHAR;
ALTER TABLE ai_reports ADD COLUMN IF NOT EXISTS duration_ms INTEGER;

-- P4: llm_usage fallback and timing (table created by V4 008_ai_advisor_tables.sql)
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS primary_model VARCHAR;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS fallback_used BOOLEAN;
ALTER TABLE llm_usage ADD COLUMN IF NOT EXISTS duration_ms INTEGER;

-- P17: strategy_proposal_batches / items run provenance, archive links, and undo timestamps
ALTER TABLE strategy_proposal_batches ADD COLUMN IF NOT EXISTS run_meta_json VARCHAR;
ALTER TABLE strategy_proposal_batches ADD COLUMN IF NOT EXISTS source_memo_ids_json VARCHAR;
ALTER TABLE strategy_proposal_batches ADD COLUMN IF NOT EXISTS undone_at TIMESTAMP;

ALTER TABLE strategy_proposal_items ADD COLUMN IF NOT EXISTS source_file VARCHAR;
ALTER TABLE strategy_proposal_items ADD COLUMN IF NOT EXISTS undone_at TIMESTAMP;
```

### B2. `schema.sql` Mirroring Rules

1. **`ai_reports` & `llm_usage`**: Like V71 (`014_insight_governance.sql`, documented at `src/database/schema.sql:1187-1193`), `ai_reports` and `llm_usage` are created by migration V4 (`008_ai_advisor_tables.sql`), NOT in `schema.sql`. Do **NOT** place raw `ALTER TABLE ai_reports` / `ALTER TABLE llm_usage` statements inside `schema.sql` (running `schema.sql` before V4 would fail); instead add a comment note in `schema.sql` referencing `237_ai_run_metadata.sql`.
2. **`strategy_proposal_batches` & `strategy_proposal_items`**: Keep the V236 `CREATE TABLE` blocks in `src/database/schema.sql` **100% verbatim** (preserving `tests/database/test_v236_strategy_proposals.py::test_schema_sql_mirrors_migration_verbatim`) and append the 5 additive V237 `ALTER TABLE strategy_proposal_* ADD COLUMN IF NOT EXISTS` statements immediately AFTER them (exact pattern of `schema.sql:542–561`).
3. Update `tests/database/test_v236_strategy_proposals.py::test_upgraded_database_matches_fresh` so its upgraded fixture applies migrations `008`, `236`, and `237` (matching fresh DB shape after V237 lands).

### B3. Source & Target Tables Cross-Check

| Feature | Reads | Writes |
|---|---|---|
| Memo Parse (`POST /memo-import/parse`) | `holdings`, `asset_registry`, `taxonomy_classes`, `portfolio_denominator_settings`, `ratio_groups`, `valuation_anchors`, `obligations`, `cash_earmarks`, `asset_theses`, `deviation_exemptions`, `strategy_memos` | `strategy_proposal_batches`, `strategy_proposal_items`, `llm_usage`, optional `strategy_memos` |
| Confirmation Desk Apply & Undo | V236 tables + all 7 live strategy tables above | V236 tables + all 7 live strategy tables (Phase 1A/1B/2A writers on apply; lossless direct SQL on undo) |
| Rule-Exception Brief & 3-Q Review | Phase 1–2 read services, `trade_logs`, `strategy_memos`, `ai_insights` | `ai_reports` (+ V237 cols), `ai_report_trades`, `ai_insights`, `llm_usage` (+ V237 cols) |
| Model Chain Health Check | `config/settings.yaml`, `os.environ` (key presence only), `llm_usage` | `llm_usage` (only when `live_probe=true`) |

---

## Section C: Memo Import Domain Service Design (`src/services/memo_import/`)

All new/edited backend files `≤ 400` lines, `from __future__ import annotations`, zero FastAPI imports outside `src/api/routes/`:

| File | Action | Responsibility |
|---|---|---|
| `src/services/memo_metadata.py` | new (~90 lines) | FastAPI-free `_extract_memo_title`, `_extract_bias`, `_extract_directives` extracted from `src/api/routes/strategy.py` and shared by both `strategy.py` and `memo_import/parser.py`. |
| `src/mcp/proposals.py` | edit (≤ 390 lines) | Factor out transactionless `stage_proposal_batch_in_txn(db, ..., run_meta_json=None, source_memo_ids_json=None, item_source_files=None)` applying the shared **live-row partial-update overlay** across all 3 channels (`memo_markdown`, `mcp_agent`, `json_import`), called by `create_proposal_batch` inside `with transaction(db):` and by `memo_import/parser.py` inside its single non-nested transaction. |
| `src/mcp/_schemas.py` | edit (≤ 400 lines) | Update `_PROPOSAL_PAYLOAD_DOC` to document `"omitted = keep live value, explicit null = clear"` partial-update semantics across MCP tool schemas. |
| `src/services/memo_import/__init__.py` | new (~45 lines) | Public exports and custom exceptions (`MemoImportError`, `MemoImportValidationError`, `MemoImportConflictError`, `MemoImportNotFoundError`, `ApplyStaleDiffError`, `UndoConcurrentEditError`). |
| `src/services/memo_import/chunker.py` | new (~210 lines) | Date/title extraction (`filename YYYY-MM-DD` → header date → `app_today()`), chronological sorting `(memo_date, original_index)`, heading-aware chunking (`##` / `###` boundaries, never splitting mid-table or mid-fence), and field-direction-aware year-less date normalization. |
| `src/services/memo_import/prompts.py` | new (~170 lines) | Extraction system/user prompt templates encoding all 7 Phase 1A/1B/2A entity schemas, partial-update omission semantics (omit unmentioned fields; explicit `null` only when memo removes a setting), year-less date rules, `source_excerpt` (≤ 240 chars), and anti-hallucination constraints. |
| `src/services/memo_import/parser.py` | new (~340 lines) | Preflight queue/chunk checks, live reference loader, bounded-concurrency (`max_workers=3`, `shutdown(wait=False, cancel_futures=True)`) & timeout-budgeted (`360s`) `LLMClient` chunk runner, malformed-JSON & unknown-`entity_type` guards, text-field clamping (`source_label` ≤ 120, `summary` ≤ 500, `source_excerpt` ≤ 500), LLM-invented ID sanitizer, chronological field-by-field merge, `run_meta` aggregation, and single-transaction staging + optional `strategy_memos` archival. |
| `src/services/memo_import/applier.py` | new (~380 lines) | Stored-item re-diff (`target_key` `id:<N>` → `target_id` rebuild, monotonic `selected` preservation), canonical `review_token` computation, batch-wide intra-batch re-diff on inline whole-payload `PATCH` and single-item `DELETE`, `review_token`-guarded atomic `apply_proposal_batch`, fresh 100%-column Decimal-as-string snapshots & SHA-256 hashing, concurrent-edit & cross-reference-guarded lossless SQL `undo_proposal_batch`, and `discard_proposal_batch`. |
| `src/api/routes/memo_import.py` | new (~340 lines) | Thin FastAPI router (`prefix="/memo-import"`) enforcing Rule 12 error envelopes, `db.close()` before LLM I/O, and `write_in_thread(...)` on every DB mutation. |

### C1. Preflight, Chunker, Partial-Update Overlay, Sanitizer & Edge Outcomes
- **Aligned Bounds (Rule 25)**:
  - `MAX_FILES_PER_PARSE = 10`
  - `MAX_FILE_BYTES = 150_000` (150 KB per memo — comfortably handles 35–75 KB handbooks)
  - `MAX_TOTAL_MARKDOWN_BYTES = 512_000` (512 KB total across files in one parse)
  - `CHUNK_TARGET_CHARS = 14_000`, `CHUNK_MAX_CHARS = 16_000`
  - `MAX_CHUNKS_PER_PARSE = 36` (aligned with `512 KB / 14 KB ≈ 36.6`)
  - `PARSE_MAX_CONCURRENCY = 3` (`ThreadPoolExecutor(max_workers=3)` shut down via `executor.shutdown(wait=False, cancel_futures=True)` on timeout so slow hung provider calls never block the request return!)
  - `PARSE_TIMEOUT_SECONDS = 360` (hard wall-clock budget per parse; chunks not completed before deadline record `"chunk_timeout:<file>#<idx>"` in `warnings` and increment `failed_chunks`, safely staying well under Cloud Run's 900s timeout!)
- **Preflight BEFORE any LLM call** (zero tokens spent on guaranteed rejections):
  1. Check `llm_keys_configured()` → else HTTP `503 llm_not_configured`.
  2. Validate file count (`1..10`), non-empty content, byte caps (`150 KB/file`, `512 KB` total).
  3. Chunk all files deterministically and assert `total_chunks <= 36` → else HTTP `422 ERR_MEMO_TOO_MANY_CHUNKS`.
  4. Query `SELECT COUNT(*) FROM strategy_proposal_batches WHERE status = 'pending_review'` and assert `< MAX_PENDING_PROPOSAL_BATCHES` (50) → else HTTP `422 ERR_PROPOSAL_QUEUE_FULL`.
  5. Load live reference lists (`candidate_assets`, `candidate_classes`, live row snapshots & IDs for all 7 tables) and call `db.close()` BEFORE entering `ThreadPoolExecutor` / `LLMClient`.
- **Breadcrumb header prepended to every chunk**:
  `[Document: <title> | Memo Date: <YYYY-MM-DD> | File: <filename> | Section: <H1 > H2>]`
- **Field-direction-aware year-less date normalization (`chunker.py`)**:
  - **Forward-looking deadline fields** (`obligation.due_date`, `cash_earmark.deadline_date`, `asset_thesis.next_review_date`, `deviation_exemption.expires_on`): resolve year-less month/day dates (`12/31`, `01-28`, `04-06`, `3月15日`) relative to `memo_date` — if `(memo_date.year, MM, DD) >= memo_date`, use `memo_date.year`; else roll forward to `memo_date.year + 1`.
  - **Backward-looking historical fields** (`valuation_anchor.denominator_as_of`): strictly **backward-looking (`<= memo_date`)** — if `(memo_date.year, MM, DD) <= memo_date`, use `memo_date.year`; else roll back to `memo_date.year - 1` (never produces a future date rejected by `anchors._check_settings`).
  - **Leap-year `02-29` guard**: when rolling `02-29` onto a non-leap target year, clamp safely to `02-28` and append warning `"leap_day_clamped:<field>:<date>"`.
  - **Past-deadline warning**: when any resolved forward-looking deadline field is `< app_today()`, keep the faithful date AND append warning `"extracted_date_in_past:<entity_type>:<date>"`.
- **Malformed LLM output, unknown `entity_type`, and invented-ID sanitization (`parser.py`)**:
  - **Malformed JSON shape guard**: accepts `dict` with `isinstance(parsed.get("items"), list)` OR a bare `list` fallback (`isinstance(parsed, list)`), filtering elements with `isinstance(el, dict)`; non-dict/corrupt chunk responses increment `run_meta.failed_chunks` and append `"chunk_malformed_json:<filename>#<idx>"` to `warnings` (never raises `AttributeError`). If ALL chunks fail, raises `LLMAllModelsFailedError` (`503`).
  - **Unknown `entity_type` guard**: drops any extracted element whose `entity_type not in ENTITY_TYPES` with warning `"unknown_entity_type_dropped:<file>:<raw_type>"` BEFORE staging (never triggers a DB `CHECK` constraint rollback after spending tokens!).
  - **LLM-invented reference sanitizer**: validates extracted `earmark_id`, `obligation_id`, and `source_memo_id` against the live DB ID sets captured before parsing — strips (removes the key via `pop` so live-row overlay preserves existing links instead of wiping them to `NULL`) any non-existent ID with warning `"stripped_unknown_reference:<field>:<val>"`. Checks `asset_thesis.asset_id` against live `asset_registry` + active `holdings` and appends warning `"unrecognized_asset_id:<asset_id>"` if unrecognized (still stages so owner can correct inline!).
- **Partial Update Field-by-Field Merge + Shared Live-Row Overlay (All 3 Channels — Prevents Wiping Unmentioned Fields!)**:
  1. **Chronological multi-file merge (older → newer, in `parser.py`)**: Files sort ascending by `(memo_date, original_index)`. When multiple files/chunks extract the same logical entity key (`emergency_fund` singleton; `ratio_group.group_key`; `valuation_anchor` `(normalized_ticker, metric)`; `asset_thesis.asset_id`; `obligation` matched by `(lower(title), category, due_date)` OR matching the **same live obligation row** by `(lower(title), category)` even when the newer memo revises `due_date` — letting the newer memo win!; `cash_earmark` `lower(name)`; `deviation_exemption` `(lower(asset_class), direction, reason_code)`), merge payloads **field-by-field** from older → newer: keys present in the newer payload override older values (including explicit `null`), while keys **absent** in the newer payload keep the older memo's value; increment `superseded_count`.
  2. **Shared live-row field-by-field overlay (inside `src/mcp/proposals.py::stage_proposal_batch_in_txn`, shared by `memo_markdown`, `mcp_agent`, AND `json_import`!)**: BEFORE calling `validate_and_diff_items`, match each incoming item against the live table's natural key / `target_id` (all 7 entity types). When a unique live row exists, construct `merged_payload = {**live_row_mutable_fields, **incoming_payload}`:
     - Any **absent key** in `incoming_payload` preserves the existing live value (e.g., updating a `ratio_group`'s `target_pct: 7.0, sell_above_pct: 9.0` preserves existing `exception_low_pct`, `rounding_step`, `funding_source_note`, `notes`, `match_asset_ids`, `match_classes`!).
     - Any **explicit `null`** key in `incoming_payload` explicitly clears that nullable field AND, when the live value was non-null (and `source_type == "memo_markdown"` or LLM-authored), emits a per-item warning `"clears_live_value:<field>"` so the owner sees intentional clearances highlighted in the Confirmation Desk!
     - **`cash_earmark.allocation_mode` mode-switch cleanup**: when `incoming_payload` changes `allocation_mode` away from the live row's mode, automatically clear incompatible old-mode fields BEFORE validation (`fixed_amount` clears `asset_id` & `shares`; `linked_asset_amount` clears `shares`; `linked_asset_shares` clears `amount` & `currency`) so mode switches never falsely fail `earmark_asset_forbidden` / `earmark_shares_invalid`!
     - Document `"omitted = keep live value, explicit null = clear"` directly in `_PROPOSAL_PAYLOAD_DOC` (`src/mcp/_schemas.py`).
     - *Contrast with inline `PATCH`*: `PATCH /memo-import/batches/{id}/items/{item_id}` **replaces the whole item payload** directly (never overlaid against live, because the inline editor already starts from the complete staged payload and submits full explicit field values).
  3. **Safe text clamping before staging**: cleanly truncate/clamp `source_label` (`<= 120` chars), `summary` (`<= 500` chars), and per-item `source_excerpt` (`<= 500` chars) before staging so overlong LLM text never rejects a batch after LLM spend.
- **Parse & `propose-json` Edge Outcomes**:
  - **0 extracted items** (after filtering unknown types): return HTTP `422 ERR_MEMO_NO_PROPOSALS_EXTRACTED` (carrying `run_meta` + `warnings`); **nothing is written** (if `archive_memos=True`, no memo is archived because staging transaction never runs/commits!).
  - **> 50 extracted items**: keep the first 50 items (prioritizing newest-memo items, strictly within V236 `CHECK (item_count <= 50)`) and append prominent warning `"items_truncated_to_limit:<original_count>:50"`.
  - **`POST /memo-import/propose-json`**: enforces top-level envelope (`1..50` items, `<= 256 KiB`, every item's `entity_type in ENTITY_TYPES` → else `422 ERR_PROPOSAL_ITEMS_EMPTY` / `ERR_PROPOSAL_ITEMS_INVALID` / `413 ERR_MEMO_PAYLOAD_TOO_LARGE` with 0 rows written), then stages leniently (`strict_validation=False`) so domain-invalid payloads land as `diff_action = "conflict"`, `selected = False`, `validation_errors = [...]` for inline human repair!
- **Single Non-Nested Staging Transaction (`archive_memos=True`)**:
  - Inside `write_in_thread(db, ...)` with ONE `with transaction(db):` block:
    1. If `archive_memos=True`: for each file (using shared `src/services/memo_metadata.py`), check `SELECT id, content FROM strategy_memos WHERE memo_date = ? AND title = ?`; insert if absent (with `source_file = filename`), or reuse existing `id` (`reused_existing: true`) and backfill `content` only if stored `content IS NULL`. Populate `source_memo_id` on extracted `asset_thesis` items lacking one from their matching file's archived `memo_id`.
    2. Call `stage_proposal_batch_in_txn(db, ...)` (validates/diffs, inserts batch + items with `run_meta_json`, `source_memo_ids_json`, per-item `source_file`, and runs `_prune_terminal_batches`).
    3. Single `COMMIT` (or full `ROLLBACK` on any error). *(Test note: archive temp-DB tests must call `db.run_migrations()` so V6's `strategy_memos.content` column exists.)*

### C2. Re-Diff Pin/Checkbox Preservation, Stale-Diff-Guarded Apply & Lossless SQL Undo

**C2.0 Submitted fields (0.8.1)**: a stored draft may only change the fields somebody asked it to change.
- Staging records, per item, the payload fields the memo, JSON or MCP client submitted: `run_meta_json._item_submitted_keys = {"<item_id>": ["group_key", "target_pct"]}` (no migration; never part of the `run_meta` in a response).
- Whenever a stored item is re-diffed (`GET`, `PATCH`, `DELETE`, selection, `apply`), every other field takes the **current live value**. Example: the draft changes `target_pct` 10 → 11, the owner then moves `sell_above_pct` 12 → 15 by hand; applying the draft gives 11 and 15.
- `PATCH` with `payload` adds the edited fields to the record. The UI names them in `edited_fields`. Without it, a field counts as edited when its value differs from the live row, unless it only repeats the stored copy (a page opened before the live change).
- **Drafts staged before 0.8.1** have no record. Such an item that differs from its live row gets the warning `draft_fields_unrecorded` and is unselected. It is applied only after the owner ticks that item (`PATCH {selected: true}`), which records exactly the differences shown. "Select all" does not confirm it, an inline edit does not confirm it, and `apply` with its id answers `422 ERR_APPLY_PREFLIGHT_FAILED`. A draft that creates a new row has nothing to overwrite and needs no confirmation.

**Stored-Item Re-Diff Invariants (`GET /batches/{id}`, `PATCH /items/{item_id}`, `DELETE /items/{item_id}`, `POST /apply`)**:
1. **Rebuild `target_id` from `target_key`**: for surrogate-key entities (`obligation`, `cash_earmark`, `deviation_exemption`), parse stored `target_key` matching `^id:(\d+)$` back into `target_id: int` before calling `validate_and_diff_items`, so pinned targets never regress to a fuzzy match or `create`!
2. **`PATCH` semantics**: inspect `body.model_fields_set` — omitted `"target_id"` keeps the existing `id:<N>` pin; explicit `target_id: null` clears the pin; explicit positive `int` updates the pin. When `"payload"` is provided, `PATCH` replaces the item payload with the one sent; fields never submitted follow the live row (C2.0). It applies the same `cash_earmark.allocation_mode` old-mode field cleanup if switching modes.
3. **Monotonic `selected` preservation**: re-diffing a stored pending item may turn `selected` **OFF** (if it became `duplicate_skip`, `conflict`, or `invalid`), **NEVER ON** (never re-checks an item the owner deliberately unchecked!).
4. **Canonical `review_token` on every `ProposalBatchDetail`**: computed deterministically as `f"sha256:{sha256(canonical_json([(item.id, item.payload, item.diff_action, item.existing_snapshot, item.selected) for item in sorted_pending_items])).hexdigest()}"` and returned on `GET /memo-import/batches/{id}`, `POST /memo-import/parse`, `POST /memo-import/propose-json`, `PATCH /memo-import/batches/{id}/items/{item_id}`, and `DELETE /memo-import/batches/{id}/items/{item_id}`.
5. **Batch-wide re-diff on `PATCH` & `DELETE`**: editing or deleting one item in a `pending_review` batch re-evaluates intra-batch rules (`duplicate_in_batch`, `MAX_GROUPS`) across ALL remaining pending items in the batch and returns the full refreshed `batch` with its updated `review_token`.
6. **Single-item discard (`DELETE /memo-import/batches/{batch_id}/items/{item_id}`)**: deletes the item row inside `write_in_thread`, decrements `strategy_proposal_batches.item_count`, re-diffs remaining pending items, and returns `{batch_id, removed_item_id, batch}` (if 0 items remain, batch remains `pending_review` with `item_count = 0` or can be discarded cleanly).

**Apply Preflight & Atomic Commit (`POST /memo-import/batches/{id}/apply`)** — inside ONE `write_in_thread` + `BEGIN TRANSACTION` / `COMMIT`, order `1 → 7`, NEVER calling nested-`BEGIN` writers (`transition_obligation`):
1. Rebuild `target_id` from `target_key` and re-evaluate live diffs for all pending items in the batch.
2. **`review_token` stale-diff protection**: recompute the batch's live `review_token` from the freshly evaluated pending items (`id`, `payload`, live `diff_action`, live `existing_snapshot`, `selected`) and compare against `request.review_token` (required on pending apply). Return HTTP `409 ERR_APPLY_STALE_DIFF` **ONLY** if they differ (0 live rows written!). When the UI subsequently refreshes `GET /memo-import/batches/{id}` to inspect the updated live diffs and receives the new `review_token`, retrying `POST /apply` with the fresh `review_token` succeeds cleanly!
3. **Preflight validation & cap check**: if ANY selected item has `validation_errors` or `diff_action == 'conflict'`, OR `live_ratio_groups + count(selected ratio_group creates) > 20` (`MAX_GROUPS`), rollback and return HTTP `422 ERR_APPLY_PREFLIGHT_FAILED` with `failed_items[]` (0 live rows written!).
4. Any item whose live diff is `duplicate_skip` (or unchecked) is marked `status = 'skipped'` (never erroneously written).
5. Right before writing each selected `create`/`update` item, capture a **fresh 100%-column live pre-change snapshot** (`canonical_json`, **all `Decimal` fields serialized as exact strings**!) into `existing_snapshot_json`.
6. Apply via the Phase 1A/1B/2A domain writer (dependency order `1 → 7`), then immediately read back the live row (including `SELECT updated_at FROM valuation_anchors WHERE ticker = ? AND metric = ?` for anchors), compute `post_apply_hash = sha256(canonical_json(mutable_columns))` (**hashing ONLY `ANCHOR_SETTING_COLUMNS` for `valuation_anchor` — NEVER `auto_*` observation columns!**), and persist `{entity_type, action, primary_key, applied_updated_at, post_apply_hash, post_apply_snapshot}` in `applied_entity_ref_json`.

**Lossless Direct-SQL Undo Matrix (`POST /memo-import/batches/{id}/undo`)** — reverse order `7 → 1`, strictly over `status == 'applied'` items (on `partially_applied`, `'skipped'` items remain `'skipped'`):

| Order | `entity_type` | Live Writer (Apply) | Live Undo (`action="create"`) | Live Undo (`action="update"`) | Primary Key & Undo Reference Checks |
|---|---|---|---|---|---|
| 1 | `emergency_fund` | `ratio_management.update_denominator_settings(db, payload)` | Direct SQL reset to `mode='unset'` (or delete singleton if absent prior) | Direct parameterized SQL `UPDATE portfolio_denominator_settings` from Decimal-preserving snapshot | `{"id": 1}` |
| 2 | `ratio_group` | `create_ratio_group` / `update_ratio_group` | `delete_ratio_group(db, key)` | Direct parameterized SQL `UPDATE ratio_groups` restoring all snapshotted mutable cols | `{"group_key": "<key>"}` |
| 3 | `valuation_anchor` | `anchors.upsert_anchor(db, ticker, metric, payload, today=on)` | `anchors.delete_anchor(db, ticker, metric)` | Direct parameterized SQL `UPDATE valuation_anchors` restoring the 6 `ANCHOR_SETTING_COLUMNS` (preserving `auto_*` price columns untouched!) | `{"ticker": "<T>", "metric": "<M>"}`; hash & diff strictly over `ANCHOR_SETTING_COLUMNS` only |
| 4 | `obligation` | `create_obligation` / `update_obligation` | **Cross-ref check** → `delete_obligation(db, id)` | Direct parameterized SQL `UPDATE obligations` restoring ALL snapshotted mutable cols (incl. `recurrence_anchor_day`, `status`, `snoozed_until`, `completed_at`) | `{"id": <int>}`; checks external live `cash_earmarks.obligation_id`, `deviation_exemptions.obligation_id`, AND `obligations.parent_obligation_id` |
| 5 | `cash_earmark` | `create_cash_earmark` / `update_cash_earmark` | **Cross-ref check** → `delete_cash_earmark(db, id)` | Direct parameterized SQL `UPDATE cash_earmarks` restoring ALL snapshotted mutable cols | `{"id": <int>}`; checks external live `deviation_exemptions.earmark_id` |
| 6 | `asset_thesis` | `theses.upsert_asset_thesis(db, asset_id, payload, today=on)` | `delete_asset_thesis(db, asset_id)` | Direct parameterized SQL `UPDATE asset_theses` restoring ALL snapshotted mutable cols (incl. nullable `next_review_date` & `last_reviewed_at`) | `{"asset_id": "<id>"}` |
| 7 | `deviation_exemption` | `create_deviation_exemption` / `update_deviation_exemption` | `delete_deviation_exemption(db, id)` | Direct parameterized SQL `UPDATE deviation_exemptions` restoring ALL snapshotted mutable cols (never failing on historical taxonomy changes!) | `{"id": <int>}` |

*Undo conflict & force rules*:
- Flags `deleted_since_apply` (row missing), `modified_since_apply` (`live_updated_at != applied_updated_at` OR `sha256(canonical_json(live_mutable_cols)) != post_apply_hash`), or `referenced_by_live_rule` (external live rows not deleted in the same undo batch pointing at a created `cash_earmark` or `obligation`, including `obligations.parent_obligation_id`, or naming a created `ratio_group` in `obligations.group_key`).
- Flags `restores_missing_reference` when the restored row would link to something that no longer exists (`cash_earmarks.obligation_id`, `deviation_exemptions.earmark_id` / `obligation_id`, `obligations.parent_obligation_id` / `group_key`, `asset_theses.source_memo_id`); `referencing_entities` names the missing rows.
- If `conflicts` is non-empty and `force == False`: refuses with HTTP `409 ERR_UNDO_CONCURRENT_EDIT` (`refused=(UndoConcurrentEditError,)`, skips `mark_dirty()`).
- If `force == True`: already-deleted `create` rows are no-ops; already-deleted `update` rows increment `skipped_deleted_count` with a warning (never fabricating a duplicate surrogate ID); referenced `create` rows delete with a warning naming `referencing_entities`; `obligations.group_key` pointing at a deleted ratio group and restored links to missing rows are set to `NULL` with a warning. An exemption that loses its earmark this way is also switched off (`is_active = FALSE`), because without the link it would silence drift alerts unconditionally.

---

## Section D: Narrower Built-in AI & `LLMClient` / `llm_health` Enhancements (`P4`)

### D1. Brief → Rule-Exception Inspector (`src/services/ai_advisor/`)

1. **Golden-safe, fake-builder-safe `render_context()` boundary (`context_builder.py` + `rule_exceptions_context.py`, ≤ 280 lines)**:
   - New module `src/services/ai_advisor/rule_exceptions_context.py` builds the deterministic 7-part bilingual exception block via `ContextBuilder.build_rule_exceptions_context()`.
   - **Opt-in & isolated low-level guard**: inside `render_context(context_builder, context_config, language=None)`:
     ```python
     if context_config.get("include_rule_exceptions", False):
         try:
             block = context_builder.build_rule_exceptions_context()
             if isinstance(block, str) and block:
                 context_blocks.append(block)
         except Exception as e:
             logger.warning("Failed to build rule_exceptions context: %s", e)
     ```
     - Defaulting `False` protects all 12 existing CNY context goldens and all Review renders; wrapping in `try/except Exception:` + `isinstance(block, str) and block` protects both `MagicMock` stubs and fake builders lacking the method (such as `tests/api/test_ai_advisor_routes.py:273,402`).
   - **Strict Brief-only defaulting & Review isolation**:
     - Leave `ux-command-center/components/advisor/useAdvisorContextConfig.ts` **UNCHANGED** (shared between Brief & Reviews!).
     - Force `"include_rule_exceptions": False` inside `review_context_config()` (`src/services/ai_advisor/review_generator.py`).
     - Default `"include_rule_exceptions": True` strictly at the **Brief** backend boundary: `BriefGenerator.generate()` (when key absent) and `POST /ai-advisor/context/render` (when `request.report_type == "brief"` and key absent).
     - `tests/services/ai_advisor/_written_scenario.py::BRIEF_CONFIG` sets `"include_rule_exceptions": False` AND `tests/services/ai_advisor/test_written_currency.py:22` adds `"include_rule_exceptions"` to `NEW_KEYS` so `golden/written_cny.json` stays untouched.
   - **7 isolated deterministic exception sub-blocks** (composing Phase 1–2 services directly, amounts via `Money(self._ctx, self._language)`):
     1. **Ratio Management** (`get_ratio_management_status`): `unavailable`/`not_set` denominator, `buy`/`reduce`/exception/`unknown` groups, `overlap_warnings`; normal `hold` groups condensed to 1 count line.
     2. **D1 Valuation Gates & Anchors** (`d1_service.get_d1_panel`, `anchors.get_anchors`): `vetoed`/`incomplete`/`needs_recheck`/DCA-multiplier-active indexes; `invalidated`/`near_invalidation`/`below_recovery`/stale anchors.
     3. **Obligations** (`obligations.list_obligations`): `overdue` and `due_soon` deadlines.
     4. **Cash Isolation** (`earmarks.list_cash_earmarks`): `unencumbered_cash` if `< 0` or `None`, `overlap_warnings`, `over_allocated_assets`.
     5. **Holding Theses** (`theses.list_asset_theses`): active held theses with `review_due == True` or linked anchor `invalidated`.
     6. **Allocation Drift with Exemption Separation** (`advisor_strategy.allocation_vs_profile` + `exemptions.list_deviation_exemptions`): separates **Unexempted Drifting Classes** (`by_design_exemption is None`) from **Active By-Design Exemptions** (labeled **"DO NOT flag as drift alert / 请勿视为偏离预警"** with `reason_code`, `reason_note`, `expires_on`) and flags **Expired / Lapsed Exemptions** separately. Also tags exempted drift rows in `build_portfolio_context()` with `[by-design exemption]` / `[设计性偏离豁免]`.
     7. **Open Required Decisions** (`valuation_reviews.list_valuation_reviews`, `loss_review_loop.list_review_rows` + `loss_review_counts`): open/due overvalued & deep-loss reviews.

2. **Non-Overrideable Rule-Exception Enforcement (`src/services/ai_advisor/prompts.py` + `config/settings.example.yaml`)**:
   - Update `_BRIEF_INSTRUCTIONS_BY_LANG` (`"en"` and `"zh-CN"`, matching bullet counts) to frame Brief as a **Rule-Exception Inspector**.
   - **Put BOTH the core Rule-Exception Inspector mandate AND the active by-design exemption guardrail inside non-overrideable `_BRIEF_REMINDERS_BY_LANG`** (both `"en"` and `"zh-CN"`, exact matching bullet counts, preserving existing `test_ai_advisor_prompts.py` substrings `"战略行动计划"` and `"再平衡需求"`!):
     - Inspect concrete Phase 1–2 rule/watcher exceptions first; when zero rules are breached and no reviews are open, state plainly that all rules are within bounds and recommend holding steady rather than inventing busywork.
     - Never raise a drift alert or rebalance recommendation for an asset class covered by an active by-design exemption (flag it only if expired or its linked earmark lapsed).
     - Enforced even when an owner has saved a custom `prompts.brief_instructions.text` override in `settings.yaml`!
   - **Clean up `config/settings.example.yaml`**: delete **lines 167–186** (the entire `prompts:` top-level key and its outdated comment block — NEVER leaving a bare `prompts:` key, which YAML parses as `None` and breaks `GET /settings/prompts`!). *(Deployment handover note: if the owner's local `config/settings.yaml` carries a legacy `prompts.brief_instructions.text` override, reset it on `/ai-prompts` if desired so the cleaner default Brief instructions also apply.)*
   - `BRIEF_SECTION_IDS` (`macro_outlook`, `holdings_risk`, `risk_alerts`, `action_items`, `watchlist`) and `adapt_stored_content_json` remain **100% unchanged**.

### D2. Review → 3-Question Process Coach (`src/services/ai_advisor/review_generator.py` & `prompts.py`)

1. **Non-Overrideable 3-Pillar Scaffold + Prompt Updates (Strict EN ↔ zh-CN Parity)**:
   - Update `_REVIEW_QUESTIONS_BY_LANG` from `"3-7 pointed review questions"` to **exactly 3** process-coach questions (preserving `"投资教练"`, `"交易记录"`, `"不要泛泛而谈"`, `"不要把问题写成宏观预测"` in `zh-CN` for `tests/services/test_ai_advisor_prompts.py`).
   - **Place the 3 Process-Coach Pillars directly inside non-overrideable `_QUESTION_SCAFFOLD`** (in both `"en"` and `"zh-CN"`, preserving `"Trade records for"` and `"do not ask why it was made"` for `tests/services/test_review_memo_context.py`!) so the 3-pillar discipline applies even if `prompts.review_questions` is overridden in `settings.yaml`:
     1. **Q1 — Plan & Rule Adherence**: Did trades follow active strategy memos, ratio bands, valuation gates, and recorded reasons?
     2. **Q2 — Unforced Errors & Skipped Checks**: Any impulse trades, missed obligation deadlines, skipped pre-trade checks, or unruled loss/overvalued reviews?
     3. **Q3 — One Concrete Rule / Process Update**: What single written rule, threshold, thesis criterion, or checklist item should be updated next period?
   - Update `_FALLBACK_QUESTIONS_BY_LANG` (3 items in EN & zh-CN) and add `_NO_TRADES_QUESTIONS_BY_LANG` (3 process-coach items in EN & zh-CN for zero-trade periods — registered in `tests/services/test_ai_advisor_prompt_parity.py`).
   - Tighten `_REVIEW_INSTRUCTIONS_BY_LANG` for process-coach framing while keeping all 5 `REVIEW_SECTION_IDS` + `north_star` + `ReviewFlow.tsx` 100% backwards-compatible.
2. **Deterministic 3-Question Enforcement in `ReviewGenerator.generate_questions()`**:
   - If `trades_text is None`: returns the 3 items from `_NO_TRADES_QUESTIONS_BY_LANG[lang]`.
   - After LLM JSON parsing: truncates to `[:3]`; if fewer than 3 valid items returned, pads missing slots from `_FALLBACK_QUESTIONS_BY_LANG[lang][len(questions):3]`; renumbers `id = 1, 2, 3`. Invariant: `len(generate_questions(...)) == 3` ALWAYS holds.

### D3. `LLMClient` (≤ 400 Lines), `llm_truncation.py`, `llm_health.py`, `run_meta.py` & Pre-V237 Guards (`P4`)

1. **Keep `src/services/llm_client.py` strictly `≤ 400` lines**:
   - **Move `_parse_json` (~40 lines)** out of `src/services/llm_client.py` into `src/services/llm_truncation.py` (currently 65 lines → ~105 lines) and re-export `from src.services.llm_truncation import _parse_json  # noqa: F401` in `llm_client.py` so every existing import continues working while giving `llm_client.py` ~40 lines of headroom well below 400 lines!
   - Extend `LLMResponse` with defaulted fields (`primary_model: str = ""`, `fallback_used: bool = False`, `attempted_models: list[str] = field(default_factory=list)`, `duration_ms: int = 0`).
   - Add optional `db_path: Optional[str] = None` to `LLMClient.__init__` so tests and routes pass their target DB path and NEVER leak `llm_usage` rows into production `data/unified.duckdb`.
   - In `LLMClient.complete(...)`: measure wall-clock `duration_ms` with `time.perf_counter()`, accumulate `attempted_models`, compute `fallback_used = (model != self._primary)`.
   - **Positional backwards compatibility on `_log_usage`**: append the 3 new optional parameters **LAST with defaults**:
     `(self, report_type, model_used, prompt_tokens, completion_tokens, total_tokens, success, error_message, primary_model: Optional[str] = None, fallback_used: Optional[bool] = None, duration_ms: Optional[int] = None)`
     so positional callers like `tests/services/test_llm_cost_unknown.py` stay 100% compatible; write via `connect_writable_with_retry(self._db_path)` with pre-V237 column fallback.
   - Add tiny `LLMClient.probe_model(self, model: str, timeout: int = 15) -> dict` inside `llm_client.py` (keeps ALL `litellm` calls in `llm_client.py` per `verify.sh [f]`; calls `litellm.completion(..., max_tokens=5, timeout=timeout)`, returns `{ok, latency_ms, error_type}`, logs `report_type="health_check"`).
2. **New `src/services/llm_health.py` (≤ 220 lines, ZERO `litellm` imports, ZERO FastAPI imports)**:
   - Exports `check_llm_chain_health(live_probe: bool = False, db_path: Optional[str] = None, settings: Optional[dict] = None) -> dict`.
   - Reads `llm` config from `settings` / `src.config` (never imports `settings_manager`).
   - Evaluates `[primary_model] + [m for m in fallback_models if m != primary_model]`.
   - **Fresh-clone / `settings.example.yaml` parity**: when `llm.channels` is missing or empty, falls back to `_PROVIDER_API_KEY_VARS` (`gemini` → `GEMINI_API_KEY`, `anthropic` → `ANTHROPIC_API_KEY`, `deepseek` → `DEEPSEEK_API_KEY`) returning honest `"ready"` / `"missing_key"` rather than false `"unlisted_model"`.
   - When `live_probe=True`, calls `LLMClient(db_path=db_path).probe_model(step["model"])` for every `"ready"` step.
   - Queries newest 5 `llm_usage` rows via `connect_readonly_with_retry(resolved_db_path)` with **`WHERE COALESCE(report_type, '') != 'health_check'`** (so connectivity probes never crowd out real Brief/Review/Memo-Import runs!), checking `PRAGMA table_info('llm_usage')` for pre-V237 test DB safety.
3. **New `src/api/routes/settings_llm_health.py` (≤ 60 lines, leaves `settings.py` UNTOUCHED!)**:
   - `router = APIRouter(prefix="/settings", tags=["settings"])`, registered in `ALL_ROUTERS`.
   - `GET /settings/llm/health-check`: static check via `asyncio.to_thread`.
   - `POST /settings/llm/health-check`: body `{live_probe: bool = True}`; runs via `asyncio.to_thread` (**without** `Depends(get_db)`), calls `mark_dirty()` if `body.live_probe` probed ≥1 model, returns `LLMChainHealthResponse`.
4. **Shared `src/services/ai_advisor/run_meta.py` (≤ 130 lines) + Pre-V237 Route Guards**:
   - **Strict mock-safe extraction**: validates every attribute strictly (`isinstance(v, str)`, `type(v) is bool`, `type(v) is int` — rejecting `bool`-as-`int`, `MagicMock`, and missing attributes on `SimpleNamespace` stubs like `FakeLLM`), degrading cleanly to `None` / `[]`.
   - **`context_sections` derivation**: derives ordered section IDs from `context_config` (enabled tiers + `rule_exceptions`, `valuation`, `technical`, `realtime`) and appends `"owner_edited"` whenever `reviewed_context_text is not None`.
   - **Brief retry aggregation**: sums `duration_ms` across truncation retry attempts, merges deduped `attempted_models` in order, and sets `fallback_used = True` if EITHER attempt fell back.
   - **Pre-V237 guards on ALL 7 read/update routes in `src/api/routes/ai_advisor.py`**: `/brief/latest`, `/brief/{brief_id}`, `/brief/history`, `/review/latest`, `/review/{review_id}`, `/review/history`, and `PUT /review/{review_id}` all check `_table_has_column(conn, "ai_reports", "primary_model")` before selecting V237 columns. Legacy rows with `NULL` V237 columns return `null` / `[]` in `run_meta` (never fabricating `0` or `false`).
   - **Golden compatibility**: add `"run_meta"`, `"primary_model"`, `"fallback_used"`, `"duration_ms"`, `"include_rule_exceptions"` to `NEW_KEYS` in `tests/services/ai_advisor/test_written_currency.py:22`.

---

## Section E: Frontend Component Reference, Data Binding Map & Demo Data Markers

### E1. Component Structure (Zero New Top-Level Nav Items — Rule 25)

#### 1. Entry Points on `/advisor/strategy` (`AdvisorStrategy.tsx`, `WatchDeskTab.tsx`, `MemoManager.tsx`)
```
Strategy Page (/advisor/strategy)
├── Tabs: [ Memos ] [ Alignment ] [ Rules & Reminders ]
│
├── Memos Tab (MemoManager.tsx)
│   └── Header: Strategy Memos                       [ Import from Memo / AI (2) ]  ← opens Modal
│       (P8(6) cleanup: removes obsolete "Import from files" strings!)
│
└── Rules & Reminders Tab (WatchDeskTab.tsx)
    └── Header bar: Watch Desk summary               [ Import from Memo / AI (2) ]  ← opens Modal
```

#### 2. `StrategyImportDeskModal.tsx` + `ProposalBatchReview.tsx`
```
┌ Strategy Import Confirmation Desk ────────────────────────────────────── [×] ┐
│ Mode: [ Upload / Paste Memos ]  [ Pending Queue & JSON (2) ]                 │
├──────────────────────────────────────────────────────────────────────────────┤
│ (Channel 1: Upload / Paste Memos)                                            │
│ ┌─ Drop 1–10 finalized .md memos here (35–75 KB supported) or Browse ──────┐ │
│ │  [2026-10-15-q4-strategy.md (42 KB) ×]  [2026-12-20-checklist.md (18 KB)]│ │
│ └──────────────────────────────────────────────────────────────────────────┘ │
│ Or paste Markdown directly: [ textarea ... ]                                 │
│ [✓] Also save uploaded memos into Strategy Memos archive                     │
│                                                  [ Parse into Drafts (LLM) ] │
├──────────────────────────────────────────────────────────────────────────────┤
│ (Channel 2: Pending Queue & JSON — Zero-LLM-Key Path!)                       │
│ Filter: [ Pending (2) ] [ Applied ] [ All ]         [ + Paste JSON / Copy Schema ]
│ • #14  2026-12-20-checklist.md (+1) · Markdown · 2 New · 1 Update · Pending  │
│ • #13  External AI Advisor Session  · MCP      · 1 New · 0 Update · Pending  │
├──────────────────────────────────────────────────────────────────────────────┤
│ Selected Batch #14 · RunRecordStrip: gemini-2.5-flash · 3.4s · 3 chunks      │
│ [Select All Valid] [Deselect All]                                            │
│                                                                              │
│ ▼ Ratio Groups (1)                                                           │
│ ┌─ [✓] [UPDATE] Metal Basket (metal_basket) ─────────── [Edit] [Remove ×] ─┐ │
│ │  target_pct: 6.0 → 7.0   |   sell_above_pct: 8.0 → 9.0                   │ │
│ │  Quote: "Raise Metal Basket target to 7% (buy below 5%, trim above 9%)." │ │
│ │  Source: 2026-12-20-year-end-checklist.md                                │ │
│ └──────────────────────────────────────────────────────────────────────────┘ │
│ ▼ Obligations & Deadlines (1)                                                │
│ ┌─ [✓] [NEW] Annual standing-order review · Due 2027-01-28 ── [Edit] [×] ──┐ │
│ │  Category: review_calendar · Remind 14d before · Recurs every 12m        │ │
│ │  Quote: "01-28: Complete annual standing-order review..."                │ │
│ └──────────────────────────────────────────────────────────────────────────┘ │
│ ▼ Cash Earmarks (1)                                                          │
│ ┌─ [✓] [NEW] Q1 Equity Deployment Pool · ¥100,000 CNY ─────── [Edit] [×] ──┐ │
│ └──────────────────────────────────────────────────────────────────────────┘ │
│                                                                              │
│ [ ActionErrorBanner / Stale-Diff Refresh Notice / Undo Conflict Warning ]    │
├──────────────────────────────────────────────────────────────────────────────┤
│ [ Discard Batch ]                              [ Close ]  [ Apply 3 Selected ]│
│ (When viewing an Applied batch: [ Undo Applied Batch ] replaces Apply/Discard)│
└──────────────────────────────────────────────────────────────────────────────┘
```

#### 3. `RunRecordStrip.tsx` (on Brief, Review & Memo Parse Cards)
```
┌──────────────────────────────────────────────────────────────────────────────┐
│ Model: deepseek/deepseek-chat  [Fallback from gemini/gemini-2.5-flash]       │
│ Context: [Rule Exceptions] [Portfolio] [Valuation] [Strategy]  ·  3.9s · 2.4k│
└──────────────────────────────────────────────────────────────────────────────┘
```

#### 4. `ChainHealthCheckCard.tsx` (on `/ai-models` in `Settings.tsx`)
```
┌ Model Chain Health Check ──────────────── [ Degraded ]  [ Check Chain Connectivity ] ┐
│ Ordered active fallback chain · checked 2026-12-24 15:35                             │
│ #  Role      Model                     Channel   Key         Probe Status            │
│ 1  Primary   gemini/gemini-2.5-flash   Enabled   Configured  [Error · RateLimit 840ms]│
│ 2  Fallback  deepseek/deepseek-chat    Enabled   Configured  [OK · 610ms]            │
│                                                                                      │
│ ▸ Recent AI Runs (Last 5, excluding probes)                                          │
│   15:10 · brief · deepseek/deepseek-chat [Fallback] · 3.9s · 2,410 tok · OK          │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

### E2. Data Binding Map

| # | UI Element | API Source / Field | Format / Behavior |
|---|---|---|---|
| 1 | WatchDesk / MemoManager CTA pending badge | `GET /memo-import/batches?status=pending_review` → `pending_count` | Hidden when `0`; pill count when `> 0`; cancelled on unmount & silent-degraded if absent/mocked in Vitest |
| 2 | Parse Markdown CTA | `POST /memo-import/parse` (`files[]`, `archive_memos`, `language`) | Disabled when `llmOff` (tooltip `llmKey.disabledTooltip`) or 0 files/text; spinner while parsing |
| 3 | Paste JSON CTA | `POST /memo-import/propose-json` (`source_label`, `items[]`) | Works when `llmOff === true` (zero-LLM-key path); validates JSON client-side before POST |
| 4 | Diff action badge | `item.diff_action` + `item.validation_errors` | `create` → green `New`; `update` → amber `Update`; `duplicate_skip` → grey `Unchanged`; `conflict` → red `Conflict`; `validation_errors.length > 0` → red `Needs Fix` |
| 5 | Before → After diff rows | `item.field_diffs[]` (`field`, `before`, `after`) | Shown on `update` items; formats null as `—`, arrays comma-joined |
| 6 | Checkbox, inline edit & single-item remove | `PATCH` / `DELETE /memo-import/batches/{id}/items/{item_id}` → refreshed `batch` | Checkbox disabled when `validation_errors.length > 0` or `diff_action === "conflict"`; inline Save or single-item Remove immediately refreshes full `batch` so sibling conflict changes reflect |
| 7 | Apply Selected button | `POST /memo-import/batches/{id}/apply` (`{review_token, item_ids}`) | Disabled when `counts.selected === 0` or applying; sends current `batch.review_token` and the ids ticked on this screen; on `409 ERR_APPLY_STALE_DIFF` refreshes `GET /batches/{id}` (receiving new `review_token`) and warns owner so retry apply succeeds cleanly; on success fires `onApplied()` and shows undoable applied state |
| 8 | Undo Applied Batch button | `POST /memo-import/batches/{id}/undo` | Shown when `batch.can_undo === true`; on `409 ERR_UNDO_CONCURRENT_EDIT`, lists `conflicts[]` (incl. `referencing_entities`) and exposes secondary `Force Undo Anyway` button (`force: true`) |
| 9 | RunRecordStrip model & fallback | `run_meta.model_used`, `run_meta.primary_model`, `run_meta.fallback_used` | Shows `model_used`; shows amber Fallback pill ONLY when `fallback_used === true` |
| 10 | RunRecordStrip context & duration | `run_meta.context_sections[]`, `run_meta.duration_ms`, `run_meta.usage.total_tokens` | Maps known section IDs via i18n; formats duration as `450ms` (`< 1000`) or `3.4s` (`>= 1000`); hides gracefully when `null`/`[]` on legacy rows |
| 11 | Chain Health Check static load | `GET /settings/llm/health-check` (`getLLMHealthCheck()`) | Runs on `/ai-models` mount & after LLM settings save; cancelled on unmount & guarded so existing Settings Vitest mocks never trigger unhandled rejections or `act(...)` warnings |
| 12 | Check Chain Connectivity button | `POST /settings/llm/health-check` (`runLLMHealthCheck()`) | Wired `onClick`, disabled while probing; updates chain table + `recent_runs` |

### E3. Demo Data Markers & `P8(6)` Obsolete String Cleanup
- **Demo / synthetic placeholders (replace with live API data in implementation)**: `DEMO_EQ_A`, `DEMO_CASH_A`, `DEMO_METAL_A`, `Metal Basket`, `ACME`, `¥100,000`, `2026-10-15-q4-strategy.md`, `batch_id: 14`.
- **Static UI chrome (do NOT replace from DB)**: modal chrome, tab labels, entity-type section headings, diff badge labels, 3-question process-coach subtitles, and column headers in `ChainHealthCheckCard`.
- **Closing `BACKLOG.md` `P8(6)`**: Update the obsolete `"Import from files"` strings in `ux-command-center/src/i18n/locales/{en,zh-CN}/aiAdvisor.json`:
  - `memoManager.editContentPlaceholder`: `"No content stored — paste or edit content here"` / `"未存储正文——可在此粘贴或编辑内容"`
  - `memoManager.fullContentNotAvailable`: `"Full content not stored. Click Edit to paste content, or use Import from Memo / AI above."` / `"未存储完整正文。点击「编辑」粘贴正文，或使用上方「从策略文档 / AI 导入」。"`
  - `memoManager.noContentStored`: `"No content stored. Click Edit to add content."` / `"未存储正文。点击「编辑」补充内容。"`
  - `memoManager.importBanner.missingContent`: `"{{count}} memo(s) do not have full content stored yet. Click Edit on any memo to paste its content."` / `"有 {{count}} 条备忘录尚未存储完整正文，可点击对应备忘录的「编辑」补充。"`
  - `memoManager.importContentFirst`: `"Add memo content first"` / `"请先补充备忘录正文"`

### E4. Frontend Files (All New Files ≤ 400 Lines; `settings.ts` & `useAdvisorContextConfig.ts` Untouched!)

| File | Action | Role |
|---|---|---|
| `ux-command-center/src/services/api/memoImport.ts` | new | Typed client for `/memo-import/*` (incl. `deleteProposalItem`), `AIRunMeta`, AND `getLLMHealthCheck()` / `runLLMHealthCheck()` (keeps `settings.ts` at 390 lines, untouched!). |
| `ux-command-center/src/services/api/index.ts` | edit | Re-export `memoImport` client & health-check helpers. |
| `ux-command-center/src/services/api/types.ts` | edit | Add optional `run_meta?: AIRunMeta` to `BriefResponse`, `ReviewResponse`, `ReviewDetailBase`; optional `primary_model?`, `fallback_used?`, `duration_ms?` to `BriefHistoryItem`, `ReviewHistoryItem`. |
| `ux-command-center/components/memo-import/StrategyImportDeskModal.tsx` | new | Unified Confirmation Desk modal (Upload/Drop/Paste `.md` + Queue/JSON Paste + Apply/Undo/Discard); lazy-loads queue ONLY when `open === true`. |
| `ux-command-center/components/memo-import/ProposalBatchReview.tsx` | new | Entity-grouped item diff list, before→after diff viewer, selection toggles, single-item remove button, stale-diff & undo-conflict banners. |
| `ux-command-center/components/memo-import/ProposalInlineEditor.tsx` | new | Inline quick-edit forms for all 7 strategy entity types. |
| `ux-command-center/components/ai-advisor/RunRecordStrip.tsx` | new | Compact honest Run Record strip for Brief, Review, and Memo Parse cards. |
| `ux-command-center/components/settings/ChainHealthCheckCard.tsx` | new | Active model chain health check & recent 5 non-probe runs card on `/ai-models` (cancelled-flag & mock-safe mount fetch). |
| `ux-command-center/components/watchers/WatchDeskTab.tsx` | edit | Add top-right `Import from Memo / AI` button + guarded pending count pill opening `StrategyImportDeskModal`. |
| `ux-command-center/components/ai-advisor/MemoManager.tsx` | edit | Add `Import from Memo / AI` button opening `StrategyImportDeskModal`; sync memo list on archive/apply. |
| `ux-command-center/pages/advisor/AdvisorBrief.tsx` | edit | Render `RunRecordStrip` on Brief card & fallback/duration badges in history list. |
| `ux-command-center/components/ai-advisor/ReviewFlow.tsx` | edit | Pass `run_meta` through `toRenderableReview`, render `RunRecordStrip` on Review card & history list; update setup subtitle for 3-question process coach. |
| `ux-command-center/pages/Settings.tsx` | edit | Mount `ChainHealthCheckCard` on `/ai-models` with refresh tick after `handleSave`. |

---

## Section F: Data Quality, i18n Keys & Currency Registry

### F1. i18n Keys & Glossary (`verify.sh [n]` Compliant)

Use existing registered namespaces ONLY (`aiAdvisor.json`, `system.json`, `errors.json` — zero new namespaces):
- `ux-command-center/src/i18n/locales/{en,zh-CN}/aiAdvisor.json`:
  - `memoImport.*`: CTA label, modal title/tabs, dropzone hints, archive checkbox, JSON paste panel + copy template button, 7 entity-type group labels, diff badge labels (`create`/`update`/`duplicate_skip`/`conflict`/`invalid`), inline editor field labels, single-item remove button, stale-diff refresh notice, apply/undo/force-undo/discard buttons & conflict reasons (`modified_since_apply`, `deleted_since_apply`, `referenced_by_live_rule`).
  - `runRecord.*`: model label, `fallbackFrom` badge, duration formatting, context section labels (`rule_exceptions`, `identity`, `portfolio`, `market`, `strategy`, `transactions`, `valuation`, `technical`, `realtime`, `owner_edited`, `candidate_assets`, `candidate_classes`, `existing_rules`), legacy-row label.
  - `memoManager.*`: `P8(6)` string updates (Section E3).
  - `reviewFlow.reviewSetupSubtitle`: updated for 3-question process coach.
- `ux-command-center/src/i18n/locales/{en,zh-CN}/system.json`:
  - `llmHealth.*`: card title/subtitle, overall statuses (`healthy`/`degraded`/`unavailable`), role labels (`primary`/`fallback`), config statuses (`ready`/`missing_key`/`channel_disabled`/`unlisted_model`), probe statuses (`not_run`/`ok`/`error`/`skipped`), Check Chain Connectivity CTA, recent runs header.
- `ux-command-center/src/i18n/locales/{en,zh-CN}/errors.json`:
  - `memoImport.*`: parse failed, no proposals extracted, too many chunks, JSON invalid, stale diff, apply failed, undo conflict, discard failed.
  - `settings.llmHealthCheck`: health check failed.
- Register all 5 new `.tsx` files in `ux-command-center/i18n-converted-files.json`.
- Reader-supplied / memo-supplied text (`source_excerpt`, `title`, `notes`, `asset_name`) is rendered verbatim, never translated. Asset classes use `localizedClassName`.

New glossary terms to add to `docs/i18n-glossary.md` marked `**⚠ needs owner ruling**`:

| English | 简体中文 | Notes |
|---|---|---|
| Strategy Import Confirmation Desk | 策略导入确认台 | **⚠ needs owner ruling** · Unified review queue where Markdown memo extractions, MCP proposals, and JSON imports are diffed, edited, and confirmed before writing live rules. |
| Import from Memo / AI | 从策略文档 / AI 导入 | **⚠ needs owner ruling** · Entry CTA in Strategy › Rules & Reminders and Strategy › Memos. |
| Run Record | 运行记录 | **⚠ needs owner ruling** · Compact provenance strip on Brief, Review, and Memo Parse showing responding model, fallback badge, context sections, and duration. |
| Fallback Triggered | 已触发降级 | **⚠ needs owner ruling** · Shown when `model_used !== primary_model`. |
| Model Chain Health Check | 模型链健康检查 | **⚠ needs owner ruling** · Readiness & connectivity check of the ordered Primary → Fallbacks chain on `/ai-models`. |
| Rule-Exception Inspector | 规则例外巡检 | **⚠ needs owner ruling** · Narrowed Brief role inspecting Phase 1–2 rule breaches while honoring active by-design exemptions. |
| 3-Question Process Coach | 三问流程教练 | **⚠ needs owner ruling** · Narrowed Review role asking 3 focused process-discipline questions. |

### F2. Currency & Money Registry Impact (`tests/api/money_endpoints.py`)
- `MONEY_ENDPOINTS`: **unchanged at 53** (zero portfolio-valued money endpoints added; `/memo-import/*` carries user-authored rule parameters with explicit native `currency` / `fixed_currency` fields, and `/settings/llm/health-check` carries zero money fields).
- `CNY_BY_DESIGN`: **unchanged at 8**.
- `TEXT_OUTPUTS`: **unchanged at 6** (Phase 3A's `2 → 6` expansion); Brief's `rule_exceptions` context block formats cash amounts through `Money(cb._ctx, lang)` so `POST /ai-advisor/context/render` stays 100% native-first compliant in both CNY and USD.
- Zero `*_cny` output field names anywhere (passes `tests/api/test_field_renames_clean.py`).

---

## Section G: Verification & Test Plan

### G1. New Backend & Migration Tests

| Test File | Coverage |
|---|---|
| `tests/database/test_v237_ai_run_metadata.py` | Fresh vs upgraded schema equality (with 008 + 236 + 237), idempotent rerun, all 5 `ai_reports` + 3 `llm_usage` + 3 `strategy_proposal_batches` + 2 `strategy_proposal_items` nullable columns, historical rows preserved untouched, zero semicolons in SQL comments, `schema.sql` verification (V236 `CREATE TABLE` blocks untouched verbatim, 5 V237 `ALTER TABLE strategy_proposal_*` appended after them; `ai_reports`/`llm_usage` NOT raw-altered in `schema.sql`). |
| `tests/services/test_memo_import_chunker.py` | Single & multi-file date/title extraction (`YYYY-MM-DD` filename, header date, today fallback; parity with `memo_metadata.py`), chronological sorting oldest→newest, heading-aware chunking (`##`/`###`) on 60 KB synthetic Markdown handbook without splitting tables/fences, breadcrumb headers, field-direction-aware year-less date resolution (forward rollover for deadlines vs backward-looking `<= memo_date` for `valuation_anchor.denominator_as_of`), leap-year `02-29` clamping, `extracted_date_in_past` warning, 150 KB/file, 512 KB total, & 36-chunk caps. |
| `tests/services/test_memo_import_parser.py` | Preflight queue-full (`422`) and `> 36` chunks (`422`) rejected BEFORE any LLM call; mocked `LLMClient` extraction across all 7 entity types with bounded concurrency (`max_workers=3`, `shutdown(wait=False, cancel_futures=True)`) and `360s` timeout budget (`chunk_timeout` warning); **shared live-row partial-update overlay tested across ALL 3 channels (`memo_markdown`, `mcp_agent`, `json_import`) and ALL 7 entity types (absent key preserves live value; explicit `null` clears nullable field + emits `clears_live_value:<field>`; `cash_earmark.allocation_mode` switch clears old-mode fields)**; chronological multi-memo merge when two memos match the same live obligation row with different `due_date` (newer memo wins); text-field clamping (`source_label` ≤ 120, `summary` ≤ 500, `source_excerpt` ≤ 500); malformed JSON shapes (`None`, bare `list`, non-`dict` items → `failed_chunks` + `warnings`, zero `AttributeError`); unknown `entity_type` dropped with warning; LLM-invented `earmark_id`/`obligation_id`/`source_memo_id` stripped & unknown `asset_thesis.asset_id` flagged; 0 extracted items → `422 ERR_MEMO_NO_PROPOSALS_EXTRACTED` rolling back `archive_memos`; >50 extracted items → truncated to 50 with warning; single non-nested transaction archival (`archive_memos=True` with `db.run_migrations()` so V6 `strategy_memos.content` exists!) reusing existing `(memo_date, title)` memos and linking `asset_thesis.source_memo_id`. |
| `tests/services/test_memo_import_applier.py` | End-to-end atomic `apply_proposal_batch` across all 7 entity types (`create` + `update`), `target_id` rebuilt from `target_key` (`id:<N>`) on re-diff, monotonic `selected` (re-diff never re-checks an owner-unchecked item!), **`review_token` stale-diff flow (`live row changes → apply returns 409 ERR_APPLY_STALE_DIFF → GET /batches/{id} returns fresh review_token → retry apply succeeds`)**, payload replacement on inline `PATCH`, `duplicate_skip` items marked `status='skipped'`, rollback-all on any live preflight error OR `live_ratio_groups + selected_creates > 20`, fresh 100%-column Decimal-as-string `existing_snapshot_json` + `applied_entity_ref_json`, **`valuation_anchor` hashing ONLY `ANCHOR_SETTING_COLUMNS` (price refresh causes ZERO false undo conflict!)**, **lossless direct-SQL undo for ALL 7 entity types** (incl. `obligation.recurrence_anchor_day`, nullable `asset_thesis.next_review_date`, and historical `deviation_exemption` taxonomy), same-second edit detection via `post_apply_hash`, cross-entity reference block (`referenced_by_live_rule` on `deviation_exemptions.earmark_id`, `deviation_exemptions.obligation_id`, `cash_earmarks.obligation_id`, AND `obligations.parent_obligation_id`), `partially_applied` undo reverting ONLY `applied` items, `force=True` override, single-item `delete_proposal_item`, and `discard_proposal_batch` touching zero live tables. |
| `tests/api/test_memo_import_routes.py` | All 10 `/memo-import/*` routes via FastAPI `TestClient`: parse (201, 413, 422 empty/chunks/no-proposals/queue-full, 503 keyless), `propose-json` working WITHOUT LLM keys (strict top-level/entity_type 422 vs lenient item conflict staging), batch list/detail, inline `PATCH` (omitted `target_id` keeps pin vs explicit `null` clears pin + batch-wide sibling re-diff), single-item `DELETE` clearing duplicate conflict, bulk selection, atomic apply (200 + 409 stale diff + `mark_dirty()`), undo (200 + 409 conflicts + `force=true`), discard, Cloud Run `/api/memo-import/*` prefix guard, Rule 12 safe error messages (zero filesystem paths). |
| `tests/services/test_brief_rule_exceptions.py` | Deterministic `build_rule_exceptions_context()` in EN & zh-CN and CNY & USD: surfaces ratio triggers, D1 vetoes/rechecks, anchor alerts, overdue obligations, negative free cash, due theses, open overvalued/loss reviews; **proves active by-design exemptions are separated & labeled DO NOT alarm while expired/lapsed exemptions ARE flagged**; verifies `render_context()` defaults `include_rule_exceptions=False`, survives `MagicMock` & fake builders (`try/except`), and `review_context_config()` forces `False`; verifies BOTH the Rule-Exception Inspector role AND active by-design exemption guardrail remain enforced in `get_brief_system_prompt()` even when `prompts.brief_instructions.text` is overridden in `settings.yaml`. |
| `tests/services/test_review_three_question_coach.py` | Verifies `generate_questions()` ALWAYS returns **exactly 3** process-coach questions (LLM returns 3, 6 → truncated to 3, 1 → padded to 3, LLM failure → 3 fallbacks, zero-trade period → 3 no-trade process questions) in both EN & zh-CN; verifies the 3 Process-Coach Pillars appear in the user prompt via non-overrideable `_QUESTION_SCAFFOLD` even when `prompts.review_questions` is overridden; verifies legacy saved reviews still load & render unchanged. |
| `tests/services/test_llm_run_records_and_health.py` | `LLMClient(db_path=tmp_db).complete` records `primary_model`, `fallback_used`, `attempted_models`, `duration_ms` without touching production DB; positional `_log_usage` callers (`test_llm_cost_unknown.py`) stay compatible; `_parse_json` importable from both `llm_client` and `llm_truncation`; `run_meta.py` rejects `MagicMock`/`bool`-as-`int`/`SimpleNamespace` missing attrs; Brief retry aggregates `duration_ms` & `attempted_models`; `context_sections` includes `"owner_edited"` when `reviewed_context_text` is passed; all 7 `ai_advisor.py` read/update routes pass on both pre-V237 and V237 schemas; `GET`/`POST /settings/llm/health-check` across `healthy`, `degraded`, `unavailable`, missing-`llm.channels` (`settings.example.yaml`) fallback, `recent_runs` excluding `report_type='health_check'`, zero key leakage, and `mark_dirty()` on live probe. |

### G2. Required Lockstep Updates to Existing Files & Tests

| Existing File | Exact Required Update |
|---|---|
| `config/settings.example.yaml` | Delete **lines 167–186** (the entire `prompts:` top-level key and its outdated comment block — never leaving a bare `prompts:` key, which parses as `None` and breaks `GET /settings/prompts`). |
| `tests/database/test_v236_strategy_proposals.py` | Update `test_upgraded_database_matches_fresh` to apply migrations `008`, `236`, and `237` (preserving `test_schema_sql_mirrors_migration_verbatim` unchanged). |
| `tests/services/ai_advisor/_written_scenario.py` | Add `"include_rule_exceptions": False` to `BRIEF_CONFIG` so `golden/written_cny.json` stays untouched. |
| `tests/services/ai_advisor/test_written_currency.py:22` | Add `"run_meta"`, `"primary_model"`, `"fallback_used"`, `"duration_ms"`, `"include_rule_exceptions"` to `NEW_KEYS`. |
| `tests/services/test_ai_advisor_prompt_parity.py` | Extend to cover `_NO_TRADES_QUESTIONS_BY_LANG`, updated Brief Rule-Exception prompts (including non-overrideable bullets in `_BRIEF_REMINDERS_BY_LANG`), and 3-Question Review `_QUESTION_SCAFFOLD`. |
| `tests/services/test_review_generator.py` | Update `:134` (`assert len(questions) == 2` → `3`) and `:156` (`assert len(questions) == 1` → `3`) to match `len(generate_questions(...)) == 3`. |
| `tests/services/test_ai_advisor_prompts.py` | Verify preserved substrings (`"战略行动计划"`, `"再平衡需求"` in `_BRIEF_REMINDERS_BY_LANG`; `"投资教练"`, `"交易记录"`, `"不要泛泛而谈"`, `"不要把问题写成宏观预测"` in `_REVIEW_QUESTIONS_BY_LANG`) remain green. |
| `tests/services/test_review_memo_context.py` | Verify preserved substrings (`"Trade records for"` and `"do not ask why it was made"` in `_QUESTION_SCAFFOLD["en"]`) remain green. |
| `ux-command-center/components/ai-advisor/MemoManager.test.tsx` | Update `:265` tooltip assertion (`"No content stored. Use 'Import from files' to restore."` → `"No content stored. Click Edit to add content."`) for `P8(6)`. |

### G3. New Frontend Tests (Vitest)
- `ux-command-center/tests/strategy-import-desk.test.tsx`: Upload/paste Markdown (disabled when keyless), Paste JSON & MCP queue (works when keyless!), entity-grouped diff rendering, before→after field diff, inline quick-edit updating sibling conflicts via refreshed `batch`, single-item remove (`DELETE`) clearing a duplicate conflict, stale-diff refresh banner on `409 ERR_APPLY_STALE_DIFF`, apply confirmation & `onApplied` refresh, undo + `409` concurrent-edit & `referenced_by_live_rule` conflict banner + Force Undo, discard, EN & zh-CN copy.
- `ux-command-center/tests/run-record-and-health.test.tsx`: `RunRecordStrip` rendering (normal model, fallback badge when triggered, context chips, duration formatting, graceful legacy-row null handling) on Brief & Review; `ChainHealthCheckCard` on `/ai-models` (static auto-load, 1-click live probe, recent 5 non-probe runs); verifies zero unhandled promise rejections or `act(...)` warnings on existing `WatchDeskTab`, `MemoManager`, and `Settings` tests.

### G4. Validation Checklist (Pre-Commit Gates)
- [x] Independent Gemini Neon Pre-Review (v2.0) and Independent Claude Opus Spec Review + Re-Check (v2.1 → Approved v2.2) all resolved and approved.
- [ ] `bash scripts/verify.sh` → exit `0` (`[a]` DB safety, `[c]` currency, `[d]` UI button handlers, `[e]` ≤400-line files incl. `llm_client.py`, `src/mcp/proposals.py`, & `settings.ts`, `[f]` zero `litellm` outside `llm_client.py` & `settings.py:995–996` untouched, `[g]` ruff + `FA102`, `[k]` `mark_dirty`, `[n]` i18n parity & ratchet).
- [ ] Backend `pytest tests/ -q` → 100% pass (including `test_v236_strategy_proposals.py`, `test_v237_ai_run_metadata.py`, `test_ai_advisor_prompt_parity.py`, `test_written_currency.py`, `test_context_cny_golden.py`, `test_ai_advisor_routes.py`, `test_llm_cost_unknown.py`, `test_money_registry_complete.py`, `test_field_renames_clean.py`, `test_cloud_run_api_prefix.py`).
- [ ] `python main.py --check-integrity --json` → `24/24` pass.
- [ ] Frontend `npm test` (Vitest) + `npm run build` (Vite) → 100% pass.
- [ ] `python tools/release/leak_gate.py --strict --paths <all_new_and_changed_files>` → `0` hits.
- [ ] `./dev.sh smoke` (EN + zh-CN) + real-browser verification on `/advisor/strategy?tab=watch-desk`, `/advisor/strategy?tab=memos`, `/advisor/brief`, `/advisor/reviews`, and `/ai-models`.
- [ ] Evidence captured: sample `/memo-import/parse` + `/apply` + `/undo` + `/settings/llm/health-check` JSON payloads and EN/zh-CN UI screenshots.
- [ ] Close `P17`, `P4`, and `P8(6)` in `BACKLOG.md`; update `docs/i18n-glossary.md`; add handover note for the owner on checking any local `settings.yaml` `prompts.brief_instructions` override.
