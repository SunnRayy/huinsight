
from datetime import date
from typing import List, Tuple, Optional, Any
import logging
import math
from src.data_manager.currency_converter import get_default_usd_cny_rate
from src.services.money import fx

logger = logging.getLogger(__name__)


def _stored_usd_cny_today(db: Any) -> float:
    """Newest stored USDCNY row (money-conversion-layer.md A5 row 12); never the live chain.

    A check path (the integrity gate runs ``calculate_portfolio_xirr``) has no request
    context: with no stored row at all the configured fallback is used, with a WARNING.
    """
    try:
        row = fx.latest(db, "USDCNY")
    except Exception as exc:  # e.g. a DB without fx_daily
        logger.warning("XIRR: stored USD/CNY lookup failed (%s)", type(exc).__name__)
        row = None
    if row is not None:
        return row.rate
    rate = get_default_usd_cny_rate()
    logger.warning("XIRR: no stored USD/CNY row in fx_daily; USD amounts use the configured fallback %s", rate)
    return rate

OUTFLOW_TRANSACTION_TYPES = frozenset(
    {
        "buy",
        "premium_payment",
        "vest",
        "rsu_vest",
        "transfer_in",
        "dividend_reinvest",
        "tax_adjustment",
    }
)
INFLOW_TRANSACTION_TYPES = frozenset(
    {
        "sell",
        "transfer_out",
        "dividend",
        "dividend_cash",
        "interest",
    }
)

def xnpv(rate: float, cashflows: List[Tuple[date, float]]) -> float:
    """
    Calculate Net Present Value for irregular intervals.
    
    Args:
        rate: Annual discount rate
        cashflows: List of (date, amount)
        
    Returns:
        NPV
    """
    if rate <= -1.0:
        return float('inf')
        
    t0 = cashflows[0][0]
    return sum([cf / ((1 + rate) ** ((d - t0).days / 365.0)) for d, cf in cashflows])

def calculate_xirr(
    cashflows: List[Tuple[date, float]],
    guess: float = 0.1
) -> Optional[float]:
    """
    Calculate XIRR (Extended Internal Rate of Return).

    Args:
        cashflows: List of (date, amount) tuples.
                   Negative = outflow (investment), Positive = inflow (return).
        guess: Initial guess for rate

    Returns:
        Annualized return rate, or None if doesn't converge
    """
    if not cashflows or len(cashflows) < 2:
        return None
        
    # Verify signs
    amounts = [cf[1] for cf in cashflows]
    if all(a >= 0 for a in amounts) or all(a <= 0 for a in amounts):
        return None
        
    # Sort by date
    cashflows.sort(key=lambda x: x[0])
    
    try:
        # Solve for rate where XNPV = 0
        # Search range [-0.99, 1000.0] (from -99% to 100,000%)
        from scipy.optimize import brentq  # lazy: ~0.3 s of every cold start otherwise
        result = brentq(lambda r: xnpv(r, cashflows), -0.99, 1000.0, maxiter=100)
        if result > 5.0:
            logger.warning(f"XIRR solution {result:.1%} exceeds 500% — verify cash flows are correct")
        return result
    except Exception as e:
        logger.warning(f"XIRR calculation failed: {e}")
        return None

