"""Ultrareview round 2 (PR #84) fixes: unknown stays unknown on the forecast and review paths."""

from unittest.mock import patch

import pytest

from tests.services.test_ie_ledger_in_r import _usd, conn  # noqa: F401 — fixture


def test_review_markdown_says_unknown_for_an_unknown_glide_path():
    from src.services.ai_advisor.review_generator import _render_north_star_markdown
    panel = {"glide_path": {"reachable": None, "years_to_target": None,
                            "assumptions": {"current_nw": None, "trailing_twr_pct": None}}}
    text = _render_north_star_markdown(panel)
    assert "Glide path: unknown (an input is unknown)" in text
    assert "current_nw=unknown" in text
    assert "not reachable" not in text


def test_review_markdown_keeps_known_values():
    from src.services.ai_advisor.review_generator import _render_north_star_markdown
    panel = {"glide_path": {"reachable": False, "years_to_target": None,
                            "assumptions": {"current_nw": 1200000.0, "trailing_twr_pct": 5.5}}}
    text = _render_north_star_markdown(panel)
    assert "not reachable within 60y" in text and "current_nw=¥1,200,000" in text


def test_legacy_amount_type_payload_converts_to_r(conn):  # noqa: F811
    from src.services.ie_ledger import default_ie_column_mapping
    from src.services.ie_ledger_in_r import payload_in_r
    from src.services.north_star_flows import _income_expense_net
    mapping = default_ie_column_mapping()
    converted, reason = payload_in_r({"amount": 7100.0, "type": "income"}, mapping, "2026-05-01", _usd(conn))
    assert reason is None
    assert _income_expense_net(converted, mapping) == pytest.approx(1000.0)  # 7,100 at 7.10, not 7,100


def test_projection_initial_value_failure_is_unknown_not_zero(conn):  # noqa: F811
    from src.financial_analysis.monte_carlo import calculate_portfolio_projection
    with patch("src.services.money.holdings_value.r_sums_sql", side_effect=RuntimeError("boom")):
        result = calculate_portfolio_projection(conn, years=2, num_simulations=10, seed=1, ctx=_usd(conn))
    assert result["initial_value"] is None
    assert result["initial_value_reason"] == "computation_failed"
    assert result["percentiles"] is None


@pytest.mark.asyncio
async def test_projection_defaults_survive_a_failing_average(conn):  # noqa: F811
    from src.api.routes.analytics import get_projection_defaults
    with patch("src.financial_analysis.projection_defaults.avg_monthly_investment_in_r",
               side_effect=RuntimeError("boom")), \
         patch("src.services.investment_contributions.contributions_summary_v2",
               return_value={"window_start_month": "2026-01"}):
        body = await get_projection_defaults(db=conn, ctx=_usd(conn))
    assert body["avg_monthly_investment_12m"] is None
    assert "suggested_return" in body


@pytest.mark.asyncio
async def test_lifetime_bridge_error_has_no_raw_exception_text(conn):  # noqa: F811
    from src.api.routes.performance import get_lifetime_bridge
    with patch("src.services.pnl.bridge.build_lifetime_bridge", side_effect=RuntimeError("secret path /x")):
        body = await get_lifetime_bridge(include_non_rebalanceable=False, db=conn, ctx=_usd(conn))
    assert body["reason"] == "computation_failed" and "secret" not in str(body)
