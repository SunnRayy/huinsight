"""No literal FX rates outside the config fallback (docs/api-specs/fx-rate.md A5, Section C test 10).

The scanner lives in ``scripts/check_fx_literals.py`` (run by verify.sh check [l]);
this file keeps the three tests by importing it.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "scripts"))

import check_fx_literals as scanner  # noqa: E402

PATTERNS = scanner.PATTERNS
WHITELIST = scanner.WHITELIST


def test_no_literal_rates_outside_whitelist():
    found = scanner.violations()
    assert not found, (
        "Literal FX rate outside the config fallback. A missing rate is None with a "
        "reason (fx-rate.md A5); use src.services.money.fx or get_default_rate():\n  "
        + "\n  ".join(found)
    )


def test_whitelist_paths_exist():
    missing = [rel for rel in WHITELIST if not (REPO / rel).is_file()]
    assert not missing, f"stale whitelist entries (file moved or deleted): {missing}"


def test_patterns_catch_the_known_shapes():
    samples = [
        'return get_rate() or 7.0', 'fx.get("USD", 7.0)', 'def f(db, fx_rate: float = 7.0):',
        'return 7.0', 'fx = rate() if rows else 7.0', 'v = reader_val / 7.0',
        'fx_rates = {"USD": 7.0, "HKD": 0.9}', 'const FALLBACK_RATE = 7.0;',
    ]
    for sample in samples:
        assert any(p.search(sample) for p in PATTERNS), sample
    for clean in ('"Crypto": 7.0,', 'PERIOD_DAYS = {"W-FRI": 7.0}', 'x = 17.05'):
        assert not any(p.search(clean) for p in PATTERNS), clean
