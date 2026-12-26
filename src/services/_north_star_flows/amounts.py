"""CNY amounts of a flow row: transactions magnitude and the monthly ledger net."""

from __future__ import annotations

from typing import Any


def _amount_to_cny(amount_net, currency: str | None, fx_rate: float) -> float:
    """Convert a native-currency transactions.amount_net to a CNY MAGNITUDE.

    amount_net: numeric (float/Decimal/int) or None
    currency:   'USD' or 'CNY' (case-insensitive); anything else treated as CNY
    fx_rate:    the stored "today" USD→CNY rate, ctx.usd_cny_today() (once per top-level function)

    Sign contract (see AGENTS.md Rule 26): transactions.amount_net carries THREE
    different per-reader sign conventions with no normalization layer —
    CN_Fund_Excel / Gold_Excel / Insurance_Excel / AIA are always positive;
    Schwab_CSV stores buys negative; RSU_Excel stores sells negative. The raw
    sign therefore carries no reliable economic direction across sources, so
    this helper returns the ABSOLUTE MAGNITUDE in CNY — callers must derive
    inflow/outflow direction from `transaction_type` (LOWER()-cased), not from
    the stored sign.

    This function is used ONLY on the transactions path. FS-cash /
    income_expense_monthly amounts (read via `info["amount_cny"]` elsewhere in
    this module) deliberately do NOT flow through here: their sign is genuine
    economic direction (a cash-balance decrease, or income-minus-expense) and
    must NOT be abs()ed. Do not add this helper to that path.
    """
    if amount_net is None:
        return 0.0
    amt = abs(float(amount_net))
    return amt * fx_rate if (currency or "CNY").upper() == "USD" else amt


def _income_expense_net(payload_json: Any, mapping=None) -> float:
    """Net = total income - total expense for one income_expense_monthly row.

    Both sides are DERIVED from the 月度收支 leaf columns via the `ie_column`
    role mapping (src/services/ie_ledger.py) — never read from the Excel's own
    总收入合计 / 总支出 aggregates (owner ruling 2026-08-01). Same derivation as
    src/financial_analysis/cash_flow.py::parse_monthly_cash_flows, through the
    same shared helper: that function aggregates many rows into monthly
    buckets; this is the per-row equivalent needed for a single record_key.
    Note `total_outflow` includes investment, because the Excel's 总支出 does.
    """
    from src.services.ie_ledger import (  # noqa: PLC0415 — lazy, avoids an import cycle
        default_ie_column_mapping,
        payload_dict,
        role_totals,
    )

    payload = payload_dict(payload_json)
    if not payload:
        return 0.0
    totals = role_totals(payload, mapping if mapping is not None else default_ie_column_mapping())
    income = totals.gross_income
    expense = totals.total_outflow
    if income == 0 and expense == 0 and "amount" in payload and "type" in payload:
        amount = float(payload.get("amount", 0.0) or 0.0)
        flow_type = str(payload.get("type", "")).lower()
        if flow_type == "income":
            income = amount
        elif flow_type == "expense":
            expense = amount
    return round(income - expense, 2)
