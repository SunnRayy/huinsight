"""North Star panel service (PRD 2026-07-07 F3, Batch B6).

Measures the two variables the trading-precision dashboards are silent on:
contribution rate (F3.1) and time-in-market (F3.2), plus an unforced-error
log (F3.3) and a deterministic glide-path projection to the target net worth
(F3.4). See docs/prd-2026-07-07-process-verification-improvements.md §F3 and
docs/plans/2026-07-07-process-verification-program.md design decision D6.

Implementation is split across two sibling modules to keep each file under
the repo's ~400-line guideline:
  - src/services/north_star_flows.py  — F3.1 cash-flow classification
  - src/services/north_star_glide.py  — F3.2/F3.4 (TIM, glide)
  - src/services/mistakes_log.py       — F3.3 (the mistakes / unforced-error log)
This module is the intended import surface: routes and tests should import
from ``src.services.north_star``, not the sibling modules directly.
"""
from __future__ import annotations

from src.services.north_star_flows import (  # noqa: F401 — re-export surface
    classify_flows_heuristic,
    contribution_metrics,
    contributions_summary,
    fs_cash_flow_candidates,
    list_classified_flows,
    list_unclassified_flows,
    tag_flow_manual,
    tag_flows_bulk,
    untag_flows,
)
from src.services.north_star_glide import (  # noqa: F401 — re-export surface
    glide_path,
    time_in_market,
)
from src.services.mistakes_log import (  # noqa: F401 — re-export surface
    MistakeConflictError,
    create_unforced_error,
    list_unforced_errors,
    restore_unforced_error,
    soft_delete_unforced_error,
    update_unforced_error,
    update_unforced_error_cost,
)


def north_star_panel(db, monthly_contribution: float = 0.0, *, ctx=None) -> dict:
    """Composes contributions + time_in_market + unforced_errors + glide_path
    — the quarterly-report North Star block (F3.5).

    In ``ctx``'s currency R (goals-target-currency.md G7; CNY without it): the contributions rows in
    R (G5.3), the glide path evaluated in the goal's currency and shown in R (G4), the request's
    ``monthly_contribution`` in R (G8). Time in market (shares) and the unforced errors
    are ``est_cost_cny`` as typed plus ``est_cost_in_view`` in R (T6)."""
    return {
        "contributions": contribution_metrics(db, ctx=ctx),
        "time_in_market": time_in_market(db),
        "unforced_errors": list_unforced_errors(db, ctx=ctx),
        "glide_path": glide_path(db, monthly_contribution=monthly_contribution, ctx=ctx),
    }
