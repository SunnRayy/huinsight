"""Append-only sync log (audit 2026-11-08 issue 7, owner decision).

Each sync appends one row to ``sync_metrics_log``: when it ran, a SHA-256 of
every ledger input file the readers read, and the headline figures — TWR,
XIRR, YTD, 1Y and closing value for each returns window, lifetime P&L and net
worth. When a closed period's numbers change (the 11/6 → 11/8 TWR 34.55% →
34.43% case), comparing two rows names the input file that changed.

Never raises into the sync: a failure is logged and the sync carries on.
Rows are only ever inserted; nothing here updates or deletes them.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_MAX_FILES_PER_PATTERN = 200
WINDOWS = ("all_time", "last_12m", "last_36m")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ledger_input_hashes(config: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """{source_key: {file name: {sha256, bytes}}} for every enabled reader input.

    Resolves files the way the readers do: the source's ``data_dir`` (or
    ``finance_dir``) joined with each ``file_patterns`` entry, which is either a
    workbook name or a glob (CSV exports). A missing file is recorded as such.
    """
    finance_dir = config.get("finance_dir") or config.get("sources", {}).get("pis", {}).get("finance_dir")
    out: Dict[str, Dict[str, Any]] = {}
    for source_key, cfg in sorted((config.get("source_registry") or {}).items()):
        if not isinstance(cfg, dict) or not cfg.get("enabled", False):
            continue
        base = cfg.get("data_dir") or finance_dir
        patterns = cfg.get("file_patterns") or {}
        files: Dict[str, Any] = {}
        if not base or not patterns:
            out[source_key] = {"_status": "no_input_configured"}
            continue
        base_path = Path(str(base))
        for pattern in patterns.values():
            matches = sorted(p for p in base_path.glob(str(pattern)) if p.is_file())
            if not matches:
                files[str(pattern)] = {"missing": True}
            for path in matches[-_MAX_FILES_PER_PATTERN:]:
                try:
                    files[path.name] = {"sha256": _sha256(path), "bytes": path.stat().st_size}
                except OSError as exc:
                    files[path.name] = {"error": str(exc)}
        out[source_key] = files
    return out


def headline_metrics(db, keep: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The figures the owner reconciles against, as the pages show them.

    ``keep`` (optional) receives the ``portfolio`` the totals came from, so the sync's snapshot
    flags use the very same assets (since-last-sync.md A3.1, guardrail 3)."""
    from src.services.investment_returns import build_investment_returns
    from src.services.pnl import Scope, compute_portfolio_pnl, summary_totals
    from src.services.rebalanceable_filter import fetch_non_rebalanceable_asset_ids

    metrics: Dict[str, Any] = {"returns": {}}
    for window in WINDOWS:
        try:
            r = build_investment_returns(db, window)
        except Exception as exc:  # one window failing must not drop the others
            metrics["returns"][window] = {"error": str(exc)}
            continue
        bridge = r.get("investment_bridge") or {}
        metrics["returns"][window] = {
            "period_start": r.get("twr_period_start"),
            "as_of": r.get("twr_as_of"),
            "twr_cumulative": r.get("twr_cumulative"),
            "twr_annualized": r.get("twr_annualized"),
            "xirr": r.get("mwr_xirr"),
            "twr_ytd": r.get("twr_ytd"),
            "twr_1y": r.get("twr_1y"),
            # Stored keys keep their names (CNY by definition: no ctx); the response names are neutral.
            "opening_value_cny": bridge.get("opening_value"),
            "closing_value_cny": bridge.get("closing_value"),
            "net_external_flow_cny": bridge.get("net_external_flow"),
            "investment_gain_cny": bridge.get("investment_gain"),
        }
    portfolio = compute_portfolio_pnl(db, scope=Scope())
    if keep is not None:
        keep["portfolio"] = portfolio
    for label, exclude in (("all_assets", False), ("rebalanceable", True)):
        totals = summary_totals(
            portfolio.assets,
            excluded_ids=fetch_non_rebalanceable_asset_ids(db, strict=False) if exclude else frozenset(),
            apply_name_filter=exclude,
        )
        metrics[label] = {
            "net_worth": totals["net_worth"],
            "lifetime_pl": totals["total_lifetime"],
            "unrealized_pl": totals["total_unrealized"],
            "realized_pl": totals["total_realized"],
        }
    metrics["snapshot_date"] = str(portfolio.snapshot_date) if portfolio.snapshot_date else None
    metrics["usd_cny"] = portfolio.today_fx
    return metrics


