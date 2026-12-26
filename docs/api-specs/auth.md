# API Spec: Authentication

Huinsight is a single-user application. This document describes the implemented
password and bearer-token flow; it does not define GitHub access or Cloud Run IAM.
Production serves API routes under `/api`; local development also serves unprefixed
routes only when neither `UIS_GCS_BUCKET` nor `UIS_AUTH_TOKEN` is set.

## Credential setup and storage

- On first startup, `src/api/main.py` seeds the single `auth_credentials` row (`id=1`).
  It hashes `UIS_AUTH_TOKEN` with bcrypt, or generates a one-time password and writes
  it to the startup log if the variable is absent. An existing row is never replaced
  by a later environment-variable change.
- `auth_credentials` stores `password_hash`, `token_version` (initially `1`), and
  `updated_at` in DuckDB. The raw password is not stored in that table.
- Startup loads the hash and version into `src/api/auth_cache.py`. Login and bearer
  validation use that in-memory cache rather than opening DuckDB connections while
  a sync may hold a write connection. Password change and global logout update the
  database and refresh the cache immediately. This assumes one serving process;
  the Cloud Run deployment sets `--max-instances=1`.
- `UIS_AUTH_TOKEN` is also the middleware's auth-enabled switch. If it is unset,
  the middleware allows all requests, even if a credential row exists. Set it for
  any reachable deployment. In Cloud Run it comes from GCP Secret Manager.

## `POST /api/auth/login`

Unauthenticated. Request: `{ "password": "string" }`, at most 4 KiB.

- `200`: `{ "token": "<password>.<token_version>" }` after bcrypt verification.
  This is a password-bearing token, not a random or signed session token. It has
  no separate expiry; it remains valid until the password or version changes.
- `401`: `{ "detail": "Invalid password" }`.
- `429`: `{ "error": { "code": "TOO_MANY_LOGIN_ATTEMPTS", "message": ... } }` with
  `Retry-After` in seconds. One client may fail 10 times in 60 seconds
  (`src/api/login_limiter.py`). The password is not checked while the limit is active,
  and a successful login clears the count. A client is an IPv4 address or an IPv6 /64;
  on Cloud Run it is the last `X-Forwarded-For` entry, the one Google adds. At most
  1,024 clients are tracked, in memory.
- `503`: auth is not configured or its stored hash is corrupt.

The frontend stores the returned token in `localStorage` under `uis-auth-token`.
`authFetch` sends it as `Authorization: Bearer <token>` on API requests and clears
local storage on a `401` response. Local logout removes only that browser's token;
it does not revoke tokens held by other browsers.

## Request guard

`RequestGuardMiddleware` (`src/api/middleware/request_guard.py`) is the outermost
middleware. It runs before authentication and before any code reads the body.
Refusals use `{ "error": { "code", "message" } }`.

- **Body size** → `413 PAYLOAD_TOO_LARGE`. `Content-Length` is checked first, then the
  bytes are counted while they arrive, so a chunked request cannot pass the limit.

  | Route (with or without `/api`) | Limit |
  |---|---|
  | `/auth/login` | 4 KiB |
  | `/mcp` | 256 KiB |
  | `/memo-import/propose-json` | 512 KiB |
  | `/memo-import/parse` | 2 MiB |
  | File uploads: `/settings/sources/upload/{reader}`, `/settings/import-adapters/{key}/upload`, `/intake/batches/{id}/files`, `/performance/ttfund-cli-import` | 30 MiB |
  | Everything else | 1 MiB |

- **Host** → `400 HOST_NOT_ALLOWED`. Accepted: `localhost`, `127.0.0.1`, `[::1]`,
  `testserver`, `*.run.app`, and the host names in `UIS_ALLOWED_ORIGIN` and
  `UIS_SCHEDULER_AUDIENCE`. This stops DNS rebinding, where a web page points its own
  name at your machine. To open the app under a custom domain or a LAN address, add
  that origin to `UIS_ALLOWED_ORIGIN`.
