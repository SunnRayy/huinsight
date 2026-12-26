"""Registry of money-bearing endpoints (docs/api-specs/reporting-currency.md Section B).

``MONEY_ENDPOINTS = [(path, params, tier, usd_ready)]``, in tier order: A holdings value, P&L and currency
effect; B history, risk and returns; C goals, flows, attribution and projection; D the stored and workbook
views. Every row is converted (``usd_ready`` is True; ``tests/api/test_money_registry_complete.py`` asserts
it). ``CNY_BY_DESIGN`` lists the stored-CNY routes, ``TEXT_OUTPUTS`` the rendered text, and ``ADDITIVE_KEYS``
the keys a converted body adds to its CNY golden.

``params`` are the query parameters the golden bodies are captured with
(``tests/api/golden/money_envelope/``); a path may appear twice with different params when
its body shape differs (``/compass/allocation`` is an array, or an object with
``include_pending``).
"""
from __future__ import annotations

from typing import Dict, List, Tuple

Row = Tuple[str, Dict[str, str], str, bool]

# Keys a flipped row adds to its CNY body by spec (goals-target-currency.md G2, G4, G6, G7): the
# golden tests compare the bodies without them, at any depth, when the golden (captured before the
# flip) lacks them.
ADDITIVE_KEYS = frozenset({"target_currency", "target_in_view", "target_in_view_reason",
                           "progress_pct", "progress_reason", "evaluation_currency",
                           "amounts_rate_basis", "return_currency",
                           # text-outputs-currency.md T3, T4, T5
                           "currency_reason", "columns_not_converted", "forecast_reason",
                           # text-outputs-currency.md T6, T7
                           "est_cost_in_view", "est_cost_in_view_reason", "value_currency",
                           "market_value_reason",
                           # text-outputs-currency.md T9.1, T9.2, T16
                           "cny_by_design_fields", "total_value_reason", "current_value_reason",
                           "current_market_value_reason",
                           # text-outputs-currency.md T11 (the stored brief, review and analysis read routes
                           # add the currency a row was written in; they carry no envelope, so no registry row:
                           # tests/services/ai_advisor/test_written_currency.py) and T8 (``currency`` of the case
                           # file's source_trace events)
                           "written_currency", "written_fx_rate", "written_fx_as_of", "currency",
                           # Phase 1C: risk-matrix.md §1 & month-end-intake.md B68 #5
                           "computed_at", "field_basis", "data_points", "snapshot_date",
                           # Phase 1D: light-web-ledger.md §3.3 item 4 (SourceFreshness.web_managed)
                           "web_managed"})

MONEY_ENDPOINTS: List[Row] = [
    ("/dashboard/kpi", {}, "A", True),
    ("/dashboard/allocation", {}, "A", True),                       # array body: headers only
    ("/compass/report", {}, "A", True),                             # array body: headers only
    ("/wealthos/summary", {}, "A", True),
    ("/wealthos/assets", {}, "A", True),
    ("/performance/summary", {}, "A", True),
    ("/performance/gains", {}, "A", True),
    ("/performance/by-class", {}, "A", True),
    ("/performance/movers", {"window": "30d"}, "A", True),
    ("/performance/lifetime-bridge", {}, "A", True),
    ("/compass/summary", {}, "A", True),
    ("/compass/allocation", {}, "A", True),                         # array body: headers only
    ("/compass/allocation", {"include_pending": "true"}, "A", True),
    ("/performance/fx-effect", {}, "A", True),
    ("/performance/fx-effect/series", {}, "A", True),
    ("/performance/since-last-sync", {}, "A", True),                 # since-last-sync.md
    ("/ratio-management/status", {}, "A", True),                     # ratio-management.md A2
    ("/light-ledger/manual-flows", {}, "A", True),                   # light-web-ledger.md §5
    ("/performance/drilldown/lifetime-gain", {}, "A", True),         # headline-drilldown.md A1
    ("/performance/drilldown/unrealized-pnl", {}, "A", True),        # headline-drilldown.md A2
    ("/watchers/earmarks", {}, "A", True),                           # rules-and-watchers.md A3
    ("/monthly-check", {}, "A", True),                               # monthly-check-cockpit.md A1
    ("/performance/history", {}, "B", True),                        # array body: headers only
    ("/risk/metrics", {}, "B", True),
    ("/performance/risk-metrics", {}, "B", True),
    ("/performance/returns", {}, "B", True),
    ("/performance/drilldown/xirr", {}, "B", True),                  # headline-drilldown.md A3
    ("/north-star/contributions", {}, "C", True),
    ("/north-star/flows/unclassified", {}, "C", True),                # array body: headers only
    ("/north-star/flows/classified", {}, "C", True),                  # array body: headers only
    ("/attribution/monthly", {"month": "2026-10"}, "C", True),          # the seeded month (seed_money)
    ("/attribution/asset/US_STK_VTI", {}, "C", True),
    ("/attribution/summary", {}, "C", True),
    ("/analytics/goals", {}, "C", True),                              # array body: headers only
    ("/analytics/goals/1/probability", {}, "C", True),
    ("/analytics/projection", {}, "C", True),
    ("/analytics/projection/defaults", {}, "C", True),
    ("/forecast/levers", {}, "C", True),
    ("/north-star/panel", {}, "C", True),
    ("/balance-sheet/summary", {}, "D", True),
    ("/balance-sheet/history", {}, "D", True),
    ("/income-expense/summary", {}, "D", True),
    ("/income-expense/history", {}, "D", True),
    ("/analytics/cashflow-trends", {}, "D", True),
    ("/analytics/cashflow-forecast", {}, "D", True),
    ("/operations/pipeline", {}, "D", True),
    ("/operations/portfolio-audit", {}, "D", True),
    ("/operations/asset-class-audit", {"class": "US Equity"}, "D", True),   # the fixture's USD class
    ("/operations/asset-case-file", {"asset_id": "US_STK_VTI"}, "D", True),
    ("/taxonomy/audit", {}, "D", True),
    ("/north-star/unforced-errors", {}, "D", True),                   # array body: headers only
    ("/reviews/value-trap/1/context", {}, "D", True),                 # the Tier D fixture's open USD review
    ("/compass/markdown", {}, "D", True),                             # object body: the envelope keys ride in it
]


