"""src.services.advisor_pages helpers (Program RVW WS-3/4). No database needed."""
from __future__ import annotations

import inspect
from datetime import date, timedelta

from src.services import advisor_pages as ap


def test_verdict_status():
    traded = date(2026, 5, 1)
    assert ap.verdict_status(None, traded, traded + timedelta(days=29)) == ap.STATUS_AWAITING
    assert ap.verdict_status(None, traded, traded + timedelta(days=30)) == ap.STATUS_DUE
    assert ap.verdict_status("neutral", traded, traded) == ap.STATUS_JUDGED
    assert ap.verdict_status("regret", traded, traded + timedelta(days=90)) == ap.STATUS_JUDGED


def test_verifiable_statuses_match_the_verify_endpoint():
    """links.verify follows what POST /ai-advisor/trades/{id}/verify accepts."""
    from src.api.routes.ai_advisor import verify_trade

    src = inspect.getsource(verify_trade)
    assert "IN ('pending', 'pending_window', 'unmatched')" in src
    assert 'existing.get("verification_status") or "pending"' in src  # NULL reads as pending
    assert ap.VERIFIABLE_STATUSES == ("pending", "pending_window", "unmatched")


def test_router_is_in_the_single_router_list():
    from src.api.main import ALL_ROUTERS
    from src.api.routes.advisor_pages import router

    assert router in ALL_ROUTERS
