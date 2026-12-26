"""Which assets take dated flows, and the currency each one is held in (light-web-ledger.md §2.1, §5). Reads only.

The currency is what the form starts with, so a wrong one books dollars as yuan. ``holdings.currency`` alone is
wrong for a dollar product the Financial Summary stores as a CNY balance; ``config/fx_exposure.yaml`` names those,
and attribution already reads them there. An asset neither source knows has currency ``None``: the owner chooses.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from src.services.light_ledger.balances import Balance, balance_history
from src.services.light_ledger.manual_flows import CURRENCIES, is_eligible
from src.services.light_ledger.manual_flows_pnl import table_exists
from src.services.money import exposure


class AssetCurrencies:
    """The exposure file, read once per request."""

    def __init__(self) -> None:
        self._exposure = exposure.load_exposure()

    def of(self, asset_id: str, balances: Sequence[Balance]) -> Optional[str]:
        recorded = balances[-1].currency if balances else None
        code = self._exposure.exposure_currency(asset_id, recorded)
        if recorded is None and code == "CNY":          # its default for "unknown", not a finding
            return None
        return code if code in CURRENCIES else None


def eligible_assets(db, currencies: AssetCurrencies) -> List[Dict[str, Any]]:
    """Every asset a flow can be recorded for, by name: held now, or with a flow or a logged cost already."""
    from src.services.pnl.manual import is_manually_loggable
    from src.services.pnl.snapshot import assets_with_reader_transactions

    sources = ["SELECT asset_id FROM holdings WHERE is_shadow = FALSE"]
    sources += [f"SELECT asset_id FROM {table}" for table in ("manual_asset_flows", "manual_asset_pnl")
                if table_exists(db, table)]
    known = [r[0] for r in db.execute(" UNION ".join(sources)).fetchall() if r[0]]
    with_ledger = assets_with_reader_transactions(db)          # one query, so only the few left are asked one by one
    ids = [a for a in known if is_manually_loggable(a, has_reader_transactions=a in with_ledger) and is_eligible(db, a)]
    if not ids:
        return []
    balances = balance_history(db, ids)
    names = dict(db.execute(f"SELECT canonical_id, display_name FROM asset_registry WHERE canonical_id IN "
                            f"({', '.join('?' for _ in ids)})", ids).fetchall())
    rows = [{"asset_id": a, "asset_name": names.get(a) or (balances[a][-1].name if a in balances else None),
             "currency": currencies.of(a, balances.get(a, []))} for a in ids]
    return sorted(rows, key=lambda r: (r["asset_name"] or r["asset_id"], r["asset_id"]))
