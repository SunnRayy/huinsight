"""Integrity checks for the two reporting currencies (Program DCY WS-7; docs/api-specs/dual-currency-integrity.md).

``usd_view_value_parity`` (I1): the USD net worth served native first, times today's stored
rate, equals the CNY net worth of the same holdings set. Plain SQL, an independent derivation
of ``money.holdings_value.value_in_r`` (ADR-030 item 3: checks take no ``ReportingContext``).

``fx_effect_account_identity`` (I2): price + currency = total per account row, the asset rows
add up to their account, and the reconciliation with the bridge's FX line is within 1 yuan.

Both are advisory (not in ``BLOCKING_CHECKS``): a source that did not sync since the rate moved
is not corrupt data. ``CheckResult`` is imported inside each function (circular import, as
``fx_checks``).
"""
from __future__ import annotations

import logging

from src.validation import fx_checks

logger = logging.getLogger(__name__)

#: Parity tolerance as a fraction of the CNY net worth (D1's 0.5 %).
PARITY_TOLERANCE = 0.005
#: Identity tolerance per account row, in yuan.
IDENTITY_TOLERANCE_CNY = 0.01
_MAX_ROWS_IN_DETAILS = 5

PARITY_THRESHOLD = ("|NW_USD x u - NW_CNY| <= 0.5% of NW_CNY; "
                    "every current USD row has a native amount")
IDENTITY_THRESHOLD = ("price + currency = total within 0.01 per account row; "
                      "sum of asset rows + remainder = account within 0.01 per row; "
                      "|reconciliation difference| <= 1 CNY")

# The net_worth_plausible set: per-asset latest non-shadow rows with a positive value (Rule 3).
_CURRENT_SET = """
    WITH latest AS (
        SELECT asset_id, MAX(snapshot_date) AS max_date
        FROM holdings WHERE is_shadow = FALSE GROUP BY asset_id
    ), cur AS (
        SELECT h.* FROM holdings h
        JOIN latest l ON h.asset_id = l.asset_id AND h.snapshot_date = l.max_date
        WHERE h.is_shadow = FALSE AND h.market_value > 0
    )
"""
_IS_USD = "UPPER(COALESCE(currency, 'CNY')) = 'USD'"


def check_usd_view_value_parity(connector):
    """USD net worth (native first) x today's rate = CNY net worth within 0.5 %. Advisory."""
    from src.services.money.native import has_native_columns
    from src.validation.data_integrity_gate import CheckResult

    name = "usd_view_value_parity"

    def skipped(why: str, reason: str):
        return CheckResult(name=name, passed=True, actual_value=why, threshold=PARITY_THRESHOLD,
                           details=reason, skipped=True)

    if not has_native_columns(connector):
        return skipped("no_native_columns", "holdings has no native-value columns (before V212) - skipped.")
    rate, skip = fx_checks.stored_usd_cny_or_skip(connector, name, PARITY_THRESHOLD)
    if skip is not None:
        return skip
    nw_cny, n_usd = connector.execute(
        _CURRENT_SET + f"SELECT COALESCE(SUM(market_value), 0), "
        f"COUNT(*) FILTER (WHERE {_IS_USD}) FROM cur").fetchone()
    nw_cny, n_usd = float(nw_cny), int(n_usd)
    if n_usd == 0 or rate is None or nw_cny <= 0:
        return skipped("no_usd_rows", "No current USD row to compare - skipped.")
    gap = float(connector.execute(
        _CURRENT_SET + "SELECT COALESCE(SUM(CAST(market_value_native AS DOUBLE) * ? "
        f"- CAST(market_value AS DOUBLE)), 0) FROM cur WHERE {_IS_USD} "
        "AND market_value_native IS NOT NULL", [float(rate)]).fetchone()[0])
    gap_pct = abs(gap) / nw_cny * 100.0
    off_where = (f"{_IS_USD} AND fx_rate IS NOT NULL "
                 "AND ABS(CAST(fx_rate AS DOUBLE) / ? - 1) > 0.005")
    n_off = int(connector.execute(_CURRENT_SET + f"SELECT COUNT(*) FROM cur WHERE {off_where}",
                                  [float(rate)]).fetchone()[0])
    n_missing = int(connector.execute(
        _CURRENT_SET + f"SELECT COUNT(*) FROM cur WHERE {_IS_USD} "
        "AND market_value_native IS NULL AND market_value <> 0").fetchone()[0])
    sample = connector.execute(
        _CURRENT_SET + "SELECT asset_id, source_system, CAST(snapshot_date AS VARCHAR) FROM cur "
        f"WHERE ({off_where}) OR ({_IS_USD} AND market_value_native IS NULL AND market_value <> 0) "
        f"ORDER BY snapshot_date, asset_id LIMIT {_MAX_ROWS_IN_DETAILS}", [float(rate)]).fetchall()
    passed = gap_pct <= PARITY_TOLERANCE * 100.0 and n_missing == 0
    details = f"{n_off} USD row(s) valued off today's rate; {n_missing} USD row(s) without native amount."
    if sample:
        details += " e.g. " + ", ".join(f"({a}, {s}, {d})" for a, s, d in sample)
    if not passed:
        details += (" Fix: sync the stale source, or fill the native amount; the CNY figure of "
                    "such a row is the stale one.")
    return CheckResult(
        name=name, passed=passed, threshold=PARITY_THRESHOLD, details=details,
        actual_value=f"gap {gap_pct:.2f}% of net worth; {n_off} USD rows off today's rate"
                     + (f"; {n_missing} without native" if n_missing else ""))