def calculate_portfolio_xirr(
    db: Any,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    include_asset_ids: Optional[List[str]] = None,
) -> Optional[float]:
    """
    Calculate XIRR for the entire portfolio.
    
    Args:
        db: DatabaseConnector or mock
        
    Returns:
        Annualized XIRR
    """
    try:
        # 1. Fetch all transactions (Cashflows)
        # Buy: Outflow (Negative)
        # Sell: Inflow (Positive)
        # Dividend: Inflow (Positive)
        # Deposit/Withdrawal: Adjust accordingly if tracked, but usually covered by Buy/Sell of assets?
        # Actually, XIRR is usually calculating return on *investment*.
        # Cash In = Buy (Amount we put IN to buy assets) -> OUTFLOW from pocket
        # Cash Out = Sell (Amount we get OUT) -> INFLOW to pocket
        # Dividend = INFLOW
        
        # Query
        normalized_asset_ids = None
        if include_asset_ids is not None:
            normalized_asset_ids = sorted({aid for aid in include_asset_ids if aid})
            if not normalized_asset_ids:
                return None

        # Find which assets we are looking at to build the correct deduplication clause
        from src.services.transaction_source_selector import build_source_filter_clauses
        
        assets_to_filter = normalized_asset_ids
        if assets_to_filter is None:
            tx_assets = db.execute("SELECT DISTINCT asset_id FROM transactions WHERE is_provisional = FALSE").fetchall()
            assets_to_filter = sorted({r[0] for r in tx_assets if r and r[0]})
            
        dedup_clause, dedup_params = build_source_filter_clauses(db, assets_to_filter)
        
        tx_filter = f" AND {dedup_clause}"
        tx_params = list(dedup_params)
        
        if start_date:
            tx_filter += " AND transaction_date >= ?"
            tx_params.append(start_date)
        if end_date:
            tx_filter += " AND transaction_date <= ?"
            tx_params.append(end_date)

        tx_query = f"""
            SELECT asset_id, transaction_date, transaction_type, amount_net, currency
            FROM transactions
            WHERE is_provisional = FALSE
            {tx_filter}
        """
        rows = db.execute(tx_query, tx_params or None).fetchall()
        
        cashflows = []
        asset_currency_map: dict[str, str] = {}
        usd_cny: Optional[float] = None  # the stored today rate, read on the first USD amount

        for row in rows:
            asset_id = row[0]
            dt = row[1]
            # Ensure date object
            if isinstance(dt, str):
                dt = date.fromisoformat(dt)
            elif hasattr(dt, 'date'):
                dt = dt.date()
                
            typ = row[2].lower()
            amt = float(row[3] or 0.0)
            currency = str(row[4] or 'CNY')
            if asset_id and asset_id not in asset_currency_map:
                asset_currency_map[asset_id] = currency
            
            if amt == 0:
                continue
                
            if typ in OUTFLOW_TRANSACTION_TYPES:
                # We spent money -> Negative
                signed_amount = -abs(amt)
            elif typ in INFLOW_TRANSACTION_TYPES:
                # We received money -> Positive
                signed_amount = abs(amt)
            else:
                continue

            if currency == 'USD':
                usd_cny = usd_cny if usd_cny is not None else _stored_usd_cny_today(db)
                signed_amount *= usd_cny
            cashflows.append((dt, signed_amount))
                
        # 2. Add Terminal Value (Current Portfolio Value)
        # Treated as if we sold everything today -> Positive Inflow
        snapshot_filter = ""
        snapshot_params = []
        if normalized_asset_ids is not None:
            placeholders = ", ".join(["?"] * len(normalized_asset_ids))
            snapshot_filter += f" AND asset_id IN ({placeholders})"
            snapshot_params.extend(normalized_asset_ids)
        if start_date:
            snapshot_filter += " AND snapshot_date >= ?"
            snapshot_params.append(start_date)
        if end_date:
            snapshot_filter += " AND snapshot_date <= ?"
            snapshot_params.append(end_date)

        val_query = f"""
            WITH latest_per_asset AS (
                SELECT asset_id, MAX(snapshot_date) as latest_date
                FROM holdings
                WHERE is_shadow = FALSE {snapshot_filter}
                GROUP BY asset_id
            )
            SELECT
                h.asset_id,
                MAX(h.currency) AS currency,
                SUM(COALESCE(h.quantity, 0) * COALESCE(h.market_price_unit, 0)) AS native_terminal_value,
                SUM(COALESCE(h.market_value, 0)) AS cny_terminal_value
            FROM holdings h
            JOIN latest_per_asset lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
            WHERE h.is_shadow = FALSE 
            GROUP BY h.asset_id
        """
        terminal_val = 0.0
        for asset_id, holding_currency, native_terminal_value, cny_terminal_value in db.execute(
            val_query, snapshot_params or None
        ).fetchall():
            asset_currency = asset_currency_map.get(asset_id, holding_currency or 'CNY')
            if asset_currency == 'USD':
                usd_cny = usd_cny if usd_cny is not None else _stored_usd_cny_today(db)
                terminal_val += float(native_terminal_value or 0.0) * usd_cny
            else:
                terminal_val += float(cny_terminal_value or 0.0)
            
        today = date.today()
        # Ensure terminal value date is >= last cashflow
        if cashflows:
            last_date = max(c[0] for c in cashflows)
            if today < last_date:
                today = last_date
                
        cashflows.append((today, terminal_val))
        logger.debug(
            'XIRR constant-FX method: USD cashflows converted at the stored today rate=%s. '
            'Terminal value for USD assets = quantity * market_price_unit * rate. '
            'CNY assets unchanged. FX timing effects stripped.',
            usd_cny
        )
        
        # 3. Calculate
        return calculate_xirr(cashflows)
        
    except Exception as e:
        logger.error(f"Error calculating portfolio XIRR: {e}")
        raise e


