#!/usr/bin/env python3
"""verify.sh check [l]: no live FX-rate call on a request path (reporting-currency.md A8).

AST-based over ``src/**/*.py``: a violation is a Call whose function is a Name or
Attribute with a forbidden name, or an ImportFrom alias of one. Comments, docstrings
and plain variables are ignored.

Permanent allowlist: the money layer, the converter, the fetchers. Temporary allowlist:
file-level, one path per line marked ``# WS-5r`` in scripts/.allowlist-live-rate.txt
(empty since WS-5r part 2); a stale entry (file with no match left) fails, so the list
only shrinks.

Output: one line per problem; exit 0 clean, 1 problems.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FORBIDDEN = {
    "get_today_usd_cny_rate", "today_usd_cny_rate", "get_latest_rate",
    "get_currency_service", "CurrencyConverterService", "fetch_fx_rates",
    "fetch_live_fx_quotes",
}
PERMANENT_PREFIXES = ("src/services/money/",)
PERMANENT_FILES = {
    "src/data_manager/currency_converter.py",
    "src/market_data/fetchers/yfinance_fetcher.py",
}
ALLOWLIST = REPO / "scripts" / ".allowlist-live-rate.txt"
FIX = (
    "Use today's rate from the request's ReportingContext (ctx.today_rate()) or "
    "src.services.money.convert; request paths never call the live chain. "
    "See docs/api-specs/reporting-currency.md A8."
)


def scan_source(source: str) -> list[tuple[int, str]]:
    """Return (line, name) for each forbidden call or import in the source."""
    tree = ast.parse(source)
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else fn.attr if isinstance(fn, ast.Attribute) else None
            if name in FORBIDDEN:
                hits.append((node.lineno, name))
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in FORBIDDEN:
                    hits.append((node.lineno, alias.name))
    return hits


def read_allowlist(path: Path) -> list[str]:
    if not path.is_file():
        return []
    entries = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        entry = raw.split("#", 1)[0].strip()
        if entry:
            entries.append(entry)
    return entries


def run(root: Path = REPO, allowlist: Path = ALLOWLIST) -> list[str]:
    allowed = set(read_allowlist(allowlist))
    seen_with_hits: set[str] = set()
    problems: list[str] = []
    for path in sorted((root / "src").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel in PERMANENT_FILES or rel.startswith(PERMANENT_PREFIXES):
            continue
        try:
            hits = scan_source(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue  # check [e] owns syntax errors
        if not hits:
            continue
        seen_with_hits.add(rel)
        if rel in allowed:
            continue
        for line, name in hits:
            problems.append(f"{rel}:{line}: live-rate name '{name}'")
    for rel in sorted(allowed - seen_with_hits):
        problems.append(f"{allowlist.name}: stale entry '{rel}' (no live-rate call left; remove it)")
    return problems


def main() -> int:
    problems = run()
    for p in problems:
        print(p)
    if problems:
        print(f"  -> Fix: {FIX}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
