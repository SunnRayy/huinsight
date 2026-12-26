# Returns owner actions

Status: implemented 2026-11-09 (P&L audit follow-up). Router: `src/api/routes/returns_owner.py`,
mounted unprefixed (local) and under `/api` (Cloud Run). UI: the Data Sources page,
"Investment returns: missing data and corrections" (`components/settings/ReturnsInputs.tsx`,
anchor `#returns-inputs`). Performance → Returns only reports, with a banner linking there
when something is waiting.

`GET /performance/returns-inputs` gives the card's state:
`{"coverage": <coverage_status>, "corrections": int|null}`. `corrections` counts the
locked-month records that the uploaded funding workbook would change. It is cached per
workbook file (mtime, size) and per frozen-flows pin, since reading the workbook takes about 0.6 s.

Every write appends a `sync_metrics_log` row (`trigger` names the action, `note` is JSON) and
re-derives coverage with `extend_flow_coverage`.

## Re-review the frozen history

The flows up to `frozen_coverage_end` are immutable to the sync. After the owner corrects them
in the funding workbook (`TWR外部现金流`) and syncs, these endpoints replace them.

`GET /performance/twr-rereview` (read-only)

```json
{"available": true, "frozen_end": "2026-08-31", "workbook": "funding_transactions.xlsx",
 "workbook_sha256": "…", "changes": [{"flow_id": "…", "change": "changed",
 "fields": ["amount_cny", "original_amount", "evidence_status"], "event_date": "2026-03-15",
 "source": "RSU", "before_cny": 0.0, "after_cny": 0.0, "before_native": 0.0, "after_native": 0.0,
 "before_status": "…", "after_status": "…"}], "evidence_text_changes": 0, "net_change_cny": 0.0,
 "history_changed_since_review": true, "needs_review": true}
```

`available: false` carries `reason`: `no_frozen_history` | `workbook_missing` | `twr_tabs_missing`.
A change is economic (date, CNY and native amount to the cent, currency, FX, source, kind,
evidence status). Evidence or date-basis text alone is counted in `evidence_text_changes`.

`POST /performance/twr-rereview` with body `{"reviewer": str(1..100), "evidence_ref": str(1..500)}`.
In one transaction, it archives the stored non-automatic rows on or before the frozen end to
`investment_external_flows_archive` and writes the workbook rows. It then re-pins
`frozen_flows_sha256`, `frozen_valuation_sha256` and `valuation_identity_sha256` and clears
`history_changed_since_review`. After that it re-derives later months, records
`investment_twr_reviews` for the new input fingerprint, and logs `trigger = twr_rereview`.

```json
{"status": "ok", "archived_rows": 0, "written_rows": 0, "changes": [], "coverage": {},
 "input_fingerprint": "…", "sync_log_id": 1}
```

The request is refused with 422 `{"error": {"code": "ERR_TWR_REREVIEW_REFUSED", "message": …}}`
when the history is not frozen yet, a field is blank, or the workbook is invalid.

## TTFund coverage

The CN gate passes a month once TTFund activity is known through its end. The web-list paste
proves activity only up to its last event, so a month with no trades needs a coverage record
(`cn_platform_coverage`, V205). A record counts only if it joins the evidence before it, with no gap.

`POST /performance/ttfund-cli-import` (multipart `file`, ≤ 5 MB): a
`huinsight.ttfund_cli_pull.v1` JSON from `scripts/ttfund_pull.py`, which runs the read-only
`ttskill invoke TRADE_QUERY --action trade_list` for `tradeType` `all` (required) and `hqb`.
Trades dated after the last web-list event become `cn_platform_events`. The queried range is
recorded with `basis = cli_pull` (sourced). Logged as `trigger = ttfund_cli_import`.

```json
{"coverage_id": 1, "covered_from": "2026-09-12", "covered_to": "2026-11-09", "trades_in_range": 0,
 "already_in_web_list": 0, "imported_events": 0, "coverage": {}, "sync_log_id": 2}
```

`POST /performance/ttfund-attestation` with body
`{"covered_from": date, "covered_to": date, "note": str(1..500)}`. The fallback when no pull is
possible: `basis = owner_attestation` (attested, no events). `covered_to` must be before today.
Logged as `trigger = ttfund_attestation`.

Both return 422 `ERR_TTFUND_*_REFUSED` with the reason for an invalid export or attestation.

## Additive fields elsewhere

- `GET /performance/returns` → `locked_history_corrections` (same count as above). The
  Returns tab shows its Data Sources banner when this is > 0 or when TTFund months block.