def _with_fx_used(db, metrics: Dict[str, Any], run_rates, portfolio=None) -> Dict[str, Any]:
    """``fx_used`` (native-values.md A5), ``fx_snapshot`` (fx-effect.md A2) with each asset's class
    and scope flag, and ``forecast_base`` (since-last-sync.md A3.1) of a sync. Each part that fails
    is left out and logged; none blocks the sync's row."""
    if run_rates is not None:
        from src.services.money.run_rates import fx_used
        metrics["fx_used"] = fx_used(run_rates)
        try:
            from src.services.fx_effect.snapshot import build_fx_snapshot
            metrics["fx_snapshot"] = build_fx_snapshot(db, run_rates)
        except Exception as exc:  # the snapshot never blocks the sync's row
            logger.warning("sync metrics log: fx_snapshot not recorded (%s)", type(exc).__name__)
        if "fx_snapshot" in metrics:
            try:
                from src.services.since_last_sync.record import annotate_snapshot
                annotate_snapshot(db, metrics["fx_snapshot"],
                                  getattr(portfolio, "assets", None))
            except Exception as exc:
                logger.warning("sync metrics log: snapshot classes not recorded (%s)",
                               type(exc).__name__)
        try:
            from src.services.forecast_levers import forecast_base_in_g
            metrics["forecast_base"] = forecast_base_in_g(db)
        except Exception as exc:
            logger.warning("sync metrics log: forecast_base not recorded (%s)", type(exc).__name__)
    return metrics


