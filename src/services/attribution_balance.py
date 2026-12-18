"""Balance-type assets in Monthly Attribution (backlog B44;
docs/archive/2026-12-12-attribution-unexplained.md; docs/api-specs/attribution.md "Balance-type assets").

Bank cash, broker cash, bonds, money funds and insurance are stored as a balance (quantity 1, or units
at price 1), so the quantity × price formula reads a deposit as a price gain. For these assets the
move less currency is classified from evidence, and what the evidence cannot settle stays in the
residual:

- ``BANK_CASH`` (``CASH_*`` of the Financial Summary, ``Wealth_CMB``): the owner's ``fs_cash_delta``
  tag (transfer or income); no tag → residual.
- ``BROKER_CASH`` (``CASH_USD``): the co-authority brokers' own ledger for the calendar month: buys and
  sells → trade, dividends and taxes → income, deposits and withdrawals → transfer; the rest → residual.
- ``BOND`` (``Bond_*`` of the Financial Summary): a move of at most ``BOND_INTEREST_MAX`` of the opening
  value → income (interest), a larger one → transfer (money invested or withdrawn).
- ``MONEY_FUND`` (CN funds of class ``Money Market``, units at price 1): the importer gives money put in and money used the same
  type, so when the recorded buys contradict the unit balance and the opposite direction fits it, they
  are money out. A leftover within ``MONEY_FUND_INTEREST_MAX`` is interest → income. When neither direction
  fits, the buys are not used and the rest of the move is money moved → transfer, flagged (B52): the units
  stay at price 1, so nothing else can move the balance.
- ``POLICY`` (``INS_*``): a new recorded value is never a price move; it stays in the residual with its
  own reason (``policy_value_updated``).

Amounts are in the reporting currency of the boundary rows and of ``rates``. Read only.
"""
from __future__ import annotations

from typing import List, Optional

from src.services.north_star_flows import FS_CASH_SOURCE, _is_fs_cash_asset

BANK_CASH, BROKER_CASH, BOND, MONEY_FUND, POLICY = "bank_cash", "broker_cash", "bond", "money_fund", "policy"
BROKER_CASH_ID = "CASH_USD"
# Observed 2026: interest months move 0.12-0.29%, money months 17% and more.
BOND_INTEREST_MAX = 0.01
# Observed 2026: 0.04-0.15% a month.
MONEY_FUND_INTEREST_MAX = 0.005
_UNIT_TOLERANCE = 1.0  # units (CNY) a money fund may end below its ledger: rounding of the recorded rows

_TAG_BUCKET = {"external_contribution": "transfer", "internal_transfer": "transfer",
               "income_reinvested": "income"}
_LEDGER_BUCKET = {"buy": "trade", "sell": "trade", "dividend": "income", "tax_adjustment": "income",
                  "interest": "income", "other": "transfer", "transfer_in": "transfer",
                  "transfer_out": "transfer"}
_UNITS_IN = ("buy", "dividend_reinvest", "transfer_in", "adjustment_buy")
_UNITS_OUT = ("sell", "transfer_out")


def money_fund_ids(db) -> "frozenset[str]":
    return frozenset(r[0] for r in db.execute(
        "SELECT canonical_id FROM asset_registry WHERE asset_class = 'Money Market'").fetchall())


def balance_kind(asset_id: str, start: Optional[dict], end: Optional[dict],
                 money_funds: "frozenset[str]" = frozenset()) -> Optional[str]:
    """The balance kind of an asset-month from its boundary rows, or None for a priced asset."""
    rows = [r for r in (start, end) if r]
    sources = {s for r in rows for s in (r.get("sources") or ())}
    if asset_id == BROKER_CASH_ID and FS_CASH_SOURCE not in sources:
        return BROKER_CASH
    if _is_fs_cash_asset(asset_id):
        return BANK_CASH
    if asset_id.startswith("Bond_") and FS_CASH_SOURCE in sources:
        return BOND
    if asset_id.startswith("INS_"):
        return POLICY
    held = [r for r in rows if r["quantity"]]
    if asset_id in money_funds and "CN_Fund_Excel" in sources and held and all(r.get("market_price_unit") == 1 for r in held):
        return MONEY_FUND
    return None


def legacy_transition(start: Optional[dict], end: Optional[dict]) -> bool:
    """A history-floor row on one side only: the two balances are not comparable."""
    return bool(start and end and bool(start.get("is_legacy")) != bool(end.get("is_legacy")))


def guarded_transition(kind: Optional[str], start: Optional[dict], end: Optional[dict], detected: bool) -> bool:
    """The source-change guard for a balance kind (CNY and reporting-currency attribution alike).

    Broker cash and bonds: only a history-floor row on one side (a tenfold balance is a movement). A policy
    whose recorded value is the same at both ends (B54): no guard, there is nothing to explain."""
    if kind in (BROKER_CASH, BOND):
        return legacy_transition(start, end)
    if kind == POLICY and start and end and round((end.get("market_value") or 0.0)
                                                  - (start.get("market_value") or 0.0), 2) == 0:
        return False
    return detected