- `GET /performance/returns` → `coverage_status.cn_coverage = {"through": date|null, "records":
  [{"from", "to", "basis": "cli_pull"|"owner_attestation", "recorded_at"}]}`. The Returns tab
  shows a chip per record: sourced or attested.
- `GET /performance/summary` → `fx_effect_cny` (all-time only, else null). This is the lifetime
  bridge's FX line, `usd_flow_fx_effect`: Returns flows at their dated rate minus the same
  flows at today's rate. **Removed 2026-11-22** (Program DCY WS-5b-2, `field-renames-cny.md` A3
  row 6): superseded by `fx_effect` (`fx-effect.md` A6); `usd_flow_fx_effect` remains for the
  bridge and the fx-effect reconciliation.
- `GET /performance/gains` → `xirr_under_one_year` (bool). The first money in is under 365 days
  before the valuation day. The XIRR is still annualized, and the UI tags it "持有期不足一年".

## Month-end data (P10, 2026-12-04)

Status: accepted 2026-12-04 (plan `docs/plans/2026-12-04-data-completeness-ux.md` §8; owner questions
answered: "Month-end data", TTFund to month-end clears the CN Funds file, overdue after 15 days).
Read-only. It explains the month gate that `extend_flow_coverage` already applies; it never changes it,
except for the two rule changes at the end of this section.

`coverage_status` (served as `GET /performance/returns` → `coverage_status` and
`GET /performance/returns-inputs` → `coverage`) gains `month_end`:

```json
{"month_end": {
  "reviewed_through": "2026-08-31",
  "included_through": "2026-10-31",
  "months": [
    {"month": "2026-07", "end": "2026-07-31", "state": "reviewed"},
    {"month": "2026-09", "end": "2026-09-30", "state": "included"},
    {"month": "2026-11", "end": "2026-11-30", "state": "waiting", "overdue": false,
     "overdue_after": "2026-12-15", "done": 3, "total": 4,
     "inputs": [
       {"code": "fs_row", "done": true, "latest_date": "2026-11-01", "needed_through": "2026-11-30",
        "action": "upload_reader:financial_summary"},
       {"code": "ttfund", "done": false, "latest_date": "2026-11-09", "needed_through": "2026-11-30",
        "action": "ttfund_export"},
       {"code": "source", "source": "Schwab", "source_system": "Schwab_CSV", "done": true,
        "latest_date": "2026-12-01", "needed_through": "2026-11-30", "action": "upload_reader:schwab"},
       {"code": "source", "source": "Gold", "source_system": "Gold_Excel", "done": false,
        "latest_date": "2026-10-20", "needed_through": "2026-11-30",
        "action": "confirm_no_activity", "event_key": "no-activity:Gold_Excel:2026-11",
        "upload": "gold"},
       {"code": "reviews", "done": false, "count": 2, "action": "confirm_reviews"}
     ]},
    {"month": "2026-12", "end": "2026-12-31", "state": "in_progress"}
  ]}}
```

- `months`: the six calendar months ending with the current one, oldest first. `state`:
  `reviewed` (end ≤ `reviewed_through`, the frozen end), `included` (end ≤ `included_through`,
  the coverage end), `waiting` (the first finished month after it: the one Returns add next),
  `queued` (a later finished month; it waits for the waiting month), `in_progress` (not finished).
- Only the `waiting` month carries `inputs`, `done`, `total`, `overdue` and `overdue_after`
  (= end + 15 days; `overdue` is true after that day).
- `overdue` is date-only. When `done == total` the month only waits for the next sync, so the
  pages show **Ready to sync** (strip: "Ready · next sync", sync icon) and never "Needs you" for
  it (12-04 localhost review: a complete November read "Waiting · 6/6").
