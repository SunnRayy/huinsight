# API & Architecture Spec: Open Standard MCP Server & Scenario Context Export 2.0 (Phase 3A · `P16`)

> Feature: Expose Huinsight's authoritative Phase 1–2 portfolio analytics through a pure-Python
> standard **Model Context Protocol (MCP `2025-03-26`)** server over dual transports (local `stdio`
> + remote `Streamable HTTP`) with **draft-only** strategy proposal staging (`V236`), AND upgrade
> AI Context Export into **Scenario Context Export 2.0** (4 decision-oriented bilingual/dual-currency
> packs + backwards-compatible `full` export) with an in-app export modal.
> Status: **v2.0 — Revised after Independent Gemini Neon Pre-Review (awaiting Claude Opus Final Review)** (roadmap 3A, BACKLOG `P16`).
> Last Updated: 2026-12-24
>
> *Scope boundary*: Phase 3A ships the MCP server, V236 draft proposal tables & validation/diff
> service, Scenario Context Export 2.0, the export modal UI, and `docs/mcp-setup.md`. Phase 3B
> (Markdown Memo rule parser + Confirmation Desk UI to apply/undo V236 batches into live strategy
> tables) reuses the exact V236 tables and `src/mcp/proposals.py` service specified here.

**Zero recalculation (Single Source of Truth).** Every MCP read tool, MCP resource, and Scenario
Pack wraps existing Phase 1–2 domain services directly. Zero financial math is re-implemented in
`src/mcp/` or `src/services/scenario_packs/`.

**Draft-only write safety.** Neither local `stdio` nor remote `Streamable HTTP` MCP may write to
any live business table (`holdings`, `transactions`, `portfolio_denominator_settings`,
`ratio_groups`, `valuation_anchors`, `obligations`, `cash_earmarks`, `asset_theses`,
`deviation_exemptions`, `valuation_reviews`, `trade_logs`, `strategy_memos`, etc.). The sole
permitted write is staging validated drafts in V236 `strategy_proposal_batches` +
`strategy_proposal_items` (`status = 'pending_review'`), and remote HTTP disables even draft
staging by default (`UIS_MCP_ALLOW_PROPOSALS=false`).

**Privacy & hygiene.** All examples, fixtures, and documentation snippets use round synthetic
figures (`¥100,000`, `¥1,000,000`, `7.00%`, `50.00%`) and synthetic identifiers (`DEMO_EQ_A`,
`DEMO_CASH_A`, `ACME`, `Metal Basket`). Zero `*_cny` output field names or string literals anywhere
in `src/mcp/`, `src/services/scenario_packs/`, or `src/api/routes/` (`test_field_renames_clean.py`).
Zero vendor lock-in in `docs/mcp-setup.md`.

---

## Architecture Decisions

