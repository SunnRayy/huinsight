"""Contribution sums, the contributions payload and the contamination gate."""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from typing import Optional

from src.services._north_star_flows import facade
from src.services.money.reporting import ReportingContext


def contributions_summary(db, window_months: int = 12, *, ctx: Optional[ReportingContext] = None) -> dict:
    """Extended contributions payload for GET /north-star/contributions.

    Args:
        window_months: trailing window (in DATA months, see
            investment_contributions.py) passed through to
            contributions_summary_v2() for the investment.* sub-object AND,
            via investment.window_start_month/window_end_month, to rsu.*
            (the coupling is intentional — see the rsu.* block below, never
            let the two windows diverge). Does NOT affect ytd_sum/
            trailing_12m_sum/by_classification (base) below, which remain the
            legacy cash_flow_tags-derived trailing-12M/YTD figures — those are
            retired from display (ADR-025 §4a) and were never toggle-driven.
            Default 12 preserves the pre-existing behaviour of every other
            caller of this function.

    Returns:
    - ytd_sum, trailing_12m_sum, unclassified_count from contribution_metrics()
    - by_classification: per-classification trailing-12m sum of amount_cny from
      cash_flow_tags. Uses trailing-12M window for consistency with
      contribution_metrics trailing_12m_sum (same trailing_start = today - 365 days).

    Rationale for trailing-12M on by_classification: it matches the primary
    metric window (trailing_12m_sum) so all numbers in the response are
    comparable without the user needing to know different time windows apply.
    """
    f = facade()
    ctx = f.ensure_context(db, ctx)  # one stored rate for the whole payload, RSU included (A5)
    fx_rate = ctx.usd_cny_today()
    today = f.date.today()
    trailing_start = today - timedelta(days=365)

    base = f.contribution_metrics(db, ctx=ctx)
    flows_r = f.FlowAmounts(db, ctx)  # by_classification in R, per row (G5.3)

    # Per-classification trailing-12M sums from REAL source amounts.
    # cft.amount_cny is 0 for internal_transfer (by PRD design), so we must
    # resolve amounts from source transactions rows to show true volume.
    # Scoped to source_table IN ('transactions', 'fs_cash_delta') —
    # income_expense_monthly is excluded from the classifier scope. V81:
    # resolved in Python via _classified_transaction_rows (natural-key
    # aware) rather than a SQL JOIN on CAST(tx.id AS VARCHAR) — that JOIN
    # silently drops every nk:-keyed and orphaned row, which is exactly the
    # undercounting bug this fixes.
    # An orphaned tag contributes no amount here (its real current amount is
    # unknowable) — same as today's behavior for a genuinely unresolvable row.
    tagged_rows = f._classified_transaction_rows(db, since=trailing_start)

    by_classification: dict[str, float] = {
        "external_contribution": 0.0,
        "internal_transfer": 0.0,
        "income_reinvested": 0.0,
    }
    for row in tagged_rows:
        cls = row["classification"]
        if cls not in by_classification:
            continue
        resolved = row["resolved"]
        if resolved is None:
            continue
        real_amount = flows_r.transaction(f._amount_to_cny(resolved["amount_net"], resolved["currency"], fx_rate),
                                          resolved["amount_net"], resolved["currency"])
        by_classification[cls] = f.round_or_none(f.plus(by_classification[cls], real_amount))

    # WS-1: same trailing-12M fold-in for fs_cash_delta tags — real current
    # delta from fs_cash_flow_candidates(), same "show true volume regardless
    # of classification" rule as the transactions loop above.
    fs_tagged_rows = f._classified_fs_cash_rows(db, since=trailing_start)
    for row in fs_tagged_rows:
        cls = row["classification"]
        if cls not in by_classification:
            continue
        info = row["info"]
        if info is None:
            continue
        by_classification[cls] = f.round_or_none(f.plus(by_classification[cls], flows_r.fs_cash(info)))

    # Dated flows of bank assets: money in and out of the portfolio (light-web-ledger.md §2.2 item 7).
    # A month tagged internal_transfer keeps that classification for its flows.
    feed = f.FlowFeed(db)
    for cls, moved in (("external_contribution", feed.external_flows(first=trailing_start)),
                       ("internal_transfer", feed.internal_flows(first=trailing_start))):
        for flow in moved:
            by_classification[cls] = f.round_or_none(
                f.plus(by_classification[cls], flows_r.dated(flow.amount, flow.currency, flow.day)))

    # investment.* is the authoritative 月度收支-derived portfolio
    # contribution/savings figure (plan 2026-07-20-investment-contributions-
    # savings.md §Reconciliation) — the tag-based sums above (ytd_sum,
    # trailing_12m_sum, by_classification) are the per-row flow view derived
    # from cash_flow_tags. NEVER sum the two: they can double-count the same
    # money recorded once in the owner's monthly ledger and once as a
    # brokerage/bank transaction or FS-cash delta.
    from src.services.investment_contributions import contributions_summary_v2

    investment = contributions_summary_v2(db, window_months=window_months, ctx=ctx)

    # rsu.* fills the gap ADR-025 left open (plan
    # 2026-07-25-cash-flow-classification-completion.md §3.3): RSU shares
    # that vest and are KEPT never appear in `投资理财` (the ledger books RSU
    # as income, not investment), so investment.net_external_ttm alone misses
    # them. Uses the EXACT SAME window investment.* was computed over — read
    # off `investment`, never recomputed independently — so the two never
    # drift out of sync (window_start_month/window_end_month is None when
    # income_expense_monthly has no rows at all; the rsu.* fields degrade to
    # zeros/None in that case rather than guessing a different window).
    from src.services.rsu_contributions import rsu_retained_ttm, rsu_vest_gross_ttm

    window_start = investment["window_start_month"]
    window_end = investment["window_end_month"]
    if window_start is not None and window_end is not None:
        vest_gross_ttm = rsu_vest_gross_ttm(db, window_start, window_end, ctx=ctx)
        retained = rsu_retained_ttm(db, window_start, window_end, ctx=ctx)
        retained_ttm = retained["retained"]  # in R (basis T, G5.2)
        retained_shares = retained["retained_shares"]
        oversold_shares = retained["oversold_shares"]
    else:
        vest_gross_ttm = 0.0
        retained_ttm = 0.0
        retained_shares = 0.0
        oversold_shares = 0.0

    rsu = {
        "vest_gross_ttm": vest_gross_ttm,
        "retained_ttm": retained_ttm,
        "retained_shares": retained_shares,
        "oversold_shares": oversold_shares,
        "window_start_month": window_start,
        "window_end_month": window_end,
    }

    return flows_r.with_reason({
        "ytd_sum": base["ytd_sum"],
        "trailing_12m_sum": base["trailing_12m_sum"],
        "unclassified_count": base["unclassified_count"],
        "by_classification": by_classification,
        "investment": investment,
        "rsu": rsu,
    }, base)


