"""Verdict vocabulary, threshold bands and keyword sets."""

from __future__ import annotations

import weakref

# V5.8.0 Decision Feedback Loop constants
VERIFICATION_STATUSES = ("pending", "pending_window", "verified", "verification_blocked")
VERDICT_GOOD_CALL = "good_call"
VERDICT_REGRET = "regret"
VERDICT_BULLET_DODGED = "bullet_dodged"
VERDICT_MISSED_OPPORTUNITY = "missed_opportunity"
# Neutral verdict: matured trade with a computable outcome that lands within the ±band
# (neither positive nor negative enough to classify directionally). DCA trades and
# on-plan executions typically fall here. Does NOT count in the hit-rate numerator or
# denominator — it is reported separately in the verdict breakdown.
VERDICT_NEUTRAL = "neutral"

# Per-asset-class verdict threshold bands (minimum |outcome_pct| to classify a verdict).
# Keyword classifier is always authoritative; these bands only govern the numeric fallback
# in derive_verdict_suggestion(). Lower = more sensitive (stable assets); higher = less
# sensitive (volatile assets). _DEFAULT_BAND used when asset_class is None or unmapped.
_DEFAULT_BAND: float = 5.0
VERDICT_THRESHOLDS: dict[str, float] = {
    "Cash": 2.0,        # cash instruments move little; even 2% is signal
    "Bond": 2.0,        # bonds / fixed income — low expected volatility
    "CN Equity": 5.0,   # Chinese equities — default band
    "US Equity": 5.0,   # US equities — default band
    "Equity": 5.0,      # generic equity fallback
    "Alts": 8.0,        # alternatives / paper gold — higher expected volatility
    "Insurance": 3.0,   # insurance policies — slow-moving NAV
    "Property": 3.0,    # real estate — slow-moving
}

REGRET_KEYWORDS = ["卖飞", "踏空", "错过", "早卖", "亏了", "后悔", "可惜", "失误"]
GOOD_CALL_KEYWORDS = [
    "止损成功",
    "规避",
    "正确",
    "成功",
    "符合预期",
    "卖对了",
    "买对了",
    "验证通过",
    "明智",
    "及时",
    "判断准确",
]
MISSED_OPPORTUNITY_KEYWORDS = ["未买入", "观望", "错过买点", "没有行动"]
BULLET_DODGED_KEYWORDS = ["躲过", "避开", "幸亏没买", "躲开了"]
GENERIC_SUGGESTION_SOURCES = {"", "unknown", "other", "system", "strategy_memo", "imported"}
_STRATEGY_MEMOS_HAS_CONTENT_CACHE: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()

# F1 process-verification guard (PRD 2026-07-07, Batch B): buckets that must never
# receive a price-derived verdict once the flag is on.
_PROCESS_NON_VALUE_BUCKETS = ("compliance", "ratio", "liquidity")
