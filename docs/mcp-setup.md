# Huinsight MCP Server Setup Guide

Huinsight implements the open **Model Context Protocol (MCP `2025-03-26`)** over two transports:
- **Local `stdio`** (`python -m src.mcp`): runs directly against a local DuckDB copy with short-lived per-call connections that coexist cleanly with a running local API server.
- **Remote `Streamable HTTP`** (`POST /api/mcp`): stateless JSON-RPC 2.0 endpoint on your Huinsight deployment, protected by a dedicated bearer token (`UIS_MCP_TOKEN`) and read-only by default.

Every MCP tool and resource wraps Huinsight's authoritative domain services directly with zero recalculation. No client vendor lock-in is required — any MCP-compatible desktop app, CLI, or custom agent can connect using standard JSON configuration.

---

## Capabilities Summary

### Read-Only Tools (8)
| Tool | Description |
|---|---|
| `get_portfolio_overview` | Headline net worth, cost basis, unrealized/realized/lifetime P&L, allocation breakdown (with optional pending-trade overlay), and top active holdings (`CNY` or `USD`). |
| `get_monthly_check_snapshot` | Complete 5-section Monthly-Check Cockpit snapshot (readiness, freshness, ratios, D1 valuation, watch desk, required decisions queue). |
| `get_valuation_panel` | Authoritative D1 valuation panel (CSI 300/500/A500 & HSI percentiles, veto gates, DCA multipliers), configured anchors, and optional latest snapshots. |
| `get_ratio_management_status` | Emergency-fund investable denominator and all configured ratio group shares, bands, actions, and overlap warnings. |
| `get_watch_desk` | Obligations & deadlines, cash earmarks & liquid-cash reconciliation, asset theses, by-design deviation exemptions, valuation reviews, and deep-loss reviews. |
| `get_headline_drilldown` | Exact reconciliation drill-down for `lifetime_gain`, `unrealized_pnl`, or `xirr`. |
| `get_data_freshness` | Per-source data freshness statuses, month-end intake coverage status, and live price freshness. |
| `get_scenario_pack` | Renders a decision-oriented bilingual/dual-currency Markdown Scenario Pack (`monthly_check`, `quarterly_north_star`, `single_asset_decision`, `risk_verification`). |

### Read-Only Resources (6)
- `huinsight://portfolio/overview`
- `huinsight://monthly-check/latest`
- `huinsight://valuation/panel`
- `huinsight://ratio/status`
- `huinsight://watchers/summary`
- `huinsight://freshness/status`

### Draft-Only Strategy Proposal Tools (2)
- `list_strategy_proposals` (read-only, always enabled): lists staged draft proposal batches and items from V236 staging tables.
- `propose_strategy_changes` (draft-only staging): validates proposals against Huinsight's live domain validators, computes diffs (`create` / `update` / `duplicate_skip` / `conflict`), and stages them as `pending_review` drafts for human confirmation.
  - **Safety guarantee**: Neither `stdio` nor `Streamable HTTP` can ever modify live portfolio or strategy tables (`holdings`, `transactions`, `ratio_groups`, `valuation_anchors`, `obligations`, `cash_earmarks`, `asset_theses`, `deviation_exemptions`, etc.).
  - Remote HTTP disables `propose_strategy_changes` by default (`UIS_MCP_ALLOW_PROPOSALS=false`).

---

## Option 1: Local `stdio` Configuration

Add an entry to your MCP client's server configuration JSON. Pass `--read-only` to disable even draft proposal staging, or omit it to allow staging `pending_review` drafts locally.

Include both `"cwd"` and `"env": {"PYTHONPATH": "/path/to/repo"}` so clients that launch subprocesses outside the repository root still resolve `src.mcp`, `config/settings.yaml`, and `VERSION`:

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

### Local `stdio` CLI Flags & Environment Variables
- `--db PATH`: path to an existing DuckDB file (falls back to `UIS_DB_PATH`, then `<repo>/data/unified.duckdb`). Refuses to start if the file does not exist (never auto-creates an empty database).
- `--read-only` (or `UIS_MCP_READ_ONLY=1`): hides `propose_strategy_changes` from `tools/list` and rejects calls to it with JSON-RPC error `-32003`.

---

## Option 2: Remote `Streamable HTTP` Configuration

Connect to the exact `/api/mcp` endpoint **without a trailing slash** (`/api/mcp/` is rejected by token-scoping middleware):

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