def flow_contamination_status(db, *, ctx: Optional[ReportingContext] = None) -> dict:
    """Returns contamination-check data for the glide-path run-rate gate (Fix 5).

    Contamination means the candidate flow universe has too many unclassified
    rows for the run-rate to be trustworthy.  Two triggers:
    - unclassified_count / total_count > 5%  (or total_count == 0 = clean)
    - any unclassified inflow > ¥50,000 (a missed salary deposit would inflate
      the run-rate dramatically)

    Returns:
        {
          "contaminated": bool,
          "unclassified_count": int,
          "total_count": int,
          "has_large_untagged_inflow": bool,
        }
    """
    f = facade()
    fx_rate = f.ensure_context(db, ctx).usd_cny_today()
    candidates = f._candidate_universe(db, fx_rate)
    tagged_keys = f._existing_tag_keys(db)

    unclassified = [(k, v) for k, v in candidates.items() if k not in tagged_keys]
    unclassified_count = len(unclassified)
    total_count = len(candidates)

    # "any untagged inflow >¥50,000"
    has_large_untagged_inflow = any(
        info["amount_cny"] > 50_000.0 for _, info in unclassified
    )

    contaminated = (
        (total_count > 0 and (unclassified_count / total_count) > 0.05)
        or has_large_untagged_inflow
    )

    return {
        "contaminated": contaminated,
        "unclassified_count": unclassified_count,
        "total_count": total_count,
        "has_large_untagged_inflow": has_large_untagged_inflow,
    }


