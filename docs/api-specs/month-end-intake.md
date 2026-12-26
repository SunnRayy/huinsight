# Phase 1C Spec — Month-End Intake Desk, Source Freshness (A4), Data Completeness UX (P10 E–H) & B68

**Status**: Approved v3 (all 22 Opus Must-fix + 7 re-check fixes + 8 tightenings applied; ready for 1C-1 coding without further Spec review)
**Companion**: `docs/api-specs/risk-matrix.md` (`GET /risk/metrics`, `GET /risk/correlation`)
**Roadmap Package**: Phase 1C (`P13`, `P10 E–H`, `A4`, `B68`)
**Depends on**: Phase 1A (`76acea5a`), Phase 1B (`3ea7a14e`), approved plan `docs/plans/2026-12-04-data-completeness-ux.md`
**Privacy**: Zero personal amounts, account names, holdings, or memo text. All examples use synthetic values.

---

## 0. Goals & Architecture Principles

1. **Retire local `validate_month.py` and one-by-one file uploads (`P13`)**:
   - One drag-and-drop **Month-End Intake Desk** inside **System → Data Sources (`/data-sources#month-end`)** (Rule 25: no new top-level menu).
   - Auto-classify every dropped file by **content signature first**, filename pattern second.
   - Run cross-file business pre-flight checks across **staged files merged with currently committed files** *before* publishing to disk/GCS or running Sync. Every failed/warned check names the **file**, **location (sheet / row / cell)**, **reason**, and **concrete fix**.
   - Publish files atomically (local + GCS with full rollback on file OR DB failure), record audit history, and optionally trigger Sync on Cloud Run.
2. **Replace hardcoded 7-day mtime staleness with per-source freshness thresholds (`A4`)**:
   - Persist per-source thresholds and exempt flags in DuckDB (`V233`) so edits survive Cloud Run restarts.
   - Measure freshness from real data recency (`data_through`, using `max(last_txn, last_valid_upload)` for `rsu`/`gold`/`insurance`), never raw file mtime.
3. **Complete Data Completeness UX (`P10 E–H`)**:
   - Cash Flow Classification orphans & Pills (`E1–E2`), Risk Matrix summary/legend/disclosure & honest `measured` vs `model` metadata (`F1–F2`, see companion `docs/api-specs/risk-matrix.md`), Dashboard `data` alerts (`G1`), and zh-CN parity/glossary (`H1–H2`).
4. **Close all 5 swallowed-error / baseline bugs (`B68`)**.
5. **Phase 3 MCP Readiness & Strict FastAPI Decoupling**:
   - Extract shared source-storage helpers from `src/api/routes/settings.py` (`:549, 621, 885, 905`) into `src/services/source_storage.py` and shared write execution from `src/api/routes/_db_write.py` into `src/services/db_write.py` (routes re-export for backwards compatibility).
   - Every Phase 1C core service (`src/services/intake/*`, `src/services/source_freshness.py`, `src/financial_analysis/month_end.py`) has **zero** imports from `src/api/` or `fastapi`. Background sync invocation stays exclusively in the FastAPI route layer.

---

## 1. Database Schema (`V233` — `src/database/migrations/233_month_end_intake.sql`)

Additive-only migration (mirrored verbatim in `src/database/schema.sql` and registered in `connector.py`).
**Migration runner rule**: NO semicolons (`;`) inside SQL comments (`connector.py:2176-2178` splits statements on `;`).

