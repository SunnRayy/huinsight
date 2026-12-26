"""Scores one trade or every matured trade, with an audit row per decision."""

from __future__ import annotations

from typing import Any

from src.services._decision_scorer import facade


def _log_verdict_audit(
    db: Any,
    trade_id: int,
    action: str,
    outcome_pct: "float | None",
    verification_result: "str | None",
    final_verdict: "str | None",
) -> None:
    """Insert one row into verdict_audit after a scoring decision.

    ``both_matched`` is set when BOTH REGRET_KEYWORDS and GOOD_CALL_KEYWORDS
    match the text, indicating the fallback resolution path was taken.
    ``mismatch`` strictly means the threshold suggestion and the keyword-derived
    verdict disagree; mixed narratives are recorded separately in both_matched
    so monitoring on classifier disagreement is not inflated.
    """
    f = facade()
    suggested = f.derive_verdict_suggestion(action, outcome_pct)
    keyword = f.classify_verdict_from_text(
        action or "", verification_result or "", outcome_pct=outcome_pct
    )

    # Detect mixed-narrative case regardless of how it resolved.
    text = (verification_result or "").strip()
    both_matched = any(kw in text for kw in f.REGRET_KEYWORDS) and any(
        kw in text for kw in f.GOOD_CALL_KEYWORDS
    )

    mismatch = (
        suggested is not None and keyword is not None and suggested != keyword
    )

    has_both_matched_col = f._table_has_column(db, "verdict_audit", "both_matched")
    try:
        if has_both_matched_col:
            db.execute(
                """
                INSERT INTO verdict_audit
                    (trade_id, suggested_from_threshold, keyword_derived,
                     final_verdict, mismatch, both_matched)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (trade_id, suggested, keyword, final_verdict, mismatch, both_matched),
            )
        else:
            db.execute(
                """
                INSERT INTO verdict_audit
                    (trade_id, suggested_from_threshold, keyword_derived,
                     final_verdict, mismatch)
                VALUES (?, ?, ?, ?, ?)
                """,
                (trade_id, suggested, keyword, final_verdict, mismatch),
            )
    except Exception as exc:
        f.logger.warning("verdict_audit insert failed for trade_id=%s: %s", trade_id, exc)


def score_single_trade(db: Any, trade_id: int) -> int:
    """Populate verdict and outcome_pct for a single trade_logs row with 30-day maturity gate."""
    f = facade()
    VERDICT_WINDOW_DAYS = f.VERDICT_WINDOW_DAYS  # bare name: test_writers_use_the_same_window reads this source
    matched = f.match_trades_to_insights(db, trade_id=trade_id)
    # Keep insight_trade_links in sync whenever a trade is scored
    try:
        from src.services.decision_links import recompute_auto_links
        recompute_auto_links(db, trade_id=trade_id)
    except Exception as _e:
        f.logger.debug("recompute_auto_links skipped for trade_id=%s: %s", trade_id, _e)
    display_scope = f.build_trade_display_scope_sql("tl")

    # F1 process-verification guard: once the flag is on, compliance/ratio/liquidity
    # trades must never get a price verdict (PRD F1 category-error fix). Column
    # existence is re-checked defensively so flag-off callers and any DB/test fixture
    # predating migration 010 are completely unaffected (extra_col stays "").
    flag_on = f._process_verification_flag_enabled()
    has_rule_bucket = flag_on and f._table_has_column(db, "trade_logs", "rule_bucket")
    extra_col = ", rule_bucket" if has_rule_bucket else ""

    rows = db.execute(
        f"""
        SELECT id, asset_id, action, log_date, verification_result, verdict{extra_col}
        FROM trade_logs tl
        WHERE tl.id = ?
          AND tl.verification_result IS NOT NULL
          AND tl.verification_result != ''
          AND (tl.verdict IS NULL OR tl.outcome_pct IS NULL)
          AND {display_scope}
        """,
        [trade_id],
    ).fetchall()

    scored = 0
    for row in rows:
        if has_rule_bucket:
            row_id, asset_id, action, log_date, verification_result, existing_verdict, rule_bucket = row
        else:
            row_id, asset_id, action, log_date, verification_result, existing_verdict = row
            rule_bucket = None
        if flag_on and (rule_bucket or "value").strip().lower() in f._PROCESS_NON_VALUE_BUCKETS:
            # Compliance/ratio/liquidity trade with the flag on: never derive a price
            # verdict for it. outcome_pct/verdict stay whatever they already are.
            continue
        # Maturity gate: only score trades whose verdict window has passed
        # (decision_definitions.VERDICT_WINDOW_DAYS, the same rule as the Decisions log).
        trade_date = f._to_date(log_date)
        if trade_date is None or (f.date.today() - trade_date).days < VERDICT_WINDOW_DAYS:
            f.logger.debug(
                "score_single_trade: trade_id=%s not yet matured (log_date=%s) — skipping",
                trade_id,
                trade_date,
            )
            continue

        # Try to compute outcome from market prices (primary) or text (fallback)
        outcome_pct = f.compute_outcome_pct_from_prices(db, row_id, asset_id, action, log_date)

        if outcome_pct is None:
            # Matured but no market price at +30d.
            # Only auto-block when the user has provided ZERO human input — no explicit
            # verdict AND no narrative. If the user wrote notes (narrative present) but
            # chose "Let backend decide", leave the trade in pending_window so they can
            # return and select a verdict manually. Auto-blocking a narrative-submitted
            # trade is the root cause of Issue #12.
            has_narrative = bool((verification_result or "").strip())
            if existing_verdict is None and not has_narrative:
                db.execute(
                    """
                    UPDATE trade_logs
                    SET verification_status = 'verification_blocked',
                        verification_block_reason = ?
                    WHERE id = ?
                    """,
                    ("no market price at log_date+30d", row_id),
                )
            f._log_verdict_audit(db, row_id, action or "", None, verification_result, None)
            scored += 1
            continue

        # Matured with prices — derive verdict only when user hasn't already set one.
        # Resolution order: keyword classifier → threshold suggestion → neutral fallback.
        verdict = f.classify_verdict_from_text(action or "", verification_result, outcome_pct=outcome_pct)
        if verdict is None:
            verdict = f.derive_verdict_suggestion(action or "", outcome_pct)
        # Neutral fallback: within-band outcome with no keyword/threshold classification.
        # Supersedes the old "no verdict → leave pending_window for manual selection" path for
        # matured rows that have a computable outcome. The loop now always closes at maturity.
        # Never set when existing_verdict is present (overwrite guard is applied below).
        # outcome_pct is not None is guaranteed here (early continue above) — kept explicit
        # for symmetry with score_all_trades and safety against future reordering.
        if verdict is None and existing_verdict is None and outcome_pct is not None:
            verdict = f.VERDICT_NEUTRAL

        # Only mark verified when we have a verdict — avoids Rule B violation in check #19
        # Never overwrite a verdict the user explicitly set — only fill when still NULL.
        updates: list[str] = ["outcome_pct = ?"]
        params: list[Any] = [outcome_pct]
        if verdict and existing_verdict is None:
            updates.extend(["verdict = ?", "verification_status = 'verified'"])
            params.append(verdict)
        params.append(row_id)
        db.execute(f"UPDATE trade_logs SET {', '.join(updates)} WHERE id = ?", params)
        f._log_verdict_audit(db, row_id, action or "", outcome_pct, verification_result, verdict)
        scored += 1

    if matched == 0 and scored == 0:
        f.logger.debug(
            "score_single_trade: trade_id=%s is manual/no-verification — no-op",
            trade_id,
        )
    f.logger.info("Decision scorer: scored %s trade_logs rows for trade_id=%s", scored, trade_id)
    return scored


def score_all_trades(db: Any) -> int:
    """Populate verdict and outcome_pct for matured trade_logs rows.

    Narrative-optional: rows without a user verification narrative are eligible for
    auto-scoring via price-based verdict derivation — but ONLY while their verification
    lifecycle is still open (status pending/pending_window/verification_blocked).
    Narrative-less rows at any other status (e.g. thousands of reader-imported ledger
    rows sitting at 'verified' with NULL verdict) are excluded at the SQL level:
    mass-verdicting them would corrupt Review Center KPIs, which count verdicts
    unscoped.  Rows WITH a narrative keep the previous semantics (any status).
    The maturity gate (≥30 days), display-scope filter, and 'never overwrite existing
    verdict' rule are unchanged.

    Per-row decisions:
    - Matured + prices + no existing verdict → auto-verdict + status 'verified'.
      Verdict resolution: keyword classifier → threshold suggestion → VERDICT_NEUTRAL
      (within-band outcome). When narrative is empty, sets verification_result=
      'auto: price-based verdict at +30d'. Every matured row with a computable outcome
      now leaves scope after the first scoring run (neutral closes the loop for DCA trades).
    - Matured + no prices + no narrative + no existing verdict → verification_blocked
      (pending rows only; blocked rows recover when prices arrive via P9 a0, which
      re-fetches both pending AND verification_blocked assets).
    - Matured + no prices + narrative → text-based outcome / keyword verdict (unchanged).
    - Existing verdict present → outcome_pct filled if missing, verdict never overwritten.
    """
    f = facade()
    VERDICT_WINDOW_DAYS = f.VERDICT_WINDOW_DAYS  # bare name: test_writers_use_the_same_window reads this source
    f.match_trades_to_insights(db)
    display_scope = f.build_trade_display_scope_sql("tl")

    # F1 process-verification guard (see score_single_trade for full rationale):
    # column existence re-checked defensively so flag-off callers and any DB/test
    # fixture predating migration 010 are completely unaffected (extra_col stays "").
    flag_on = f._process_verification_flag_enabled()
    has_rule_bucket = flag_on and f._table_has_column(db, "trade_logs", "rule_bucket")
    extra_col = ", rule_bucket" if has_rule_bucket else ""

    rows = db.execute(
        f"""
        SELECT id, asset_id, action, log_date, verification_result, verdict,
               verification_status, outcome_pct{extra_col}
        FROM trade_logs tl
        WHERE (tl.verdict IS NULL OR tl.outcome_pct IS NULL)
          -- Maturity gate (VERDICT_WINDOW_DAYS, mirrors score_single_trade): a
          -- day-0 text-derived verdict would permanently pre-empt the matured
          -- market-price scoring, since scored rows leave this scope.
          -- Matters more now that P9 runs this on every sync.
          AND tl.log_date <= CURRENT_DATE - INTERVAL '{VERDICT_WINDOW_DAYS}' DAY
          -- KPI protection: narrative-less rows may only be auto-processed while
          -- their verification lifecycle is still open. Reader-imported ledger rows
          -- (status='verified', verdict NULL, no narrative) pass the display scope
          -- but must NEVER be mass-verdicted by the narrative-optional path.
          AND (
              COALESCE(tl.verification_result, '') != ''
              OR tl.verification_status IN ('pending', 'pending_window', 'verification_blocked')
          )
          AND {display_scope}
        """
    ).fetchall()

    scored = 0
    for row in rows:
        if has_rule_bucket:
            (
                row_id, asset_id, action, log_date, verification_result,
                existing_verdict, verification_status, stored_outcome_pct, rule_bucket,
            ) = row
        else:
            (
                row_id, asset_id, action, log_date, verification_result,
                existing_verdict, verification_status, stored_outcome_pct,
            ) = row
            rule_bucket = None
        if flag_on and (rule_bucket or "value").strip().lower() in f._PROCESS_NON_VALUE_BUCKETS:
            # Compliance/ratio/liquidity trade with the flag on: never derive a price
            # verdict for it. Leave the row exactly as it is.
            continue
        has_narrative = bool((verification_result or "").strip())

        # Compute numeric outcome — price primary; text fallback only when narrative exists.
        outcome_pct = f.compute_outcome_pct_from_prices(db, row_id, asset_id, action, log_date)
        if outcome_pct is None and has_narrative:
            outcome_pct = f.compute_outcome_pct_from_text(verification_result)

        # No price + no narrative + no existing verdict → blocked (mirrors score_single_trade).
        # Guarded to pending rows only: a human-'verified' row must never be demoted, and an
        # already-blocked row must not be re-blocked + re-audited on every sync (it stays in
        # scope because verdict/outcome remain NULL — re-processing would grow verdict_audit
        # unboundedly). Blocked rows re-enter the scoring path below when prices arrive later
        # (P9 a0 price continuity), which is their recovery route.
        if outcome_pct is None and not has_narrative and existing_verdict is None:
            if verification_status in ("pending", "pending_window"):
                db.execute(
                    """
                    UPDATE trade_logs
                    SET verification_status = 'verification_blocked',
                        verification_block_reason = ?
                    WHERE id = ?
                    """,
                    ("no market price at log_date+30d", row_id),
                )
                f._log_verdict_audit(db, row_id, action or "", None, verification_result, None)
                scored += 1
            continue

        # Derive verdict: keyword classifier (when narrative) → threshold suggestion → neutral.
        # outcome_pct is guaranteed non-None here (None branch → early continue above).
        verdict = f.classify_verdict_from_text(action or "", verification_result or "", outcome_pct=outcome_pct)
        if verdict is None:
            verdict = f.derive_verdict_suggestion(action or "", outcome_pct)
        # Neutral fallback: within-band matured outcome with no keyword/threshold classification.
        # Supersedes the old below-band no-op path: these rows now get a verdict on the first
        # scoring run and leave scope (verdict IS NOT NULL → excluded by the outer WHERE).
        # Never set when existing_verdict is present (overwrite guard applied below).
        # Requires a computed outcome: a narrative row with NO price data must stay
        # pending_window (verified+neutral with outcome NULL would violate check #19 Rule B
        # and assert an outcome we never measured).
        if verdict is None and existing_verdict is None and outcome_pct is not None:
            verdict = f.VERDICT_NEUTRAL

        updates: list[str] = []
        params: list[Any] = []

        # No-op idempotence: only write outcome_pct when it actually changes.
        # With the neutral fallback, rows that previously stayed in scope forever
        # (below-band, verdict NULL) now get a verdict on the first run and leave scope.
        # This guard still protects rows with an existing verdict and changing price data.
        if outcome_pct is not None and (
            stored_outcome_pct is None
            or abs(float(stored_outcome_pct) - outcome_pct) > 1e-9
        ):
            updates.append("outcome_pct = ?")
            params.append(outcome_pct)

        # Never overwrite a verdict the user explicitly set — only fill when still NULL.
        new_verdict: str | None = None
        if verdict and existing_verdict is None:
            new_verdict = verdict
            updates.append("verdict = ?")
            params.append(verdict)
            # Mark verified when status is pending, unmatched (narrative-submitted), or
            # blocked-recovering after prices arrived via P9 a0 price continuity.
            # Rule B: verified ⇒ verdict present.
            if verification_status in ("pending", "pending_window", "unmatched", "verification_blocked"):
                updates.append("verification_status = 'verified'")
                updates.append("verification_date = CURRENT_DATE")
                if verification_status == "verification_blocked":
                    updates.append("verification_block_reason = NULL")
                # Provenance marker: auto-scored rows with no human narrative are labelled so
                # the UI can render an "自动" chip and distinguish them from human-verified rows.
                if not has_narrative:
                    updates.append("verification_result = 'auto: price-based verdict at +30d'")

        if not updates:
            # Nothing changed — do not audit, or a row stuck in scope (e.g. existing verdict,
            # no price for outcome; or below-band with outcome already filled) would insert
            # a duplicate verdict_audit row on every sync.
            continue

        params.append(row_id)
        db.execute(f"UPDATE trade_logs SET {', '.join(updates)} WHERE id = ?", params)
        # Audit AFTER the UPDATE (mirrors score_single_trade ordering — no orphaned
        # audit row if the UPDATE raises). final_verdict is what the row actually
        # carries after this decision: the human verdict when present, else the one
        # just assigned, else None.
        audit_verdict = existing_verdict if existing_verdict is not None else new_verdict
        f._log_verdict_audit(db, row_id, action or "", outcome_pct, verification_result, audit_verdict)
        scored += 1

    f.logger.info("Decision scorer: scored %s trade_logs rows", scored)
    return scored
