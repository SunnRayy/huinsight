# CN Funds ledger corrections (BACKLOG D1)

**Status:** Accepted 2026-12-05 (the owner: archive the old rows once the in-app preview shows exactly them).
Unclear rows added 2026-12-11 (B32, the owner: list them; an unlisted corrected row is never archived, so the
old and the new row both count).
**Code:** `src/sync/phases/cn_ledger_corrections.py`, `src/api/routes/cn_ledger.py`,
`ux-command-center/components/settings/CnLedgerCorrections.tsx`. Migrations V220, V224.

## Problem

The CN Funds import is append-only (`_replace_transactions`): the sheet has no order id, so a changed
row may be a different order and is never treated as a correction. When the owner corrects a row in
基金交易记录, the sync adds the corrected row and keeps the old one. Found 12-04: three reinvestments
of one fund were corrected (their NAV) weeks later; the DB holds both versions, so those units are
counted twice and the fund's FIFO cost and P&L are off.

## Rule: a superseded row

A CN ledger row in `transactions` is **superseded** when, at a sync that read keyed CN rows:

1. its `source_event_key` is carried by at least one row of the workbook just read, and
2. no workbook row equals it in every identity field (date, fund, type, units, price, gross, net,
   fee, currency, account, memo, key, raw business type, confirmation status, counterparty), and
3. a DB row with the same key does equal a workbook row (its **replacement**).

The key covers date, fund, raw business type, gross amount and units, so the replacement is the same
order with a corrected detail. Identical orders that share a key are all still in the workbook and are
never flagged. A row whose key left the workbook entirely (a deleted or trimmed row) is not flagged:
that is not a correction and stays out of scope.

Detection runs at every sync that reads keyed CN rows and **replaces** the pending list
(`cn_ledger_superseded` for clear rows, `cn_ledger_unclear` for unclear ones). Nothing is removed at
sync time.

## Unclear rows (B32)

The frozen key reduces to (date, fund, units) when 原始业务类型 and 确认金额 are empty, so different
real rows can share it. When the matched rows of a key differ, the replacement is a matched row of the
same type, account and direction appended after the old row (of several, the newest). When that would
be a guess, the row is **unclear** and is listed with status `needs_choice`, a reason, and its
**candidates**: every DB row of the key that equals a workbook row. Reasons:

| `reason` | Meaning |
|---|---|
| `no_fit` | No row of the same type, account and direction was appended after it |
| `several_fits` | Several rows fit, and another corrected row of the same kind competes for them |
| `later_other_kind` | A row appended later has a kind no corrected row here has; it may be this row with its type, account or sign corrected |

The sync never picks for an unclear row. The owner picks one candidate on the page and archives as
for a clear row. Storage: `cn_ledger_unclear` (V224: `transaction_id`, `source_event_key`, `reason`,
`candidate_ids` as a JSON array of `transactions.id`, `detected_at`). A separate table keeps V220's
`replacement_id NOT NULL`, so every clear-row query is unchanged. A DB without V224 leaves unclear rows
off the list and only logs them (the behaviour before B32).

## `GET /data-sources/cn-ledger-corrections`

```json
{
  "items": [
    {"transaction_id": 1086015, "replacement_id": 1088649, "transaction_date": "2026-09-11",
     "fund_code": "000001", "fund_name": "…", "transaction_type": "dividend_reinvest",
     "changed": [{"field": "price_unit", "before": 1.2000, "after": 1.2100}],
     "quantity": 500.0, "detected_at": "2026-12-05T10:00:00"}
  ],
  "count": 1
}
```

`changed` lists every identity field that differs between the old row and its replacement. Rows
appear only while they are still in `transactions`. Items are ordered by date, fund and id. Each item
has `status`: `"ready"` (a clear row, fields as above) or `"needs_choice"` (an unclear row):

```json
{"transaction_id": 2001, "replacement_id": null, "status": "needs_choice", "reason": "several_fits",
 "transaction_date": "2021-08-11", "fund_code": "000002", "fund_name": "…",
 "transaction_type": "dividend_cash", "quantity": 0, "detected_at": "…", "changed": [],
 "candidates": [
   {"transaction_id": 2003, "transaction_date": "2021-08-11", "transaction_type": "dividend_cash",
    "account": "…", "quantity": 0, "amount": 900.0,
    "changed": [{"field": "amount_gross", "before": 899.95, "after": 900.0}, …]}
 ]}
```

`amount` is the candidate's `amount_gross`; a candidate's `changed` compares the old row with that
candidate, as `changed` does for a clear row. A candidate no longer in `transactions` is not offered.
`count` counts both kinds.

## `POST /data-sources/cn-ledger-corrections/archive`

Body `{"transaction_ids": [1086015, …], "replacements": {"2001": 2003}}`. `replacements` (optional,
default `{}`) maps an unclear row to the candidate the owner chose. The request is refused (422,
`ERR_CN_LEDGER_ARCHIVE_REFUSED`) and nothing changes when:

- an id is not in the current pending list (clear or unclear);
- an unclear id has no entry in `replacements`, or its entry is not one of its candidates, or that
  candidate is no longer in `transactions`;
- `replacements` names an id that is not in `transaction_ids`;
- `replacements` gives a clear row a replacement other than its own (restating it is accepted).

For each id, in two transactions (DuckDB checks foreign keys against committed state):

0. (unclear ids only) move the row into `cn_ledger_superseded` with the chosen replacement; from here
   it is archived exactly as a clear row, and a retry after a failed step 2 finds it there;
1. copy the row into `cn_ledger_archived_transactions` with `replacement_id` and `archived_at`;
   re-point `trade_logs.linked_transaction_id` and `holdings.derived_from_transaction_id` to the
   replacement;
2. delete it from `transactions` and from the pending list.

Response `{"archived": n}`; a sync-log row names the action. Cost basis and P&L use the change at the
next sync. **Reversal:** insert the archived rows back into `transactions` (same ids) and re-point the
links; the archive table keeps every column.

## Page

Data Sources shows a card only while the list is not empty: "CN Funds workbook corrections: N old
rows". It has a table (date, fund, type, units, what changed: old → new) and one action, "Archive N
old rows", with an inline confirm. It never uses a browser dialog.

An unclear row shows "Choose the corrected row" with its reason in the "what changed" cell, and one
radio option per candidate (date, type, units, amount, account, and what differs from the old row).
The archive action counts the clear rows plus the unclear rows that have a choice; unclear rows without
one stay listed, and a note says how many wait for a choice. The action is disabled while that count is
0. The request sends the choices in `replacements`.