def _identity_breaks(accounts: list, assets: list) -> tuple:
    """(breaks, known_rows, unknown_rows, descriptions) per spec I2 items 1 and 2."""
    breaks, known, unknown = [], 0, 0
    for row in accounts:
        parts = (row.get("price_effect"), row.get("currency_effect"), row.get("total_change"))
        if any(p is None for p in parts):
            unknown += 1
            continue
        known += 1
        if abs(parts[0] + parts[1] - parts[2]) > IDENTITY_TOLERANCE_CNY:
            breaks.append(f"identity:{row.get('key')}")
    for row in accounts:
        effect = row.get("currency_effect")
        members = [a for a in assets if a.get("group") == row.get("key")]
        if effect is None or not members or any(m.get("currency_effect") is None for m in members):
            continue
        total = sum(m["currency_effect"] for m in members)
        if abs(total - effect) > IDENTITY_TOLERANCE_CNY * (1 + len(members)):
            breaks.append(f"accounts_vs_assets:{row.get('key')}")
    return breaks, known, unknown


def check_fx_effect_account_identity(connector):
    """Account-level currency-effect identity and reconciliation on the real data. Advisory."""
    from src.services.fx_effect.engine import compute_fx_effect
    from src.services.fx_effect.reconcile import GAP_TOLERANCE_CNY
    from src.validation.data_integrity_gate import CheckResult

    name = "fx_effect_account_identity"
    if not fx_checks._has_foreign_exposure(connector):
        return CheckResult(name=name, passed=True, actual_value="no_foreign_currency_data",
                           threshold=IDENTITY_THRESHOLD, skipped=True,
                           details="No USD/HKD holdings or transactions - skipped.")
    _rate, skip = fx_checks.stored_usd_cny_or_skip(connector, name, IDENTITY_THRESHOLD)
    if skip is not None:
        return skip
    try:
        by_account = compute_fx_effect(connector, period="all", group_by="account")
        by_asset = compute_fx_effect(connector, period="all", group_by="asset")
    except Exception as exc:  # the type name only: a message could carry values
        return CheckResult(name=name, passed=False, actual_value=f"engine raised {type(exc).__name__}",
                           threshold=IDENTITY_THRESHOLD,
                           details=f"compute_fx_effect raised {type(exc).__name__}.")
    accounts, assets = by_account["rows"], by_asset["rows"]
    breaks, known, unknown = _identity_breaks(accounts, assets)
    recon = by_account.get("reconciliation")
    recon_ok = recon is None or abs(recon["difference"]) <= GAP_TOLERANCE_CNY
    if not recon_ok:
        breaks.append("reconciliation")
    problems = ",".join(by_account.get("problems") or []) or "none"
    complete = (by_account.get("total") or {}).get("complete")
    return CheckResult(
        name=name, passed=not breaks, threshold=IDENTITY_THRESHOLD,
        actual_value=(f"{len(breaks)} identity breaks in {known} known account rows; "
                      + ("reconciliation within 1 CNY" if recon_ok else "reconciliation gap over 1 CNY")),
        details=(f"Breaks: {', '.join(breaks) or 'none'}. Info: {unknown} account row(s) with an "
                 f"unknown part, {len(assets)} asset rows, total.complete={complete}, "
                 f"problems={problems}."))