```sql
-- Per-source staleness thresholds (A4) overriding built-in cadence defaults
CREATE TABLE IF NOT EXISTS source_freshness_settings (
    reader_key VARCHAR PRIMARY KEY,
    threshold_days INTEGER CHECK (threshold_days IS NULL OR threshold_days BETWEEN 1 AND 3650),
    exempt BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Lightweight audit trail of committed month-end intake batches (P13 and Phase 3 MCP)
-- Retention: pruned to latest 50 rows on every commit (Rule 25)
CREATE TABLE IF NOT EXISTS intake_batch_runs (
    batch_id VARCHAR PRIMARY KEY,
    target_month VARCHAR NOT NULL,
    file_count INTEGER NOT NULL,
    files_json VARCHAR NOT NULL,
    pass_count INTEGER NOT NULL,
    info_count INTEGER NOT NULL,
    warn_count INTEGER NOT NULL,
    fail_count INTEGER NOT NULL,
    warnings_acknowledged BOOLEAN NOT NULL DEFAULT FALSE,
    checks_json VARCHAR NOT NULL,
    sync_started_at VARCHAR,
    committed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

- All DB writes run via `src/services/db_write.py::write_in_thread(db, work, refused=(...))` (never calling `mark_dirty()` on 422 before write; always calling `mark_dirty()` on write commit or unexpected 500).
- On every `intake_batch_runs` insert, prune rows older than the latest **50** (`ORDER BY committed_at DESC`).

---

## 2. Part A — Month-End Intake Desk (`P13`)

### 2.1 File Auto-Classifier (`src/services/intake/classifier.py`)

Content-first detection, filename hint secondary. Allowed extensions match what `openpyxl` and the readers actually parse (`.xlsx` only for Excel — drop `.xls` and `.xlsm` — plus `.csv` and `.json`).

Pure function: `classify_file(path: Path, filename: str, settings: dict) -> FileClassification`

| `reader_key` | `role` | Allowed Ext | Primary Content Signature | Cardinality in Batch |
|---|---|---|---|---|
| `financial_summary` | `workbook` | `.xlsx` | Sheets `资产负债` AND `月度收支` | Single (≤1) |
| `cn_fund` | `workbook` | `.xlsx` | Sheets `基金持仓汇总` AND `基金交易记录` | Single (≤1) |
| `gold` | `workbook` | `.xlsx` | Sheets `黄金持仓` AND `黄金交易记录` | Single (≤1) |
| `rsu` | `workbook` | `.xlsx` | Sheet `Transactions` with headers `交易日期`, `交易类型`, `数量`, `单位价格_USD` | Single (≤1) |
| `insurance` | `workbook` | `.xlsx` | Sheets `保险汇总` AND `保费记录` | Single (≤1) |
| `schwab` | `positions` | `.csv` | Header row containing `Symbol`, `Qty (Quantity)`, `Mkt Val (Market Value)`, `Cost Basis` (after `COLUMN_ALIASES`) | Single (≤1) |
| `schwab` | `transactions` | `.csv` | Row 1 containing `Date`, `Action`, `Symbol`, `Description`, `Amount` | **Multiple allowed** (reader loads all matching transaction CSVs) |
| `ibkr` | `flex_csv` | `.csv` | Line 1 starts with `BOF` and file contains `"BOS","POST"` and/or `"BOS","CRTT"` | Single (≤1) |
| `ttfund_cli_pull` | `ttfund_json` | `.json` | Valid JSON object with `"format" == "huinsight.ttfund_cli_pull.v1"` (`src/sources/ttfund_cli.py:66`) | Single (≤1); routed to `import_cli_pull`, not reader dir |
| `fx_reference` | `fx_csv` | `.csv` | Header containing `date` and (`usd_cny` or `rate` or `DEXCHUS`) | Single (≤1); pre-flight only, not stored |
| `unknown` | `unsupported` | any | Anything else (e.g., `.pdf` statements, unrecognized files) | **Blocks commit** until removed or reassigned |

**Role-Based Filename Normalization & Alphabetical Selection Simulation (`config_driven_reader.py:521,584,963`):**
- Readers pick the **last filename alphabetically** (`sorted(matches)[-1]`) for single-snapshot roles (`positions`, `flex_csv`, workbooks), whereas `schwab:transactions` reads **all** matching transaction CSVs.
- **Role-specific pattern mapping** (NEVER "first pattern of reader"!):
  - `schwab:positions` → pattern `Individual-Positions-*.csv` (canonical suggestion: `Individual-Positions-<YYYY-MM-DD>.csv`)
  - `schwab:transactions` → pattern `Individual_*_Transactions_*.csv` (canonical suggestion: `Individual_XXX_Transactions_<YYYYMMDD>-<seq>.csv`)
  - `ibkr:flex_csv` → pattern `IBKR_UIS_Report*.csv` (canonical suggestion: `IBKR_UIS_Report_<YYYYMMDD>T235959Z.csv` — note ISO compact `YYYYMMDD` so it sorts **after** existing `ibkr_flex.py` downloads like `IBKR_UIS_Report_20261201T...Z.csv`, where `'1' > '-'` would otherwise cause `20261201T...` to beat `2026-12-31`!)
  - Workbooks (`financial_summary`, `cn_fund`, `gold`, `rsu`, `insurance`) → match the reader's configured `file_patterns`; if mismatched (e.g. `Financial Summary_new.xlsx` vs `Financial_Summary_new.xlsx`), suggest the configured pattern target cleanly.
- **`commit_filename` Safety Validation** (applies to both auto-suggested names and `PATCH` overrides):
  - Must be a plain basename (`Path(name).name == name`, no `/`, `\`, `..`, NUL, or control chars, length 1–180).
  - Extension MUST be in the role's allowed extensions.
  - Basename MUST match the role's specific `fnmatch` pattern (otherwise rejected with HTTP 422).
- **Alphabetical Selection Pre-Flight Simulation (`PF-00b`)**:
  - Pre-flight simulates `sorted(existing_dir_files ∪ staged_commit_filenames)[-1]` for every single-snapshot role.
  - If an existing file in the reader's directory would still sort alphabetically **after** the staged `commit_filename` (meaning Sync would silently ignore the newly uploaded file!), `PF-00b` raises a **WARN** naming both files.
  - Auto-suggest a higher-sorting timestamped `commit_filename` **ONLY when the staged report's data date is at least as new as the existing higher-sorting file's date** (never suggest overriding a newer report with an older upload!).

### 2.2 Cross-File Pre-Flight Validation Engine (`src/services/intake/preflight.py`)

Pure function:
`run_preflight_validation(staged_files, db, *, target_month=None, settings=None) -> PreflightReport`

**Merged File Context (Staged + Committed):**
- Cross-file checks (`PF-04`, `PF-06`, etc.) operate on **staged files overlaid on currently active committed files** in each reader's directory (`resolved_dir`). Thus uploading `Financial Summary` in batch 1 and `Gold` in batch 2 still runs `PF-06` against the committed `Financial Summary`! Every finding clearly tags whether each referenced file came from `staged` or `committed`.

**Target Month Resolution:**
- Last finished calendar month = month prior to `date.today()`'s month (e.g. on `2026-12-23`, last finished month is `2026-11`).
- If `target_month` (`YYYY-MM`) is explicitly provided by the user, validate format and use it.
- Otherwise, inspect `financial_summary` (staged or committed) sheet `资产负债` rows (`row >= 5`, header row 4): pick the latest row whose `YYYY-MM` is **≤ last finished calendar month** (capped at last finished month so an in-progress draft row never hijacks automatic selection). Fallback: last finished calendar month.

**Config-Driven Column Lists (Privacy-Clean — No Employer/Bank Names in Public Code or Docs):**
- `TWR_SCOPE_COLS`: reuse existing `INVESTMENT_VALUE_COLUMNS` from `src/financial_analysis/twr.py` (with any configured optional/retired columns skipped when null/0).
- `RAW_INPUT_COLS` (for `PF-02` previous-month copy-paste detection): read from `config/readers/financial_summary.yaml` (`preflight.raw_input_columns`, optional per-install override in `settings.yaml`, defaulting to all numeric non-formula input columns in the investment/fixed-income sections of `资产负债` when unconfigured). Keeps specific bank/employer column names strictly in local/private config rather than public source or specs!

**Structured Check Result (`PreflightCheck`):**
```json
{
  "check_id": "PF-03a",
  "category": "formula_integrity",
  "title_key": "intake.checks.noHardcodedFx",
  "severity": "fail",
  "blocking": true,
  "file": "Financial Summary_new.xlsx",
  "file_origin": "staged",
  "sheet": "资产负债",
  "row": 46,
  "cell": "M46",
  "detail": "Formula '=L46*7.1234' multiplies by a literal FX rate instead of referencing USD Rate.",
  "fix_hint": "Replace the literal multiplier with a reference to the USD Rate cell in row 46, save in Excel, and re-upload."
}
```

**Complete Check Catalog:**

| Check ID | Scope / Files | Exact Rule & Tolerance | Severity & Blocking |
|---|---|---|---|
| `PF-00a` | Every staged file | Format validation via `source_format_validator` (`validate_schwab_format`, `validate_ibkr_format`, `validate_cn_fund_format`, etc.), `ttfund_cli.py` format validation (`"format": "huinsight.ttfund_cli_pull.v1"`), zero `unknown` files, no duplicate single-snapshot roles, valid `commit_filename`. **Explicit exemption**: `validate_cn_fund_format`'s `partial_snapshot_warning` (`source_format_validator.py:289-318`) is NOT a `PF-00a` blocking failure — it is surfaced as a `WARN` in `PF-07` instead! | **FAIL (blocking)** |
| `PF-00b` | Every staged single-snapshot reader file | Simulate alphabetical reader selection (`sorted(existing ∪ staged)[-1]`). Flag if an existing file in `resolved_dir` sorts higher than `commit_filename` (only propose a higher-sorting rename if the staged report date >= existing file date). | **WARN** |
| `PF-01` | All staged `.xlsx` + `financial_summary` (`资产负债`) | 1) `workbook_formulas.uncached_formula_cells(path)` returns 0 uncached cells on every staged `.xlsx`.<br>2) On `financial_summary` (`data_only=True`), every non-optional column in `TWR_SCOPE_COLS` is non-null in row `r`. | **FAIL (blocking)** |
| `PF-02` | `financial_summary` (`资产负债`, row `r` vs `r-1`) | For each column in configured `RAW_INPUT_COLS`: flag if `val(r) not in (None, 0)` and `Decimal(val(r)) == Decimal(val(r-1))`. | **WARN** (requires explicit acknowledgement; *deliberate change from script FAIL — see table below*) |
| `PF-03a` | `financial_summary` (`资产负债`, `data_only=False`, row `r`) | Reject hardcoded literal FX multipliers in formulas in **either operand order** and with optional `$` anchors: regex `(?:\$?[A-Z]+\$?\d+\s*\*\s*\d+\.\d{3,}|\d+\.\d{3,}\s*\*\s*\$?[A-Z]+\$?\d+)`. | **FAIL (blocking)** |
| `PF-03b` | `financial_summary` (`资产负债`, `data_only=False`, row `r`) | Let `bh` be the column letter of `USD Rate`. Every reference matching `\b\$?{bh}\$?(\d+)\b` in row `r` formulas MUST have `int(ref) == r`. | **FAIL (blocking)** |
| `PF-03c` | `financial_summary` (`USD Rate`) vs official FX | Resolve reference rate: (1) staged `fx_reference` CSV exact match on `month_end` → `official_csv`; else (2) UIS `fx_daily` (`pair='USDCNY'`) via `src/services/money/fx.py::rate(db, 'USDCNY', month_end)` (`fx.py:102`). Check if returned row is an official (non-`live:`) row on the month's last business day (within weekend lookback ≤3d, not stale/live). Compare `abs(Decimal(ref) - Decimal(fs_rate)) <= Decimal('0.0001')`. | **FAIL (blocking)** ONLY when mismatch `> 1e-4` against `official_csv` or official last-business-day `fx_daily` row. **WARN** if source is `live:`, older than last business day, or unavailable (`fx_reference_unavailable`). |
| `PF-04` | `financial_summary` (`Schwab_USD`, `IBKR_USD`) vs `schwab:positions` & `ibkr:flex_csv` (staged or committed) | Reuse existing reader hooks (`src/sources/hooks/ibkr.py`, Schwab positions parser):<br>- **IBKR**: sum `POST` position values + `CRTT` → `EndingCash` (NOT `CASH`!).<br>- **Schwab**: sum parsed positions + cash excluding the `Account Total` summary row (no double-counting!).<br>Compare against `Schwab_USD` / `IBKR_USD` (tolerance `0.01` USD). | **WARN** (kept as WARN — *deliberate change from script PDF FAIL because IBKR statements include accruals and Flex/Positions CSVs may differ by accruals or export date*). |
| `PF-05a` | `rsu` (`Transactions`, header-name matched) | Match columns by header name (`交易日期`, `交易类型`, `数量`, `单位价格_USD`, ticker). Reuse `src/sources/hooks/rsu.py` + `config_driven_reader.py:855` rules: reject blank/non-numeric qty, reject `Sell` with `qty > 0`, reject `Vest` with `qty < 0`, reject unrecognized transaction types (do NOT silently accept `卖出` since reader does not recognize it!). | **FAIL (blocking)** |
| `PF-05b` | `rsu` (`Transactions`, rows `date <= month_end`) | Cumulative `sum(Decimal(qty))` per ticker through `month_end` MUST be `>= Decimal('-1e-9')`. | **FAIL (blocking)** |
| `PF-06` | `gold` (`黄金交易记录`, `黄金持仓`) vs `financial_summary` (`纸黄金(克)`) (staged or committed) | Filter `黄金交易记录` to `纸黄金` rows when product/asset column is present. Compute `ledger_grams = sum(qty where type != '卖出') - sum(abs(qty) where type == '卖出')` for `date <= month_end`.<br>1) `ledger_grams < -1e-9` → **FAIL (blocking)**.<br>2) Compare `abs(ledger_grams - fs_grams) >= 0.01` → **WARN**.<br>3) Compare `abs(ledger_grams - summary_sheet_grams) >= 0.01` → **WARN** (catches R17 sheet drift). | **FAIL** on negative grams; **WARN** on `>= 0.01` g discrepancy. |
| `PF-07` | `cn_fund` (`funding_transactions.xlsx`) & `ttfund_cli_pull` | 1) Run `validate_cn_fund_format` (including `partial_snapshot_warning` — do NOT call DB-only `cn_workbook_evidence.units_check`).<br>2) If `TWR估算口径` sheet present, check `coverage_end >= month_end` unless a staged `ttfund_cli_pull` JSON covers through `month_end`. | **FAIL** on format/corrupt workbook; **WARN** on partial snapshot or pre-sync short coverage (since `cn_fund.yaml:61` reprocesses pasted rows at sync). |
| `PF-08` | Batch summary (`INFO`) | TWR `SCOPE` total & share of `合计流动资产` (raw workbook CNY), month external flow count & net sum (if `TWR外部现金流` present), RSU cumulative shares per ticker, filename-rename mapping, and projected `month_end` checklist readiness. | **INFO** (never blocks) |

**Deliberate Deltas vs Local `validate_month.py` (Documented Explicitly):**

| Script Check | `validate_month.py` | Phase 1C Web Pre-Flight | Rationale |
|---|---|---|---|
| Check #2 (unchanged `RAW` value) | Hard `FAIL` | **Acknowledgeable `WARN`** | A legitimately unchanged fixed-income/bond balance would otherwise trap the owner with no web override; mandatory checkbox still prevents accidental drag-copy. |
| Check #3c (missing/non-official FX) | Hard `FAIL` | **`FAIL`** on official mismatch; **`WARN`** when FX feed is `live:`/stale/unavailable | Cloud Run / local DB may lack an official last-business-day H.10 row right after month-end; avoids false lockouts while still flagging visibly. |
| Check #4 (broker balance vs PDF) | `FAIL` against local PDF | **`WARN`** against Schwab/IBKR CSVs (via reader hooks) | Docker image has no PDF parser; IBKR statement totals include accruals not in CSV. |
| Check #7a/b (coverage & local receipt folders) | `FAIL` coverage / `WARN` host paths | **`WARN`** pre-sync coverage; host local-receipt-folder check **omitted** | `cn_fund.yaml` reprocesses pasted rows at sync; host filesystem paths do not exist on Cloud Run (Rule: no host path probing). |

### 2.3 Ephemeral Staging & Atomic Commit (`staging.py`, `commit.py`)

- **Storage root**: `Path(tempfile.gettempdir()) / "uis_intake" / batch_id`.
- **Cloud Run Memory & HTTP/1 Limits**:
  - Frontend uploads **one file per HTTP request** (`POST /intake/batches/{batch_id}/files`) so individual requests stay safely under Cloud Run's **32 MiB HTTP/1 request limit** (per-file cap: **25 MiB** on Cloud Run / 50 MiB max, batch cap: **20 files, 100 MiB total**).
  - Cap open concurrent staging batches on disk to **5** (evicting the oldest idle batch when a 6th is created) so `/tmp` never threatens Cloud Run's 2 GiB instance memory.
  - TTL: 60 minutes from last activity; missing/expired batch returns **HTTP 410** (`ERR_INTAKE_BATCH_EXPIRED`).
- **Commit Execution & Strict Rollback Order**:
  1. **Sync-in-progress & double-commit guard (ALWAYS, even when `trigger_sync=false`!)**: The route reads `current_sync()["running"]` (`src/api/routes/sync.py`) and passes `sync_running: bool` into `commit_intake_batch`; also acquire an in-process per-batch / intake commit lock (preventing double-commit of the same `batch_id` AND re-checking `current_sync()["running"]` before publish). If sync is running or batch is already committing, refuse with **HTTP 409** (`ERR_SYNC_IN_PROGRESS` / `ERR_INTAKE_ALREADY_COMMITTING`).
  2. **Localhost sync guard**: If `trigger_sync=true` and `UIS_GCS_BUCKET` is unset/empty, refuse with **HTTP 422** (`ERR_LOCAL_SYNC_DISABLED`) (`CLAUDE.md` rule: never run sync against the local mirror).
  3. **Server-side re-validation**: Re-run `run_preflight_validation` (never trust client state). Refuse with **422** `ERR_INTAKE_BLOCKED` (`fail_count > 0`) or **422** `ERR_INTAKE_WARNINGS_UNCONFIRMED` (`warn_count > 0` and not acknowledged).
  4. **Phase 1 — Publish Files (OUTSIDE `write_in_thread`, so DB reads are NOT blocked during GCS network I/O!)**:
     - Track `published_actions`: for each reader file, record whether target existed (`backup_path = *.bak.<ts>` or `was_new = True`).
     - Write new file via temp + `os.replace`, then if `UIS_GCS_BUCKET` set, call `upload_source_to_gcs(bucket, reader, dest_path)`.
     - On ANY error in Phase 1 → run **Rollback** immediately and return **503** (`ERR_INTAKE_COMMIT_FAILED`).
  5. **Phase 2 — Single Atomic Database Transaction (`write_in_thread`, serialized under `_WRITING` + `mark_dirty()`)**:
     - Add an optional `commit: bool = True` parameter to `import_cli_pull(db, raw_bytes, *, commit: bool = True)` so `commit_intake_batch` runs **ONE single DuckDB transaction** covering:
       - `import_cli_pull(writable_db, raw_bytes, commit=False)` + `extend_flow_coverage(writable_db)` + activity log entry (when a `ttfund_cli_pull` JSON is staged),
       - `source_upload_history` inserts (`origin='intake_batch'`) for each committed reader file,
       - `intake_batch_runs` insert (`V233`) + retention prune to latest 50 rows.
     - Single `COMMIT` at the end; on ANY error in Phase 2 → DuckDB `ROLLBACK` (leaving zero stray TTFund events!) + run **Phase 1 File Rollback** (restoring local files & GCS!) and return **500/503** (`ERR_INTAKE_COMMIT_FAILED`).
  6. **Phase 3 — Per-Role Retention Prune (ONLY after Phase 1 AND Phase 2 both succeed!)**:
     - Prune local reader dir AND GCS bucket **per role pattern** (not flat per-reader!), keeping the latest `max(3, len(committed_for_role))` matching files per role and protecting every filename committed in this batch — so committing 3 `schwab:transactions` files NEVER evicts the active `schwab:positions` file!
     - Remove `/tmp/uis_intake/<batch_id>/`.
  7. **Rollback Helper (Exact Order & Incomplete-Rollback Reporting)**:
     - For each item in `reversed(published_actions)`:
       - If overwritten: restore local file from `backup_path` FIRST (`os.replace(backup_path, dest_path)`), THEN call `upload_source_to_gcs(bucket, reader, dest_path)` (since `upload_source_to_gcs` names the GCS object from the local path, `gcs.py:359`).
       - If newly created: delete local `dest_path`, THEN delete GCS object via new `delete_source_from_gcs(bucket, reader, dest_path.name)` helper added to `src/storage/gcs.py`.
     - If any rollback step itself fails, continue attempting the remaining restorations and include `rollback_incomplete: true` + `unrestored_files: [...]` in the HTTP 503 error payload so the owner sees the exact state.
  8. **Optional Sync Kickoff (Route Layer Only)**:
     - After `commit_intake_batch` returns cleanly, if `trigger_sync=true` (and `UIS_GCS_BUCKET` set), the FastAPI route calls `begin_full_sync(background_tasks, started_by="owner")` (`sync.py:230-265`, matching documented `"owner" | "agent"` values).
     - If `begin_full_sync` returns a start timestamp string → update `intake_batch_runs.sync_started_at` (best-effort) and return `sync_started_at`.
     - If `begin_full_sync` returns `None` (a concurrent sync raced in after commit) → return HTTP 200 with `committed: true`, `sync_started_at: null`, `sync_skipped_reason: "sync_in_progress"`.

### 2.4 Intake API Endpoints (`src/api/routes/intake.py`, router prefix `/intake`, mounted in `ALL_ROUTERS` → served at `/api/intake/*`)

| Method & Route Path | Purpose | Status Codes |
|---|---|---|
| `POST /intake/batches` | Create an empty staging batch (JSON body optional: `{"target_month": "YYYY-MM" | null}`). Returns `{batch_id, target_month, expires_at, sync_allowed, files: []}`. | 201, 422 |
| `POST /intake/batches/{batch_id}/files` | Upload **1 file** (`multipart/form-data`, field `file`) to stay under Cloud Run 32 MiB HTTP/1 limit. Auto-classifies & returns updated batch state. | 200, 410, 413, 422 |
| `PATCH /intake/batches/{batch_id}/files/{file_id}` | Override `reader_key`, `role`, and/or `commit_filename` (strict basename + role pattern + extension check). | 200, 404, 410, 422 |
| `DELETE /intake/batches/{batch_id}/files/{file_id}` | Remove a staged file from the batch. | 200, 404, 410 |
| `POST /intake/batches/{batch_id}/validate` | Run full cross-file pre-flight validation (optional JSON body `{"target_month": "YYYY-MM"}`). Returns `PreflightReport`. | 200, 410, 422, 500 |
| `POST /intake/batches/{batch_id}/commit` | Commit all staged files atomically (`{"acknowledge_warnings": bool, "trigger_sync": bool, "target_month": "YYYY-MM" | null}`). Returns `{batch_id, committed_files, ttfund_imported, sync_started_at, sync_skipped_reason}`. | 200, 409, 410, 422, 503 |
| `GET /intake/latest` | Return latest committed `intake_batch_runs` record (or `{"latest": null}` when none exists). | 200, 500 |

- Error contract: Rule 12 (`api_error_response`, never 200 on failure).
- Money registry note: `/intake/*` and `/settings/sources/{reader}/freshness` are operational endpoints (not reporting-currency money endpoints), so **`test_money_registry_complete.py` counts must NOT be changed**. `PF-08` summary figures explicitly state `"currency": "CNY"` / `"raw_workbook"`.
- Health golden test note: pin `today` in `/settings/sources/health` golden/unit tests because `file_stale` now derives from `today - data_through`.

---

## 3. Part B — Per-Source Staleness Thresholds (`A4`)

### 3.1 Pure Domain Service (`src/services/source_freshness.py`)

`get_sources_freshness(db, settings, *, today=None) -> dict[str, SourceFreshness]`

**`data_through` Calculation (Fixes RSU / Gold / Insurance Blind Spot!):**
- `schwab`, `ibkr`, `cn_fund`: latest `transaction_date` or non-shadow/non-zero `snapshot_date` per `source_system` (existing logic).
- `financial_summary`: calendar month-end of latest `balance_sheet_monthly` row.
- **`rsu`, `gold`, `insurance`**: `rsu` stamps the sync date onto holdings (`rsu.yaml:30`), and `gold`/`insurance` fall back to file mtime. For these three, compute `data_through` as **`max(latest_transaction_date, latest_valid_upload_date)`** (from `transactions` and `source_upload_history` where `origin in ('upload', 'intake_batch')`). Never use sync-stamped holdings dates!
- **Fail-closed error handling**: Fix `_data_through_all` (`settings.py:789-813`) so DB query errors **raise** instead of returning `{}` (which previously faked `"unknown"` and silenced alerts!).

**Default Cadence Thresholds (Aligns with 15-Day Month-End Grace Window!):**

| Reader Key | Default `threshold_days` | Rationale |
|---|---|---|
| `schwab`, `ibkr`, `cn_fund`, `financial_summary`, `gold`, `rsu` | **`46`** | Month-end `11-30` + 31 days (`12-31`) + 15-day grace (`01-15`) → turns `stale` on `01-16` (`age_days = 47 > 46`), matching P10 overdue rule! |
| `insurance` | **`365`** | Annual policy review cadence |

**Complete State Matrix (Every Edge Case Defined):**

| Condition | `stale_status` | `file_stale` (compat field for `DataSourceManager.tsx:400`) | Raises Dashboard `data` Alert? |
|---|---|---|---|
| Reader `enabled == False` | `"disabled"` | `False` | **No** (even if old data exists) |
| `exempt == True` (user marked exempt) | `"exempt"` | `False` | **No** |
| Enabled, `data_through is None` (brand-new / empty DB) | `"unknown"` | `False` | **No** |
| Enabled, `age_days > threshold_days` | `"stale"` | `True` | **Yes** (unless deduplicated by `month_end_overdue`) |
| Enabled, `age_days >= int(threshold_days * 0.8)` | `"aging"` | `False` | **No** |
| Enabled, `age_days < int(threshold_days * 0.8)` | `"fresh"` | `False` | **No** |

### 3.2 API Changes (`src/api/routes/settings.py`)

1. **`GET /settings/sources`** (and **`PUT /settings/sources`** — pass `db` so pills NEVER flip to `"unknown"` after saving!): enrich each source item with `data_through`, `age_days`, `threshold_days`, `default_threshold_days`, `custom_threshold_days`, `freshness_exempt`, `stale_status`, and `file_stale` (`== (stale_status == "stale")`).
2. **`GET /settings/sources/health`**: replace hardcoded `_STALE_DAYS = 7` on file mtime with `get_sources_freshness()` while retaining `file_modified` as informational metadata.
3. **`PUT /settings/sources/{reader}/freshness`**:
   - Request body: `{"threshold_days": int | null, "exempt": bool}` (reject booleans-as-ints, strings, `< 1`, or `> 3650` with 422; unknown `reader` returns 404).
   - Persists to `source_freshness_settings` (`V233`) via `write_in_thread` + `mark_dirty()`.
   - Returns updated `SourceFreshness` object.

---

## 4. Part C — Complete `P10 (Workstreams E–H)`

### 4.1 Workstream E — Cash Flow Classification (`pages/CashFlowClassification.tsx`)
- **E1 (Orphans)**: Replace inline `<p>` warnings with design-system `<Notice>`; add "Orphaned only (N)" / "Show the N" filter toggle on Classified tab (`orphaned === true`); wire select-all on the filtered set to `handleBulkUntag` (with explicit copy noting current-page selection when >50 rows, or loading full orphaned list when filter active). Remove stale North Star run-rate file comment.
- **E2 (Visual alignment)**: Replace hand-rolled `ClassificationPill` (`borderRadius: 999`, `#6366f1`, warning yellow) with operations `<Pill>` using `--chart-1..5` tokens.

### 4.2 Workstream F — Risk Matrix (`pages/RiskMatrix.tsx`, `src/api/routes/data.py`, `docs/api-specs/risk-matrix.md`)
- Full API contract defined in companion **`docs/api-specs/risk-matrix.md`**:
  - `GET /risk/metrics`: returns `computed_at` (ISO-8601 UTC) and `field_basis` (`"measured" | "model" | null` — `null` whenever the corresponding metric value is `null`) on **every** return path. Normalize `computed_at` in `test_returns_golden.py` and register new keys.
  - `GET /risk/correlation`: returns `measured_pairs` (exact count of non-null off-diagonal pairs in the matrix, NOT `total - insufficient` which overcounts flat series!) and `stale_class_readers` (backend moves the 30-day rule out of `RiskMatrix.tsx:100-115` and maps each stale class via its latest snapshot `source_system` → `reader_key` + `reader_label` + `last_observed`).
- Frontend `RiskMatrix.tsx`: 1 plain summary sentence + 1 color legend + 1 closed `<Disclosure>` ("How this is measured") + clock `<Icon>` on stale classes with ≥1 measured cell + tooltip on **all** stale class labels (even 0-measured classes, naming the reader + link to `/data-sources`) + `LC` dot+`<InfoTip>` + render `computed_at` and `field_basis` from API.

### 4.3 Workstream G — Dashboard Action Center `data` Alerts (`alert_generator.py`, `DashboardCards.tsx`)
- Check #6 in `generate_alerts(db, failed)` (`category: "data"`, own `try/except` appending `"data"` to `failed`):
  1. **Overdue month-end**: emit 1 `medium` alert (`kind: "month_end_overdue"`, `link: "/data-sources#month-end"`) ONLY when a waiting month has `overdue == True` and `done < total`. Record the set of reader keys already flagged by its incomplete blockers.
  2. **Stale sources (`A4`)**: collect non-exempt enabled readers with `stale_status == "stale"` **excluding any reader already flagged by `month_end_overdue`** (zero duplicate alerts!). If ≥1 remains, emit 1 consolidated `medium` alert (`kind: "sources_stale"`, `link: "/data-sources#sources-table"`).
- Note on Dashboard's 6-alert cap (`DashboardCards.tsx`): ensure `data` alerts are not silently buried behind 6 low/medium alerts — either reserve 1 slot for `data` when present or surface a compact link when truncated.
- Frontend updates: add `'data'` to alert category union (`types.ts:679`), `'intake_batch'` to upload origin unions (`types.ts:1895, 1968`), `dashboard.tags.data` in EN/zh-CN locales, `DATA` Pill (`warning` tone) in `DashboardCards.tsx`, and `id="sources-table"` anchor on `DataSourceManager.tsx`.

### 4.4 Workstream H — zh-CN Parity & Glossary (`docs/i18n-glossary.md`, locales)
- Add glossary rows: `Financial Summary` → `Financial Summary` (owner-ruled 2026-12-04); mark new terms `月末数据`, `已核对的历史`, `经验估算`, `入库预检`, `过期阈值` with `⚠ needs owner ruling` (`docs/i18n-glossary.md:159` format).
- Run `./dev.sh smoke --lang zh` and visually verify EN + zh-CN pages.

---

## 5. Part D — Clear `B68` (All 5 Swallowed-Error / Baseline Bugs)

| # | Location | Fix | Tests / Callers Updated |
|---|---|---|---|
| 1 | `src/financial_analysis/metrics.py` (`calculate_portfolio_metrics` + Calmar block `:241`) | Remove broad `except Exception` at `:253-259` so DB/query errors propagate (keep legitimate `< 2 snapshots` insufficient-data return). For the optional Calmar block at `:241` (which `/risk/metrics` does NOT return), log a warning and return `calmar_ratio: None` with an explicit reason rather than crashing `/risk/metrics` over an unused field. Confirm only production caller `data.py:783` returns 500 via `api_error_response`. | DB error in `calculate_portfolio_metrics` → `/risk/metrics` returns 500; existing `test_metrics.py:141,163` stay green. |
| 2 | `src/api/routes/market_data.py` (`_load_auto_refresh_config`) | Replace hardcoded `settings.yaml` path (`:172`) with `settings_manager.load_settings()` (safely falls back to `settings.example.yaml` on fresh installs!). Return default ONLY when settings load cleanly without `market_data.auto_refresh`; on corrupt YAML / load error raise so `/market-data/refresh/schedule` returns 500. | Fresh install returns 200 default; corrupt YAML returns 500. |
| 3 | `src/api/routes/data.py` (`_performance_history`) | Remove silent `except Exception: continue` (`:588-590`) so a corrupt `balance_sheet_monthly` row returns 500 via `api_error_response`. | Corrupt BS row → `/performance/history` returns 500. |
| 4 | `src/api/routes/data.py` (`/dashboard/actions`) | Delete `/dashboard/actions` route, remove `core.ts:63` (`getDashboardActions`), remove `test_action_center.py` test for it and its 2 frontend test mocks. | `GET /api/dashboard/actions` returns 404. |
| 5 | `src/api/routes/data.py` (`/dashboard/kpi`) + `ux-command-center/src/services/api/types.ts` + `pages/Dashboard.tsx` | Add `snapshot_date: str | None` (`YYYY-MM-DD`, latest **holdings** date used for `net_worth`) to `GET /dashboard/kpi`, `types.ts:24-36`, and `ADDITIVE_KEYS` (golden contract). In `Dashboard.tsx`, sort `performanceHistory` by pure `YYYY-MM-DD` string comparison (never `new Date()`), compare **month prefixes**: filter to `p.name.slice(0, 7) < kpi.snapshot_date.slice(0, 7)` (since summary-workbook rows labelled `YYYY-MM-01` hold that month's month-end value, preventing `2026-12-01` from comparing against `2026-12-31`!), and take the latest remaining point (`null` → `"—"` when none or `kpi.snapshot_date` is null). | Unit tests: (a) live tail `2026-12-23` present → picks `2026-11-01`; (b) live tail missing → picks `2026-11-01` (not `2026-10-01`); (c) `2026-12-01` BS point vs `2026-12-31` KPI → picks `2026-11-01` (NOT `2026-12-01`); (d) only same-month point → `"—"`. |

---

## 6. Frontend Components & File-Size Budget (All ≤ 400 Lines)

Under `ux-command-center/components/intake/` (all registered in `i18n-converted-files.json`, Demo Mode `.money-value` compliant for any monetary figures in `PF-08`):
1. `intakeTypes.ts` — TypeScript contracts matching `/intake/*` and `A4` freshness fields.
2. `MonthEndIntakeDesk.tsx` — Unified drag-and-drop intake panel inside Data Sources `#month-end`, sequential 1-file-per-request upload, reader override, `sync_allowed` local guard, `410` expired-batch recovery.
3. `PreflightReportPanel.tsx` — Grouped Blocking Errors / Warnings (with explicit acknowledgement checkbox) / Passed & Summary rows, each naming File · Sheet/Row · Detail · Fix.
4. `SourceFreshnessPopover.tsx` — Inline threshold/exempt editor in `DataSourceManager.tsx` (`id="sources-table"`).
5. Refactored `CashFlowClassification.tsx` (`P10 E`), `RiskMatrix.tsx` (`P10 F1`), `DashboardCards.tsx` (`P10 G1`), `Dashboard.tsx` (`B68 #5`).

---

## 7. Implementation Split & Quality Gates

- **Batch 1C-1 (Backend)**: `V233` + `schema.sql` + `connector.py` + `src/storage/gcs.py` (`delete_source_from_gcs`) + `src/services/{source_storage,db_write,source_freshness}.py` + `src/services/intake/*` + `src/api/routes/intake.py` + `settings.py` `A4` + `P10 F2` (`risk-matrix.md`, `/risk/metrics`, `/risk/correlation`) + `P10 G1` (`alert_generator.py`) + `B68 #1–#5` backend + full pytest + golden updates.
- **Batch 1C-2 (Frontend)**: `src/services/api/intake.ts` + `components/intake/*` + `DataSourceManager.tsx` & `ReturnsInputs.tsx` + `P10 E/F1/G1/H` + `B68 #4–#5` frontend + Vitest + `tsc` 0 errors on Phase 1C files + Vite build.
- **Final Gate**: Full pytest, Vitest, `npm run build`, `bash scripts/verify.sh`, `--check-integrity --json` (24/24), `./dev.sh smoke` (EN + `--lang zh`), visual screenshot inspection, **Independent Opus Diff Review**, close `P13`/`P10`/`A4`/`B68` in `BACKLOG.md`, commit to private `main`.