- **Origin** → `403 ORIGIN_NOT_ALLOWED`. Checked on `POST`, `PUT`, `PATCH` and `DELETE`,
  and on every method of `/mcp`. Accepted: loopback on any port, the origins in
  `UIS_ALLOWED_ORIGIN` (comma-separated; `*` is ignored), and, except on `/mcp`, an
  `https` origin equal to the request's own host, because a Cloud Run service has two
  URL forms. A request without `Origin` is not from a browser page and passes.

CORS uses the same list (`src/api/allowed_origins.py`). When `UIS_ALLOWED_ORIGIN` is
unset, only the local development addresses on ports 5003 and 8008 are allowed.

## Request validation and exemptions

`BearerTokenMiddleware` compares the version in a bearer token with the cached
version and checks the password part against the cached bcrypt hash. Missing or
invalid credentials return `401` with `WWW-Authenticate: Bearer`.

bcrypt checks run on their own two threads (`src/api/bcrypt_pool.py`), never on the
event loop. A token that passed is remembered for 5 minutes, at most 64 tokens
(`src/api/token_cache.py`). The cache key binds the stored hash, the token version and
an HMAC of the token under a random per-process key, so a password change or global
logout invalidates every entry at once, and no token is kept in memory. A failed check
is never remembered.

`/api/mcp` accepts only `UIS_MCP_TOKEN`, never the password or a session token
(`mcp-and-scenario-packs.md` A6).

When auth is enabled, these requests bypass bearer validation:

- `OPTIONS` requests; `GET /health` and `GET /health/deep`.
- `POST /api/auth/login`.
- Non-`/api/` GET requests for the SPA shell and static assets. API routers are
  mounted only under `/api` when auth or GCS mode is enabled.
- `GET /api/sync/stream` with a valid stream ticket (see below).

`POST /api/settings/sources/fetch/{reader}` also accepts a Google-signed OIDC ID
token from the configured Cloud Scheduler service account. The middleware verifies
its audience, service-account email, and signature; otherwise it falls back to
normal password-bearer validation. This exception applies only to that fetch path.

## `GET /api/auth/validate`

Requires a valid bearer token. Returns `200 { "ok": true }`; invalid or missing
tokens receive the middleware's `401` response. The current frontend does not
call this endpoint on page load: it initially treats a locally stored token as
present, and an API `401` clears it.

## `POST /api/auth/change-password`

Requires a valid bearer token and
`{ "current_password": "string", "new_password": "string" }`.
The endpoint verifies the current password, bcrypt-hashes the new one, increments
`token_version`, refreshes the cache, and returns
`200 { "token": "<new_password>.<new_version>" }`. Earlier tokens are invalid.
An incorrect current password returns `401`; a new password containing `.`
returns `400` because `.` separates the token version. The backend does not
enforce a minimum password length.

## `POST /api/auth/logout-all`

Requires a valid bearer token. Increments `token_version`, refreshes the cache,
and returns `200 { "ok": true }`. This invalidates previously issued tokens,
including the caller's. It does not change the password; a new login can issue
a token with the new version.

## Sync log SSE ticket

Native `EventSource` cannot send the bearer header. The frontend first calls
`POST /api/sync/stream-ticket` with its normal bearer token and receives
`{ "ticket": "<random-ticket>" }`. It then connects to
`GET /api/sync/stream?ticket=<random-ticket>`. Tickets are generated with
`secrets.token_urlsafe(32)`, kept in memory, valid only for this stream, and
reusable for 10 minutes so EventSource can reconnect. `?token=<password>` is
not accepted. The in-memory store also assumes a single serving process.

## Schema

```sql
CREATE TABLE IF NOT EXISTS auth_credentials (
    id INTEGER PRIMARY KEY DEFAULT 1,
    password_hash VARCHAR NOT NULL,
    token_version INTEGER NOT NULL DEFAULT 1,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```
