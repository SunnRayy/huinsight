"""Phase 2A Watchers pure domain services (docs/api-specs/rules-and-watchers.md)."""
from __future__ import annotations

from src.services.watchers._common import (
    WatcherConflictError,
    WatcherError,
    WatcherNotFoundError,
    WatcherValidationError,
    app_today,
    table_exists,
)
from src.services.watchers.earmarks import (
    create_cash_earmark,
    delete_cash_earmark,
    list_cash_earmarks,
    update_cash_earmark,
)
from src.services.watchers.exemptions import (
    create_deviation_exemption,
    delete_deviation_exemption,
    exemption_alerts,
    list_deviation_exemptions,
    match_deviation_exemption,
    update_deviation_exemption,
)
from src.services.watchers.obligations import (
    create_obligation,
    delete_obligation,
    list_obligations,
    obligation_alerts,
    transition_obligation,
    update_obligation,
)
from src.services.watchers.theses import (
    delete_asset_thesis,
    list_asset_theses,
    mark_thesis_reviewed,
    thesis_review_alerts,
    upsert_asset_thesis,
)
from src.services.watchers.valuation_reviews import (
    list_valuation_reviews,
    record_valuation_ruling,
    scan_valuation_reviews,
    valuation_review_alerts,
    valuation_review_counts,
)

__all__ = [
    "WatcherConflictError",
    "WatcherError",
    "WatcherNotFoundError",
    "WatcherValidationError",
    "app_today",
    "create_cash_earmark",
    "create_deviation_exemption",
    "create_obligation",
    "delete_asset_thesis",
    "delete_cash_earmark",
    "delete_deviation_exemption",
    "delete_obligation",
    "exemption_alerts",
    "list_asset_theses",
    "list_cash_earmarks",
    "list_deviation_exemptions",
    "list_obligations",
    "list_valuation_reviews",
    "mark_thesis_reviewed",
    "match_deviation_exemption",
    "obligation_alerts",
    "record_valuation_ruling",
    "scan_valuation_reviews",
    "table_exists",
    "thesis_review_alerts",
    "transition_obligation",
    "update_cash_earmark",
    "update_deviation_exemption",
    "update_obligation",
    "upsert_asset_thesis",
    "valuation_review_alerts",
    "valuation_review_counts",
]
