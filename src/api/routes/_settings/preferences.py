"""User profile and reporting-currency preference endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException

from src.api.dependencies import get_db, get_writable_db
from src.api.routes._errors import api_error_response
from src.api.routes._settings import facade
from src.api.routes._settings.schemas import (
    InvestorPhilosophy,
    ProfileResponse,
    ProfileUpdate,
    ReportingCurrencyUpdate,
)
from src.database.connector import DatabaseConnector

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/profile", response_model=ProfileResponse)
def get_profile() -> ProfileResponse:
    """Return user profile including investor philosophy.

    GET /settings/profile
    Response: { display_name, avatar_url, philosophy: { goal?, horizon?,
                risk_tolerance?, core_weakness?, portfolio_structure? } }
    """
    f = facade()
    profile = f.settings_manager.get_profile()
    raw_phil = profile.get("philosophy") or {}
    return ProfileResponse(
        display_name=profile.get("display_name") or "",
        avatar_url=profile.get("avatar_url") or None,
        philosophy=InvestorPhilosophy(**{k: v for k, v in raw_phil.items() if k in InvestorPhilosophy.model_fields}),
    )


@router.put("/profile", response_model=ProfileResponse)
def update_profile(body: ProfileUpdate) -> ProfileResponse:
    """Update user profile fields (display_name, avatar_url, philosophy).

    PUT /settings/profile
    Body: { display_name?, avatar_url?, philosophy?: { goal?, horizon?,
            risk_tolerance?, core_weakness?, portfolio_structure? } }
    - Omitted top-level fields are preserved from the current profile.
    - philosophy is a PARTIAL update: only keys supplied in the request body
      are written; omitted philosophy keys retain their existing values.

    Response: same shape as GET /settings/profile.
    """
    f = facade()
    current = f.settings_manager.get_profile()
    display_name = body.display_name.strip() if body.display_name is not None else (current.get("display_name") or "")
    if body.avatar_url is not None:
        avatar = body.avatar_url.strip()
        if avatar and len(avatar) > 200_000:
            raise HTTPException(status_code=400, detail="Avatar too large (max 200KB)")
        avatar_url = avatar  # '' = removed on purpose, so the legacy settings.yaml photo stays hidden
    else:
        # Untouched photo: keep what is shown. '' (not NULL) when there is none, because NULL
        # brings the legacy settings.yaml photo back after a deliberate removal.
        avatar_url = current.get("avatar_url") or ""

    # Merge philosophy: existing dict + incoming non-None fields
    current_phil: dict = current.get("philosophy") or {}
    if body.philosophy is not None:
        incoming = body.philosophy.model_dump(exclude_none=True)
        merged_phil = {**current_phil, **incoming}
    else:
        merged_phil = current_phil  # unchanged

    f.settings_manager.save_profile(display_name, avatar_url, philosophy=merged_phil)
    f.mark_dirty()
    return ProfileResponse(
        display_name=display_name,
        avatar_url=avatar_url or None,
        philosophy=InvestorPhilosophy(**{k: v for k, v in merged_phil.items() if k in InvestorPhilosophy.model_fields}),
    )


# ------------------------------------------------------------------
# Reporting currency (Program DCY WS-5a, docs/api-specs/reporting-currency.md A2)
# ------------------------------------------------------------------


def _reporting_currency_setting(db) -> dict:
    f = facade()
    stored = f._reporting.read_stored_currency(db)
    try:
        usd_rate_available = f._fx.latest(db, "USDCNY") is not None
    except Exception as exc:  # a DB without fx_daily
        logger.warning("reporting currency: USDCNY lookup failed (%s)", type(exc).__name__)
        usd_rate_available = False
    return {
        "reporting_currency": stored or "CNY",
        "stored": stored,
        "requested_from": "profile" if stored else "default",
        "supported": list(f._reporting.SUPPORTED_REPORTING),
        "usd_rate_available": usd_rate_available,
    }


@router.get("/reporting-currency")
async def get_reporting_currency(db: DatabaseConnector = Depends(get_db)) -> dict:
    """The stored choice and what a request without ``?currency=`` resolves to. Never fails
    for a missing row: no row or NULL → CNY, ``requested_from: "default"``."""
    return facade()._reporting_currency_setting(db)


@router.put("/reporting-currency")
async def put_reporting_currency(
    body: ReportingCurrencyUpdate,
    db: DatabaseConnector = Depends(get_writable_db),
):
    """Store ``CNY`` or ``USD`` (trimmed, upper-cased); anything else is a 422."""
    f = facade()
    code = f._reporting.parse_currency(body.reporting_currency)
    if code is None:
        raise f._reporting.ReportingCurrencyError()
    try:
        db.execute(
            """
            INSERT INTO user_profile (id, reporting_currency, updated_at)
            VALUES (1, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(id) DO UPDATE SET
                reporting_currency = excluded.reporting_currency,
                updated_at = excluded.updated_at
            """,
            [code],
        )
    except Exception as e:
        logger.exception("reporting currency write failed")
        return api_error_response(e, context="reporting_currency")
    f.mark_dirty()
    return f._reporting_currency_setting(db)
