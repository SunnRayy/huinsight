# dual-currency-integrity: integrity checks, cleanup and rules for two currencies (Program DCY WS-7)

> Status: **Accepted 2026-12-04.** Proposed 2026-12-02 (Fable); lead accepted L1–L7 as recommended. The owner ruled: O1 all four DCY checks advisory in 0.5.0, revisit after January 2027's syncs (`holdings_native_value_consistency` blocking if it never failed); O2 the Rule 2 addendum and CLAUDE.md wording (I9.1, I9.2) accepted as written.
>
> Plan: `docs/archive/2026-11-17-dual-currency-program.md` §2.5 "Integrity checks added" (:203-205), WS-7 row
> (:235), acceptance 2, 3, 5, 6, 7 (:243-252), §6 (:280-290: new checks start advisory). Rules: AGENTS.md Rules 2
> (:95-117), 4, 13 (:413-443), 18 (:464-); ADR-030 §4 and amendment item 3 (the pipeline and the checks take no
> reporting context); `docs/architecture/data-pipeline-v6.md` §12 (:1015-1048), §15 K (:1229).
> Inputs: `fx-effect.md` A10.5–A10.6; `returns-in-usd.md` A1.5; `reporting-currency.md` Section B;
> `field-renames-cny.md` (checklist); `use-money.md` U4, L4. Briefs: `docs/archive/2026-11-17-dcy-worker-briefs.md`,
> section "WS-7".

Line numbers are HEAD `1dcd5bbe`. WS-7 runs after WS-6, so `tests/api/money_endpoints.py`, `types.ts` and the
frontend will have moved: grep before editing.

---

## I0. What exists

- 18 checks in `INTEGRITY_CHECKS` (`src/validation/data_integrity_gate.py:1566-1585`), count
  `INTEGRITY_CHECK_COUNT` (:1589), 6 blocking in `BLOCKING_CHECKS` (:1609-1616); unknown names default to blocking
  (`is_blocking`, :1622).
- Program DCY checks already in place, both advisory (`src/validation/fx_checks.py`, 214 lines):
  `fx_rate_coverage` (rate coverage, plan item 1) and `holdings_native_value_consistency` (native × rate = stored
  value, plan item 2).
- Parity already proved by tests on synthetic data:
  - TWR/XIRR no-flow parity `(1 + R_cny) = (1 + R_usd)·u1/u0`: `tests/services/test_returns_in_r_account.py:100-124`
    (example 1, `abs=1e-12`); household risk on a no-flow USD household `tests/api/test_tier_b_usd_history.py:224`;
    account risk `tests/services/test_returns_in_r_account.py:164`.
  - Net worth × rate = CNY net worth when every USD row is at today's rate: `tests/api/test_tier_a_usd_values.py:90`;
    native first, not CNY ÷ rate: `:99`.
  - Currency-effect identities 1–4 of `fx-effect.md` A10.5: `tests/services/fx_effect/test_in_r.py`,
    `tests/api/test_fx_effect_usd.py`.
