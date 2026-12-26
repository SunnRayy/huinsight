"""North Star F3.1 — cash-flow classification (PRD 2026-07-07, Batch B6).

Split out of src/services/north_star.py to keep each file under the 400-line
guideline; north_star.py re-exports everything here and is the intended
import surface for routes/tests.

D6 — classification is additive tagging on cash_flow_tags, never a rewrite of
transactions/income_expense_monthly. classify_flows_heuristic only ever
assigns 'internal_transfer' — the one classification inferable with high
confidence from same-day pairing (matched transfer_in/transfer_out; a
same-day SGOV/money-market leg switched into/out of another asset).
'external_contribution' and 'income_reinvested' are manual-only (PUT
/north-star/flows/tag) — the system never guesses "this is new money"
(Cross-Cutting Requirement 3).

Candidate universe for contribution classification ("flow rows"):
  - transactions with transaction_type IN ('transfer_in', 'transfer_out')
  - transactions with transaction_type IN ('buy', 'sell') whose asset_id
    matches a liquidity-parking pattern (SGOV — same pattern rule_buckets.py
    uses for the 'liquidity' bucket)

income_expense_monthly rows are EXCLUDED from the classifier scope: they are
Excel monthly-summary calculations, not actual transactions. They must never
appear in the unclassified list, the classified list, or the contribution
counts. Only 'transactions' rows are flow candidates.

Anything in the candidate universe with no cash_flow_tags row is "unclassified"
and is surfaced with a visible count — never silently bucketed either way.

WS-1 (plan 2026-07-20-fs-cash-flows-attribution.md) extends the candidate
universe with a second source: Financial-Summary cash/deposit accounts
(source_system='Financial_Summary_Excel', asset_id CASH_* or Wealth_CMB) are
stored as monthly BALANCES in holdings, not transactions — their
month-over-month deltas are real cash flows but are invisible to the
transactions-only scan above. fs_cash_flow_candidates() computes those deltas
on the fly (nothing written to holdings/transactions) and tags live under
cash_flow_tags.source_table='fs_cash_delta' with a stable natural key
(`fscash:{asset_id}|{YYYY-MM}`) — manual-only, same as external_contribution/
income_reinvested elsewhere in this module (the system never guesses "new
money").

This module is a thin façade: the code lives in ``src/services/_north_star_flows/``.
Submodules look dependencies and helpers up on this module at call time, so
importing or patching ``src.services.north_star_flows.<name>`` works as before.
"""
from __future__ import annotations

from datetime import date as date

from src.services.light_ledger.flow_feed import FlowFeed as FlowFeed
from src.services.money.reporting import ReportingContext as ReportingContext, ensure_context as ensure_context
from src.services.north_star_flows_in_r import FlowAmounts as FlowAmounts, plus as plus, round_or_none as round_or_none

# ---------------------------------------------------------------------------
# Re-exported from the domain submodules
# ---------------------------------------------------------------------------
from src.services._north_star_flows.keys import (
    _LIQUIDITY_ASSET_PATTERNS as _LIQUIDITY_ASSET_PATTERNS,
    _VALID_CLASSIFICATIONS as _VALID_CLASSIFICATIONS,
    _AMOUNT_TOLERANCE_CNY as _AMOUNT_TOLERANCE_CNY,
    _AMOUNT_TOLERANCE_PCT as _AMOUNT_TOLERANCE_PCT,
    _is_liquidity_asset as _is_liquidity_asset,
    _NK_PREFIX as _NK_PREFIX,
    is_natural_key as is_natural_key,
    compose_natural_key as compose_natural_key,
    parse_natural_key as parse_natural_key,
    _resolve_transactions_row as _resolve_transactions_row,
    _resolve_and_compose_key as _resolve_and_compose_key,
    _natural_key_ids as _natural_key_ids,
)
from src.services._north_star_flows.amounts import (
    _amount_to_cny as _amount_to_cny,
    _income_expense_net as _income_expense_net,
)
from src.services._north_star_flows.fs_cash import (
    FS_CASH_SOURCE as FS_CASH_SOURCE,
    FS_CASH_FLOW_MIN_CNY as FS_CASH_FLOW_MIN_CNY,
    FS_CASH_NK_PREFIX as FS_CASH_NK_PREFIX,
    FS_CASH_FLOW_FLOOR_MONTH as FS_CASH_FLOW_FLOOR_MONTH,
    _is_fs_cash_asset as _is_fs_cash_asset,
    _compose_fs_cash_key as _compose_fs_cash_key,
    _parse_fs_cash_key as _parse_fs_cash_key,
    _fs_cash_month_str as _fs_cash_month_str,
    fs_cash_flow_candidates as fs_cash_flow_candidates,
)
from src.services._north_star_flows.tags import (
    _candidate_universe as _candidate_universe,
    _existing_tag_keys as _existing_tag_keys,
    _manual_key_set as _manual_key_set,
    _upsert_tag as _upsert_tag,
)
from src.services._north_star_flows.tagged_rows import (
    _classified_transaction_rows as _classified_transaction_rows,
    _resolve_manual_flow_row as _resolve_manual_flow_row,
    _classified_manual_flow_rows as _classified_manual_flow_rows,
    _classified_fs_cash_rows as _classified_fs_cash_rows,
)
from src.services._north_star_flows.heuristic import classify_flows_heuristic as classify_flows_heuristic
from src.services._north_star_flows.listing import (
    list_unclassified_flows as list_unclassified_flows,
    list_classified_flows as list_classified_flows,
)
from src.services._north_star_flows.tagging import (
    tag_flow_manual as tag_flow_manual,
    tag_flows_bulk as tag_flows_bulk,
    untag_flows as untag_flows,
)
from src.services._north_star_flows.contributions import (
    contributions_summary as contributions_summary,
    flow_contamination_status as flow_contamination_status,
    contribution_metrics as contribution_metrics,
)
