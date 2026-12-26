"""Correlation constants, risk payload metadata and stale-class reader hints."""

from __future__ import annotations

from datetime import date, datetime, timezone

from src.api.routes._data import facade
from src.database.connector import DatabaseConnector

# Floor on the correlation lookback, not a fixed span: a coarser grid needs a
# longer window to reach a usable number of periods (see _correlation_grid).
CORR_WINDOW_DAYS = 180
CORR_MIN_OVERLAP_PERIODS = 8
CORR_JUMP_K = 6.0
CORR_JUMP_ABS_FLOOR = 0.30       # calibrated for a 1-day period; scaled by grid
CORR_JUMP_ABS_HARD_CAP = 2.0     # calibrated for a 1-day period; scaled by grid
CORR_WINSOR_P_LOW = 0.05
CORR_WINSOR_P_HIGH = 0.95
CORR_LOW_CONFIDENCE_MARGIN = 3

# A cell whose returns are mostly bridged (numerator real, denominator carried)
# is measuring less than it appears to; mark it low-confidence in the matrix.
CORR_BRIDGED_LOW_CONFIDENCE_SHARE = 0.34
CORR_STALE_THRESHOLD_DAYS = 30


def _with_risk_meta(payload: dict, *, measured: bool, data_points: int = 0) -> dict:
    """Attach computed_at (UTC ISO-8601), data_points, and honest field_basis (risk-matrix.md §1)."""
    computed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    field_basis = {}
    for key in ("volatility", "sharpe", "var_95", "beta", "div_score"):
        if payload.get(key) is None:
            field_basis[key] = None
        elif key in ("beta", "div_score"):
            field_basis[key] = "model"
        else:
            field_basis[key] = "measured" if measured else "model"
    return {
        **payload,
        "data_points": int(data_points),
        "computed_at": computed_at,
        "field_basis": field_basis,
    }


def _resolve_stale_class_readers(
    db: DatabaseConnector,
    assets: list[str],
    class_evidence: dict,
    window_end: str,
    class_expr: str,
    tx_filter: str,
    query_params: list,
) -> dict:
    """Map stale asset classes (> CORR_STALE_THRESHOLD_DAYS behind window_end) to reader hints (risk-matrix.md §2)."""
    f = facade()
    if not window_end or not assets:
        return {}
    end_dt = date.fromisoformat(window_end)
    stale_classes: dict[str, tuple[str, int]] = {}
    for cls in assets:
        last_obs = (class_evidence.get(cls) or {}).get("last_observed")
        if not last_obs:
            continue
        age_days = (end_dt - date.fromisoformat(last_obs)).days
        if age_days > f.CORR_STALE_THRESHOLD_DAYS:
            stale_classes[cls] = (last_obs, age_days)
    if not stale_classes:
        return {}

    reg = f.get_registry()
    sys_to_key = reg.system_to_key()
    display_names = reg.source_display_names()

    src_rows = db.execute(
        f"""
        WITH auth AS (
            SELECT h.asset_id, h.snapshot_date, h.source_system, h.is_shadow
            FROM holdings h
            WHERE h.is_shadow = FALSE
        )
        SELECT {class_expr} AS asset_class, auth.source_system, auth.snapshot_date
        FROM auth
        LEFT JOIN asset_registry r ON auth.asset_id = r.canonical_id
        LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
        LEFT JOIN taxonomy_classes parent_tc ON tc.parent_id = parent_tc.id
        WHERE 1=1{tx_filter}
        ORDER BY auth.snapshot_date DESC
        """,
        query_params or None,
    ).fetchall()

    latest_source_by_cls: dict[str, tuple[str, object]] = {}
    for cls_name, source_system, snap_date in src_rows:
        label = str(cls_name or "Unknown")
        if label in stale_classes and label not in latest_source_by_cls:
            latest_source_by_cls[label] = (str(source_system or ""), snap_date)

    # For any class whose latest active row is Consolidated, resolve underlying non-consolidated reader row.
    consolidated_classes = {c for c, (src, _) in latest_source_by_cls.items() if src == "Consolidated"}
    underlying_by_cls: dict[str, str] = {}
    if consolidated_classes:
        under_rows = db.execute(
            f"""
            SELECT {class_expr} AS asset_class, auth.source_system, auth.snapshot_date
            FROM holdings auth
            LEFT JOIN asset_registry r ON auth.asset_id = r.canonical_id
            LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
            LEFT JOIN taxonomy_classes parent_tc ON tc.parent_id = parent_tc.id
            WHERE auth.source_system IS NOT NULL
              AND auth.source_system NOT IN ('Consolidated', 'PIS', 'PIS_Historical'){tx_filter}
            ORDER BY auth.snapshot_date DESC
            """,
            query_params or None,
        ).fetchall()
        for cls_name, source_system, _snap_date in under_rows:
            label = str(cls_name or "Unknown")
            if label in consolidated_classes and label not in underlying_by_cls:
                underlying_by_cls[label] = str(source_system)

    out: dict[str, dict] = {}
    for cls, (last_obs, age_days) in stale_classes.items():
        source_system, _ = latest_source_by_cls.get(cls, ("", None))
        if source_system == "Consolidated":
            resolved_sys = underlying_by_cls.get(cls)
            if resolved_sys and resolved_sys in sys_to_key:
                reader_key = sys_to_key[resolved_sys]
                reader_label = display_names.get(resolved_sys, reader_key)
            else:
                reader_key = "financial_summary" if "Financial_Summary_Excel" in sys_to_key else None
                reader_label = display_names.get("Financial_Summary_Excel", "Financial Summary") if reader_key else None
        elif source_system in sys_to_key:
            reader_key = sys_to_key[source_system]
            reader_label = display_names.get(source_system, reader_key)
        else:
            reader_key = None
            reader_label = source_system or None
        out[cls] = {
            "reader_key": reader_key,
            "reader_label": reader_label,
            "last_observed": last_obs,
            "age_days": age_days,
        }
    return out