- What no check does yet: parity on the **real** data (acceptance 5's "for the same sync"), the account-level
  identity and reconciliation on the real data (acceptance 2–3; `fx-effect.md` A10.6 hands it to WS-7), and the
  `cost_basis_ratio_under_10x` correction.

A check never takes a `ReportingContext` (ADR-030 amendment item 3). It may read `fx_daily` through
`src/services/money/fx.py` (`fx.latest`), as `fx_checks.stored_usd_cny_or_skip` (`fx_checks.py`) does.

---

## I1. New check `usd_view_value_parity` (advisory)

**Purpose.** Acceptance 5 on the real data: the USD net worth served native first, times today's stored rate,
equals the CNY net worth of the same holdings set.

**Set.** The `net_worth_plausible` set: per-asset latest non-shadow rows with `market_value > 0`
(`data_integrity_gate.py:210-220`; per-asset MAX, never global MAX, Rule 3). Consolidated rows are in it and
the broker rows they supersede are not (Rule 4), as on the Dashboard.

**Rate.** `u = fx.latest(connector, "USDCNY").rate` through `fx_checks.stored_usd_cny_or_skip` (no stored rate →
skipped, never a constant).

**Computation (plain SQL, L1).**

```
NW_CNY = Σ market_value                                   (all rows of the set)
NW_USD = Σ_{currency = USD} market_value_native  +  (NW_CNY − Σ_{currency = USD} market_value) ÷ u
gap    = NW_USD × u − NW_CNY  =  Σ_{USD} (market_value_native × u − market_value)
```

This is `holdings_value.value_in_r` (`src/services/money/holdings_value.py:72-`) written out; the check does
not import it, so it is an independent derivation (memory "Two-sources signature bug").

**Pass/fail.**
- Fails when `|gap| / NW_CNY > 0.005` (0.5 %, the D1 tolerance, L2), or when a USD row of the set has
  `market_value_native IS NULL` and `market_value <> 0` (the served USD net worth would be unknown,
  `missing_native`).
- `actual_value`: `"gap 0.03% of net worth; 0 USD rows off today's rate"` (a percentage and counts; no amount).
- `threshold`: `"|NW_USD × u − NW_CNY| ≤ 0.5% of NW_CNY; every current USD row has a native amount"`.
- `details`: count of USD rows whose `fx_rate` differs from `u` by more than 0.5 %, and up to five
  `(asset_id, source_system, snapshot_date)` of them; count of USD rows without native. No values.
- Skipped (`skipped=True`, passed) when: no USD row in the set; no stored rate; the V212 columns are missing
  (`src.services.money.native.has_native_columns`).

**What a failure means.** A current USD row valued at an old rate (its source has not synced since the rate
moved), or a row without its native amount. The CNY figure of that row is the stale one; the USD view is right.
Hence advisory.

**Mirror (2026-12-01 pull, read-only copy, counts only):** 62 current rows, 11 of them USD; 0 USD rows off the
newest rate; 0 without native; gap 0.0000 %. The check passes today.

---

## I2. New check `fx_effect_account_identity` (advisory)

**Purpose.** Acceptance 2 and 3 on the real data, in CNY (`fx-effect.md` A10.6: "the account-level identity
integrity check of WS-7").

**Computation.** Two engine calls on the check's connection, no context:
`a = compute_fx_effect(connector, period="all", group_by="account")` and
`b = compute_fx_effect(connector, period="all", group_by="asset")`
(`src/services/fx_effect/engine.py:125-162`).

**Fails when any of:**
1. **Identity 1 per account row** (`fx-effect.md` A10.5 item 1): a row of `a["rows"]` with `price_effect`,
   `currency_effect` and `total_change` all known and `|price + currency − total| > 0.01`.
2. **Accounts agree with assets** (A10.5 item 2 across the two calls): for each account key of `a` with a known
   `currency_effect`, `|Σ currency_effect of b's rows whose group is that key (asset rows and the
   "<group>:unassigned" remainder) − a's currency_effect| > 0.01 × (1 + number of those rows)`. The worker
   confirms the asset-row key that names the group (`group` at HEAD) before writing the SQL-free comparison.
3. **Reconciliation** (acceptance 3): `a["reconciliation"]` is not `None` and
   `|difference| > GAP_TOLERANCE_CNY` (¥1, `src/services/fx_effect/reconcile.py:24`).
4. The engine raises (the check catches it, fails with the exception's type name only).

**Information only (in `details`, not a failure):** `a["problems"]` codes (for example `unassigned_exposure`),
the number of rows with an unknown part (`price_reason`/`reason` set), `total.complete`.

- `actual_value`: `"0 identity breaks in 2 known account rows; reconciliation within ¥1"`.
- `threshold`: `"price + currency = total within 0.01 per account row; Σ asset rows + remainder = account within
  0.01 per row; |reconciliation difference| ≤ ¥1"`.
- Skipped when no USD/HKD holdings or transaction (`fx_checks._has_foreign_exposure`) or no stored rate.
- **Runtime** (mirror copy, this machine): account call 0.30 s, asset call 0.15 s. The gate's stated budget is
  under 5 s in total (data-pipeline-v6 §12); the worker reports the whole gate's runtime before and after.

**Mirror (counts only):** 5 account rows, 2 with all parts known, 0 identity breaks, reconciliation within ¥1,
27 asset rows. The worker confirms item 2 on the mirror copy.

---

## I3. TWR no-flow parity: a test, not a check

`(1 + TWR_cny) = (1 + TWR_usd)·r1/r0` holds only for an account with no flows. The real accounts have flows, so a
DB check would need a reference series that exists only in tests; `returns-in-usd.md` A1.5 also says the relation
"is a check, never a response field". Acceptance 5's TWR half is met by the tests listed in I0. **WS-7 adds no
check for it**; it lists those tests in the acceptance table of the briefs' "Done when".

---

## I4. Corrected `cost_basis_ratio_under_10x` (stays blocking)

**Defect.** `_check_cost_basis_ratio` (`data_integrity_gate.py:933-972`) computes
`cost_price_unit × quantity / market_value`. For a USD row `cost_price_unit` is native USD (data-pipeline-v6 §15 K,
:1229) while `market_value` is CNY, so the ratio is about 1/7 of the true one: a total-cost-as-unit-price error
(the PIS defect the check exists for) on a USD row must reach about 70× before the check sees it. The check is
less sensitive for USD rows, not wrong for CNY rows.

**Correction: compare native with native.** The denominator becomes the value in the row's own currency:

```sql
CASE WHEN UPPER(COALESCE(h.currency, 'CNY')) = 'CNY' THEN h.market_value
     WHEN h.market_value_native IS NOT NULL AND h.market_value_native > 0 THEN h.market_value_native
     WHEN h.fx_rate IS NOT NULL AND h.fx_rate > 0 THEN h.market_value / h.fx_rate
     ELSE h.market_value END                         -- old behaviour, never looser than today
```

The rest is unchanged: same set (:944-958), same threshold 10, same `LIMIT 5`, same name, same blocking status.
`details` names the currency of each listed ratio (`ratio=12.3x (USD)`). Skipped before V212 (the old SQL runs).

- **Direction (Rule 18):** for USD rows the ratio grows by the rate (about 7×), so the check tightens; for CNY rows
  nothing changes. HKD rows (rate about 0.9) would loosen by about 10 %; the mirror has no current HKD holdings
  row (the HKD deposit is a CNY workbook balance), and the worker reports the count. This is a correction the
  plan asks for ("corrected, not loosened"), so it needs the lead's review, not the owner's.
- **Mirror (counts only):** current rows CNY 51, USD 11. Old SQL: 0 rows over 10×. New SQL: 0 rows over 10×; the
  largest native ratio of a USD row is 1.7×. The check stays green, so no sync would fail on the change.
- **Rule 13 baseline:** the worker records, on the mirror copy, the count of rows per `source_system` in the bands
  `<1×`, `1–3×`, `3–10×`, `>10×` under the old and the new SQL (counts only).

`cash_pnl_is_zero` (:975) excludes `CASH_USD` for the same reason (its comment, :987-989). Not changed in WS-7
(not in the plan's list); noted in `docs/known-issues.md` (I9).

---

## I5. `net_worth_plausible`: the band is right; the docstring is not

The check sums CNY `market_value` over the per-asset latest set and compares with a CNY band 1M–100M
(`MIN_NW`, `MAX_NW`, :224-225). Under Rule 2 every stored `market_value` is CNY, and the checks never run in R
(ADR-030 item 3), so the band needs no currency correction. Two fixes only:
1. Docstring (:205) says "between 1M and 50M CNY"; the code says 100M; data-pipeline-v6 §12 row 1 says 1M–100M.
   Change the docstring to "1M and 100M CNY". No threshold change.
2. Its strings stay `¥` (CNY by design, `text-outputs-currency.md` T9.5).

Not blocking; `BLOCKING_CHECKS` unchanged.

---

## I6. Currency assumptions of the other checks (reviewed, no change)

| Check | Currency it reads | Verdict |
|---|---|---|
| `no_raw_usd_in_schwab_holdings` (:241) | CNY `market_value` < 500 for qty > 1 | Right under Rule 2 (the docstring says 50,000; code 500; data-pipeline-v6 §12 row 2 says 500): docstring fix only |
| `twr_in_range`, `xirr_proxy_in_range`, `twr_xirr_consistency` | CNY returns | Right; no context |
| `active_holdings_have_positive_value`, `shadow_mutual_exclusion`, `reader_rows_not_all_shadowed`, `consolidated_equals_sum` | not currency-dependent / CNY sums | Right |
| `cash_pnl_is_zero` | CNY cash only, CASH_USD excluded | Right for what it checks; the exclusion noted (I4) |
| `no_extreme_single_asset_change` | CNY `market_value` swing | A rate move alone is far below 15×; right |
| `net_worth_cross_endpoint_consistency` (:1265) | three CNY paths | Right; it must stay context-free when WS-5 services gain `ctx` (it calls none of them at HEAD) |
| `trade_log_verdict_consistency`, `insight_trade_links_no_orphans`, `unmatched_security_transfer` | not money sums | Right |
| `fx_rate_coverage`, `holdings_native_value_consistency` | `fx_daily`, natives | Program DCY, advisory |

---

## I7. Registry, renames and dead code

**I7.1 Every money endpoint is converted** (`reporting-currency.md` Section B). New test
`tests/api/test_money_registry_complete.py`:
- every `MONEY_ENDPOINTS` row has `usd_ready is True` (45 rows when WS-5e ends: 31 Tier A–C, 14 Tier D);
- `CNY_BY_DESIGN` has the 8 routes of T9.3 and each answers `reason: "cny_by_design"` to a USD request (already
  tested per row in 5e-2a; this test asserts only the list is non-empty and unchanged in length);
- `TEXT_OUTPUTS` has its 2 rows (5e-4, 5e-6);
- no line of `tests/api/money_endpoints.py` or `ux-command-center/src/services/api/types.ts` matches
  `--- (end )?WS-5e session` or `--- (end )?WS-6 session` (the marked blocks are removed; their contents stay,
  moved to the place they belong: rows into the list in tier order, types next to their interfaces).
- `test_usd_request_answers_cny_endpoint_not_converted` (`tests/api/test_money_envelope_golden.py:95-108`) is
  parametrised over an empty list once every row is ready: remove it (L7) and keep the reason covered by the unit
  test of `build_context(…, usd_ready=False)` (`tests/services/money/test_convert_and_context.py:129-130`, which
  exists).
- The module docstring of `money_endpoints.py` (:1-26) is rewritten to describe the finished registry in a few
  lines (no workstream history).

**I7.2 Rename checklist as a test** (`field-renames-cny.md` checklist): new
`tests/api/test_field_renames_clean.py` greps `src/api` and `src/services` for `"[a-z_]+_cny"` string literals and
fails on any name outside the A4 kept list (`cost_basis_cny`, `realized_pnl_cny`, `est_cost_cny`, `amount_cny`,
`estimate_cny`, `before_cny`, `after_cny`, `net_change_cny`, `net_value_cny`, and the stored column names the
worker lists from the grep, each with its file). The list lives in the test, with one comment per name.

**I7.3 Backend dead code (live-rate path, L4).** After WS-5r nothing in `src/` calls the live chain except
`fx.py:278` (`fetch_live_fx_quotes`, the money layer's own fetch, kept).
- Delete from `src/data_manager/currency_converter.py`: `CurrencyConverterService` (:71-224),
  `get_currency_service` (:226-237), module `convert_amount` (:239-), and the `_service` global. Keep
  `get_default_usd_cny_rate` (:22, used by `src/financial_analysis/xirr.py:25`) and `get_default_rate` (:47).
- Delete `fetch_fx_rates` from `src/market_data/fetchers/yfinance_fetcher.py` (:92-); keep
  `fetch_live_fx_quotes` (:42) and fix its docstring's reference to `CurrencyConverterService` (:51).
- `scripts/check_live_rate_calls.py` keeps every forbidden name (a reintroduction still fails); the permanent
  allowlist entry for `currency_converter.py` stays (it still holds the fallback).
- Tests that import or patch the deleted names (a `monkeypatch.setattr`/`patch` of a missing attribute raises):
  delete `tests/core/test_usd_conversion.py`, the `CurrencyConverterService` tests of
  `tests/data_manager/test_currency_converter.py` (keep any `get_default_rate` test), the three `fetch_fx_rates`
  tests of `tests/market_data/test_price_refresh.py:324-395` and its import (:17); remove the patches in
  `tests/sources/test_ibkr_reader.py:51-80`, `tests/sync/test_schwab_sync_integration.py:123,144`,
  `tests/sync/test_rsu_price_date.py:29`, `tests/sync/test_reader_ingest_column_contract.py:109`,
  `tests/services/test_reader_mappings.py:1023`, `tests/validation/test_run_reader_validation.py:49`,
  `tests/sync/test_native_value_writers.py:33` (a "fail loudly" guard, now moot: verify.sh [l] guards it),
  `tests/api/_money_fixture.py:188`, `tests/services/fx_effect/conftest.py:18`,
  `tests/services/money/_fx_helpers.py:53`. Each removal keeps the test's assertions; a test whose only purpose
  was the deleted path is deleted, listed in the report.

**I7.4 Frontend dead code (after WS-6 session 6-5, `use-money.md` U4).** Delete the helpers with no caller left:
`formatCNY`, `useFormatCurrency`, `useFormatCurrencyStr` (`src/utils/format.tsx:43-93`), the `fmtCNY` export of
`formatMoney.ts:264-270` and its re-export `components/operations/index.ts:19` (if no CNY-by-design site still
uses it; otherwise rename it `fmtStoredCny` and keep), `makeFmtCNY` and the compat `fmtCNY` of
`pages/dashboard/HeroKpis.tsx:12-58`, and any `convertFromCNY`/`currencySymbol` left in tests. `npm run build`,
`npx vitest run`, `npm run i18n:check` green.

**I7.5 Frontend guard (L5).** `scripts/verify.sh` check [c] ("Hardcoded currency conversion constants", :222)
gains a grep over `ux-command-center/{pages,components,src}` (excluding tests and `src/i18n`):
`convertFromCNY|usdCnyRate *[/*]|symbol: *'¥'` → exit 2, with an allowlist file
`scripts/.allowlist-frontend-cny.txt` (one `path:reason` per CNY-by-design site that formats `¥` directly; empty if
6-5 routed all of them through `STORED_CNY`). Entry in `docs/known-issues.md` §currency-constants.

**I7.6 `/risk/correlation` `return_basis`** (`use-money.md` L4, L6 here): one additive key
`return_basis: "CNY"` in the route (`src/api/routes/data.py:833-`), a test, the type in `types.ts`.

---

## I8. Blocking or advisory

| Check | New/changed | Blocking | In `BLOCKING_CHECKS` |
|---|---|---|---|
| `usd_view_value_parity` | new (I1) | advisory | no |
| `fx_effect_account_identity` | new (I2) | advisory | no |
| `cost_basis_ratio_under_10x` | corrected (I4) | blocking (unchanged) | yes (unchanged) |
| `net_worth_plausible` | docstring (I5) | advisory (unchanged) | no |
| `fx_rate_coverage`, `holdings_native_value_consistency` | unchanged | advisory | no |

`BLOCKING_CHECKS` does not change. The two new names must be in `INTEGRITY_CHECKS` before any sync runs them, or
`is_blocking` treats a failure as blocking (fail-safe, :1622-1633). Whether any DCY check becomes blocking after a
clean month is O1.

**Count.** 18 → 20. The new checks go in a new module `src/validation/dual_currency_checks.py` (< 250 lines;
`fx_checks.py` is 214 and `data_integrity_gate.py` is 1,633, both over or near the 400-line limit), registered
with two lines at the end of `INTEGRITY_CHECKS` beside the `fx_checks` entries (tail import as :1564). Every count
claim changes in the same commit (verify.sh [i], `scripts/verify.sh:466-530`): `CLAUDE.md:106`, `AGENTS.md:88`,
`AGENTS.md:719`, `README.md:235`, `agent-handoff.md:77`, `.claude/skills/financial-calculation-audit/SKILL.md`,
`.claude/skills/batch-merge-gate/SKILL.md` (then `scripts/sync_agent_skills.py`), the comment at
`data_integrity_gate.py:1588` ("instead of hard-coding 14"), and data-pipeline-v6 §12 (I9). `CLAUDE.md` is the
lead's to edit (I9.2).

---

## I9. Docs

**I9.1 AGENTS.md Rule 2 addendum (proposed text; the lead applies it).** Insert after the paragraph that ends
"catches only the grossest case." (:116):

> **Reporting currency (Program DCY, 0.5.0).** Storage stays CNY: `market_value` is CNY; `market_value_native` and
> `fx_rate` (V212) hold the amount in the row's own currency and the rate used; `fx_daily` holds the dated
> rates. The USD view is computed per request in `src/services/money/` (`ReportingContext`, `convert`,
> `holdings_value`):
> 1. **Native first.** A figure in USD is the native amounts of USD rows plus the other rows converted at their
>    own date's rate, never a CNY total ÷ a rate.
> 2. **Unknown is `null` with a `*_reason`**, never 0, in a response, a text or a page.
> 3. **No context below the request.** Readers, sync phases, integrity checks and stored audit records never take
>    a reporting currency; stored records shown in USD are labelled CNY (`cny_by_design`).
> 4. **One rate source.** Request code reads `fx_daily` through `src/services/money/fx.py`; no live rate outside
>    it (verify.sh [l]) and no rate literal outside the config fallback (verify.sh [c]).
> 5. **A new money endpoint** joins `MONEY_ENDPOINTS` in `tests/api/money_endpoints.py` with its USD tests, or
>    `CNY_BY_DESIGN` with the reason. A new `*_cny` output name fails `tests/api/test_field_renames_clean.py`.
> 6. **Checks:** `usd_view_value_parity` (USD net worth × rate = CNY net worth within 0.5 %) and
>    `fx_effect_account_identity` (price + currency = total per account; reconciliation within ¥1), both advisory.

**I9.2 CLAUDE.md data rules (proposed wording; the lead applies it).** Replace rule 2 of "Data Accuracy Rules"
(`CLAUDE.md:108`) with:

> 2. ALL stored `market_value` is in **CNY**; the USD view is computed per request from `market_value_native` and
>    `fx_daily` in `src/services/money/` (native first; unknown = null + reason, never 0). Never store or sum
>    USD-view figures. A USD-source row valued near qty × USD price (not × FX) means raw USD was stored.

and in rule 1 (`CLAUDE.md:106`) "(18 checks)" → "(20 checks)".

**I9.3 `docs/architecture/data-pipeline-v6.md` §12 (:1015-1048).** Title "Integrity Gate — Self-Derived Checks"
(no number: the canonical count is `INTEGRITY_CHECK_COUNT`); ":1021 All 15 checks" → "All checks"; row 1 unchanged;
row 2 threshold as the code (500 CNY); row 7 description corrected to "`cost_price_unit × quantity` over the value in
the row's own currency stays under 10× (native comparison for USD rows)"; add rows 16–20 (`unmatched_security_transfer`,
`fx_rate_coverage`, `holdings_native_value_consistency`, `usd_view_value_parity`, `fx_effect_account_identity`),
each with its threshold and "advisory"; one line naming the blocking set (`BLOCKING_CHECKS`). Add v6 to verify.sh
[i] `TARGET_FILES` (:487-497) so the count cannot drift again (L3).

**I9.4 `docs/known-issues.md`.**
- New entry `§dual-currency-checks` under "Automated Checks" (after §live-rate-calls, :493-513): the two checks,
  what a failure means (I1, I2), how to fix (sync the stale source; fill the native; read the problems list), see
  also this spec.
- §live-rate-calls: "Allowlists" line updated (the converter class and `fetch_fx_rates` deleted, the names stay
  forbidden).
- §currency-constants (:303): the frontend guard of I7.5.
- §fx-constant (:125): one line at the end "2026-12: `CurrencyConverterService` and `fetch_fx_rates` deleted
  (WS-7); the stored rate is the only source."
- Under "Data Accuracy Limitations": `cash_pnl_is_zero` excludes `CASH_USD` (I4), not automated.

**I9.5 AGENTS.md Rule 13** (:421) says "record `N/16`": change to `N/<INTEGRITY_CHECK_COUNT>` wording without a
number (it is not caught by verify.sh [i]).

---

## I10. Tests

- `tests/validation/test_dual_currency_checks.py` (new), on temp DBs (`DatabaseConnector(tmp_path / "t.duckdb")`
  or `:memory:`, never the default path; verify.sh [a]):
  - parity: synthetic set (one CNY row, two USD rows at u) passes with gap 0; one USD row at an old rate moving
    the total by 1 % fails and lists that row; a USD row with NULL native fails; no USD rows → skipped; no stored
    rate → skipped; pre-V212 schema → skipped.
  - identity: on `tests/services/fx_effect/conftest.py` fixtures, passes; a patched engine row with
    price + currency ≠ total by 0.02 fails; a reconciliation difference of 1.5 fails; an engine exception fails
    with the type name only; no foreign exposure → skipped.
- `tests/validation/` cost-basis test: a USD row with native cost 12× its native value fails under the new SQL
  and passed under the old (the regression the correction fixes); a CNY row unchanged; a USD row without
  native uses `market_value / fx_rate`.
- Registry and renames: I7.1, I7.2.
- Count: `tests/validation/test_integrity_gate_blocking.py` and `tests/e2e/test_financial_integrity.py` use
  `INTEGRITY_CHECK_COUNT`/`len(INTEGRITY_CHECKS)`; the worker checks they need no literal change (grep `18` there).
- Gates: `./dev.sh verify --full`, `bash scripts/verify.sh` exit 0, `python main.py --check-integrity` on the
  mirror copy 20/20 or the advisory failures explained.

---

## I11. Rule 13 protocol (for 7-1)

On a read-only copy of the mirror in `output/dcy/` (never `data/unified.duckdb` read-write; never `--sync-v3`):
before → `--check-integrity` 18/18 (record); after → 20 checks, each new one's result and runtime; the I4 bands
per source, old and new; the whole gate's runtime before and after. Counts and percentages only, no values.

---

## Owner questions

- **O1. Blocking after a clean month?** Plan §6 leaves open whether the DCY checks (`fx_rate_coverage`,
  `holdings_native_value_consistency`, and the two new ones) become blocking after a month of clean syncs.
  *Recommendation: keep all four advisory in 0.5.0; look at January 2027's sync history; make
  `holdings_native_value_consistency` blocking if it never failed (a missing native makes the USD view wrong), and
  keep the rate and parity checks advisory (a FRED outage or a source that did not sync is not corrupt data).*
- **O2. The Rule 2 addendum and CLAUDE.md wording (I9.1, I9.2).** Standing rules change.
  *Recommendation: accept as written.*

## Lead decisions

- **L1. Parity by plain SQL, not through `holdings_value`/a `ReportingContext`.** *Recommendation: plain SQL; it keeps
  ADR-030 item 3 (no context in checks) and is an independent second derivation; the served code is covered by
  `test_tier_a_usd_values.py`.*
- **L2. Parity tolerance 0.5 % of net worth** (D1's workbook tolerance) and the `net_worth_plausible` set.
  *Recommendation: accept; on the mirror the gap is 0.*
- **L3. Add data-pipeline-v6 to verify.sh [i] targets.** *Recommendation: yes; §12 said 15 checks for months
  because only v4 is checked.*
- **L4. Delete the live-rate dead code and edit about 13 test files (I7.3)** versus leaving it allowlisted.
  *Recommendation: delete; a dead live path is how two pages came to differ (BACKLOG P9(b)), and the checker keeps
  the names forbidden.*
- **L5. Frontend guard in verify.sh [c] (I7.5).** *Recommendation: yes; it is a grep in an existing check, no CI
  minutes.*
- **L6. `/risk/correlation` `return_basis` in WS-7 (I7.6)** rather than leaving the static label of WS-6.
  *Recommendation: add it; the accepted spec has it and the cost is one key and one test.*
- **L7. Remove the C7 parametrised test** once its list is empty (I7.1). *Recommendation: remove; a test over an
  empty list only reports "skipped".*

## Code or docs that contradict an accepted spec or the code (found while writing)

1. `_check_net_worth_plausible` docstring "1M and 50M CNY" (`data_integrity_gate.py:205`) vs `MAX_NW = 100_000_000`
   (:225) and data-pipeline-v6 §12 (1M–100M).
2. data-pipeline-v6 §12 says "15 Self-Derived Checks" and lists rows 1–15; the gate has 18. Row 7 describes the
   ratio inverted ("`market_value / cost_basis`"). It is not in verify.sh [i]'s targets (v4 is).
3. `cost_basis_ratio_under_10x` divides native USD cost by CNY value for USD rows (I4).
4. `_check_no_currency_mixing` docstring says "< 50,000 CNY"; the SQL uses 500 (:268).
5. AGENTS.md Rule 13 (:421) "record `N/16`"; plan acceptance 7 (:252) "16/16 plus the new ones": the count is 18.
6. `/risk/correlation` lacks `return_basis` (`returns-in-usd.md` A4.3).