def _unit_gap(start: Optional[dict], end: Optional[dict], events: List[dict]) -> float:
    """Units the month's recorded events do not explain (positive = more units than recorded)."""
    moved = sum(abs(e["quantity"]) * (1 if e["type"] in _UNITS_IN else -1 if e["type"] in _UNITS_OUT else 0)
                for e in events)
    return (end["quantity"] if end else 0.0) - (start["quantity"] if start else 0.0) - moved


def _is_interest(gap: float, start: Optional[dict], end: Optional[dict]) -> bool:
    held = max(start["quantity"] if start else 0.0, end["quantity"] if end else 0.0)
    return -_UNIT_TOLERANCE <= gap <= MONEY_FUND_INTEREST_MAX * held


def money_fund_events(start: Optional[dict], end: Optional[dict], events: List[dict]) -> List[dict]:
    """``events`` with the buys read as money out when only that direction fits the unit balance, and
    without them when neither direction does (B52)."""
    if _is_interest(_unit_gap(start, end, events), start, end):
        return events
    turned = [dict(e, type="sell") if e["type"] == "buy" else e for e in events]
    if _is_interest(_unit_gap(start, end, turned), start, end):
        return turned
    return [e for e in events if e["type"] != "buy"]


def _broker_cash(eff: dict, start: Optional[dict], end: Optional[dict], ledger: List[dict],
                 rates, rate_day) -> dict:
    """Trade, income and transfer from the brokers' ledger at dated rates; currency on the opening
    balance and on each movement. A movement with no dated rate stays in the residual."""
    currency = (end or start)["currency"]
    n0 = (start.get("native") or 0.0) if start else 0.0
    r0 = start.get("fx_rate") if start else None
    r1 = (end.get("fx_rate") if end else None) or rates.get(currency, rate_day)
    fx: Optional[float] = None if r1 is None or (n0 and r0 is None) else (n0 * (r1 - r0) if n0 else 0.0)
    out = {"trade": 0.0, "income": 0.0, "transfer": 0.0}
    missing = 0
    for ev in ledger:
        bucket, amount = _LEDGER_BUCKET.get(ev["type"]), ev["amount_net"]
        if bucket is None or not amount:
            continue
        r_i = rates.get(ev["currency"], ev["date"])
        if r_i is None:
            missing += 1
            continue
        out[bucket] += amount * r_i
        if fx is not None and ev["currency"].upper() == currency.upper():
            fx += amount * (r1 - r_i)
    return {**eff, **out, "price": 0.0, "fx": fx, "fx_rate_missing": missing}


def settle(kind: Optional[str], eff: dict, *, delta: float, start: Optional[dict], end: Optional[dict],
           events: List[dict], ledger: List[dict], tag: Optional[str], rates, rate_day) -> dict:
    """``eff`` (attribution_fx.asset_effects) for a balance-type asset. ``absorb`` names the effect that
    takes the rest of the move (``transfer`` / ``income``); None leaves the rest in the residual.
    ``delta`` = the month's value change. ``events`` as given to asset_effects."""
    if kind == BANK_CASH:
        return {**eff, "price": 0.0, "absorb": _TAG_BUCKET.get(tag)}
    if kind == BROKER_CASH:
        return {**_broker_cash(eff, start, end, ledger, rates, rate_day), "absorb": None}
    if kind == BOND:
        opening, rest = (start["market_value"] if start else 0.0), delta - (eff["fx"] or 0.0)
        if abs(rest) > BOND_INTEREST_MAX * abs(opening):
            absorb = "transfer"
        else:  # with the currency part unknown a small move may be currency: leave it visible
            absorb = "income" if eff["fx"] is not None else None
        return {**eff, "price": 0.0, "absorb": absorb}
    if kind == MONEY_FUND:
        fits = _is_interest(_unit_gap(start, end, events), start, end)
        return {**eff, "absorb": "income"} if fits else {**eff, "absorb": "transfer", "unrecorded": True}
    if kind == POLICY:
        return {**eff, "price": 0.0, "absorb": None}
    return {**eff, "absorb": None}


def broker_ledger(db, sources, m_start, m_end, counted_sql: str, counted_params) -> List[dict]:
    """The co-authority brokers' cash movements dated in the month (every asset, signed as stored)."""
    if not sources:
        return []
    rows = db.execute(
        f"""
        SELECT transaction_date, LOWER(transaction_type), amount_net, COALESCE(currency, 'USD')
        FROM transactions
        WHERE source_system IN ({", ".join(["?"] * len(sources))})
          AND transaction_date >= ? AND transaction_date <= ? AND COALESCE(amount_net, 0) <> 0
          AND {counted_sql}
        ORDER BY transaction_date
        """,
        [*sorted(sources), str(m_start), str(m_end), *counted_params],
    ).fetchall()
    return [{"date": d, "type": t, "amount_net": float(a), "currency": c} for d, t, a, c in rows]
