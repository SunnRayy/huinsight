"""No ``*_cny`` output name is left in the API or services (field-renames-cny.md checklist, dual-currency-integrity.md I7.2).

The renames of ``field-renames-cny.md`` A2 are done: a body carries ``amount``, ``value``, ... in the served
currency. Only the names of A4 (stored inputs, CNY by definition, rates) may appear as ``"name_cny"`` string
literals in ``src/api`` and ``src/services``, and only in the files listed here. A new name, or a listed name in a
new file, fails with the file and line, so a renamed field cannot come back by accident.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Set

ROOT = Path(__file__).resolve().parents[2]
LITERAL = re.compile(r"""["']([a-z_]+_cny)["']""")

# name -> files allowed to hold it as a string literal, one comment per name.
KEPT: Dict[str, Set[str]] = {
    # Owner-entered amounts of manual_asset_pnl, stored as entered in CNY (A4).
    "cost_basis_cny": {"src/api/routes/manual_pnl.py"},
    "realized_pnl_cny": {"src/api/routes/manual_pnl.py"},
    # Owner-entered cost estimate of a logged mistake, stored as entered (A4); the in-view figure is est_cost.
    "est_cost_cny": {"src/services/mistakes_log.py", "src/services/mistakes_in_r.py"},
    # The stored CNY column investment_external_flows.amount_cny / the CNY flow info dicts the converters read
    # (A4 "stored tables"); the served field is amount (field-renames-cny.md row 26).
    "amount_cny": {"src/services/_north_star_flows/amounts.py", "src/services/_north_star_flows/contributions.py",
                   "src/services/_north_star_flows/fs_cash.py", "src/services/_north_star_flows/tagged_rows.py",
                   "src/services/_north_star_flows/tagging.py", "src/services/_north_star_flows/tags.py",
                   "src/services/north_star_flows_in_r.py", "src/services/attribution_read_in_r.py"},
    # Rates named after their pair (A4).
    "usd_cny": {"src/api/routes/valuation.py", "src/services/asset_xirr.py", "src/services/sync_metrics_log.py",
                "src/services/since_last_sync/pair.py"},  # a sync's stored rate (since-last-sync.md SyncPoint)
    # sync_metrics_log.metrics keys: stored history (A4).
    "opening_value_cny": {"src/services/sync_metrics_log.py"},
    "closing_value_cny": {"src/services/sync_metrics_log.py"},
    "net_external_flow_cny": {"src/services/sync_metrics_log.py"},
    "investment_gain_cny": {"src/services/sync_metrics_log.py"},
    # A user setting in the verification YAML (a stored input in CNY, not an output field).
    "target_net_worth_cny": {"src/services/verification_config.py"},
    # Internal service dicts, never a response body: rsu_retained_ttm() returns the stored-CNY total next to
    # "retained" (the same lots in the view currency); the callers read "retained".
    "retained_cny": {"src/services/rsu_contributions.py"},
    # The RSU realised-gain report of ``python main.py --rsu-realized-gains`` (a CLI table printing USD and
    # CNY columns side by side); no API route serves it.
    "gain_cny": {"src/services/rsu_realized_gains.py"},
    "total_gain_cny": {"src/services/rsu_realized_gains.py"},
}


def _hits():
    for folder in ("src/api", "src/services"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for name in LITERAL.findall(line):
                    yield name, rel, number


def test_only_the_kept_cny_names_are_left():
    stray = [f"{rel}:{number} {name}" for name, rel, number in _hits() if rel not in KEPT.get(name, set())]
    assert not stray, "a *_cny output name outside field-renames-cny.md A4:\n" + "\n".join(stray)


def test_every_kept_entry_is_still_needed():
    seen = {(name, rel) for name, rel, _ in _hits()}
    unused = [f"{name} in {rel}" for name, files in KEPT.items() for rel in files if (name, rel) not in seen]
    assert not unused, f"kept names with no occurrence left (remove them from KEPT): {unused}"
