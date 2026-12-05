# API Spec: Agent-started sync

> Feature: a coding agent can start a full cloud sync and read its status with its own token, and nothing else
> Status: Implemented (on `main` 2026-11-14; not deployed until the secret exists)
> Last Updated: 2026-11-14

Backlog item A1. Approved by the owner on 2026-11-14 with two conditions: the number of agent-started
syncs is capped (DB writes and bucket versions must not surge), and the token can do **only** two
things — start a sync and read sync status.

---

## Section A: API Contract

### Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/agent/sync/start` | Start a full sync (all enabled sources). Capped. |
| GET | `/api/agent/sync/status` | Whether a sync is running, how the last one ended, and how much of the cap is used. |

Both are also mounted without the `/api` prefix, like every other router (`/agent/sync/...`).

### Authentication

- Header: `X-UIS-Agent-Token: <token>`. The owner's `Authorization: Bearer <password>.<version>`
  is **not** accepted on these two paths, and the agent token is **not** accepted anywhere else.
- The token is the value of the `UIS_AGENT_TOKEN` environment variable (Secret Manager secret
  `UIS_AGENT_TOKEN`, mounted by the deploy). Compared with `hmac.compare_digest`.
- **Fail closed:** if `UIS_AGENT_TOKEN` is unset, empty or shorter than 32 characters, both
  endpoints return 404 for every caller (the feature does not exist on that deployment). This is
  also the local default: `./dev.sh start` does not set it.
- Wrong or missing token → 401 `{"detail": "Unauthorized"}`.
- The agent token never authenticates any other path or method. A request to any other path that
  carries only `X-UIS-Agent-Token` is handled exactly as a request with no credentials.

### POST /api/agent/sync/start

No request body. Per-reader sync is not offered.

```typescript
// 202
interface AgentSyncStarted {
  status: "started";
  started_at: string;          // ISO, server local time (same clock as GET /sync/status)
  agent_starts_last_24h: number; // including this one
  cap: number;                 // AGENT_SYNC_CAP_PER_24H
}
```

| Status | When | Body |
|--------|------|------|
| 202 | Sync started | `AgentSyncStarted` |
| 401 | Bad or missing token | `{"detail": "Unauthorized"}` |
| 404 | Feature disabled (no token configured) | `{"detail": "Not Found"}` |
| 409 | A sync is already running, whoever started it | `{"error": {"code": "ERR_SYNC_RUNNING", "message": ..., "started_at": ..., "started_by": "owner" \| "agent"}}` |
| 429 | Cap reached | `{"error": {"code": "ERR_AGENT_SYNC_CAP", "message": ..., "cap": 2, "next_allowed_at": "<ISO>"}}` plus `Retry-After` in seconds |
| 503 | The database looks wrong, or the check itself could not run (see "Safety") | `{"error": {"code": "ERR_DB_SUSPECT", "message": ...}}` |

### GET /api/agent/sync/status

```typescript
interface AgentSyncStatus {
  running: boolean;
  started_at: string | null;        // of the running sync
  started_by: "owner" | "agent" | null;
  last_run: {
    started_by: "owner" | "agent" | "unknown";  // "unknown" for runs recorded before this feature
    finished_at: string | null;
    success: boolean | null;        // null when the outcome was not recorded
    warning_count: number | null;
    error_count: number | null;
    integrity_passed: number | null;
    integrity_total: number | null;
    net_worth_moved_over_5pct: boolean | null;  // AGENTS.md Rule 18 trigger; a flag, never the amount
  } | null;                         // null when no sync has ever been recorded
  agent_starts_last_24h: number;
  cap: number;
  next_allowed_at: string | null;   // null when a start is allowed now
}
```

The response carries **no** holdings, amounts, asset names, log lines or file names. `null` means
"not recorded"; it is never replaced by `0` or `false`.

| Status | When |
|--------|------|
| 200 | `AgentSyncStatus` |
| 503 | The record cannot be read right now: `{"error": {"code": "ERR_DB_BUSY"}}` with `Retry-After: 30`. Never a 200 with invented values. While a sync runs in this process the last successful read is served instead (the running sync holds the write connection). |

How `last_run` is derived (as built):
- Outcome fields come from the newest `sync_audit_reports` row with `report_type='sync'`; `finished_at`
  is that row's `created_at` (written near the end of the sync, in P8).
- `started_by` comes from the first `sync_metrics_log` row (`trigger` in `sync`, `agent`) recorded at or
  after that audit row: `agent` → agent, `sync` → owner, no such row → unknown (runs before 2026-11-08).