def golden_name(path: str, params: Dict[str, str]) -> str:
    """File name of a row's golden body: ``performance_movers__window-30d.json``."""
    stem = path.strip("/").replace("/", "_").replace("-", "_")
    if params:
        stem += "__" + "_".join(f"{k}-{v}" for k, v in sorted(params.items()))
    return stem + ".json"


def without_additive(body, golden):
    """``body`` without the ``ADDITIVE_KEYS`` its golden lacks, at any depth (objects, and the
    objects of arrays, compared with the union of the golden array's objects)."""
    if isinstance(body, dict) and isinstance(golden, dict):
        return {k: without_additive(v, golden.get(k)) for k, v in body.items()
                if k not in ADDITIVE_KEYS or k in golden}
    if isinstance(body, list) and isinstance(golden, list):
        template: dict = {}
        for item in golden:
            if isinstance(item, dict):
                for key, value in item.items():
                    template.setdefault(key, value)
        return [without_additive(item, template) if isinstance(item, dict) else item for item in body]
    return body


# The text outputs (text-outputs-currency.md T16): ``(method, path, params_or_body, usd_ready)``: the context
# render and ``GET /export/ai-context``. Test: the T10.2 line names the served currency and the
# envelope agrees (``tests/services/ai_advisor/test_context_in_r.py``).
TEXT_OUTPUTS: List[Tuple[str, str, dict, bool]] = [
    ("POST", "/ai-advisor/context/render",
     {"report_type": "brief", "language": "en",
      "context_config": {"tiers": {"portfolio": {"enabled": True, "detail": "detailed"}},
                         "include_valuation_context": False, "include_technical_context": False}},
     True),
    ("GET", "/export/ai-context", {}, True),   # full; headers X-Reporting-Currency, X-FX-Rate, X-FX-As-Of
    ("GET", "/export/ai-context", {"pack": "monthly_check", "language": "en"}, True),
    ("GET", "/export/ai-context", {"pack": "quarterly_north_star", "language": "en"}, True),
    ("GET", "/export/ai-context", {"pack": "single_asset_decision", "asset_id": "US_STK_VTI", "language": "en"}, True),
    ("GET", "/export/ai-context", {"pack": "risk_verification", "language": "en"}, True),
]

# The T9.3 GET routes: every figure is a stored CNY record or an integrity-gate value, so a USD request
# is served CNY with ``reason "cny_by_design"``. ``(path, params, tier)``; ids are the Tier D fixture's
# (``tests/api/_tier_d_fixture.py``: LATEST_SYNC, PRIOR_SYNC). The POST ``/audit/v2/on-demand`` is tested
# directly, and the ``/operations/sync-history`` list is not money-bearing (T9.4).
CNY_BY_DESIGN: List[Tuple[str, Dict[str, str], str]] = [
    ("/operations/sync-history/td-sync-latest", {}, "D"),
    ("/settings/sources/health", {}, "D"),
    ("/audit/v2/reports", {}, "D"),
    ("/audit/v2/latest", {}, "D"),
    ("/audit/v2/reports/s1", {}, "D"),
    ("/audit/v2/integrity", {}, "D"),
    ("/integrity/status", {}, "D"),
    ("/integrity/audit", {}, "D"),
]

# The two converted routes that also return stored CNY figures (T9.2): each listed
# field is identical in both views and the route lists it in ``cny_by_design_fields``.
CNY_BY_DESIGN_FIELDS: Dict[str, List[str]] = {
    "/operations/pipeline": ["last_run.net_worth_after"],
    "/operations/portfolio-audit": [
        "source_reconciliation[].db_value", "source_reconciliation[].prior_value",
        "integrity_grouped[].fails[].actual", "integrity_grouped[].fails[].thr", "sync_changelog[].detail"],
}
