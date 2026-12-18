"""Structural guard (AGENTS.md Rule 24, BACKLOG C5): the USD/CNY rate has one source.

Plan: docs/archive/2026-12-17-checks-b47-c13-c5.md. A rate comes from ``src/services/money/`` (the dated
store ``fx_daily`` and the run's rate). Two ways a second source creeps in:

1. SQL that reads ``fx_daily`` directly, with its own window, pair or fallback, outside the money layer.
2. A call to the configured fallback rate (``get_default_rate`` / ``get_default_usd_cny_rate``), a
   constant from settings that must only stand in when no rate is stored, outside the money layer.

verify.sh [c] (literal rates) and [l] (live-rate calls) cover the other two shapes. This test scans
``src/`` and ``scripts/``; an entry in an allowlist names a known, reviewed reader. Adding one needs a
reason in the plan, not a quiet edit here.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCANNED = ("src", "scripts")
MONEY_LAYER = ("src/services/money/", "src/database/", "src/data_manager/currency_converter.py")

FX_SQL = re.compile(r"\b(?:FROM|JOIN)\s+fx_daily\b(?!\s*:)", re.IGNORECASE)  # not prose like "from fx_daily:"
FX_SQL_ALLOWED = {
    "src/sync/phases/superseded_reprice.py",   # V225's dated window join (B43), kept with B53 held
    "src/services/attribution_in_r.py",        # existence probe only: SELECT 1 ... LIMIT 1
}

FALLBACK_CALL = re.compile(r"\bget_default_(?:usd_cny_)?rate\s*\(")
FALLBACK_ALLOWED = {
    "src/financial_analysis/xirr.py",          # XIRR with no stored USDCNY row at all (logs a warning)
}


def _python_files():
    for top in SCANNED:
        for path in sorted((ROOT / top).rglob("*.py")):
            yield path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8")


def _code_lines(text: str):
    for no, line in enumerate(text.splitlines(), start=1):
        if not line.lstrip().startswith("#"):
            yield no, line


def _hits(pattern, allowed):
    found, seen = [], set()
    for rel, text in _python_files():
        if rel.startswith(MONEY_LAYER):
            continue
        for no, line in _code_lines(text):
            if pattern.search(line):
                seen.add(rel)
                if rel not in allowed:
                    found.append(f"{rel}:{no}: {line.strip()}")
    return found, seen


def test_fx_daily_is_read_only_through_the_money_layer():
    found, _ = _hits(FX_SQL, FX_SQL_ALLOWED)
    assert not found, ("SQL reads fx_daily outside src/services/money/. Use money.fx.rate / rate_for_currency / "
                       "daily_rates (the one dated store and lookback):\n" + "\n".join(found))


def test_the_configured_fallback_rate_is_called_only_by_the_money_layer():
    found, _ = _hits(FALLBACK_CALL, FALLBACK_ALLOWED)
    assert not found, ("The configured fallback rate is called outside the money layer. Use the request's "
                       "ctx.today_rate() or money.fx, which label a fallback as such:\n" + "\n".join(found))


def test_allowlists_hold_no_stale_entries():
    """An entry whose reader is gone must leave the list, or it silently allows a future one."""
    _, sql_seen = _hits(FX_SQL, FX_SQL_ALLOWED)
    _, call_seen = _hits(FALLBACK_CALL, FALLBACK_ALLOWED)
    assert FX_SQL_ALLOWED <= sql_seen, FX_SQL_ALLOWED - sql_seen
    assert FALLBACK_ALLOWED <= call_seen, FALLBACK_ALLOWED - call_seen
