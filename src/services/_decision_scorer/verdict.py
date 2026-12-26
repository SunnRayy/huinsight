"""Verdict from the verification text or from the numeric outcome."""

from __future__ import annotations

from src.services._decision_scorer import facade


def derive_verdict_suggestion(
    action: str,
    outcome_pct: float | None,
    asset_class: str | None = None,
) -> str | None:
    """Suggest a verdict label from action direction and numeric outcome; UI hint only, not authoritative.

    Uses per-asset-class threshold bands from VERDICT_THRESHOLDS; falls back to _DEFAULT_BAND.
    The keyword classifier (classify_verdict_from_text) always takes precedence over this function.
    """
    f = facade()
    if outcome_pct is None:
        return None
    band = f.VERDICT_THRESHOLDS.get(asset_class or "", f._DEFAULT_BAND) if asset_class else f._DEFAULT_BAND
    if abs(outcome_pct) < band:
        return None
    action_lower = (action or "").lower()
    is_buy = "buy" in action_lower or "买" in action_lower
    is_sell = "sell" in action_lower or "卖" in action_lower
    if is_buy:
        return f.VERDICT_GOOD_CALL if outcome_pct >= band else f.VERDICT_REGRET
    if is_sell:
        # For sells: positive outcome_pct means price dropped after sell → dodged a bullet;
        # negative outcome_pct means price rose after sell → missed the upside.
        return f.VERDICT_BULLET_DODGED if outcome_pct >= band else f.VERDICT_MISSED_OPPORTUNITY
    return None


def _count_keyword_hits(text: str, keywords) -> int:
    """Count DISTINCT semantic keyword hits in text.

    A keyword that is a strict substring of another MATCHED keyword from the
    same set is not counted separately: '止损成功' must count once, not twice
    via its substring '成功' — otherwise the mixed-narrative count tie-break
    is corrupted by lexical overlap instead of reflecting semantic signals.
    """
    matched = [kw for kw in keywords if kw in text]
    return sum(
        1
        for kw in matched
        if not any(kw != other and kw in other for other in matched)
    )


def classify_verdict_from_text(
    action: str,
    verification_result: str,
    *,
    outcome_pct: "float | None" = None,
    asset_class: "str | None" = None,
) -> "str | None":
    """Classify executed trade outcome from verification text.

    Evaluates BOTH REGRET_KEYWORDS and GOOD_CALL_KEYWORDS for all action types
    (previously GOOD_CALL was unreachable for Sell trades).

    Resolution order:
    1. Exactly one set matches → that verdict.
    2. Both sets match (mixed narrative) → ``derive_verdict_suggestion()`` as
       numeric tie-break when outcome_pct is available and resolves to
       VERDICT_REGRET or VERDICT_GOOD_CALL; otherwise higher match count wins;
       if tied → None (unscored rather than guessing).
    3. Neither matches → check MISSED_OPPORTUNITY / BULLET_DODGED (unchanged).
    """
    f = facade()
    if not verification_result:
        return None

    text = verification_result.strip()

    regret_count = f._count_keyword_hits(text, f.REGRET_KEYWORDS)
    good_call_count = f._count_keyword_hits(text, f.GOOD_CALL_KEYWORDS)

    regret_hit = regret_count > 0
    good_call_hit = good_call_count > 0

    if regret_hit and not good_call_hit:
        # For buy actions, MISSED_OPPORTUNITY keywords are more semantically specific
        # than the generic "错过" in REGRET_KEYWORDS ("错过" is a substring of
        # "错过买点"). Prefer missed_opportunity when both co-occur on a buy.
        action_lower = (action or "").lower()
        is_buy = "buy" in action_lower or "买" in action_lower
        if is_buy and any(kw in text for kw in f.MISSED_OPPORTUNITY_KEYWORDS):
            return f.VERDICT_MISSED_OPPORTUNITY
        return f.VERDICT_REGRET

    if good_call_hit and not regret_hit:
        return f.VERDICT_GOOD_CALL

    if regret_hit and good_call_hit:
        # Mixed narrative: prefer the numeric signal when it resolves to one of
        # these two verdicts (only meaningful for Buy actions; Sell actions get
        # bullet_dodged/missed_opportunity from derive_verdict_suggestion, which
        # do not override here).
        suggested = f.derive_verdict_suggestion(action, outcome_pct, asset_class)
        if suggested in (f.VERDICT_REGRET, f.VERDICT_GOOD_CALL):
            return suggested
        # Numeric unavailable or outside band: use match count.
        if regret_count > good_call_count:
            return f.VERDICT_REGRET
        if good_call_count > regret_count:
            return f.VERDICT_GOOD_CALL
        # Tied counts — do not guess.
        return None

    # Neither regret nor good_call matched: check the remaining verdict types.
    for kw in f.MISSED_OPPORTUNITY_KEYWORDS:
        if kw in text:
            return f.VERDICT_MISSED_OPPORTUNITY

    for kw in f.BULLET_DODGED_KEYWORDS:
        if kw in text:
            return f.VERDICT_BULLET_DODGED

    return None