def calculate_investment_account_xirr(
    db: Any,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Optional[dict]:
    """Dated account return in CNY, matching TWR scope and input version (CNY wrapper).

    Endpoint values and flow FX have already been qualified by the shared loader.
    No security trades or current holdings/FX are consulted here.
    """
    from src.financial_analysis.twr import load_investment_return_inputs

    inputs = load_investment_return_inputs(db, start_date, end_date, require_monthly_values=False)
    if inputs is None:
        return None
    result = xirr_from_inputs(inputs)
    return {('residual_cny' if key == 'residual' else key): value for key, value in result.items()}


def xirr_from_inputs(inputs: dict) -> dict:
    """XIRR of the two-endpoint vector of qualified inputs, in the inputs' currency (pure;
    returns-in-usd.md A1.2). Neutral key ``residual``; the CNY wrapper names it ``residual_cny``."""
    from scipy.optimize import brentq  # lazy, see above

    snapshots, flows = inputs['snapshots'], inputs['cashflows']
    first, last = snapshots[0], snapshots[-1]
    by_date = {first['date']: -first['value']}
    for flow in flows:
        by_date[flow['date']] = by_date.get(flow['date'], 0.0) - flow['amount']
    by_date[last['date']] = by_date.get(last['date'], 0.0) + last['value']
    vector = sorted((day, amount) for day, amount in by_date.items() if amount != 0)
    result = {
        **{key: value for key, value in inputs.items() if key not in ('snapshots', 'cashflows')},
        'method': 'dated_external_flow_xirr',
        'annualized': None,
        'residual': None,
        'solver_status': 'no_solution',
    }
    if len(vector) < 2 or any(not math.isfinite(amount) for _, amount in vector):
        return result
    signs = [amount > 0 for _, amount in vector]
    changes = sum(left != right for left, right in zip(signs, signs[1:]))
    if changes == 0:
        return result
    rate = calculate_xirr(vector)
    if changes > 1:
        # Scan log(1+r) to expose distinct crossing roots in the solver range.
        # A finite scan cannot exclude tangent roots; keep that limitation explicit.
        grid = [math.expm1(math.log(0.01) + i * (math.log(1001) - math.log(0.01)) / 240)
                for i in range(241)]
        roots = [] if rate is None else [rate]
        try:
            for left, right in zip(grid, grid[1:]):
                low, high = xnpv(left, vector), xnpv(right, vector)
                if not math.isfinite(low) or not math.isfinite(high):
                    result['solver_status'] = 'numerical_failure'
                    return result
                if low == 0:
                    roots.append(left)
                elif (low < 0) != (high < 0):
                    roots.append(brentq(lambda candidate: xnpv(candidate, vector), left, right))
        except (OverflowError, ValueError, ZeroDivisionError, RuntimeError):
            result['solver_status'] = 'numerical_failure'
            return result
        unique = []
        for root in sorted(roots):
            if not unique or abs(root - unique[-1]) > 1e-7 * max(1.0, abs(root)):
                unique.append(root)
        if len(unique) > 1:
            result['solver_status'] = 'multiple_roots'
            return result
        rate = unique[0] if unique else None
    if rate is None or not math.isfinite(rate):
        result['solver_status'] = 'no_converged_root_in_solver_range'
        return result
    residual = abs(xnpv(rate, vector))
    result['residual'] = residual
    if not math.isfinite(residual) or residual > 0.01:
        result['solver_status'] = 'residual_too_large'
        return result
    result.update(annualized=rate, solver_status=(
        'solved_ambiguity_not_ruled_out' if changes > 1 else 'solved'
    ))
    return result
