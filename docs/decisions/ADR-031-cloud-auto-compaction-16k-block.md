# ADR-031: Automatic Lossless Compaction of the Cloud DB into 16 KiB Blocks

**Date:** 2026-12-25
**Status:** Accepted
**Deciders:** Owner, Claude Code (implementation)

---

## Context

The cloud DB grows by about 3.5 MiB a day while the data in it barely changes, so it needed a manual,
owner-approved compaction about every 10 days (2026-12-17 and 2026-12-24). The 2026-12-25 audit found why:

- DuckDB allocates whole blocks, 256 KiB each by default. Each small table and each index takes at least one,
  and every sync touches 17–20 tables. About 8.5 MiB of data filled more than 60 MiB.
- DuckDB never reclaims dead rows in a table that has an index, so only a full EXPORT → IMPORT shrinks the file.

With 16 KiB blocks the audit's synthetic copy of the schema was about 80% smaller and grew about 90% more
slowly: an estimated 9–13 MiB after compaction and two or three compactions a year.

`AGENTS.md` Rule 6 requires owner approval for every production DB change, so running this unattended needs an
authorization with fixed limits. It also needs a safe write path. Until now `src/storage/gcs.py` read the
object's generation just before uploading and, on a mismatch, read it again and overwrote: two instances could
silently replace each other's data.

---

## Decision

### 1. The authorization (the owner, 2026-12-25, standing)

Cloud Run may compact its own DB at a cold start without asking, **only** when all of this holds:

- **Storage layout only.** Same tables, columns, constraints, indexes, sequences and views, and in every table
  the same row count and row hashes. The one row that differs is the bookkeeping row
  `sync_state.last_auto_compact_at`, written after the proof.
- **The generation lock (section 2) is in place.**
- **Trigger:** the downloaded file is larger than 64 MiB and the last automatic compaction is at least 7 days old.

Anything else that changes production data still follows the Rule 6 protocol. This does not cover schema
changes, deleting rows, dropping tables, or `maint_db.py --compact-cloud`.

### 2. Generation lock (`src/storage/gcs.py`, `src/storage/gcs_flush.py`)

- The download records the generation it read. Each upload of `db/unified.duckdb` is conditional on that
  generation (`if_generation_match`) and moves it forward. With no object in the bucket it is 0 (create only).
- On a mismatch the canonical DB is left alone. The local file is saved to
  `backups/conflict/<timestamp>_unified.duckdb.gz` and `GCSGenerationConflictError` is raised. Pruning keeps
  these copies like named snapshots (180 days).
- The flush records `GCS_GENERATION_CONFLICT`, `_flushed_seq` does not advance, and `/health/deep` reports
  `degraded` with that code only. The instance cannot recover by itself: it saves one more conflict copy per new
  batch of writes until it restarts and reads the current DB. Merging a conflict copy is manual.

### 3. Compaction (`src/database/compaction.py`)

- The new file is created with `default_block_size=16384`. DuckDB stores that in the file, so later connections
  need no option. `DatabaseConnector` keeps the DuckDB default: a new or demo DB at 16 KiB can be under the 1 MB
  startup guard.
- `verify_equivalent` compares the table set, the catalog, and for each table the row count plus an
  order-independent hash of all rows (XOR and sum). Any difference or error deletes the new file, raises
  `RuntimeError` and leaves the original as it was. It replaces a row count of three tables that read an error as 0.

### 4. Cold start (`src/storage/auto_compact.py`, called from the lifespan in `src/api/main.py`)

After the download and before the first connection, when no request and no other connection exists:

1. A **child process** works on a copy: named snapshot `auto-pre-compact` → compaction (512 MB, one thread) →
   size check (at least 1 MiB and smaller than before) → cooldown stamp → upload conditional on the generation
   that was downloaded.
2. Only after GCS has accepted the upload does the parent swap the file in.
3. **Hard limit: 90 seconds**, then the child is killed. A thread could not be stopped. Cloud Run's default
   startup probe, which this service uses, allows 240 seconds.
4. **Any failure starts the service on the original file**, unchanged, with one structured log line
   (`"event": "auto_compact"`).
5. If the upload was refused or its outcome is unknown, the instance downloads the current DB again and starts on
   that.
6. An attempt that did not succeed is not repeated for 24 hours (the snapshot dates it). Otherwise every cold
   start would repeat it and leave another snapshot.

**Off switch:** `UIS_AUTO_COMPACT_ENABLED=0`. `UIS_AUTO_COMPACT_THRESHOLD_MB` changes the threshold. A value set
with `gcloud run services update` lasts until the next deploy, because `deploy.yml` uses `--set-env-vars`; for a
permanent change edit that line.

### 5. Limits that assumed 256 KiB blocks

`maint_db.py --pull-cloud` accepts a file from 1 MiB (was 10 MiB, which would refuse a healthy compacted DB); the
checks on holdings, required tables and schema version stay. `ops_check.py` warns above 40 MiB and fails above
80 MiB (was 100 and 150).

---

## Consequences

**Positive:**
- No manual compaction every 10 days, and smaller downloads, backups and object versions.
- A lost update between two instances is now visible and recoverable instead of silent.

**Negative / Trade-offs:**
- The cold start that compacts takes longer, by at most 90 seconds plus one download.
- During a deploy the old and the new instance overlap. If the old one still has unsaved writes when the new one
  uploads, those writes go to a conflict copy. Before, one side silently overwrote the other.
- `maint_db.py --compact-cloud` still uploads without a generation check, so it needs a quiet window as before.

**Reversible:** compacting once more with `block_size=262144` restores the old layout, and
`backups/named/*_auto-pre-compact_*` holds the DB from before each run.

---

## Alternatives Considered

| Alternative | Reason Not Chosen |
|-------------|------------------|
| Compact at the end of a sync | About 25 places open the DB directly; an open connection could keep writing to the replaced file |
| Compact in a thread with a time limit | A thread cannot be killed: a late upload could replace the DB under the running service |
| 16 KiB blocks for every DB | A new or demo DB can fall under the 1 MB startup guard |
| `COPY FROM DATABASE` | Fails on the `trade_logs` → `transactions` foreign key |
| Keep compacting by hand with 16 KiB blocks | Works, but still depends on someone noticing the size |

---

## References

- Authorization and audit: task `T-261225-04` / `T-261225-08`, 2026-12-25
- [ADR-006](ADR-006-gcs-cloud-persistence-topology.md) (GCS persistence),
  [ADR-021](ADR-021-single-production-cloud-mirror.md) (pull-cloud),
  [2026-05-05-duckdb-size-management.md](2026-05-05-duckdb-size-management.md)
- Cloud Run startup probe defaults: https://docs.cloud.google.com/run/docs/configuring/healthchecks