def record_sync_metrics(db, config: Dict[str, Any], *, trigger: str = "sync",
                        note: Optional[str] = None, run_rates=None,
                        sync_audit_id: Optional[str] = None) -> Optional[int]:
    """Append one row; returns its id, or None when it could not be written.

    ``trigger`` names what caused the row: ``sync``, or an owner action such as
    ``twr_rereview``, ``ttfund_cli_import`` or ``ttfund_attestation`` (``note`` says what).
    ``run_rates`` (a sync's ``RunRates``) is recorded as ``metrics.fx_used``
    (docs/api-specs/native-values.md A5), with the native exposure at that sync as
    ``metrics.fx_snapshot`` (docs/api-specs/fx-effect.md A2); rows without it carry neither.
    ``sync_audit_id`` (a full sync's ``sync_audit_reports.id``) is recorded as
    ``metrics.sync_audit_id`` so Sync History can name who started the run (A8).
    """
    try:
        source = db.execute(
            "SELECT input_fingerprint, source_sha256 FROM investment_twr_source WHERE id = 1"
        ).fetchone()
    except Exception:
        source = None
    try:
        row = db.execute(
            """INSERT INTO sync_metrics_log
               (recorded_at, trigger, app_version, input_fingerprint, funding_source_sha256,
                ledger_hashes, metrics, note)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
            [
                datetime.now(timezone.utc).replace(tzinfo=None),  # stored as naive UTC
                trigger,
                os.environ.get("APP_VERSION") or None,
                source[0] if source else None,
                source[1] if source else None,
                json.dumps(ledger_input_hashes(config), ensure_ascii=False, sort_keys=True),
                json.dumps(_with_audit_id(_headline_with_sync_parts(db, run_rates),
                                          sync_audit_id),
                           ensure_ascii=False, sort_keys=True, default=str),
                note,
            ],
        ).fetchone()
        return int(row[0]) if row else None
    except Exception:
        logger.exception("sync metrics log: row not written")
        return None


def _headline_with_sync_parts(db, run_rates) -> Dict[str, Any]:
    kept: Dict[str, Any] = {}
    metrics = headline_metrics(db, keep=kept)
    return _with_fx_used(db, metrics, run_rates, portfolio=kept.get("portfolio"))


def _changed_files(newer: Dict[str, Any], older: Dict[str, Any]) -> List[str]:
    changed = []
    for source in sorted(set(newer) | set(older)):
        a, b = newer.get(source) or {}, older.get(source) or {}
        for name in sorted(set(a) | set(b)):
            if (a.get(name) or {}).get("sha256") != (b.get(name) or {}).get("sha256"):
                state = "added" if name not in b else "removed" if name not in a else "changed"
                changed.append(f"{source}/{name} ({state})")
    return changed


def list_sync_metrics(db, limit: int = 20) -> List[Dict[str, Any]]:
    """Newest first, each with the ledger files changed since the row before it."""
    rows = db.execute(
        "SELECT id, recorded_at, trigger, app_version, input_fingerprint, funding_source_sha256, "
        "ledger_hashes, metrics, note FROM sync_metrics_log ORDER BY id DESC LIMIT ?",
        [int(limit) + 1],
    ).fetchall()
    parsed = []
    for r in rows:
        parsed.append({
            "id": r[0],
            "recorded_at": r[1].replace(tzinfo=timezone.utc).isoformat() if r[1] else None,
            "trigger": r[2],
            "app_version": r[3],
            "input_fingerprint": r[4],
            "funding_source_sha256": r[5],
            "ledger_hashes": json.loads(r[6]) if isinstance(r[6], str) else (r[6] or {}),
            "metrics": json.loads(r[7]) if isinstance(r[7], str) else (r[7] or {}),
            "note": r[8],
        })
    out = []
    for i, entry in enumerate(parsed[:limit]):
        previous = parsed[i + 1] if i + 1 < len(parsed) else None
        entry["changed_files"] = (
            _changed_files(entry["ledger_hashes"], previous["ledger_hashes"]) if previous else None
        )
        entry["returns_inputs_changed"] = (
            previous is not None and entry["input_fingerprint"] != previous["input_fingerprint"]
        )
        out.append(entry)
    return out


#: sync_metrics_log.trigger of a full sync -> who started it (agent-sync spec; A8).
STARTED_BY = {"agent": "agent", "sync": "owner"}


def _with_audit_id(metrics: Dict[str, Any], sync_audit_id: Optional[str]) -> Dict[str, Any]:
    if sync_audit_id:
        metrics["sync_audit_id"] = str(sync_audit_id)
    return metrics


def started_by_for_runs(db, runs: List[tuple]) -> List[str]:
    """Who started each sync, given ``(sync_audit_reports.id, created_at)`` per run.

    Exact when the run's metrics row names its audit id (``metrics.sync_audit_id``, syncs from
    2026-12-17 on). Older rows fall back to time: a full sync writes its audit row first and its
    metrics row last, so the trigger is the first ``sync``/``agent`` metrics row recorded at or
    after the audit row and before the next sync's audit row. ``created_at`` is the writing
    server's local time and ``recorded_at`` naive UTC, so the fallback assumes the reader shares
    the writer's time zone (true on Cloud Run; on a +08 localhost runs under ~8 h apart can read
    "unknown"). Returns "owner", "agent" or "unknown", one per input, same order.
    """
    ids = [str(r[0]) for r in runs if r[0] is not None]
    by_id: Dict[str, str] = {}
    if ids:
        marks = ",".join("?" for _ in ids)
        for aid, trig in db.execute(
            f"""SELECT json_extract_string(metrics, '$.sync_audit_id'), trigger FROM sync_metrics_log
                WHERE trigger IN ('sync', 'agent')
                  AND json_extract_string(metrics, '$.sync_audit_id') IN ({marks})""",
            ids).fetchall():
            by_id[aid] = STARTED_BY.get(trig, "unknown")
    created_ats = [r[1] for r in runs]
    known = [c for c in created_ats if c is not None]
    if not known:
        return [by_id.get(str(r[0]), "unknown") for r in runs]

    def utc(local: datetime) -> datetime:
        return local.astimezone(timezone.utc).replace(tzinfo=None)

    start = min(known)
    audit = sorted(r[0] for r in db.execute(
        "SELECT created_at FROM sync_audit_reports WHERE report_type = 'sync' AND created_at >= ?",
        [start]).fetchall() if r[0] is not None)
    metrics = db.execute(
        """SELECT recorded_at, trigger FROM sync_metrics_log
           WHERE trigger IN ('sync', 'agent') AND recorded_at >= ?
           ORDER BY recorded_at, id""",
        [utc(start)]).fetchall()
    out = []
    for rid, created in runs:
        if str(rid) in by_id:
            out.append(by_id[str(rid)])
            continue
        if created is None:
            out.append("unknown")
            continue
        later = [a for a in audit if a > created]
        lo, hi = utc(created), (utc(later[0]) if later else None)
        hit = next((t for r, t in metrics if r >= lo and (hi is None or r < hi)), None)
        out.append(STARTED_BY.get(hit, "unknown"))
    return out

