#!/usr/bin/env python3
"""No literal FX rates outside the config fallback (docs/api-specs/fx-rate.md A5, Section C test 10).

Scans ``src/`` and ``ux-command-center/src/`` (test files excluded) for 7.0 / 0.9
used as a rate. The only permitted home is ``currency_converter.py`` (the config
fallback and its last-resort constant). Moved from tests/services/money/test_no_literal_rates.py
by WS-5a so verify.sh check [l] can run it; the pytest file imports it.

Prints one ``path:line: text`` per violation; exit 0 clean, 1 violations.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ROOTS = (REPO / "src", REPO / "ux-command-center" / "src")
SUFFIXES = {".py", ".ts", ".tsx"}

PATTERNS = [
    re.compile(r"\bor 7\.0\b"),                       # `x or 7.0`
    re.compile(r",\s*7\.0\)"),                        # `.get("USD", 7.0)`
    re.compile(r"=\s*7\.0\b"),                        # `rate = 7.0`, `fx_rate: float = 7.0`
    re.compile(r"\breturn 7\.0\b"),                   # `return 7.0`
    re.compile(r"\belse 7\.0\b"),                     # `... if rows else 7.0`
    re.compile(r"[/*]\s*7\.0\b"),                     # `value / 7.0`
    re.compile(r"""["']HKD["']\s*[,:]\s*0\.9\b"""),   # `"HKD", 0.9` / `"HKD": 0.9`
    re.compile(r"FALLBACK_RATE"),
]

WHITELIST = {
    # The config fallback (get_default_rate) and its last-resort constant — permanent.
    "src/data_manager/currency_converter.py": "config fallback (fx-rate.md A4)",
    # A5 row 17 (attribution _fx_rate) removed in WS-3c: dated rates (fx-effect.md A7).
    # A5 rows 18–21 (WS-2) removed: the writers use the sync's run rates.
    # A5 row 22 (useCurrency.tsx FALLBACK_RATE) removed in WS-4a: no rate is unknown, with a reason.
}


def _is_test_file(path: Path) -> bool:
    name = path.name
    return ".test." in name or ".spec." in name or "__tests__" in path.parts


def _is_comment(line: str) -> bool:
    stripped = line.lstrip()
    return stripped.startswith(("#", "//", "*", "/*"))


def violations() -> list[str]:
    found = []
    for root in ROOTS:
        for path in sorted(root.rglob("*")):
            if path.suffix not in SUFFIXES or not path.is_file() or _is_test_file(path):
                continue
            rel = path.relative_to(REPO).as_posix()
            if rel in WHITELIST or "node_modules" in path.parts:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if _is_comment(line):
                    continue
                if any(p.search(line) for p in PATTERNS):
                    found.append(f"{rel}:{number}: {line.strip()}")
    return found


def main() -> int:
    found = violations()
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
