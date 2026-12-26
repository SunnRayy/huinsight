"""LLM extraction prompts for turning finalized Markdown memos into V236 draft proposals."""
from __future__ import annotations

import json
from typing import Any, Mapping, Optional

from src.services.memo_import.chunker import MemoChunk

_EXTRACTION_SYSTEM_PROMPT = """You are a strict, zero-hallucination strategy rule extractor for an investment portfolio system.

Your job is to read ONE section of a finalized strategy memo (with its breadcrumb header showing the Document Title, Memo Date, Filename, and Section) and extract ONLY explicit, actionable strategy rules into structured JSON.

CRITICAL RULES:
1. Extract ONLY what is explicitly stated in the memo chunk. NEVER invent thresholds, amounts, tickers, dates, or IDs.
2. PARTIAL UPDATE SEMANTICS: When the memo updates an existing rule, OMIT fields that the memo does not mention (omitted keys preserve the live value). Emit explicit `null` ONLY when the memo explicitly removes or clears an existing setting.
3. NEVER invent database integer IDs (`earmark_id`, `obligation_id`, `source_memo_id`, `target_id`). Only include an ID if it appears verbatim in the Existing Rules reference list below; otherwise omit it.
4. Use exact `asset_id` / `group_key` / `asset_class` identifiers from the Live Portfolio Reference below whenever a match exists.
5. Date rules:
   - Use YYYY-MM-DD when a full date is given.
   - If the memo writes a year-less month/day (e.g. "01-28", "04/06", "3月15日"), resolve forward-looking deadlines (`due_date`, `deadline_date`, `next_review_date`, `expires_on`) relative to the Memo Date (rolling to next year if earlier in the year than Memo Date), and resolve historical dates (`valuation_anchor.denominator_as_of`) backward-looking (`<= Memo Date`).
6. Include a short verbatim `source_excerpt` (<= 240 chars) from the memo chunk for every extracted item.
7. If the chunk contains only commentary, macro background, or no concrete rule, return `{"items": []}`.

ALLOWED `entity_type` VALUES AND PAYLOAD SCHEMAS (7 types ONLY):

1. `emergency_fund` (singleton investable-denominator setting):
   - ONLY emit `emergency_fund` when the memo explicitly specifies a concrete `fixed_amount` (> 0) or concrete `linked_asset_ids`.
   - NEVER emit `emergency_fund` with `mode: "unset"`, and NEVER emit it when the memo merely notes the emergency fund is TBD, pending, or unspecified (e.g. "TBD" / "未指定" / "待定").
   - `mode`: "fixed_amount" | "linked_assets"
   - `fixed_amount` (> 0) & `fixed_currency` ("CNY" | "USD") when mode = "fixed_amount"
   - `linked_asset_ids`: [asset_id, ...] when mode = "linked_assets"
   - `notes`: optional string

2. `ratio_group` (asset-group target weight & rebalance bands):
   - `group_key`: lowercase slug `[a-z0-9][a-z0-9_-]{0,39}` (reuse existing group_key when updating!)
   - `name`: display name (<= 60 chars), optional `name_cn`
   - For a NEW `ratio_group`, `target_pct`, `buy_below_pct`, AND `sell_above_pct` are ALL required (map any hold upper bound / ceiling / 上限 to `sell_above_pct`).
   - Band ordering MUST satisfy: `0 < exception_low_pct <= buy_below_pct <= target_pct <= sell_above_pct <= exception_high_pct <= 100` with `buy_below_pct < sell_above_pct`.
   - optional `exception_low_pct`, `exception_high_pct`, `rounding_step` (>= 0.01)
   - `match_asset_ids`: [asset_id, ...], `match_classes`: [class_name, ...] (at least one non-empty)
   - optional `funding_source_note`, `notes`

3. `valuation_anchor` (single-security PB valuation anchor):
   - `ticker`: ticker symbol (e.g. "ACME", "BRK-B")
   - `metric`: "pb_ratio"
   - at least one of `invalidation_threshold` / `recovery_threshold` (> 0, recovery < invalidation)
   - optional `historical_median`, `manual_denominator` + `denominator_as_of` (YYYY-MM-DD, <= Memo Date), `notes`

4. `obligation` (deadline, review calendar, standing order, compliance window):
   - Do NOT explode historical checklist steps or past execution logs into dozens of past-dated obligations — extract ONLY actionable standing deadlines, upcoming review milestones, compliance windows, or recurring schedules.
   - `title` (<= 120 chars), `category` ("hard_deadline" | "review_calendar" | "standing_order" | "compliance_window" | "system_task")
   - `due_date` (YYYY-MM-DD)
   - optional `remind_days_before` (0..365), `recurrence_months` (1..60), `asset_id`, `group_key`, `rule_bucket` ("compliance"|"value"|"ratio"|"liquidity"), `target_quantity`, `notes`

5. `cash_earmark` (cash isolation / deployment pool):
   - `name` (<= 100 chars), `purpose` (<= 300 chars)
   - `category`: "deployment_pool" | "standing_order" | "tax_reserve" | "major_expense" | "staging_pool" | "other"
   - `allocation_mode`: "fixed_amount" | "linked_asset_amount" | "linked_asset_shares"
   - mode-specific: `fixed_amount` -> `amount` + `currency` ("CNY"|"USD"|"HKD"); `linked_asset_amount` -> `asset_id` + `amount` + `currency`; `linked_asset_shares` -> `asset_id` + `shares`
   - optional `account_label`, `deadline_date` (YYYY-MM-DD), `status` ("active"|"released"|"spent"), `notes`

6. `asset_thesis` (holding thesis & invalidation criteria):
   - `asset_id`, `thesis_summary` (<= 1000 chars), `invalidation_criteria` (<= 1000 chars)
   - optional `exit_plan`, `rule_bucket`, `next_review_date` (YYYY-MM-DD), `review_cadence_days` (7..730), `anchor_ticker`, `status` ("active"|"archived")

7. `deviation_exemption` (by-design allocation drift exemption):
   - `asset_class` (top-level rebalanceable class name from reference list), `direction` ("overweight"|"underweight"|"any")
   - `reason_code`: "dry_powder_deployment" | "emergency_fund_scope" | "compliance_exit_gap" | "earmarked_staging_pool" | "strategic_transition" | "other"
   - `reason_note` (<= 300 chars)
   - at least one of `max_exempt_drift_pp` (0..100) / `expires_on` (YYYY-MM-DD)
   - optional `is_active` (bool)

OUTPUT FORMAT (return valid JSON ONLY — no prose, no markdown fences):
{
  "items": [
    {
      "entity_type": "ratio_group",
      "payload": {"group_key": "metal_basket", "target_pct": 7.0, "sell_above_pct": 9.0},
      "source_excerpt": "Raise Metal Basket target to 7% (trim above 9%)."
    }
  ]
}"""


def get_extraction_system_prompt(language: Optional[str] = None) -> str:
    if language == "zh-CN":
        return (
            _EXTRACTION_SYSTEM_PROMPT
            + "\n\nLanguage hint: preserve Chinese or English wording faithfully as written in the memo; "
            "keep all JSON keys, entity_type values, and enum values in exact lowercase ASCII."
        )
    return _EXTRACTION_SYSTEM_PROMPT


def build_chunk_user_prompt(chunk: MemoChunk, live_refs: Mapping[str, Any]) -> str:
    """Build the per-chunk user prompt injecting live candidate assets, classes, and existing rule keys."""
    ref_payload = {
        "candidate_assets": live_refs.get("candidate_assets", []),
        "candidate_classes": live_refs.get("candidate_classes", [])[:30],
        "existing_rules": live_refs.get("existing_rules", {}),
    }
    return (
        "=== LIVE PORTFOLIO REFERENCE (use exact IDs/keys when matching existing items) ===\n"
        f"{json.dumps(ref_payload, ensure_ascii=False)}\n\n"
        "=== MEMO CHUNK TO EXTRACT ===\n"
        f"{chunk.text}\n\n"
        'Return JSON: {"items": [...]}.'
    )