def contribution_metrics(db, *, ctx: Optional[ReportingContext] = None) -> dict:
    """YTD/trailing-12m/monthly external_contribution sums + unclassified count.

    V81: resolved in Python via _classified_transaction_rows (natural-key
    aware) instead of a SQL INNER JOIN on CAST(tx.id AS VARCHAR) — that join
    silently dropped every nk:-keyed and orphaned tag from the sum.

    WS-1: also folds in fs_cash_delta external_contribution amounts (real
    current delta from fs_cash_flow_candidates()) into the same YTD/trailing/
    monthly sums, so tagged FS savings show up alongside transaction-based
    contributions. unclassified_count already includes untagged FS-cash
    deltas automatically — it comes from _candidate_universe(), which merges
    fs_cash_flow_candidates() in.
    """
    f = facade()
    fx_rate = f.ensure_context(db, ctx).usd_cny_today()
    today = f.date.today()
    year_start = f.date(today.year, 1, 1)
    trailing_start = today - timedelta(days=365)

    tag_rows = f._classified_transaction_rows(db, classification="external_contribution")
    flows_r = f.FlowAmounts(db, ctx)  # each row in R (G5.3); an unknown row makes its sums unknown

    ytd_sum = 0.0
    trailing_12m_sum = 0.0
    monthly: dict[str, float] = defaultdict(float)
    for row in tag_rows:
        resolved = row["resolved"]
        if resolved is None:
            continue
        amt = flows_r.transaction(f._amount_to_cny(resolved["amount_net"], resolved["currency"], fx_rate),
                                  resolved["amount_net"], resolved["currency"])
        d = row["flow_date"] if isinstance(row["flow_date"], f.date) else None
        if d is None:
            continue
        if d >= year_start:
            ytd_sum = f.plus(ytd_sum, amt)
        if d >= trailing_start:
            trailing_12m_sum = f.plus(trailing_12m_sum, amt)
        monthly[d.strftime("%Y-%m")] = f.plus(monthly[d.strftime("%Y-%m")], amt)

    fs_tag_rows = f._classified_fs_cash_rows(db, classification="external_contribution")
    for row in fs_tag_rows:
        info = row["info"]
        if info is None:
            continue
        amt = flows_r.fs_cash(info)
        d = info["flow_date"] if isinstance(info["flow_date"], f.date) else None
        if d is None:
            continue
        if d >= year_start:
            ytd_sum = f.plus(ytd_sum, amt)
        if d >= trailing_start:
            trailing_12m_sum = f.plus(trailing_12m_sum, amt)
        monthly[d.strftime("%Y-%m")] = f.plus(monthly[d.strftime("%Y-%m")], amt)

    for flow in f.FlowFeed(db).external_flows():      # dated flows of bank assets, signed like the FS-cash deltas
        amt = flows_r.dated(flow.amount, flow.currency, flow.day)
        if flow.day >= year_start:
            ytd_sum = f.plus(ytd_sum, amt)
        if flow.day >= trailing_start:
            trailing_12m_sum = f.plus(trailing_12m_sum, amt)
        monthly[f"{flow.day:%Y-%m}"] = f.plus(monthly[f"{flow.day:%Y-%m}"], amt)

    monthly_series = [{"month": m, "amount": f.round_or_none(v)} for m, v in sorted(monthly.items())][-24:]

    candidates = f._candidate_universe(db, fx_rate)
    tagged_keys = f._existing_tag_keys(db)
    unclassified_count = sum(1 for key in candidates if key not in tagged_keys)

    return flows_r.with_reason({
        "ytd_sum": f.round_or_none(ytd_sum),
        "trailing_12m_sum": f.round_or_none(trailing_12m_sum),
        "monthly_series": monthly_series,
        "unclassified_count": unclassified_count,
    })