For local development servers without `UIS_AUTH_TOKEN` set, `/mcp` and `/api/mcp` are both available. When `UIS_AUTH_TOKEN` or `UIS_GCS_BUCKET` is set (production / Cloud Run), only `/api/mcp` is mounted.

### Server Environment Variables
| Variable | Default | Purpose |
|---|---|---|
| `UIS_MCP_TOKEN` | unset | Dedicated bearer token scoped **strictly** to exact `/mcp` and `/api/mcp`. Must be at least **32 characters** and different from `UIS_AUTH_TOKEN`. When authentication is on (`UIS_AUTH_TOKEN` or `UIS_GCS_BUCKET` set), a missing, short or copied value turns the endpoint off with HTTP `503` (`MCP_TOKEN_NOT_CONFIGURED`). |
| `UIS_MCP_ALLOW_PROPOSALS` | `false` | Set to `true` (or `1` / `yes`) to enable draft-only `propose_strategy_changes` over remote HTTP. When `false`, the tool is omitted from `tools/list` and direct calls return JSON-RPC `-32003`. |
| `UIS_DB_PATH` | `data/unified.duckdb` | Path to the DuckDB database file. |

---

## Security & Safety Guarantees

1. **Strict Token Scoping**: `UIS_MCP_TOKEN` is accepted ONLY on exact `/mcp` and `/api/mcp` paths. Presenting it to `/api/dashboard/kpi`, `/api/settings`, `/api/watchers/obligations`, `/api/export/ai-context`, `/api/agent/sync/start`, or `/api/mcp/` returns `401 Unauthorized` when authentication is enabled.
2. **No Login-Password Fallback (since 0.8.1)**: with authentication on, the MCP endpoint accepts `UIS_MCP_TOKEN` and nothing else. The login password and the session token from the login page get `401`; without a usable `UIS_MCP_TOKEN` every request gets `503`. In local development without authentication, a token shorter than 32 characters gets `401` instead of open access.
3. **Zero Live Table Mutations**: `propose_strategy_changes` writes strictly to V236 staging tables (`strategy_proposal_batches` and `strategy_proposal_items`) with bounded caps (max 50 items/batch, 256 KiB payload, max 50 `pending_review` batches, newest 200 discarded or undone batches retained; applied batches are always kept so they can be undone).
4. **Stateless POST-Only HTTP**: `POST /api/mcp` handles JSON-RPC 2.0 requests, batches (up to 20 items, at most 5 of them `tools/call`), and notifications (`202 Accepted`). `GET` and `DELETE` return `405 Method Not Allowed` with `Allow: POST`.
5. **Origin Check**: a request with an `Origin` header (sent by browsers) must come from `localhost`, `127.0.0.1`, `[::1]` or an origin listed in `UIS_ALLOWED_ORIGIN`, otherwise it gets `403`. Desktop and command-line clients send no `Origin` and are not affected.

---

## Troubleshooting

- **JSON-RPC `-32003` (`proposals_disabled_in_readonly_mode`)**: The server is running in read-only mode (`--read-only` on stdio or `UIS_MCP_ALLOW_PROPOSALS=false` on HTTP). Enable proposals only if you intend to stage `pending_review` drafts.
- **JSON-RPC `-32001` (`database_temporarily_busy`)**: Another process or sync job is briefly holding a DuckDB write lock. Retry the call after a short pause.
- **`ModuleNotFoundError: No module named 'src'` on stdio**: Ensure `"cwd"` is set to the repository root and `"PYTHONPATH"` includes the repository root in your client config.
- **`401 Unauthorized` on remote HTTP**: Confirm the URL ends in exact `/api/mcp` (no trailing slash), the `Authorization: Bearer ...` header matches `UIS_MCP_TOKEN`, and `UIS_MCP_TOKEN` is at least 32 characters long.
- **`503` with `MCP_TOKEN_NOT_CONFIGURED`**: The server requires authentication but has no usable `UIS_MCP_TOKEN`. Create one with `openssl rand -base64 48 | tr -d '\n'`, store it on the server (Secret Manager on Cloud Run), redeploy, and use the same value in your client.
- **`403` with `ORIGIN_NOT_ALLOWED`**: You are using a browser-based MCP client. Add its origin to `UIS_ALLOWED_ORIGIN`.
- **JSON-RPC `-32600` with `ERR_MCP_BATCH_TOOL_CALL_LIMIT`**: The batch holds more than 5 `tools/call` messages. Split it.
- **Database file not found on stdio**: Verify `--db` points to an existing `.duckdb` file; `src.mcp` intentionally refuses to auto-create an empty database.
