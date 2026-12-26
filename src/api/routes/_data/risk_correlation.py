"""Asset-class correlation matrix endpoint."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_db
from src.api.routes._data import facade
from src.database.connector import DatabaseConnector

router = APIRouter()


@router.get("/risk/correlation")
async def get_risk_correlation(
    level: str = "top",
    include_non_rebalanceable: bool = Query(default=False),
    db: DatabaseConnector = Depends(get_db)
):
    """Get empirical asset class correlation matrix from authoritative holdings history."""
    f = facade()
    try:
        from src.api.routes.performance import fetch_included_asset_ids
        from src.api.routes._correlation_grid import (
            GRID_LABELS,
            build_grid,
            class_evidence as class_evidence_for,
            classify_returns,
            detect_grid_frequency,
            intra_period_lag_days,
            jump_scale_for,
            window_days_for,
        )

        level_key = "sub" if (level or "").strip().lower() == "sub" else "top"

        exclude = not include_non_rebalanceable
        include_asset_ids = fetch_included_asset_ids(db) if exclude else None

        def empty_payload(method: str = "empirical_holdings", window_start: str = "", window_end: str = ""):
            return {
                "matrix": [],
                "assets": [],
                "method": method,
                "effective_periods": 0,
                "overlap_min": 0,
                "overlap_median": 0,
                "insufficient_pairs": 0,
                "total_pairs": 0,
                "measured_pairs": 0,
                "stale_threshold_days": f.CORR_STALE_THRESHOLD_DAYS,
                "stale_class_readers": {},
                "window_start": window_start,
                "window_end": window_end,
                "min_overlap_periods": f.CORR_MIN_OVERLAP_PERIODS,
                "winsor_p_low": f.CORR_WINSOR_P_LOW,
                "winsor_p_high": f.CORR_WINSOR_P_HIGH,
                "excluded_jump_dates": [],
                "excluded_jump_points_count": 0,
                "excluded_jump_points_by_class": {},
                "clipped_points_by_class": {},
                "clipped_pair_share": 0.0,
                "grid_frequency": "",
                "grid_label": "",
                "window_days": f.CORR_WINDOW_DAYS,
                "bridged_return_share": 0.0,
                "fabricated_returns_suppressed": 0,
                "max_intra_period_lag_days": 0,
                "mean_intra_period_lag_days": 0.0,
                "class_evidence": {},
                "return_basis": "CNY",
            }

        if include_asset_ids is not None and not include_asset_ids:
            return empty_payload()

        class_expr = (
            "COALESCE(parent_tc.name, tc.name, r.asset_class, 'Unknown')"
            if level_key == "top"
            else "COALESCE(tc.name, r.asset_class, 'Unknown')"
        )
        tx_filter = ""
        query_params = []
        if include_asset_ids is not None:
            placeholders = ", ".join(["?" for _ in include_asset_ids])
            tx_filter = f" AND auth.asset_id IN ({placeholders})"
            query_params = list(include_asset_ids)

        # B54: a history-floor (PIS) row at a month end carries the quantity of its export day, not of that
        # day; Monthly Attribution's opening of the next month is the value the trade ledger proves (B52).
        query = f"""
            WITH auth AS (
                SELECT
                    h.asset_id,
                    h.snapshot_date,
                    h.source_system,
                    h.market_value,
                    ROW_NUMBER() OVER (
                        PARTITION BY h.asset_id, h.snapshot_date
                        ORDER BY h.is_shadow ASC
                    ) AS rn
                FROM holdings h
            )
            SELECT
                auth.snapshot_date,
                {class_expr} AS asset_class,
                SUM(COALESCE(am.mv_start, auth.market_value)) AS total_value
            FROM auth
            LEFT JOIN attribution_monthly am
              ON auth.source_system = 'PIS_Historical' AND am.asset_id = auth.asset_id
             AND am.month = CAST(auth.snapshot_date + INTERVAL 1 DAY AS DATE)
             AND auth.snapshot_date = LAST_DAY(auth.snapshot_date)
            LEFT JOIN asset_registry r ON auth.asset_id = r.canonical_id
            LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
            LEFT JOIN taxonomy_classes parent_tc ON tc.parent_id = parent_tc.id
            WHERE auth.rn = 1{tx_filter}
            GROUP BY 1, 2
            ORDER BY 1, 2
        """
        rows = db.execute(query, query_params or None).fetchall()
        if not rows:
            return empty_payload()

        pivot_data: dict = {}
        for snapshot_date, asset_class, total_value in rows:
            if snapshot_date is None:
                continue
            label = str(asset_class or "Unknown")
            if label in ("Unknown", "Unclassified"):
                continue
            if snapshot_date not in pivot_data:
                pivot_data[snapshot_date] = {}
            pivot_data[snapshot_date][label] = (
                pivot_data[snapshot_date].get(label, 0.0) + float(total_value or 0.0)
            )

        if not pivot_data:
            return empty_payload()

        pivot = pd.DataFrame(pivot_data).T.sort_index()
        pivot.index = pd.to_datetime(pivot.index)
        if pivot.empty or len(pivot) < 3:
            return empty_payload()

        # Pick the grid from the data BEFORE trimming, so a slow class's cadence
        # is measured over its own history rather than over whatever survives a
        # 180-day cut (six month-end snapshots is not enough to time a cadence).
        grid_freq, _slowest_gap = detect_grid_frequency(pivot)
        window_days = window_days_for(grid_freq, f.CORR_WINDOW_DAYS)

        cutoff = pivot.index.max() - pd.Timedelta(days=window_days)
        pivot = pivot[pivot.index >= cutoff]
        if pivot.empty or len(pivot) < 3:
            window_start = cutoff.date().isoformat()
            window_end = cutoff.date().isoformat()
            return empty_payload(window_start=window_start, window_end=window_end)

        window_start = pivot.index.min().date().isoformat()
        window_end = pivot.index.max().date().isoformat()

        # Align every class onto one common period grid before differencing.
        #
        # This replaces pct_change() on the raw union index, which shifted by one
        # union row and so gave a class a return only when it was stamped on two
        # ADJACENT union dates. With one daily class in the portfolio the union
        # index is daily, and every coarser class yielded zero returns — not too
        # few, zero — regardless of window length. See issue #34 and the module
        # docstring in _correlation_grid.py for the measurements.
        levels, real_mask, obs_dates = build_grid(pivot, grid_freq)
        returns, bridged_mask, fabricated_suppressed = classify_returns(levels, real_mask)
        max_lag_days, mean_lag_days = intra_period_lag_days(obs_dates)
        class_evidence = class_evidence_for(pivot)

        # Jump detection is calibrated for a 1-day period; rescale it to the grid
        # so an ordinary month-on-month cash swing is not flagged as a structural
        # break (that miscalibration was eating overlap from the thinnest series).
        jump_scale = jump_scale_for(grid_freq)
        jump_abs_floor = f.CORR_JUMP_ABS_FLOOR * jump_scale
        jump_abs_hard_cap = f.CORR_JUMP_ABS_HARD_CAP * jump_scale

        returns_masked = returns.copy()

        excluded_jump_dates: set[str] = set()
        excluded_jump_points_by_class: dict[str, int] = {}
        for asset in returns_masked.columns:
            series = returns_masked[asset].dropna()
            if series.empty:
                continue
            values = series.to_numpy(dtype=float)
            median_val = float(np.median(values))
            mad = float(np.median(np.abs(values - median_val)))
            std = float(np.std(values))
            scale = max(mad, std * 0.6745)
            threshold = float(np.median(np.abs(values)) + (f.CORR_JUMP_K * scale))
            jump_mask = ((series.abs() > threshold) | (series.abs() > jump_abs_hard_cap)) & (
                series.abs() > jump_abs_floor
            )
            flagged_idx = series.index[jump_mask]
            if len(flagged_idx) == 0:
                continue
            returns_masked.loc[flagged_idx, asset] = np.nan
            excluded_jump_points_by_class[str(asset)] = int(len(flagged_idx))
            excluded_jump_dates.update(ts.date().isoformat() for ts in flagged_idx)

        returns_clean = returns_masked.copy()
        clipped_points_by_class: dict[str, int] = {}
        clipped_total = 0
        valid_total = 0
        for asset in returns_clean.columns:
            series = returns_clean[asset].dropna()
            if series.empty:
                clipped_points_by_class[str(asset)] = 0
                continue
            valid_total += int(series.shape[0])
            low_q = float(series.quantile(f.CORR_WINSOR_P_LOW))
            high_q = float(series.quantile(f.CORR_WINSOR_P_HIGH))
            clipped = series.clip(lower=low_q, upper=high_q)
            clipped_count = int((clipped != series).sum())
            clipped_total += clipped_count
            clipped_points_by_class[str(asset)] = clipped_count
            returns_clean.loc[series.index, asset] = clipped

        corr_df = returns_clean.corr(method="pearson", min_periods=f.CORR_MIN_OVERLAP_PERIODS)

        assets = [str(col) for col in pivot.columns.tolist()]
        matrix = []
        for a1 in assets:
            correlations = {}
            for a2 in assets:
                overlap = (
                    int(returns_clean[a1].notna().sum())
                    if a1 == a2
                    else int(returns_clean[[a1, a2]].dropna().shape[0])
                )
                if a1 == a2:
                    # A class with no usable returns has not been shown to
                    # correlate perfectly with itself — nothing was measured.
                    # Reporting 1.00 there is the same fabrication as any other
                    # number with no evidence behind it.
                    correlations[a2] = {
                        "value": 1.0 if overlap > 0 else None,
                        "overlap": overlap,
                        "low_confidence": False,
                        "bridged_share": 0.0,
                    }
                else:
                    corr_value = None
                    if a1 in corr_df.index and a2 in corr_df.columns:
                        raw = corr_df.loc[a1, a2]
                        if pd.notna(raw):
                            corr_value = max(-1.0, min(1.0, float(raw)))
                    # How much of this pair's evidence rests on a carried
                    # denominator rather than two observations.
                    pair_rows = returns_clean[[a1, a2]].dropna().index
                    if len(pair_rows):
                        bridged_hits = int(
                            (bridged_mask.loc[pair_rows, a1] | bridged_mask.loc[pair_rows, a2]).sum()
                        )
                        bridged_share = bridged_hits / len(pair_rows)
                    else:
                        bridged_share = 0.0
                    thin = (
                        f.CORR_MIN_OVERLAP_PERIODS
                        <= overlap
                        <= (f.CORR_MIN_OVERLAP_PERIODS + f.CORR_LOW_CONFIDENCE_MARGIN)
                    )
                    # Low confidence covers measured bias as well as thinness: a
                    # mostly-bridged cell looks as solid as a fully observed one
                    # unless the matrix itself says otherwise.
                    low_conf = corr_value is not None and (
                        thin or bridged_share >= f.CORR_BRIDGED_LOW_CONFIDENCE_SHARE
                    )
                    correlations[a2] = {
                        "value": corr_value,
                        "overlap": overlap,
                        "low_confidence": bool(low_conf),
                        "bridged_share": round(bridged_share, 4),
                    }
            matrix.append({"asset": a1, "correlations": correlations})

        off_diagonal_pairs = [(a1, a2) for i, a1 in enumerate(assets) for a2 in assets[i + 1 :]]
        overlap_counts = [
            int(returns_clean[[a1, a2]].dropna().shape[0])
            for a1, a2 in off_diagonal_pairs
        ]
        total_pairs = len(off_diagonal_pairs)
        insufficient_pairs = sum(1 for c in overlap_counts if c < f.CORR_MIN_OVERLAP_PERIODS)
        matrix_by_asset = {row["asset"]: row["correlations"] for row in matrix}
        measured_pairs = sum(
            1
            for a1, a2 in off_diagonal_pairs
            if (val := matrix_by_asset[a1][a2]["value"]) is not None and math.isfinite(val)
        )
        stale_class_readers = f._resolve_stale_class_readers(
            db, assets, class_evidence, window_end, class_expr, tx_filter, query_params
        )
        overlap_min = min(overlap_counts) if overlap_counts else 0
        overlap_median = float(np.median(overlap_counts)) if overlap_counts else 0.0

        total_emitted = int(returns.notna().to_numpy().sum())
        bridged_total = int(bridged_mask.to_numpy().sum())

        return {
            "matrix": matrix,
            "assets": assets,
            "method": "empirical_holdings",
            # Periods on the grid the returns were actually measured on, not rows
            # of the raw union index — those two numbers diverge by an order of
            # magnitude on a mixed-cadence portfolio.
            "effective_periods": max(len(levels) - 1, 0),
            "overlap_min": overlap_min,
            "overlap_median": overlap_median,
            "insufficient_pairs": insufficient_pairs,
            "total_pairs": total_pairs,
            "measured_pairs": measured_pairs,
            "stale_threshold_days": f.CORR_STALE_THRESHOLD_DAYS,
            "stale_class_readers": stale_class_readers,
            "window_start": window_start,
            "window_end": window_end,
            "min_overlap_periods": f.CORR_MIN_OVERLAP_PERIODS,
            "winsor_p_low": f.CORR_WINSOR_P_LOW,
            "winsor_p_high": f.CORR_WINSOR_P_HIGH,
            "excluded_jump_dates": sorted(excluded_jump_dates),
            "excluded_jump_points_count": int(sum(excluded_jump_points_by_class.values())),
            "excluded_jump_points_by_class": excluded_jump_points_by_class,
            "clipped_points_by_class": clipped_points_by_class,
            "clipped_pair_share": round((clipped_total / valid_total), 6) if valid_total > 0 else 0.0,
            "grid_frequency": grid_freq,
            "grid_label": GRID_LABELS.get(grid_freq, grid_freq),
            "window_days": window_days,
            "bridged_return_share": (
                round(bridged_total / total_emitted, 4) if total_emitted else 0.0
            ),
            "fabricated_returns_suppressed": fabricated_suppressed,
            "max_intra_period_lag_days": max_lag_days,
            "mean_intra_period_lag_days": round(mean_lag_days, 2),
            "class_evidence": class_evidence,
            # Correlations are computed on the CNY-valued history in both views (returns-in-usd.md A4.3).
            "return_basis": "CNY",
        }
    except Exception as e:
        # Rule 12: an empty matrix with HTTP 200 is indistinguishable from "this
        # portfolio has no correlations", which is exactly the silent-failure
        # shape commit c085931 removed from /risk/metrics. The client throws and
        # the page renders its error state instead.
        f.logger.exception("risk correlation failed")
        return f.api_error_response(e, context="risk_correlation")