- `success` = no step that is both critical and failed; `error_count` = failed steps; both `null` for
  legacy rows without steps. `integrity_*` are `null` when the gate did not run.
  `net_worth_moved_over_5pct` is `null` when both recorded net worths are 0 (the diff's failure fallback).

---

## Section B: Key Behaviours

- **Cap.** `AGENT_SYNC_CAP_PER_24H = 2` (a module constant, not a setting, so it cannot be raised
  through the app). A start is refused with 429 when two agent-started syncs began in the previous
  24 hours. The window is rolling. The owner's own "Sync all files" button is not capped and does
  not count toward the cap.
- **Persisted times are end times.** The persisted count uses when a sync was recorded, so after a
  restart the window runs slightly longer than 24 hours (the safe direction). The design assumes one
  Cloud Run instance (`--max-instances=1`).
- **The cap survives a restart.** Cloud Run instances restart often, so an in-memory counter alone
  is not enough. The count is the larger of (a) agent starts recorded in memory by this process and
  (b) agent-started runs in the persisted sync record within the window. Every agent start is
  recorded in the persisted sync record with who started it — reuse the existing record written by
  the sync (`record_sync_metrics(..., trigger=...)`), passing `trigger="agent"`; do not add a table
  unless the existing record cannot carry it. A start that fails before the sync records anything
  still counts in memory.
- **One sync at a time.** The existing `_sync_running` guard in `src/api/routes/sync.py` is shared:
  an agent start while the owner's sync runs gets 409, and the owner's button gets its existing 409
  while an agent sync runs. `GET /sync/status` (owner) gains `started_by`.
- **Same pipeline.** The agent start calls the same background function as `POST /sync/start`
  (`run_sync_background`): same GCS-flush suppression, same post-sync flush, same integrity gate.
  No sync logic is copied.
- **Safety (CLAUDE.md, Database Safety rule 1).** Before starting, check the database the way the
  rule states: file larger than 1 MB and `SELECT COUNT(*) FROM holdings` at least 600, through the
  read-only connection. If either fails, return 503 `ERR_DB_SUSPECT` and do not start.
- **Audit.** Each accepted or refused agent start writes one WARNING log line
  (`AGENT_SYNC start accepted|refused reason=<code>`), never including the token. Who started a
  run is stored in `sync_metrics_log.trigger`. Showing it on the Sync History page is a follow-up
  (BACKLOG A8): that page reads `sync_audit_reports`, which has no trigger column.
- **No other surface.** No UI is added. The agent token is not shown, set or rotated from the app.

### What an agent may do with it

Start a sync after a deploy or a source upload when the work in hand needs fresh data, then poll
`status` (no faster than every 30 seconds) until `running` is false, and stop for the owner if
`success` is false, `error_count > 0`, an integrity check failed, or `net_worth_moved_over_5pct`
is true. Reaching the cap is not an error to route around: wait, or ask the owner to click.

---

## Section C: Setup (one time, by the owner)

The deploy mounts the secret, so the secret must exist **before** the first deploy that carries
this feature, or the deploy fails.

```bash
openssl rand -base64 48 | tr -d '\n' | gcloud secrets create UIS_AGENT_TOKEN --project "$GCP_PROJECT" --data-file=-
```

The Cloud Run service account needs `roles/secretmanager.secretAccessor` on it (same as the other
secrets; `deploy/` setup script updated). To revoke: disable the secret version and redeploy, or
delete the secret and remove the mount. Rotating it does not affect the owner's login.

---

## Section D: Tests (acceptance)

1. Feature disabled (no env var, empty, or 31 characters): both paths 404, with and without a header.
2. Wrong token 401; right token 202 / 200.
3. The agent token on `GET /api/dashboard/kpi`, `POST /api/sync/start`, `POST /api/settings/llm`,
   `POST /api/auth/change-password` and `GET /api/sync/stream` → 401 in every case.
4. The owner bearer token on the two agent paths → 401.
5. Third start within 24 hours → 429 with `next_allowed_at` equal to the first start plus 24 hours;
   allowed again once the window has passed (inject the clock).
6. Cap counted from the persisted record after the in-memory counter is cleared (simulated restart).
7. Start while a sync is running → 409 with `started_by`; nothing is counted.
8. Suspect database (under 600 holdings rows) → 503, nothing started, nothing counted.
9. Status never contains amounts or names: the response keys are exactly those in the interface.
10. The owner's `POST /sync/start` is unaffected by the cap and does not increase the agent count.
11. `/agent/sync/*` is reachable with and without the `/api` prefix.