| # | Decision | Ruling |
|---|---|---|
| R1 | Pure-Python MCP `2025-03-26` (zero extra deps) | Official PyPI `mcp` SDK requires Python `>=3.10` and breaks the local `.venv` (Python `3.9.6`). Implement a lightweight, spec-compliant JSON-RPC 2.0 + MCP `2025-03-26` server under `src/mcp/` using Python stdlib + existing domain services only. Zero FastAPI imports inside `src/mcp/`. Every module `≤ 400` lines with `from __future__ import annotations` (passes `ruff FA102` and `verify.sh [e]`). Resolve `config/settings.yaml` and `VERSION` via `project_root()` (`src/database/connector.py`) so `stdio` works regardless of process `cwd`. |
| R2 | Dual transport + DuckDB lock & batch coexistence | **Local `stdio`** (`python -m src.mcp [--db PATH] [--read-only]`): opens `connect_readonly_with_retry(db_path)` per read call and closes immediately so it coexists cleanly with a running `:8008` API server; for `propose_strategy_changes` (unless `--read-only`), opens `connect_writable_with_retry(db_path)` inside `BEGIN/COMMIT` strictly on V236 draft tables and closes immediately; refuses to auto-create a non-existent DB file (Rule 6). **Remote `Streamable HTTP`** (`POST /mcp` / `POST /api/mcp`): injects only `db_path` (`Depends(get_db_path)`), so no connection is open while the request body arrives; each read opens its own short-lived `connect_readonly_with_retry(db_path)` in a worker thread, at most 2 at a time; enabled draft proposals go through `write_path_in_thread(db_path, ..., refused=(...))` (`src/services/db_write.py`, which acquires `_WRITING`, writes in a worker thread, and calls `mark_dirty()`). |
| R3 | Fail-closed token-scoped remote HTTP auth + default read-only | Dedicated `UIS_MCP_TOKEN` (`>= 32` chars, `hmac.compare_digest` on `Authorization: Bearer <token>`) scoped **strictly** to exact paths `MCP_PATHS = frozenset({"/mcp", "/api/mcp"})` (no trailing-slash or subpath variants). `mcp_token_check(headers)` returns a 4-state verdict `Literal["unset", "misconfigured", "unauthorized", "ok"]` so a short/misconfigured token (`0 < len < 32`) ALWAYS fails closed (never falls into local dev pass-through!). With authentication on, the owner password and session tokens are never accepted, and a missing or misconfigured token answers `503 MCP_TOKEN_NOT_CONFIGURED` (A6). `OPTIONS` passes first for CORS preflight. Remote HTTP defaults to read-only (`UIS_MCP_ALLOW_PROPOSALS=false`): `tools/list` omits `propose_strategy_changes` and `tools/call` refuses it with JSON-RPC `-32003` (`proposals_disabled_in_readonly_mode`). |
| R4 | V236 shared proposal contract (3A + 3B) | Migration `V236` (`src/database/migrations/236_strategy_proposals.sql`) creates `strategy_proposal_batches` + `strategy_proposal_items` with `source_type IN ('mcp_agent', 'memo_markdown', 'json_import')`, live-DB diff classification (`create` / `update` / `duplicate_skip` / `conflict`), `existing_snapshot_json`, `validation_errors_json`, `selected`, and `applied_entity_ref_json`. No DuckDB `FOREIGN KEY` constraints on child tables (matching V235's DuckDB parent-UPDATE safety pattern); `UNIQUE (batch_id, item_index)` backs item lookup without a redundant secondary index. Bounded per Rule 25: max 50 items/batch, max 256 KiB payload, max 50 `pending_review` batches, automatic retention pruning keeping the newest 200 discarded/undone batches (applied batches are never pruned). |
| R5 | Native-first dual currency & bilingual Scenario Packs 2.0 | `GET /export/ai-context?pack=full\|monthly_check\|quarterly_north_star\|single_asset_decision\|risk_verification&asset_id=...&language=en\|zh-CN&currency=CNY\|USD` short-circuits `pack == "full"` BEFORE calling `resolve_language_code`, keeping `MarkdownContextGenerator` + existing test mocks + CNY/USD goldens 100% untouched. All 4 new packs use `ReportingContext`, `Money(ctx, lang).amounts_line(db)` within `lines[:6]`, `ctx.headers()`, `resolve_language_code(db, language)`, ASCII-safe `Content-Disposition` filenames, date-only `as_of` headers (`YYYY-MM-DD`, no wall-clock `HH:MM:SS`), and honest `unknown (<reason>)` / `未知（<reason>）` (never `0`). All 4 packs join `TEXT_OUTPUTS` in `tests/api/money_endpoints.py` (`2 → 6`, query params in tuple slot 3); `MONEY_ENDPOINTS` stays `53`. |
| R6 | Rule 25 UI surface discipline | Zero new top-level navigation items or standalone pages. Upgrade the existing "Export AI Context" triggers on `Dashboard`, `WealthOS`, `RiskMatrix`, and `Performance` — and add one compact export trigger in `MonthlyCheckCockpit` — to open `ScenarioPackExportModal.tsx` (strictly lazy: `ExportAPI` is accessed ONLY when `open === true`) with page-aware default pack selection, Copy Markdown + Download `.md`, and full backwards compatibility on zero-arg `ExportAPI.downloadAiContext()`. |

---

## Section A: MCP Server Contract (`src/mcp/` & `src/api/routes/mcp.py`)

### A1. Package & File Layout (All Files ≤ 400 Lines)

| File | Responsibility | FastAPI / DB Mode |
|---|---|---|
| `src/mcp/__init__.py` | Exports `PROTOCOL_VERSION = "2025-03-26"`, `SUPPORTED_PROTOCOL_VERSIONS`, `SERVER_NAME = "huinsight-mcp"`, `server_version()` (reads `project_root() / "VERSION"`, fallback `"dev"`), `load_mcp_config()` (`load_config(str(project_root() / "config" / "settings.yaml"))`). | None |
| `src/mcp/protocol.py` | Pure JSON-RPC 2.0 + MCP `2025-03-26` request/notification/batch router (`dispatch_jsonrpc`, `handle_message`). Negotiates protocol version, formats `CallToolResult` / `ReadResourceResult` / JSON-RPC errors. Never prints to stdout. | None (delegates via callable hooks) |
| `src/mcp/tools.py` | Tool definitions (JSON Schema `inputSchema` + MCP `ToolAnnotations`), argument validation, read-tool adapters wrapping Phase 1–2 services, and safe JSON serializer (`dataclasses.is_dataclass` via `.to_dict()` / `dataclasses.asdict`, `Decimal` → `float`, `date`/`datetime` → ISO, non-finite `NaN`/`Inf` → `None`). | Borrows read-only `db` (proposals routed separately) |
| `src/mcp/resources.py` | 6 read-only `huinsight://` resource descriptors and reader delegating to `src/mcp/tools.py`. | Borrows read-only `db` |
| `src/mcp/proposals.py` | V236 draft proposal domain service (`validate_and_diff_items`, `create_proposal_batch`, `list_proposal_batches`, `get_proposal_batch`). Validates all 7 entity types against live Phase 1A/1B/2A validators, computes live diffs + intra-batch duplicate/conflict detection, enforces Rule 25 caps and retention. | Read for diff/list; writable `BEGIN/COMMIT` strictly on V236 tables |
| `src/mcp/stdio.py` | Line-delimited JSON-RPC 2.0 transport over `sys.stdin` / `sys.stdout` (flush per line), logging strictly to `sys.stderr`, per-call short-lived DB open/close, 256 KiB line cap. Loads `settings = load_mcp_config()` via `project_root()` and passes `settings=settings` to every tool/resource that needs config. | `connect_readonly_with_retry` / `connect_writable_with_retry` |
| `src/mcp/__main__.py` | CLI entry point: `python -m src.mcp [--db PATH] [--read-only]`. Verifies DB file exists before serving (never auto-creates an empty DB). | Invokes `stdio.run_stdio_server` |
| `src/api/routes/mcp.py` | Thin FastAPI router `APIRouter(prefix="/mcp", tags=["MCP"])` registered in `ALL_ROUTERS` (`src/api/main.py`): stateless Streamable HTTP with exact routes `@router.post("")`, `@router.get("")`, `@router.delete("")` (`POST` 200/202/400/413/415; `GET`/`DELETE` 405). | `Depends(get_db_path)`; one short-lived `connect_readonly_with_retry(db_path)` per read, in a worker thread (max 2 at once); `write_path_in_thread` for enabled proposals |

### A2. JSON-RPC 2.0 & MCP `2025-03-26` Protocol Contract

#### Supported Methods

| Method | Kind | Params | Result |
|---|---|---|---|
| `initialize` | Request | `{protocolVersion?: string, capabilities?: object, clientInfo?: {name, version}}` | `{protocolVersion, capabilities: {tools: {listChanged: false}, resources: {subscribe: false, listChanged: false}}, serverInfo: {name: "huinsight-mcp", version}, instructions}` |
| `notifications/initialized` | Notification | `{}` (optional) | No response on `stdio`; HTTP `202 Accepted` (empty body) on Streamable HTTP |
| `notifications/cancelled` | Notification | `{requestId, reason?}` | No-op acknowledgement (`None` / HTTP `202 Accepted`) |
| `ping` | Request | `{}` (optional) | `{}` |
| `tools/list` | Request | `{cursor?: string}` (ignored; all tools fit on one page) | `{tools: ToolDefinition[]}` (omits `propose_strategy_changes` when `allow_proposals=False`) |
| `tools/call` | Request | `{name: string, arguments?: object}` | `{content: [{type: "text", text: string}], isError: boolean}` |
| `resources/list` | Request | `{cursor?: string}` | `{resources: ResourceDefinition[]}` |
| `resources/read` | Request | `{uri: string}` | `{contents: [{uri: string, mimeType: "application/json", text: string}]}` |

#### Protocol Negotiation & Batch Rules
- `SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")`. If `params.protocolVersion` is in `SUPPORTED_PROTOCOL_VERSIONS`, echo it; otherwise return `"2025-03-26"`.
- **Stateless operation**: `tools/*`, `resources/*`, and `ping` MUST succeed without requiring a prior `initialize` call in the same HTTP process (required for stateless Cloud Run Streamable HTTP).
- **JSON-RPC request IDs**: `id` MUST be `str` or `int` (reject `bool`; if key `"id"` is absent, treat as Notification and emit no response object).
- **Batch arrays** (`isinstance(payload, list)`): empty array `[]` → JSON-RPC `-32600` (`Invalid Request`); `len > 20` → `-32600` (`Batch size exceeds limit of 20`); otherwise process sequentially and return the array of non-`None` responses (if all items are notifications, return `None` → HTTP `202 Accepted` / nothing written on stdio).

#### JSON-RPC & Tool Error Contract (Rule 12 Safe Errors — Never Leak `str(exc)`)

| Condition | Wire Level | Code | Message / Shape |
|---|---|---|---|
| Malformed JSON | JSON-RPC Error | `-32700` | `"Parse error"` (HTTP `400` on Streamable HTTP) |
| Invalid JSON-RPC envelope / missing `method` / bad batch | JSON-RPC Error | `-32600` | `"Invalid Request"` |
| Unknown method (with `id`) | JSON-RPC Error | `-32601` | `"Method not found"` |
| Unknown tool name, missing `params.name`/`params.uri`, or non-object `arguments` | JSON-RPC Error | `-32602` | `"Invalid params: <curated_code>"` |
| Unknown resource URI | JSON-RPC Error | `-32002` | `"Resource not found"` (`data: {"uri": "<uri>"}`) |
| `propose_strategy_changes` called when read-only (`--read-only` or `UIS_MCP_ALLOW_PROPOSALS=false`) | JSON-RPC Error | `-32003` | `"proposals_disabled_in_readonly_mode"` |
| Transient DuckDB lock conflict (`is_transient_conflict(exc)`) | JSON-RPC Error | `-32001` | `"database_temporarily_busy"` |
| Domain / caller input validation error inside `tools/call`: `ReportingCurrencyError`, `D1ValidationError`, `ValueError` (invalid `period`, `surface`, `as_of`, `end_date`, `holdings_limit`, `limit`, `status`), `ScenarioPackError`, `ScenarioPackNotFoundError`, `ProposalValidationError`, `ProposalLimitError`, `WatcherValidationError`, `RatioValidationError` | `CallToolResult` (`isError: true`) | — | `content[0].text` = JSON `{"error": {"code": "<CURATED_CODE>", "message": "<curated>", "details": [...]}}` (never `-32603`!) |
| Unexpected internal exception inside tool/resource | JSON-RPC Error | `-32603` | `"Internal error (<ExceptionTypeName>)"` (logged with `logger.exception` to stderr; never leaks filesystem paths or SQL) |

#### Safe JSON Serialization (`src/mcp/tools.py`)
All JSON tool and resource payloads pass through a dedicated serializer `_json_default(obj)` + recursive finite-float scrubber:
- `dataclasses.is_dataclass(obj) and not isinstance(obj, type)` → `obj.to_dict()` if callable, else `dataclasses.asdict(obj)` (required for `SourceFreshness` from `get_sources_freshness`!).
- `Decimal` → `float(obj)` if finite, else `None`.
- `datetime` / `date` → `.isoformat()`.
- `float` where `not math.isfinite(x)` (`NaN`, `±Inf`) → `None` (serialized with `allow_nan=False`).

### A3. Read-Only MCP Tools (8 Tools — 100% Verified Domain Service Wrappers)

All 8 read tools advertise `annotations: {"readOnlyHint": true, "destructiveHint": false, "idempotentHint": true, "openWorldHint": false}` and return `content: [{"type": "text", "text": <payload>}]`. Tools 1–7 serialize JSON; Tool 8 (`get_scenario_pack`) returns the rendered Markdown text directly.

Every currency-accepting tool resolves `currency` via `resolve_choice(db, arguments.get("currency"))` → `build_context(db, choice, usd_ready=True, today=on)` → `ctx.today_rate(ENVELOPE_PAIR)` (returning `CallToolResult(isError=True)` with `ERR_REPORTING_CURRENCY` on any currency outside `CNY | USD`).

*`as_of` on current-holdings tools*: On `get_monthly_check_snapshot`, `get_watch_desk`, `get_data_freshness`, and `get_scenario_pack`, `as_of` defaults to `app_today()`; any non-today date is rejected with `CallToolResult(isError=True)` (`code="as_of_historical_not_supported"`) because holdings, ratios, freshness, and earmark reconciliation are current-state.

| # | Tool Name | Input Schema (`properties`) | Exact Wrapped Domain Services (Zero Recalculation) | Currency & Output Shape |
|---|---|---|---|---|
| 1 | `get_portfolio_overview` | `currency?: "CNY"\|"USD"`, `include_non_rebalanceable?: boolean` (default `false`), `include_pending?: boolean` (default `false`), `holdings_limit?: integer` (`1..500`, default `50`) | `src.services.portfolio_semantics.build_portfolio_summary_semantics` (CNY) / `src.services.portfolio_semantics_in_r.summary_semantics_in_r` (USD); `src.services.compass_allocation.build_compass_allocation`; `src.services.portfolio_semantics.fetch_wealthos_active_holdings` (+ `src.services.portfolio_semantics_in_r.active_holdings_in_r` in USD) | `with_envelope({as_of, summary, allocation, pending_meta, holdings_total_count, holdings_truncated, holdings}, ctx)`. **Shape invariants**: `as_of = app_today().isoformat()` while `summary.snapshot_date` carries the holdings snapshot date; when `include_pending=True`, unpack `build_compass_allocation`'s dict so `allocation` is ALWAYS a `list` and `pending_meta` holds `{pending_count, ...}` (`None` when `include_pending=False`); preserve `fetch_wealthos_active_holdings`'s descending CNY `market_value` order after `active_holdings_in_r` (never re-sort on nullable USD `market_value`!). |
| 2 | `get_monthly_check_snapshot` | `currency?: "CNY"\|"USD"`, `as_of?: "YYYY-MM-DD"` | `src.services.monthly_check.get_monthly_check_snapshot(db, ctx=ctx, today=on, settings=cfg)` | Exact `MonthlyCheckResponse` (`with_envelope` already applied) |
| 3 | `get_valuation_panel` | `end_date?: "YYYY-MM-DD"`, `include_snapshots?: boolean` (default `false`), `as_of?: "YYYY-MM-DD"` | `src.services.valuation.d1_service.get_d1_panel(db, end_date=end_date, today=on)`; `src.services.valuation.anchors.get_anchors(db, today=on)["anchors"]` (unpacked list!); optional `src.services.valuation.latest_snapshots.get_latest_valuation_snapshots(db, today=on)` | `{as_of, d1, anchors: ValuationAnchor[], snapshots?}` (native listing currency on anchor prices; dimensionless multiples/percentiles). `D1ValidationError` maps to `CallToolResult(isError=True)`. |
| 4 | `get_ratio_management_status` | `currency?: "CNY"\|"USD"` | `src.services.ratio_management.get_ratio_management_status(db, ctx=ctx)` | Exact `RatioManagementStatusResponse` (`with_envelope` already applied) |
| 5 | `get_watch_desk` | `currency?: "CNY"\|"USD"`, `status?: "active"\|"all"` (default `"active"`), `as_of?: "YYYY-MM-DD"` | `src.services.watchers.obligations.list_obligations(db, status=status, today=on)`; `src.services.watchers.earmarks.list_cash_earmarks(db, status=status, ctx=ctx, today=on)` (inner 4 envelope keys stripped); `src.services.watchers.theses.list_asset_theses(db, status=status, today=on)`; `src.services.watchers.exemptions.list_deviation_exemptions(db, active_only=(status == "active"), today=on)`; `src.services.watchers.valuation_reviews.list_valuation_reviews(db, today=on)` (when `status == "active"`, filter `reviews` to `r["needs_decision"] or r["status"] in ("open", "pending_scan", "ruled")` while keeping full `counts`); `src.services.loss_review_loop.list_review_rows(db, status="all", now=now)` (filtered to `r["status"] == "open" or r["recheck_due"]` when `status == "active"`) + `src.services.loss_review_rules.loss_review_counts(db, today=on, now=now)` | `with_envelope({as_of, obligations, earmarks, theses, exemptions, valuation_reviews, loss_reviews}, ctx)` |
| 6 | `get_headline_drilldown` | `metric: "lifetime_gain"\|"unrealized_pnl"\|"xirr"` (**required**), `period?: "all_time"\|"last_36m"\|"last_12m"` (default `"all_time"`), `include_non_rebalanceable?: boolean` (default `false`), `surface?: "returns"\|"dashboard"\|"wealthos"` (default `"returns"`), `currency?: "CNY"\|"USD"` | `src.services.drilldown.build_lifetime_gain_drilldown`; `src.services.drilldown.build_unrealized_pnl_drilldown`; `src.services.drilldown.build_xirr_drilldown` | Exact drilldown payload wrapped with `with_envelope(payload, ctx)` (matching `src/api/routes/headline_drilldown.py`). Invalid `metric`/`period`/`surface` (`ValueError`) maps to `CallToolResult(isError=True)`. |
| 7 | `get_data_freshness` | `as_of?: "YYYY-MM-DD"` | `src.services.source_freshness.get_sources_freshness(db, cfg, today=on)` (serialized via dataclass serializer); `src.financial_analysis.flow_coverage.coverage_status(db, today=on)`; `src.services.price_freshness.compute_price_freshness(db, now=datetime.combine(on, time(12, 0)))` | `{as_of, sources, coverage, price_freshness}` (non-money) |
| 8 | `get_scenario_pack` | `pack: "monthly_check"\|"quarterly_north_star"\|"single_asset_decision"\|"risk_verification"` (**required**), `asset_id?: string` (required iff `single_asset_decision`), `language?: "en"\|"zh-CN"`, `currency?: "CNY"\|"USD"`, `as_of?: "YYYY-MM-DD"` | `src.services.scenario_packs.generate_scenario_pack(db, pack=..., asset_id=..., language=..., ctx=ctx, today=on, settings=cfg)` | Markdown string directly in `content[0].text` (starts with date-only `as_of` metadata + T10.2 `amounts_line`). `ScenarioPackError` / `ScenarioPackNotFoundError` map to `CallToolResult(isError=True)`. |

*Settings resolution across both transports*: `src/mcp/` always loads settings via `load_mcp_config()` (`load_config(str(project_root() / "config" / "settings.yaml"))`, zero FastAPI imports — never imports `src/services/settings_manager.py`). On `POST /mcp`, the FastAPI route passes `settings=settings_manager.load_settings()`, which reads the exact same `config/settings.yaml`.

### A4. Read-Only MCP Resources (6 Resources)

| URI | Name | MIME Type | Delegates To |
|---|---|---|---|
| `huinsight://portfolio/overview` | Portfolio Overview | `application/json` | `get_portfolio_overview` (default params: profile currency or CNY, rebalanceable scope) |
| `huinsight://monthly-check/latest` | Latest Monthly Check Snapshot | `application/json` | `get_monthly_check_snapshot` (default params) |
| `huinsight://valuation/panel` | Authoritative Valuation Panel (D1 & Anchors) | `application/json` | `get_valuation_panel(include_snapshots=False)` |
| `huinsight://ratio/status` | Ratio Management & Denominator Status | `application/json` | `get_ratio_management_status` (default params) |
| `huinsight://watchers/summary` | Active Watch Desk Summary | `application/json` | `get_watch_desk(status="active")` |
| `huinsight://freshness/status` | Data Freshness & Month-End Coverage | `application/json` | `get_data_freshness` (default params) |

### A5. Draft-Only Strategy Proposal Tools (2 Tools — Zero Live Table Writes)

#### Tool 9: `propose_strategy_changes`
- **Annotations**: `{"readOnlyHint": false, "destructiveHint": false, "idempotentHint": false, "openWorldHint": false}`.
- **Availability**:
  - Local `stdio`: enabled unless `--read-only` CLI flag (or `UIS_MCP_READ_ONLY=1`) is set.
  - Remote `Streamable HTTP`: **disabled by default** (`UIS_MCP_ALLOW_PROPOSALS` defaults to `false`). When disabled, omitted from `tools/list` and calling it directly returns JSON-RPC error `-32003` (`proposals_disabled_in_readonly_mode`).
- **Input Schema** (explicitly documents required natural keys inside `payload` per `entity_type` in the tool's JSON Schema description and `items.properties.payload`):

```typescript
interface ProposeStrategyChangesArgs {
  source_label: string;                       // 1..120 chars, e.g. "External AI Advisor Session"
  summary?: string;                           // optional <= 500 chars summary of proposed batch
  source_memo_id?: number;                    // optional positive integer referencing strategy_memos.id
  items: {
    entity_type:
      | "emergency_fund"
      | "ratio_group"
      | "valuation_anchor"
      | "obligation"
      | "cash_earmark"
      | "asset_thesis"
      | "deviation_exemption";
    // Required natural keys inside `payload`:
    // - emergency_fund:      `mode` (+ mode-specific fields)
    // - ratio_group:         `group_key`, `name`, `target_pct`, `buy_below_pct`, `sell_above_pct`, and non-empty `match_asset_ids` or `match_classes`
    // - valuation_anchor:    `ticker`, `metric` ("pb_ratio"), plus at least one of `invalidation_threshold` / `recovery_threshold`
    // - obligation:          `title`, `category`, `due_date`
    // - cash_earmark:        `name`, `purpose`, `category`, `allocation_mode` (+ mode-specific amount/currency/asset_id/shares)
    // - asset_thesis:        `asset_id`, `thesis_summary`, `invalidation_criteria`
    // - deviation_exemption: `asset_class`, `direction`, `reason_code`, `reason_note`, plus at least one of `max_exempt_drift_pp` / `expires_on`
    payload: Record<string, unknown>;
    target_id?: number;                       // optional existing row id for surrogate-key entities (obligation, cash_earmark, deviation_exemption)
    source_excerpt?: string;                  // optional <= 500 chars rationale or source quote
  }[];                                        // 1..50 items
}
```

- **Strict Entity Validation, Create vs Update Defaults & Live-DB Diff Matrix (All 7 Entity Types)**:

| `entity_type` | Live Target Table (Read-Only Diff Only!) | Reused Canonical Validator | Natural / Match Key | Create vs Update Defaults & Diff Rules |
|---|---|---|---|---|
| `emergency_fund` | `portfolio_denominator_settings` | `ratio_engine.validate_denominator(payload)` | Singleton (`id = 1`) | Unsaved row → `create` (or `duplicate_skip` if `mode="unset"` & `notes=None`); saved & equal → `duplicate_skip`; saved & differs → `update`. |
| `ratio_group` | `ratio_groups` | `ratio_engine.validate_group(payload.get("group_key"), payload)` + `MAX_GROUPS = 20` capacity check | `payload["group_key"]` | Missing & within 20-group cap → `create`; missing & batch would exceed `MAX_GROUPS` → `conflict` (`ratio_group_limit_reached`); exists & equal → `duplicate_skip`; exists & differs → `update`. |
| `valuation_anchor` | `valuation_anchors` | `anchors.validate_anchor_payload(payload.get("ticker"), payload.get("metric"), payload, today=on)` (extracted from `check_key` + `_check_settings` in `src/services/valuation/anchors.py`) | `(normalize_ticker(payload["ticker"]), payload["metric"])` | Missing → `create`; exists & all 6 setting columns equal → `duplicate_skip`; exists & differs → `update`. |
| `obligation` | `obligations` | `obligations.validate_obligation_payload(payload, default_remind=...)` (promoted from `_validate_write` in `src/services/watchers/obligations.py`) | `target_id` if provided; else active/snoozed row by `(lower(trim(title)), category, due_date)` then `(lower(trim(title)), category)` | **Defaults**: `default_remind = existing.remind_days_before` on matched update else `14`. **Snooze guard**: if matched row has `status == "snoozed"` and `category in HARD_CATEGORIES` and `due_date >= today` and `snoozed_until > due_date`, raise validation error `obligation_snooze_past_deadline`! **Diff**: `target_id` missing → `conflict` (`target_not_found`); >1 active match → `conflict` (`ambiguous_match`); 1 match identical → `duplicate_skip`; 1 match differs → `update`; 0 matches → `create`. |
| `cash_earmark` | `cash_earmarks` | `earmarks.validate_earmark_payload(payload, default_status=...)` (promoted from `_validate_write` in `src/services/watchers/earmarks.py`) | `target_id` if provided; else active row by `lower(trim(name))` | **Defaults**: `default_status = existing.status` on matched update else `"active"`. **Diff**: `target_id` missing → `conflict` (`target_not_found`); >1 active match → `conflict` (`ambiguous_match`); 1 match identical → `duplicate_skip`; 1 match differs → `update`; 0 matches → `create`. |
| `asset_thesis` | `asset_theses` | `theses.validate_thesis_payload(payload.get("asset_id"), payload, default_status=..., today=on)` (extracted from `upsert_asset_thesis` in `src/services/watchers/theses.py`) | `payload["asset_id"]` | **Defaults**: `default_status = existing.status` on matched update else `"active"`. **Duplicate diff rule**: if `payload` omitted `next_review_date` (so it was only auto-derived as `today + review_cadence_days`), compare without `next_review_date` when checking `duplicate_skip` so re-proposing an unchanged thesis on a later day classifies as `duplicate_skip`, not spurious `update`. Missing → `create`; exists & equal → `duplicate_skip`; exists & differs → `update`. |
| `deviation_exemption` | `deviation_exemptions` | `exemptions.validate_exemption_payload(db, payload, default_active=...)` (promoted from `_validate_write` in `src/services/watchers/exemptions.py`) | `target_id` if provided; else rows with **`is_active = TRUE`** (including expired active rows!) matching `(lower(asset_class), direction, reason_code)` | **Defaults**: `default_active = existing.is_active` on matched update else `True`. Matching over `is_active = TRUE` ensures renewing an expired active exemption classifies as `update` rather than silently duplicating it. **Diff**: `target_id` missing → `conflict` (`target_not_found`); >1 match → `conflict` (`ambiguous_match`); 1 match identical → `duplicate_skip`; 1 match differs → `update`; 0 matches → `create`. |

- **Uniform Intra-Batch Duplicate & Conflict Rule (All 7 Entity Types)**:
  - Compute each item's canonical target key (`singleton`, `group_key`, `(ticker, metric)`, `asset_id`, `id:<target_id>`, or normalized natural match key).
  - If two or more items in the same batch resolve to the same `(entity_type, target_key)`:
    - If their normalized payloads are **identical**: keep the first item's live diff classification and mark subsequent identical copies `diff_action = "duplicate_skip"`, `selected = FALSE`.
    - If their normalized payloads **differ**: mark **all** colliding items for that `(entity_type, target_key)` as `diff_action = "conflict"`, `selected = FALSE`, and append `"duplicate_in_batch"` to `validation_errors` so neither conflicting mutation can be applied silently!
- **Validation & Staging Behavior**:
  1. Envelope checks (before any DB write): `1 <= len(items) <= 50`, serialized batch payload `<= 256 KiB`, valid `source_label` (`1..120` chars), all `entity_type` in the 7 allowed types, and current `pending_review` batch count `< 50` (`proposal_pending_queue_full`).
  2. In `strict_validation=True` mode (always used by MCP `propose_strategy_changes`): every item is validated against its exact live domain validator BEFORE writing. If ANY item fails schema validation, NO rows are inserted (`mark_dirty()` is NOT called), and `tools/call` returns `CallToolResult(isError=True)` listing `{index, entity_type, error_codes}` so the agent can correct its payload.
  3. In `strict_validation=False` mode (used by Phase 3B Markdown Memo parser): items with validation errors are staged with `selected = FALSE` and `validation_errors_json = [...]` so the human can fix them in the Confirmation Desk.
  4. `selected` defaults to `TRUE` for clean `create`/`update` items, and `FALSE` for `duplicate_skip`, `conflict`, or schema-invalid items.
  5. Writes ONLY `strategy_proposal_batches` + `strategy_proposal_items` inside a single `BEGIN/COMMIT` transaction, followed by Rule 25 retention pruning of `discarded`/`undone` batches over 200. The fields each item submitted are recorded in `run_meta_json` (`docs/api-specs/memo-import-and-ai-runs.md` C2).
- **Output Shape**:

```typescript
interface ProposalItemRecord {
  id: number;
  item_index: number;
  entity_type: string;
  target_key: string | null;
  diff_action: "create" | "update" | "duplicate_skip" | "conflict";
  existing_snapshot: Record<string, unknown> | null;
  payload: Record<string, unknown>;
  validation_errors: string[];
  source_excerpt: string | null;
  selected: boolean;
  status: "pending_review" | "applied" | "skipped" | "discarded" | "failed" | "undone";
}

interface ProposalBatchResult {
  batch_id: number;
  batch_key: string;
  source_type: "mcp_agent" | "memo_markdown" | "json_import";
  source_label: string;
  source_memo_id: number | null;
  summary: string | null;
  status: "pending_review" | "partially_applied" | "applied" | "discarded" | "undone";
  counts: { total: number; create: number; update: number; duplicate_skip: number; conflict: number };
  requires_human_confirmation: true;
  created_at: string;                         // ISO-8601 UTC
  items: ProposalItemRecord[];
}
```

#### Tool 10: `list_strategy_proposals`
- **Annotations**: `{"readOnlyHint": true, "destructiveHint": false, "idempotentHint": true, "openWorldHint": false}`.
- **Input Schema**: `status?: "pending_review" | "partially_applied" | "applied" | "discarded" | "undone" | "all"` (default `"pending_review"`), `limit?: integer` (`1..100`, default `20`), `include_items?: boolean` (default `true`).
- **Behavior**: Read-only query over `strategy_proposal_batches` (and child `strategy_proposal_items` when `include_items=True`), ordered newest first (`created_at DESC, id DESC`). Always available, including in read-only mode.

### A6. Remote Streamable HTTP Transport (`src/api/routes/mcp.py`) & Auth (`src/api/middleware/auth.py`)

#### Route Registration & Exact Path Rules
- `src/api/routes/mcp.py`: `router = APIRouter(prefix="/mcp", tags=["MCP"])`, defining **exact empty-subpath handlers** `@router.post("")`, `@router.get("")`, and `@router.delete("")` (registered in `ALL_ROUTERS` in `src/api/main.py`):
  - Local dev (`UIS_GCS_BUCKET` and `UIS_AUTH_TOKEN` unset): mounted at exact `/mcp` AND `/api/mcp`.
  - Cloud Run / Auth-enabled mode: mounted at exact `/api/mcp` only (passes `test_cloud_run_api_prefix.py` with ZERO additions to `NON_API_ALLOWLIST`).
- **Trailing-slash behavior (`/mcp/`, `/api/mcp/`)**: `MCP_PATHS = frozenset({"/mcp", "/api/mcp"})` is exact-match only (matching `AGENT_SYNC_PATHS` in `docs/api-specs/agent-sync.md`). A trailing-slash request `/api/mcp/` is NOT in `MCP_PATHS`, so an MCP token is rejected with `401` on `/api/mcp/` (never silently accepted on path variants), and an unauthenticated/owner request receives FastAPI's normal redirect (`307`) or `404`/`401`. Clients MUST connect to exact `/mcp` or `/api/mcp` without a trailing slash (documented in `docs/mcp-setup.md`).
- Add `"MCP-Protocol-Version"`, `"X-Scenario-Pack"`, `"X-Content-Language"`, `"Content-Disposition"` to CORS `expose_headers` in `src/api/main.py`.

#### HTTP Method Contract (MCP `2025-03-26` Stateless Server)
- **`POST ""` (`/mcp` & `/api/mcp`)**:
  - Rejects non-`application/json` `Content-Type` with HTTP `415`.
  - Rejects body `> 262,144` bytes (256 KiB) with HTTP `413` (`PAYLOAD_TOO_LARGE`), counted while it streams in (`docs/api-specs/auth.md`, "Request guard").
  - Rejects a request whose `Origin` header is not on the allowlist with HTTP `403` (`ORIGIN_NOT_ALLOWED`), for every method. No `Origin` header = not a browser = allowed through to the token check.
  - A batch holds at most 20 messages, at most **5** of them `tools/call`. More → the whole batch is refused before any tool runs: JSON-RPC `-32600`, `data.code = "ERR_MCP_BATCH_TOOL_CALL_LIMIT"`.
  - Malformed JSON → HTTP `400` with JSON-RPC `-32700` Parse error.
  - Notification-only body (no `id`) → HTTP `202 Accepted` with empty body and header `MCP-Protocol-Version: 2025-03-26`.
  - Request (or batch containing ≥1 request) → HTTP `200 OK`, `Content-Type: application/json`, header `MCP-Protocol-Version: 2025-03-26`, JSON-RPC response body.
  - **DuckDB connection lifecycle across single requests & mixed JSON-RPC batches**:
    - The route injects `db_path` only. No connection is open until the whole body has arrived and parsed; a slow client would otherwise hold a read-only connection and block every write and the GCS flush.
    - Each item that needs the database (`resources/read`, read tools, `list_strategy_proposals`) opens its own short-lived `with connect_readonly_with_retry(db_path) as ro:` in a worker thread (`run_in_threadpool`) and closes it at once. `asyncio.Semaphore(2)` limits how many run at a time.
    - For `tools/call` targeting `propose_strategy_changes`:
      - If `UIS_MCP_ALLOW_PROPOSALS` is not `"1" | "true" | "yes"` (case-insensitive): return JSON-RPC error `-32003` (`proposals_disabled_in_readonly_mode`) without opening a writer.
      - If enabled: execute inside `await write_path_in_thread(db_path, ..., refused=(ProposalValidationError, ProposalLimitError))` (acquires `_WRITING`, opens `connect_writable_with_retry(db_path)`, calls `mark_dirty()` on write, skips `mark_dirty()` on pre-write refusal).
- **`GET ""` and `DELETE ""` (`/mcp` & `/api/mcp`)**:
  - Return HTTP `405 Method Not Allowed` with `Allow: POST` and Rule 12 error envelope `{"error": {"code": "ERR_MCP_METHOD_NOT_ALLOWED", "message": "Stateless MCP Streamable HTTP endpoint accepts POST only"}}`.

#### Fail-Closed Authentication Matrix (`src/api/middleware/auth.py`)
Define exact constants:
```python
MCP_PATHS = frozenset({"/mcp", "/api/mcp"})
MCP_TOKEN_MIN_LENGTH = 32
```
`mcp_token_check(headers) -> Literal["unset", "misconfigured", "unauthorized", "ok"]`:
- Reads `expected = (os.getenv("UIS_MCP_TOKEN") or "").strip()`.
- If `not expected`: returns `"unset"`.
- If `len(expected) < MCP_TOKEN_MIN_LENGTH`, or it equals `UIS_AUTH_TOKEN`: logs a one-time warning (without echoing the token) and returns `"misconfigured"`.
- Reads `Authorization` header; if it starts with `"Bearer "` and `hmac.compare_digest(auth[7:].encode("utf-8"), expected.encode("utf-8"))`, returns `"ok"`; else `"unauthorized"`.

Middleware dispatch order for `path in MCP_PATHS` (evaluated **before** the dev pass-through and **before** the non-`/api/` GET SPA-shell exemption):
1. If `request.method == "OPTIONS"` → pass immediately (CORS preflight).
2. Evaluate `verdict = mcp_token_check(request.headers)` and `auth_enabled()` (`UIS_AUTH_TOKEN` **or** `UIS_GCS_BUCKET` set):
   - `verdict == "ok"` → allow (`await call_next(request)`).
   - `verdict == "unset"` and auth off → local dev pass-through.
   - `verdict in ("unset", "misconfigured")` and auth on → `503` with `{"error": {"code": "MCP_TOKEN_NOT_CONFIGURED", "message": ...}}`, whatever token the caller sent.
   - everything else (`"unauthorized"`; `"misconfigured"` with auth off) → `401 Unauthorized` + `WWW-Authenticate: Bearer`. **Never dev pass-through, never the SPA GET exemption.**

**The owner password is never a way in (the owner's decision, 2026-12-25, 0.8.1).** Until 0.8.0 the middleware fell back to the owner bearer token on these paths. That made every MCP client configuration a copy of the login password, which opens the whole API including writes. There is no fallback any more, so a deployment without `UIS_MCP_TOKEN` has no MCP endpoint.

| Auth (`UIS_AUTH_TOKEN` or `UIS_GCS_BUCKET`) | `UIS_MCP_TOKEN` state | Valid `UIS_MCP_TOKEN` | Owner password or session token | Missing / Invalid Token |
|---|---|---|---|---|
| off | `"unset"` (empty) | Passes (local dev) | Passes (local dev) | Passes (local dev) |
| off | `"misconfigured"` (`0 < len < 32`) | **`401 Unauthorized`** (fail-closed!) | **`401 Unauthorized`** | **`401 Unauthorized`** |
| off | valid (`len >= 32`) | **200/202/405** | `401 Unauthorized` | `401 Unauthorized` |
| on | `"unset"` | n/a | **`503 MCP_TOKEN_NOT_CONFIGURED`** | **`503 MCP_TOKEN_NOT_CONFIGURED`** |
| on | `"misconfigured"` (`0 < len < 32`, or equal to `UIS_AUTH_TOKEN`) | **`503 MCP_TOKEN_NOT_CONFIGURED`** | **`503 MCP_TOKEN_NOT_CONFIGURED`** | **`503 MCP_TOKEN_NOT_CONFIGURED`** |
| on | valid (`len >= 32`) | **200/202/405** | **`401 Unauthorized`** | `401 Unauthorized` |

**Token Scoping Invariant**: `mcp_token_check()` is NEVER called on any path outside `MCP_PATHS`. Presenting `Authorization: Bearer <UIS_MCP_TOKEN>` to `/api/dashboard/kpi`, `/api/settings`, `/api/watchers/obligations`, `/api/export/ai-context`, `/api/agent/sync/start`, or `/api/mcp/` MUST return `401 Unauthorized` when `UIS_AUTH_TOKEN` is set.

---

## Section B: Database Migration `V236` (`src/database/migrations/236_strategy_proposals.sql`)

- Registered in `src/database/connector.py`: `self._apply_sql_file(236, "236_strategy_proposals.sql", "V236 strategy proposal draft tables")`.
- Mirrored verbatim in `src/database/schema.sql`.
- Added to `test_no_sync_or_reader_module_writes_an_owner_table` in `tests/database/test_v86_manual_asset_pnl_migration.py` (both tables).
- Zero seed rows; zero semicolons inside `--` comments.
- No redundant secondary index on `strategy_proposal_items(batch_id, item_index)` because `UNIQUE (batch_id, item_index)` already indexes `(batch_id, item_index)`.

```sql
-- V236: Draft-only strategy proposal batches and items (shared by Phase 3A MCP and Phase 3B Memo Import Confirmation Desk)
-- Retention (AGENTS.md Rule 25): max 50 items per batch, max 50 pending_review batches, newest 200 terminal batches retained on insert
-- Reversal: drop strategy_proposal_items, strategy_proposal_batches, 1 index, and 2 sequences, remove V236 from connector.py, schema.sql and schema_version 236

CREATE SEQUENCE IF NOT EXISTS seq_strategy_proposal_batches_id START 1;
CREATE SEQUENCE IF NOT EXISTS seq_strategy_proposal_items_id START 1;

CREATE TABLE IF NOT EXISTS strategy_proposal_batches (
    id             INTEGER PRIMARY KEY DEFAULT nextval('seq_strategy_proposal_batches_id'),
    batch_key      VARCHAR NOT NULL UNIQUE,
    source_type    VARCHAR NOT NULL CHECK (source_type IN ('mcp_agent', 'memo_markdown', 'json_import')),
    source_label   VARCHAR NOT NULL,
    source_memo_id INTEGER,
    summary        VARCHAR,
    status         VARCHAR NOT NULL DEFAULT 'pending_review' CHECK (status IN ('pending_review', 'partially_applied', 'applied', 'discarded', 'undone')),
    item_count     INTEGER NOT NULL DEFAULT 0 CHECK (item_count >= 0 AND item_count <= 50),
    created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    reviewed_at    TIMESTAMP,
    applied_at     TIMESTAMP,
    discard_reason VARCHAR
);

CREATE TABLE IF NOT EXISTS strategy_proposal_items (
    id                      INTEGER PRIMARY KEY DEFAULT nextval('seq_strategy_proposal_items_id'),
    batch_id                INTEGER NOT NULL,
    item_index              INTEGER NOT NULL CHECK (item_index >= 0),
    entity_type             VARCHAR NOT NULL CHECK (entity_type IN ('emergency_fund', 'ratio_group', 'valuation_anchor', 'obligation', 'cash_earmark', 'asset_thesis', 'deviation_exemption')),
    target_key              VARCHAR,
    diff_action             VARCHAR NOT NULL CHECK (diff_action IN ('create', 'update', 'duplicate_skip', 'conflict')),
    existing_snapshot_json  VARCHAR,
    payload_json            VARCHAR NOT NULL,
    validation_errors_json  VARCHAR,
    source_excerpt          VARCHAR,
    selected                BOOLEAN NOT NULL DEFAULT TRUE,
    status                  VARCHAR NOT NULL DEFAULT 'pending_review' CHECK (status IN ('pending_review', 'applied', 'skipped', 'discarded', 'failed', 'undone')),
    applied_entity_ref_json VARCHAR,
    error_code              VARCHAR,
    created_at              TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at              TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    applied_at              TIMESTAMP,
    UNIQUE (batch_id, item_index)
);

CREATE INDEX IF NOT EXISTS idx_strategy_proposal_batches_status
    ON strategy_proposal_batches (status, created_at);
```

### B1. Rule 25 Boundedness & Retention Constants (`src/mcp/proposals.py`)
- `MAX_PROPOSAL_ITEMS_PER_BATCH = 50`
- `MAX_PROPOSAL_PAYLOAD_BYTES = 262_144` (256 KiB)
- `MAX_PENDING_PROPOSAL_BATCHES = 50` (refuses new inserts with `proposal_pending_queue_full` until reviewed/discarded)
- `MAX_TERMINAL_PROPOSAL_BATCHES = 200` (inside every `create_proposal_batch` transaction, deletes batches with `status IN ('discarded', 'undone')` outside the newest 200 by `created_at DESC, id DESC`, deleting child `strategy_proposal_items` first). `applied` and `partially_applied` batches are never deleted: their snapshots are what Undo restores from.

---

## Section C: Scenario Context Export 2.0 (`src/services/scenario_packs/` & `src/api/routes/export.py`)

### C1. Endpoints

| Method | Path | Purpose | Writes | Currency Registry |
|---|---|---|---|---|
| GET | `/export/ai-context` | Download or fetch Markdown context (`?pack=full\|monthly_check\|quarterly_north_star\|single_asset_decision\|risk_verification&asset_id=...&language=en\|zh-CN&currency=CNY\|USD`) | no | **`TEXT_OUTPUTS`** (`tests/api/money_endpoints.py`, `2 → 6` rows, all `usd_ready=True`) |
| GET | `/export/scenario-packs` | List available scenario packs and candidate held/watched assets for `single_asset_decision` picker | no | **Non-money** (zero monetary amounts; does NOT join `MONEY_ENDPOINTS`) |

#### `GET /export/ai-context` Contract & Backwards-Compatibility Guarantees
- **Top-level module imports in `src/api/routes/export.py`**: keep module-level `build_context` and `MarkdownContextGenerator` imports (preserving `tests/api/test_export.py` mocks), AND import `src.services.scenario_packs` at top level so test `freeze_clock` fixtures freeze pack submodules before the first request.
- **`pack` parameter** (default `"full"`):
  - **`pack == "full"` short-circuit**: BEFORE calling `resolve_language_code`, run `MarkdownContextGenerator(db, ctx=ctx).generate()` unchanged, emit `X-Scenario-Pack: full` and `X-Content-Language: en` (matching English-only `MarkdownContextGenerator`), and return `Personal_Investment_Analysis_Context_YYYYMMDD.md`. Keeps `test_export.py`, `test_export_cny_golden.py`, and `test_context_export_in_r.py` 100% byte-identical!
  - `"monthly_check" | "quarterly_north_star" | "single_asset_decision" | "risk_verification"` → resolve language via `resolve_language_code(db, language)` (from `src/services/ai_advisor/language_resolver.py`), load settings, and run `src.services.scenario_packs.generate_scenario_pack(db, pack=pack, asset_id=asset_id, language=lang, ctx=ctx, settings=settings)`.
  - Invalid `pack` → HTTP `422` `{"error": {"code": "ERR_EXPORT_PACK_INVALID", "message": "Unsupported scenario pack"}}`.
- **`asset_id` parameter** (required iff `pack == "single_asset_decision"`):
  - Missing/blank for `single_asset_decision` → HTTP `422` `{"error": {"code": "ERR_EXPORT_ASSET_REQUIRED", "message": "asset_id is required for single_asset_decision pack"}}`.
  - Asset not found across active holdings, `asset_registry`, `asset_theses`, and `valuation_anchors` → HTTP `404` `{"error": {"code": "ERR_EXPORT_ASSET_NOT_FOUND", "message": "Asset not found"}}`.
- **`currency` parameter**: resolved via `resolve_choice(db, currency)` → `build_context(db, choice, usd_ready=True)` → `ctx.today_rate(ENVELOPE_PAIR)`. Unsupported currency raises `ReportingCurrencyError` → HTTP `422` (`ERR_REPORTING_CURRENCY`).
- **Response Headers & ASCII-Safe Filename**:
  - `Content-Type: text/markdown; charset=utf-8`
  - `<SAFE_ASSET_ID> = re.sub(r"[^A-Za-z0-9._-]+", "_", asset_id).strip("._-")[:64] or "asset"` — strictly ASCII so non-ASCII/Chinese `asset_id` NEVER raises `UnicodeEncodeError` in Starlette's `latin-1` header encoding!
  - `Content-Disposition: attachment; filename=<filename>`:
    - `full`: `Personal_Investment_Analysis_Context_YYYYMMDD.md`
    - `monthly_check`: `Huinsight_Monthly_Check_Pack_YYYYMMDD.md`
    - `quarterly_north_star`: `Huinsight_Quarterly_North_Star_Pack_YYYYMMDD.md`
    - `single_asset_decision`: `Huinsight_Single_Asset_<SAFE_ASSET_ID>_YYYYMMDD.md`
    - `risk_verification`: `Huinsight_Risk_Verification_Pack_YYYYMMDD.md`
  - `X-Scenario-Pack: <pack>`
  - `X-Content-Language: <en|zh-CN>`
  - `**ctx.headers()` (`X-Reporting-Currency`, `X-FX-Rate`, `X-FX-As-Of`)
- **Rule 12 Error Handling**: Unhandled failures return `api_error_response(exc, context="export_ai_context", status_code=503 if is_transient_conflict(exc) else 0)` — never HTTP 200 with empty text.

#### `GET /export/scenario-packs` Response Schema

```typescript
type ScenarioPackId =
  | "monthly_check"
  | "quarterly_north_star"
  | "single_asset_decision"
  | "risk_verification"
  | "full";

interface ScenarioPackDescriptor {
  id: ScenarioPackId;
  requires_asset_id: boolean;
  default_filename_prefix: string;
  section_keys: string[];                     // stable i18n-friendly section identifiers
}

interface ScenarioCandidateAsset {
  asset_id: string;
  display_name: string;
  asset_class: string | null;
  asset_class_cn: string | null;
  is_held: boolean;
  has_thesis: boolean;
  has_anchor: boolean;
}

interface ScenarioPackCatalogResponse {
  packs: ScenarioPackDescriptor[];            // ordered: monthly_check, quarterly_north_star, single_asset_decision, risk_verification, full
  candidate_assets: ScenarioCandidateAsset[]; // held-first, then alphabetical by display_name; ZERO money fields
}
```

Example JSON response (`GET /export/scenario-packs`):
```json
{
  "packs": [
    {
      "id": "monthly_check",
      "requires_asset_id": false,
      "default_filename_prefix": "Huinsight_Monthly_Check_Pack",
      "section_keys": ["readiness", "freshness", "ratio_management", "valuation_d1", "watch_desk", "decisions_queue", "agent_checklist"]
    },
    {
      "id": "quarterly_north_star",
      "requires_asset_id": false,
      "default_filename_prefix": "Huinsight_Quarterly_North_Star_Pack",
      "section_keys": ["portfolio_allocation", "north_star", "returns_and_risk", "decisions_and_memos", "agent_checklist"]
    },
    {
      "id": "single_asset_decision",
      "requires_asset_id": true,
      "default_filename_prefix": "Huinsight_Single_Asset",
      "section_keys": ["position_summary", "holding_thesis", "valuation_and_anchors", "watchers_and_reviews", "decision_history", "agent_checklist"]
    },
    {
      "id": "risk_verification",
      "requires_asset_id": false,
      "default_filename_prefix": "Huinsight_Risk_Verification_Pack",
      "section_keys": ["concentration_and_ratios", "liquidity_isolation", "risk_and_fx", "valuation_and_drift_risks", "freshness_caveats", "agent_checklist"]
    },
    {
      "id": "full",
      "requires_asset_id": false,
      "default_filename_prefix": "Personal_Investment_Analysis_Context",
      "section_keys": ["portfolio_state", "performance", "market_environment", "holdings_detail", "valuation_dashboard"]
    }
  ],
  "candidate_assets": [
    {
      "asset_id": "DEMO_EQ_A",
      "display_name": "ACME Broad Index ETF",
      "asset_class": "US Equity",
      "asset_class_cn": "美股",
      "is_held": true,
      "has_thesis": true,
      "has_anchor": true
    },
    {
      "asset_id": "DEMO_CASH_A",
      "display_name": "Treasury Money Fund",
      "asset_class": "Cash",
      "asset_class_cn": "现金",
      "is_held": true,
      "has_thesis": false,
      "has_anchor": false
    }
  ]
}
```

### C2. Domain Service Layout & Pack Composition (`src/services/scenario_packs/`)

All modules `≤ 400` lines, `from __future__ import annotations`, zero FastAPI imports, zero `*_cny` string literals (`test_field_renames_clean.py`):
- `src/services/scenario_packs/__init__.py` — imports pack submodules at module level (for `freeze_clock`), exports `PACK_IDS`, `SCENARIO_PACK_IDS`, `ScenarioPackResult`, `ScenarioPackError`, `ScenarioPackNotFoundError`, `safe_asset_slug`, `generate_scenario_pack`, `list_scenario_packs`.
- `src/services/scenario_packs/_common.py` — bilingual EN / zh-CN labels, `Money(ctx, lang)` wrapper (`fmt_money`, `fmt_pct`, `unknown_text`, `md_table`), mandatory deterministic header block:
  - Line 1: `# <Pack Title>`
  - Line 2: `As of: YYYY-MM-DD | Pack: <pack_id>` (date-only `YYYY-MM-DD`, NO wall-clock `HH:MM:SS` so identical inputs produce byte-for-byte identical Markdown across `stdio`, HTTP MCP, and HTTP export!)
  - Line 3: `Money(ctx, lang).amounts_line(db)` (always inside `lines[:6]` for `test_text_outputs_first_line_and_envelope_agree`)
  - Isolated section runner: if an optional table is absent or a sub-service fails, emits an explicit bilingual degraded notice with `type(exc).__name__` — never fabricates `0` or empty success.
- `src/services/scenario_packs/monthly_check_pack.py` — **`monthly_check` (月检包)**:
  - Wraps `get_monthly_check_snapshot(db, ctx=ctx, today=on, settings=cfg)`.
  - Renders: (1) Readiness status & blocker flags, (2) Data freshness & month-end coverage inputs, (3) Investable denominator & ratio group bands + by-design deviations, (4) D1 CSI/HSI valuation gates & anchors (native prices labeled clearly), (5) Watch Desk (urgent deadlines, liquid cash − EF − earmarks = free cash, due theses, expired exemptions), (6) Bidirectional required decisions (overvalued, deep-loss, awaiting verdict), (7) Monthly-check review questions for the AI advisor.
- `src/services/scenario_packs/quarterly_pack.py` — **`quarterly_north_star` (季度北极星包)**:
  - Wraps: `summary_semantics_in_r` / `build_portfolio_summary_semantics`, `build_compass_allocation`, `advisor_strategy.allocation_vs_profile`, `north_star_panel(db, ctx=ctx)`, `build_investment_returns(db, period="all_time", ctx=ctx)` & `last_12m`, `build_investment_risk(db, period="all_time", ctx=ctx)`, `compute_fx_effect(db, period="all", today=on, ctx=ctx)`, `advisor_pages.scoreboard(db, today=on, months=12)`, and recent `strategy_memos` (up to 5 rows reading exact columns `memo_date, title, strategic_bias, key_directives`).
  - **Field rename hygiene (`test_field_renames_clean.py`)**: for `north_star.unforced_errors` rows, read ONLY `est_cost_in_view` and `est_cost_in_view_reason` — NEVER reference any `*_cny` key!
  - Renders: (1) Portfolio headline & allocation drift (with by-design exemptions), (2) North Star metrics (contribution rate, time-in-market, glide path, unforced errors), (3) Multi-horizon returns, risk ratios & currency effect, (4) 12-month decision scoreboard & recent strategy memos, (5) Quarterly strategy review questions.
- `src/services/scenario_packs/single_asset_pack.py` — **`single_asset_decision` (单标的决策包)**:
  - Wraps: `fetch_wealthos_active_holdings` (+ `active_holdings_in_r` in USD), `build_unrealized_pnl_drilldown` / `build_lifetime_gain_drilldown` (matching asset), `get_ratio_management_status(db, ctx=ctx)` (matching ratio groups & denominator share), `get_latest_valuation_snapshots` & `get_anchors` (matching `asset_id` / `anchor_ticker`), `list_asset_theses` (matching thesis), `list_obligations` & `list_cash_earmarks` (linked to `asset_id`), `list_valuation_reviews` & `loss_review_loop.list_review_rows` (matching asset), `advisor_pages.list_decisions(db, today=on, asset_id=asset_id, limit=20)`.
  - Renders: (1) Position, weight, cost/P&L & ratio group membership (or explicit "Not currently held / Watchlist candidate" state), (2) Holding thesis, invalidation criteria & exit plan, (3) Valuation snapshot & configured anchor distances, (4) Linked deadlines, earmarks & open/ruled reviews, (5) Asset decision log & verdicts, (6) Single-asset Buy/Hold/Trim decision checklist.
- `src/services/scenario_packs/risk_pack.py` — **`risk_verification` (风控核验包)**:
  - Wraps: `get_ratio_management_status(db, ctx=ctx)` (exceptions & overlap warnings), `list_cash_earmarks(db, status="active", ctx=ctx, today=on)` (cash isolation & over-allocated assets), `advisor_strategy.allocation_vs_profile(db, today=on)` + `list_deviation_exemptions(db, today=on)`, `build_investment_risk(db, period="all_time", ctx=ctx)`, `compute_fx_effect(db, period="all", today=on, ctx=ctx)`, `get_sources_freshness` + `compute_price_freshness` + `coverage_status`, `get_d1_panel` + `get_anchors`, and top-10 position concentration from `fetch_wealthos_active_holdings` (+ `active_holdings_in_r`, preserving CNY sort order).
  - Renders: (1) Concentration & ratio-band exception flags, (2) Liquidity isolation stress (Liquid − EF − Earmarks = Unencumbered Free Cash), (3) Volatility, max drawdown & FX exposure, (4) Valuation vetoes, anchor alerts & unexempted drift, (5) Data staleness & unknown-value caveats, (6) Risk verification stress-test checklist.

### C3. Money Registry Impact (`tests/api/money_endpoints.py` & `test_context_in_r.py`)
- `MONEY_ENDPOINTS`: **unchanged at 53** (`39` non-D, `14` D) — `GET /export/scenario-packs` has zero money fields; `/mcp` is a JSON-RPC 2.0 endpoint tested directly in `tests/mcp/`.
- `CNY_BY_DESIGN`: **unchanged at 8**.
- `TEXT_OUTPUTS`: expand from **2 → 6** (all `usd_ready=True`), storing `GET` query params cleanly in the 3rd tuple slot (never embedded in the URL string, avoiding `httpx` `params=` overwrite!):
  1. `("POST", "/ai-advisor/context/render", {"report_type": "brief", "language": "en", ...}, True)` (existing)
  2. `("GET", "/export/ai-context", {}, True)` (existing `full`)
  3. `("GET", "/export/ai-context", {"pack": "monthly_check", "language": "en"}, True)`
  4. `("GET", "/export/ai-context", {"pack": "quarterly_north_star", "language": "en"}, True)`
  5. `("GET", "/export/ai-context", {"pack": "single_asset_decision", "asset_id": "US_STK_VTI", "language": "en"}, True)`
  6. `("GET", "/export/ai-context", {"pack": "risk_verification", "language": "en"}, True)`
- Update `tests/services/ai_advisor/test_context_in_r.py:195-217`:
  - For `method == "GET"`, pass `params={**body, "currency": currency}, json=None` (and `params={**body, "currency": "EUR"}, json=None` for the 422 assertion); for `method == "POST"`, keep `json=body or None, params={"currency": currency}`.
  - For `path == "/export/ai-context"`, assert `resp.headers.get("X-Scenario-Pack") == body.get("pack", "full")` (proves the pack query parameter actually routed to each scenario pack, not silently falling back to `full`!).
- Update `assert len(TEXT_OUTPUTS) == 6` in `tests/api/test_money_registry_complete.py`.

---

## Section D: Frontend Component Reference & Data Binding Map

### D1. Component Layout (`ScenarioPackExportModal.tsx` — Zero New Top-Level Nav Items)

```
┌ Export AI Context Pack ───────────────────────────────────────────── [×] ┐
│ Currency: CNY (follows top bar) · Language: [English ▾]                 │
├─────────────────────────────────────────────────────────────────────────┤
│ Choose a scenario pack:                                                 │
│ ┌──────────────────────────────┐  ┌──────────────────────────────┐      │
│ │ ● Monthly Check Pack         │  │ ○ Quarterly North Star Pack  │      │
│ │   Readiness, ratio lights,   │  │   Allocation drift, North    │      │
│ │   D1 gates, watch desk       │  │   Star, TWR/XIRR, memos      │      │
│ └──────────────────────────────┘  └──────────────────────────────┘      │
│ ┌──────────────────────────────┐  ┌──────────────────────────────┐      │
│ │ ○ Single-Asset Decision Pack │  │ ○ Risk Verification Pack     │      │
│ │   Position, thesis, anchor,  │  │   Concentration, liquidity,  │      │
│ │   reviews & decision log     │  │   drawdown, FX & staleness   │      │
│ └──────────────────────────────┘  └──────────────────────────────┘      │
│                                                                         │
│ [ Only shown when Single-Asset Decision Pack is selected ]              │
│ TARGET ASSET                                                            │
│ [ DEMO_EQ_A — ACME Broad Index ETF (Held · Thesis · Anchor)        ▾ ]  │
│                                                                         │
│ ┌─────────────────────────────────────────────────────────────────┐     │
│ │ ○ Full Portfolio Context (Complete Legacy Export)               │     │
│ └─────────────────────────────────────────────────────────────────┘     │
│                                                                         │
│ [ ActionErrorBanner / Copied confirmation Notice when active ]          │
├─────────────────────────────────────────────────────────────────────────┤
│                              [Close]  [Copy Markdown]  [Download .md]   │
└─────────────────────────────────────────────────────────────────────────┘
```

### D2. Data Binding Map

| # | UI Element | API Source / Field | Behavior / Format |
|---|---|---|---|
| 1 | Pack cards list | `GET /export/scenario-packs` → `packs[]` (fetched ONLY when `open === true`; fallback to static 5-pack catalog if fetch fails, with error banner) | Radio-card selection; initializes to `defaultPack` prop |
| 2 | Target asset picker | `GET /export/scenario-packs` → `candidate_assets[]` (`asset_id`, `display_name`, `asset_class`, `asset_class_cn`, `is_held`, `has_thesis`, `has_anchor`) | Shown only when `pack === "single_asset_decision"`; copy/download buttons disabled until `asset_id` is non-empty; `display_name` rendered verbatim; class formatted with `localizedClassName(asset_class, asset_class_cn, lang)` |
| 3 | Output language select | Local state defaulting to `useLanguage().lang` (`"en" \| "zh-CN"`) | Passed as `&language=<lang>` on `GET /export/ai-context` |
| 4 | Active currency badge | `useCurrency().currency` (attached automatically by `authFetch` via `withCurrencyParam`) | Informational pill (`CNY` / `USD`); response `X-Reporting-Currency` confirms served currency |
| 5 | Copy Markdown button | `ExportAPI.fetchAiContextMarkdown({pack, assetId, language})` → `navigator.clipboard.writeText(markdown)` | Wired `onClick`, disabled while loading or missing `assetId`; shows temporary "Copied" confirmation |
| 6 | Download `.md` button | `ExportAPI.downloadAiContext({pack, assetId, language})` | Wired `onClick`, triggers browser `.md` download using parsed `Content-Disposition` filename (`filename="?([^";]+)"?`) with safe pack-prefixed fallback when header is absent |

### D3. Frontend Files & Backwards Compatibility (All New Files ≤ 400 Lines)

| File | Change | Role |
|---|---|---|
| `ux-command-center/src/services/api/market.ts` | edit | Add `ScenarioPackId`, `ScenarioPackCatalogResponse`, `ExportAiContextOptions`, `ExportAPI.getScenarioPacks()`, `ExportAPI.fetchAiContextMarkdown(opts?)`, and extend `ExportAPI.downloadAiContext(opts?)` with optional parameter. Zero-arg `ExportAPI.downloadAiContext()` keeps calling `GET /api/export/ai-context` with default legacy filename fallback (100% backwards-compatible with all 8 existing Vitest mocks!). Parses `Content-Disposition` via `filename="?([^";]+)"?` with safe pack-prefixed fallback. |
| `ux-command-center/components/export/ScenarioPackExportModal.tsx` | new | Modal built on `ModalShell`, `ActionBtn`, `Pill`, `Notice`, `FormSelect`, `FieldLabel`, `ActionErrorBanner`. **Strictly lazy**: returns `null` when `!open` and never reads/invokes `ExportAPI` until `open === true` (guarantees zero mount side-effects in `monthly-check-guidance.test.tsx` and all 8 existing page tests!). Supports Day/Night CSS variables; registered in `ux-command-center/i18n-converted-files.json`. |
| `ux-command-center/pages/Dashboard.tsx` | edit | Wire existing Export AI Context button to open `ScenarioPackExportModal` (`defaultPack="monthly_check"`). |
| `ux-command-center/pages/WealthOS.tsx` | edit | Wire existing Export AI Context button to open `ScenarioPackExportModal` (`defaultPack="single_asset_decision"`). |
| `ux-command-center/pages/RiskMatrix.tsx` | edit | Wire existing Export AI Context button to open `ScenarioPackExportModal` (`defaultPack="risk_verification"`). |
| `ux-command-center/pages/Performance.tsx` | edit | Wire existing Export AI Context button to open `ScenarioPackExportModal` (`defaultPack="quarterly_north_star"`). |
| `ux-command-center/components/monthly-check/MonthlyCheckCockpit.tsx` | edit | Add compact "Export Pack" `ActionBtn` beside Refresh opening `ScenarioPackExportModal` (`defaultPack="monthly_check"`). |

---

## Section E: Data Quality, i18n Glossary & Client Setup Guide

### E1. i18n Keys & Glossary (`verify.sh [n]` Compliant)

Use existing registered namespaces ONLY (`common.json`, `reports.json`, `errors.json` — zero new namespaces):
- `ux-command-center/src/i18n/locales/{en,zh-CN}/reports.json` → `monthlyCheck.exportPack`, `scenarioPackExport.*` (modal title, subtitle, pack titles/descriptions for all 5 packs, asset picker label/placeholder/badges, language selector, copy/copied/download/close buttons, loading states).
- `ux-command-center/src/i18n/locales/{en,zh-CN}/errors.json` → `market.scenarioPacksLoad`, `market.copyClipboardFailed`.
- Reader-supplied asset names (`display_name`, `asset_id`) and memos are rendered verbatim without translation. Asset classes use `localizedClassName(asset_class, asset_class_cn, lang)`.

New glossary terms to add to `docs/i18n-glossary.md` marked `**⚠ needs owner ruling**`:

| English | 简体中文 | Notes |
|---|---|---|
| Scenario Context Pack | 场景上下文包 | **⚠ needs owner ruling** · Targeted Markdown export tailored to one decision workflow (Monthly Check, Quarterly North Star, Single-Asset Decision, Risk Verification). |
| Monthly Check Pack | 月检包 | **⚠ needs owner ruling** · Export pack matching the Monthly-Check Cockpit. |
| Quarterly North Star Pack | 季度北极星包 | **⚠ needs owner ruling** · Export pack combining North Star metrics, multi-horizon returns/risk, and recent strategy memos. |
| Single-Asset Decision Pack | 单标的决策包 | **⚠ needs owner ruling** · Export pack scoped to one held or watched asset (position, thesis, anchor, reviews, decisions). |
| Risk Verification Pack | 风控核验包 | **⚠ needs owner ruling** · Export pack focused on concentration, liquidity isolation, drawdown, FX exposure, and data staleness. |
| Draft Strategy Proposal | 策略变更草案 | **⚠ needs owner ruling** · Staged V236 proposal created via MCP or Memo Import awaiting owner confirmation; never writes directly to live strategy tables. |

### E2. Vendor-Neutral Client Setup Guide (`docs/mcp-setup.md`)
- Explains Huinsight's MCP `2025-03-26` capabilities (8 read tools, 6 resources, 2 draft-only proposal tools).
- Generic **local `stdio`** JSON config snippet (includes `"cwd"` so relative config/imports always work, plus `"env": {"PYTHONPATH": "/path/to/repo"}` note for clients that do not honor `cwd`):
  ```json
  {
    "mcpServers": {
      "huinsight": {
        "command": "/path/to/repo/.venv/bin/python",
        "args": ["-m", "src.mcp", "--db", "/path/to/unified.duckdb", "--read-only"],
        "cwd": "/path/to/repo",
        "env": {
          "PYTHONPATH": "/path/to/repo"
        }
      }
    }
  }
  ```
- Generic **remote `Streamable HTTP`** config snippet (exact `/api/mcp` path without trailing slash):
  ```json
  {
    "mcpServers": {
      "huinsight-remote": {
        "transport": "streamable-http",
        "url": "https://huinsight.example.com/api/mcp",
        "headers": {
          "Authorization": "Bearer <YOUR_32_CHAR_UIS_MCP_TOKEN>"
        }
      }
    }
  }
  ```
- Documents environment variables (`UIS_MCP_TOKEN` min 32 chars, `UIS_MCP_ALLOW_PROPOSALS=false` default, `UIS_DB_PATH`), safety guarantees (draft-only staging, token scoping, exact path `/api/mcp` with no trailing slash), and troubleshooting (DuckDB lock coexistence, read-only error `-32003`, running outside repo root).
- Added to `tools/release/export_manifest.txt` under Public docs after passing `leak_gate.py --strict`.

---

## Section F: Verification & End-to-End Parity Test Plan

### F1. Roadmap 3A "Done When" Parity Gate (`tests/mcp/test_mcp_transport_parity.py`)
One deterministic temp DuckDB file seeded with synthetic holdings (CNY + USD native), `fx_daily` anchored to `app_today()`, `risk_profiles` + `risk_profile_allocations`, V231 `valuation_d1_snapshots` + `valuation_anchors`, V232 `portfolio_denominator_settings` + `ratio_groups`, V235 watchers, and `investment_twr_source`. Queried through **three independent paths**:
1. Real subprocess `stdio` MCP client (`[sys.executable, "-m", "src.mcp", "--db", str(db_path)]`)
2. FastAPI `TestClient` remote `Streamable HTTP` MCP client (`POST /api/mcp` with `UIS_MCP_TOKEN` and `app.dependency_overrides[get_db_path]`)
3. FastAPI `TestClient` HTTP REST domain routes (`GET /api/performance/summary?include_non_rebalanceable=false`, `GET /api/dashboard/kpi`, `GET /api/ratio-management/status`, `GET /api/valuation/d1/panel`, `GET /api/monthly-check`, `GET /api/export/ai-context?pack=monthly_check&language=en`)

Assertions (run in **both CNY and USD**):
- Exact `net_worth`, `total_cost_basis`, `total_unrealized_pl`, `total_realized_pl`, and `total_lifetime_pl` parity (`round(..., 2)` / `0.00` diff) across `stdio` MCP (`get_portfolio_overview`), HTTP MCP (`get_portfolio_overview`), and `GET /api/performance/summary?include_non_rebalanceable=false` (plus `GET /api/wealthos/summary` for `total_lifetime_gain` / `remaining_cost_basis`).
- Exact ratio group `current_pct`, `status`, `effective_denominator`, and `action_amount` parity across all 3 paths.
- Exact D1 `pe_ttm`, `percentile`, `veto_gate`, and `dca_multiplier` parity across all 3 paths.
- Exact `checklist_summary` counts (`overall_status`, `ratio_actions_count`, `valuation_recheck_count`, `deadlines_overdue_count`, `decisions_required_count`) across all 3 paths.
- **Byte-for-byte identical Markdown** between `stdio` `get_scenario_pack(pack="monthly_check", language="en", as_of=app_today().isoformat())`, HTTP MCP `get_scenario_pack(...)`, and `GET /api/export/ai-context?pack=monthly_check&language=en` (guaranteed by date-only `as_of` headers!).

### F2. Complete Test Suite Breakdown

*Test isolation discipline (`verify.sh [a]` Pattern 3)*: EVERY new API test file using `TestClient(app)` MUST set `app.dependency_overrides[get_db] = ...` (cleaned up in `finally`) AND explicitly `monkeypatch.delenv("UIS_MCP_TOKEN", raising=False)` / `monkeypatch.delenv("UIS_MCP_ALLOW_PROPOSALS", raising=False)` so tests never touch the host DB or leak env state across `pytest-xdist` workers.

| Test File | Coverage |
|---|---|
| `tests/database/test_v236_strategy_proposals.py` | Fresh vs upgraded schema equality, idempotent rerun, zero seed rows, all CHECK constraints on `strategy_proposal_batches` & `strategy_proposal_items`, `UNIQUE (batch_id, item_index)` (and single secondary index on batches), `schema.sql` verbatim mirror, zero semicolons in SQL comments. |
| `tests/database/test_v86_manual_asset_pnl_migration.py` | Add `strategy_proposal_batches` and `strategy_proposal_items` to `test_no_sync_or_reader_module_writes_an_owner_table`. |
| `tests/mcp/test_mcp_protocol.py` | JSON-RPC 2.0 `initialize`, version negotiation (`2025-03-26`, `2024-11-05`, unknown fallback), `notifications/initialized`, `ping`, `tools/list`, `resources/list`, error codes (`-32700`, `-32600`, `-32601`, `-32602`, `-32002`, `-32003`, `-32603`), batch limits (`[]`, `>20`, `>5` `tools/call`), `stdio` stderr-only logging, missing DB fail-closed, AND subprocess launch with `cwd=tmp_path` + `PYTHONPATH=REPO_ROOT` verifying `project_root()` config & `VERSION` resolution. |
| `tests/mcp/test_mcp_tools_and_resources.py` | All 8 read tools + 6 resources in CNY and USD, `SourceFreshness` dataclass serialization, `get_valuation_panel` unpacked `anchors` list, `get_portfolio_overview` normalized `allocation` list + `pending_meta` + preserved USD sort order with nullable `market_value`, `get_watch_desk` `active` vs `all` filtering across exemptions/valuation_reviews/loss_reviews, domain validation errors (`D1ValidationError`, `ValueError`, `ReportingCurrencyError`, `ScenarioPackError`) mapping to `isError: true`, `unknown (<reason>)` on `missing_native` / `rate_unavailable`, zero `*_cny` wire keys, Rule 12 safe errors, DuckDB coexistence while another RO handle is held open. |
| `tests/mcp/test_mcp_proposals.py` | All 7 entity types (`create`, `update`, `duplicate_skip`, `conflict`), create-vs-update defaults (`remind_days_before`, `earmark.status`, `exemption.is_active`, `thesis.status`, omitted `next_review_date` duplicate stability), `obligation_snooze_past_deadline` guard, active-expired `deviation_exemption` renewal as `update`, uniform intra-batch `duplicate_in_batch` conflict vs identical `duplicate_skip`, strict schema rejection writing 0 rows, `MAX_PROPOSAL_ITEMS_PER_BATCH = 50`, `MAX_PENDING_PROPOSAL_BATCHES = 50`, 256 KiB payload cap, `MAX_TERMINAL_PROPOSAL_BATCHES = 200` retention pruning, `--read-only` refusal (`-32003`), AND structural AST/regex guard proving `src/mcp/` NEVER writes to any live business table. |
| `tests/api/test_mcp_http_auth.py` | Streamable HTTP `POST` (200/202/400/413/415), `GET`/`DELETE` (405 + `Allow: POST`), `OPTIONS` CORS preflight, all 6 auth matrix rows including `"misconfigured"` (`0 < len < 32`) fail-closed `401` even without `UIS_AUTH_TOKEN`, the owner password and session token refused, `503 MCP_TOKEN_NOT_CONFIGURED` with auth on, **strict token scoping** (`UIS_MCP_TOKEN` gets `401` on `/api/dashboard/kpi`, `/api/settings`, `/api/watchers/obligations`, `/api/export/ai-context`, `/api/agent/sync/start`, and `/api/mcp/`), `UIS_MCP_ALLOW_PROPOSALS=false` hides tool + refuses `-32003`, `UIS_MCP_ALLOW_PROPOSALS=true` writes via `write_path_in_thread` + triggers `mark_dirty()` (and skips `mark_dirty()` on validation error), **mixed write+read JSON-RPC batch** (`[propose_strategy_changes, list_strategy_proposals]`) proving post-write batch read reopens a short-lived RO connection cleanly, Cloud Run mode (`UIS_GCS_BUCKET` + `UIS_AUTH_TOKEN`) mount guard. |
| `tests/services/test_scenario_packs.py` & `tests/api/test_export_scenario_packs.py` | All 4 packs + `full` backwards-compatibility (including `pack=full` short-circuit with `X-Content-Language: en` and unchanged `test_export.py`), EN & zh-CN bilingual rendering, CNY & USD native-first accuracy, T10.2 `amounts_line` in `lines[:6]`, date-only `as_of` header (no wall-clock `HH:MM:SS`), honest `unknown (<reason>)` / `未知（<reason>）`, `single_asset_decision` 422 missing `asset_id` & 404 unknown `asset_id`, **non-ASCII / Chinese `asset_id`** ASCII-safe `Content-Disposition` filename test, invalid `pack` 422, `GET /export/scenario-packs` candidate assets with zero money fields, Rule 12 5xx on broken DB. |
| `tests/api/money_endpoints.py`, `tests/services/ai_advisor/test_context_in_r.py`, `tests/api/test_money_registry_complete.py` | Add 4 scenario packs to `TEXT_OUTPUTS` (`2 → 6`, query params in 3rd tuple slot), update `test_text_outputs_first_line_and_envelope_agree` to merge GET params and assert `X-Scenario-Pack`, verify `test_export_cny_golden.py` and `test_field_renames_clean.py` stay 100% green. |
| `ux-command-center/tests/scenario-pack-export-modal.test.tsx` | Modal open/close, lazy mount (zero `ExportAPI` access while closed), all 5 pack cards, page-aware `defaultPack`, `single_asset_decision` asset picker & disabled-until-selected guard, Copy Markdown (clipboard) + Download `.md` (including `Content-Disposition` filename parsing & fallback), language switcher, EN & zh-CN copy, error banner, backwards compatibility with `monthly-check-guidance.test.tsx` and all 8 existing `ExportAPI.downloadAiContext` page tests. |

### F3. Pre-Commit Verification Gates
- [ ] Independent Gemini Neon Pre-Review completed (`v2.0` incorporates B1–B8 and NB1–NB7).
- [ ] Independent Claude Opus Final Spec Review completed before writing code.
- [ ] `bash scripts/verify.sh` → exit `0` (including `[a]` DB safety, `[c]` currency, `[d]` UI button handlers, `[e]` ≤400-line files, `[g]` ruff + `FA102`, `[k]` `mark_dirty`, `[l]` live-rate/FX literals, `[n]` i18n parity & ratchet).
- [ ] Full backend `pytest tests/ -q` → 100% pass (including `test_mcp_transport_parity.py`, `test_export_cny_golden.py`, `test_money_registry_complete.py`, `test_field_renames_clean.py`, `test_cloud_run_api_prefix.py`).
- [ ] `python main.py --check-integrity --json` → `24/24` pass.
- [ ] Frontend `npm test` (Vitest) + `npm run build` (Vite) → 100% pass.
- [ ] `python tools/release/leak_gate.py --strict --paths <all_new_and_changed_files>` → `0` hits.
- [ ] `./dev.sh smoke` (EN + zh-CN) + real-browser inspection of `ScenarioPackExportModal` across Dashboard, WealthOS, RiskMatrix, Performance, and Monthly Check Cockpit.
- [ ] Update `BACKLOG.md`, `docs/i18n-glossary.md`, and `tools/release/export_manifest.txt` (`docs/mcp-setup.md`).
