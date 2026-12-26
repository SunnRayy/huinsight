"""Market assessment API endpoints."""
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from src.api.dependencies import get_db
from src.database.connector import DatabaseConnector
from src.financial_analysis.regime import assess_portfolio_regime
from src.api.routes._errors import api_error_response
from src.services.money import fx

router = APIRouter(prefix="/market", tags=["Market"])


@router.get("/regime")
async def get_market_regime(db: DatabaseConnector = Depends(get_db)):
    """Get current market regime assessment (Bull/Neutral/Bear + volatility)."""
    try:
        result = assess_portfolio_regime(db)
        if result is None:
            return {
                "trend": "Unknown",
                "volatility_level": "Unknown",
                "error": "Insufficient market data for regime assessment",
            }
        return result
    except Exception as e:
        return api_error_response(e, context="market-regime")


_PAIR_DISPLAY = {"USDCNY": "USD/CNY", "HKDCNY": "HKD/CNY"}
_CHANGE_BASES = ("1m", "ytd", "1y")


def _fx_change_payload(change) -> Optional[dict]:
    if change is None:
        return None
    return {
        "from_date": change.from_rate.date.isoformat(),
        "from_rate": round(change.from_rate.rate, 4),
        "change": round(change.change, 4),
        "change_pct": round(change.change_pct, 2),
    }


def fx_rate_payload(db, pair: str, today: Optional[date] = None) -> dict:
    """Today's stored rate for ``pair`` with date, source and changes (fx-rate.md A6).

    Read only. No stored row → ``rate: null`` with ``reason: "no_rate_stored"``.
    """
    today = today or date.today()
    row = fx.latest(db, pair, today)
    payload = {"pair": _PAIR_DISPLAY[pair], "pair_code": pair}
    if row is None:
        payload.update({
            "rate": None, "as_of": None, "source": None, "is_live": None,
            "age_days": None, "stale": True, "reason": "no_rate_stored",
            "changes": {basis: None for basis in _CHANGE_BASES},
        })
        return payload
    age_days = (today - row.date).days
    payload.update({
        "rate": round(row.rate, 4),
        "as_of": row.date.isoformat(),
        "source": row.source,
        "is_live": row.is_live,
        "age_days": age_days,
        "stale": age_days > fx.LOOKBACK_DAYS,
        "reason": None,
        "changes": {
            basis: _fx_change_payload(fx.change(db, pair, basis, today)) for basis in _CHANGE_BASES
        },
    })
    return payload


@router.get("/fx-rate")
async def get_fx_rate(
    pair: Literal["USDCNY", "HKDCNY"] = Query("USDCNY", description="USDCNY or HKDCNY"),
    db: DatabaseConnector = Depends(get_db),
):
    """Today's stored rate for a pair, with its date, source and 1M/YTD/1Y changes.

    DISPLAY ONLY in Phase 1 — stored values are CNY; the frontend divides CNY by
    ``rate`` for a USD view. Reads ``fx_daily`` only: never fetches, never writes.
    No stored row → HTTP 200 with ``rate: null`` and ``reason: "no_rate_stored"``
    (never a fallback rate). Contract: docs/api-specs/fx-rate.md A6.
    """
    try:
        return fx_rate_payload(db, pair)
    except Exception as e:
        return api_error_response(e, context="fx-rate")