- `inputs`, in this order:
  - `fs_row`: the Financial Summary row for the month (`balance_sheet_monthly` at the month start,
    with an investment value). `action = upload_reader:financial_summary`.
  - `ttfund`: TTFund activity known through the month end (a web-list event in the month, or a
    coverage record reaching the end, including the CN Funds workbook's units check). `latest_date`
    = the later of the last event and the coverage frontier. `action = upload_reader:cn_fund`; the
    export and the declaration are fallbacks under "Other ways" (see "TTFund from the CN Funds
    workbook" below; until 12-04 the action was `ttfund_export`).
  - `source`: one per reader source that still holds a position at the month end (the carried
    sources of `_source_blockers`), from `source_completeness`. Done when the source has data to the
    end, a valid upload after the end, or a "no activity" confirmation. Not done:
    `action = upload_reader:<key>` when there was activity inside the month (only a newer file can
    complete it), else `action = confirm_no_activity` with `event_key` (for `PUT
    /performance/flow-review/{key}` with `decision = internal`) and `upload = <key>` as the
    alternative. `CN_Fund_Excel` is left out once `ttfund` is done (owner question 3); when it is
    listed, `source` is `"CN Funds"` so it reads apart from the TTFund trades row. `latest_date` (the
    "data ends" date) leaves out shadowed zero-quantity tombstones, as the Data Sources "Data
    through" column does (`GET /settings/sources` → `data_through`); `done` is unaffected.
  - Present only when pending: `reviews` (`count`, the open confirmations other than the
    "no activity" ones above; `action = confirm_reviews`), `fs_value_check` (`count`),
    `ibkr_cash_transactions`, `fx`.
- `done` / `total` count the inputs. A month with every input done but not yet included means the
  next sync adds it.
- `month_end` is null when there is no Returns source row.

`GET /performance/returns-inputs` also gains `needs_review` (bool): `corrections > 0` or
`history_changed_since_review` (Financial Summary values in reviewed months changed after the review),
and `history_changed_since_review` itself. The card shows "Reviewed history" as one quiet line unless
`needs_review` is true.

Rule changes that come with it (pipeline, `--check-integrity` after each):

1. `no_activity_reviews` also offers the month after `coverage_end`, even before that month's
   Financial Summary row exists (it used to stop at the newest FS month, so the "confirm no
   activity" item the coverage chip suggested existed nowhere).
2. `_source_blockers` skips `CN_Fund_Excel` once TTFund activity is known through the month end.
   Returns take CN fund flows from the TTFund list/export (`derive_flows` skips CN ledger rows); the
   ledger only prices a sell confirmed in shares, and a sell it cannot price still becomes an
   open confirmation, so nothing is lost.

## TTFund from the CN Funds workbook (P10 follow-up, 2026-12-04)

Status: shipped in 0.5.2. Running a script and uploading its JSON every month is a chore. The owner
already pastes TTFund holdings into the CN Funds workbook after each month-end
and records the trades in `基金交易记录`. Two read-only rules make that routine enough, so the export and
the declaration become fallbacks. Module: `src/financial_analysis/cn_workbook_evidence.py`.

1. **Units check (completeness).** Holdings pastes are grouped into sessions: snapshot dates at most
   3 days apart (QDII rows carry a NAV date a day or two early); a session with fewer than 3 funds is a
   partial paste and is skipped. For every fund in the newest full session or the one before it:
   `gap = units now − units at the fund's own previous snapshot − units the 基金交易记录 trades add
   between them` (buy, transfer_in, dividend_reinvest, adjustment_buy add; sell, transfer_out remove;
   dividend_cash adds none). A fund matches when `|gap| ≤ 0.05` units, or, for a money fund (`货币型`),
   when `0 ≤ gap ≤ 1%` of its units (daily income booked as units). When every fund matches, TTFund
   activity is known through the newest session's date: `coverage_frontier` adds a derived record
   `{"from": earliest previous snapshot + 1 day, "to": session date, "basis": "holdings_check"}` that
   joins like the others. Nothing is stored. A trade applied on the last day and confirmed after the
   paste is missed for that month and shows up in the next month's check.
2. **Workbook trades after the TTFund list (classification).** A ledger buy, sell or cash dividend
   dated after the platform frontier (the last web-list event, export or declaration, not counting
   rule 1) has no 关联账户 to classify it. With a recorded bank card it is classified by the web-list
   rules (card buy in, card sell or dividend out; 活期宝 internal). Without one it becomes a confirmation,
   reason `CN workbook trade needs bank card confirmation`, key `cn-ledger:<source_event_key>`; the
   owner answers money in / money out / inside the account. Internal types (transfer_in/out,
   dividend_reinvest) never ask.

`month_end` → the waiting month's `ttfund` input gains:

```json
{"code": "ttfund", "done": true, "evidence": "holdings_check", "latest_date": "2026-11-30",
 "units_check": {"through": "2026-11-30", "ok": true, "funds": 19, "mismatches": []}}
```

`evidence` is `web_list` (a web-list event in the month or later), or the basis of the coverage record
that moved the frontier past the month end (`holdings_check`, `cli_pull`, `owner_attestation`); null when
not done. `units_check` is null when there are not two full pastes. Each mismatch is `{"fund_code",
"fund_name", "since", "units_before", "units_after", "recorded_change", "gap", "money_fund"}`. The input's
`action` is `upload_reader:cn_fund`: a newer paste (holdings dated on or after the month end) or a fixed
trade, then upload the workbook. The export and the declaration stay as fallbacks under "Other ways".
`coverage_status.cn_coverage.records` lists the derived record with `"basis": "holdings_check"`.
