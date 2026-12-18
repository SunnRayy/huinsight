"""The AI-context export's money in the reporting currency R (docs/api-specs/text-outputs-currency.md T12).

``MarkdownContextGenerator`` keeps its CNY figures and its layout; every money source it reads goes through
``ExportR``, which in the CNY view returns the figure it was given (the same value, so the text is unchanged)
and in the USD view answers in R, native first: per asset from ``PnlInR`` over the generator's engine map,
class and source sums from ``r_sums_sql``, liabilities from ``workbook_in_r.liability_leaves_in_r``.

An unknown figure is NaN, so a sum that holds one is unknown too and no arithmetic of the generator can turn
it into a number; ``fmt``/``pct_text`` print it as ``unknown (reason)`` (the first reason met). A figure the
CNY view prints ``¥0`` for when it is ``None`` prints ``—`` (lead L4).
"""
from __future__ import annotations

import json
import logging
import math
from datetime import date, datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.services.ai_advisor.context_money import Money
from src.services.money.holdings_value import RValue, r_sums_sql, value_in_r
from src.services.pnl.in_r import PnlInR
from src.services.pnl.return_measures import invested_measures
from src.services.returns_in_r import month_end
from src.services.workbook_in_r import liability_leaves_in_r

logger = logging.getLogger(__name__)

NAN = float("nan")
LIABILITY_PREFIXES = ("短期负债", "长期负债", "其他负债")
_LATEST = ("latest_per_asset AS (SELECT asset_id, MAX(snapshot_date) AS latest_date FROM holdings "
           "WHERE is_shadow = FALSE GROUP BY asset_id)")
_REBALANCEABLE = "COALESCE(tc.is_rebalanceable, r.is_rebalanceable, TRUE) = TRUE"

#: T12: the P&L note in a USD view (the CNY text is ``context_generator.FX_EFFECT_NOTE``).
FX_EFFECT_NOTE_R = (
    "P&L figures are in local-currency price terms: an asset's gain is its native price gain, and a gain "
    "in another currency is converted into {code} at today's rate. The currency effect (exchange-rate moves "
    "on the money invested) is reported separately, in the Currency block of the AI context."
)


def _as_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


class ExportR:
    """The export's figures in the served currency (``identity``: CNY, every method a pass-through)."""

    def __init__(self, db: Any, ctx: Any, engine_map: Callable[[], Dict[str, Any]]) -> None:
        self.db, self.ctx, self._engine_map = db, ctx, engine_map
        self.code = str(ctx.currency)
        self.identity = self.code == "CNY"
        self.money = Money(ctx, "en")
        self.reason: Optional[str] = None
        self._conv: Optional[PnlInR] = None
        self._sources: Optional[Dict[str, RValue]] = None
        self._totals: Dict[str, RValue] = {}

    # -- unknowns -----------------------------------------------------------------------------

    def _val(self, part: RValue) -> Optional[float]:
        """The value of an ``RValue``; NaN (reason kept) when it is unknown."""
        if part.reason:
            self.reason = self.reason or part.reason
            return NAN
        return part.value

    @property
    def conv(self) -> PnlInR:
        if self._conv is None:
            natives = invested_measures(self.db, self.ctx.usd_cny_today())[1]
            self._conv = PnlInR(self.ctx, invested_native=natives)
        return self._conv

    # -- formatting ---------------------------------------------------------------------------

    def fmt(self, value: Any, reason: Optional[str] = None) -> str:
        """``¥1,234`` / ``$1,234``; ``None`` prints ``—`` (never ``¥0``), unknown ``unknown (reason)``."""
        if value is None:
            return self.money.unknown(reason) if reason else "—"
        try:
            if value != value:
                return self.money.unknown(self.reason)
            return self.money.fmt(value)
        except (TypeError, ValueError):
            return "—"

    def pct_text(self, value: Any, reason: Optional[str] = None) -> str:
        if value is None:
            return self.money.unknown(reason) if reason else "N/A"
        try:
            if value != value:
                return self.money.unknown(self.reason)
            return f"{float(value):.2f}%"
        except (TypeError, ValueError):
            return "N/A"

    def amounts_line(self) -> str:
        return self.money.amounts_line(self.db)

    def fx_note(self, cny_note: str) -> str:
        return cny_note if self.identity else FX_EFFECT_NOTE_R.format(code=self.code)

    @property
    def flow_currency(self) -> str:
        """2.4's text: the flows the roll-ups convert at today's rate (C9: price-only in both views)."""
        return "USD" if self.identity else f"non-{self.code}"

    @staticmethod
    def div_pct(num: float, den: float, at_least: Optional[float] = None, default: Optional[float] = 0.0):
        """``num / den × 100`` where ``den`` is positive (or ``≥ at_least``), else ``default``; NaN if unknown."""
        if num != num or den != den:
            return NAN
        if (den > 0) if at_least is None else (den >= at_least):
            return num / den * 100
        return default

    # -- per-asset figures (engine records) -------------------------------------------------------

    def mv(self, asset_id: str, cny: float) -> float:
        if self.identity:
            return cny
        a = self._engine_map().get(asset_id)
        part = self.conv.market_value(a) if a is not None else self.conv.from_cny(cny)
        value = self._val(part)
        return cny if value is None else value

    def cost(self, a: Any) -> Optional[float]:
        if self.identity:
            return a.cost_basis_cny
        return self._val(self.conv.cost(a, a.cost_basis_cny))

    def unrealized(self, a: Any) -> float:
        if self.identity:
            return a.unrealized_cny or 0.0
        value = self._val(self.conv.asset(a).unrealized)
        return 0.0 if value is None else value

    def realized(self, amount: Any, currency: Optional[str]) -> float:
        """A ``calculate_realized_pnl`` result in R: the CNY view converts USD at today's rate."""
        amount = float(amount or 0.0)
        if self.identity:
            return amount * self.ctx.usd_cny_today() if currency == "USD" else amount
        if currency == self.code:
            return amount
        value = self._val(self.conv.from_cny(amount))
        return amount if value is None else value

    def measures(self, base: dict) -> dict:
        """``invested_and_xirr``'s map (CNY, ``base``) with the invested amount in R."""
        if self.identity:
            return base
        self.conv                                       # noqa: B018  (builds the natives)
        return {aid: (self._val(self.conv.invested(aid, t[0])), t[1], t[2]) for aid, t in base.items()}

    # -- sums of holdings rows (SQL, native first) ---------------------------------------------

    def total(self, kind: str, cny: float) -> float:
        """Investable (``reb``) or all latest holdings in R."""
        if self.identity:
            return cny
        if kind in self._totals:   # the callers ask 3-4 times per export; one SQL per kind
            return self._val(self._totals[kind])
        where = _REBALANCEABLE if kind == "reb" else "TRUE"
        row = self.db.execute(f"""
            WITH {_LATEST}
            SELECT SUM(h.market_value){r_sums_sql(self.ctx)}
            FROM holdings h JOIN latest_per_asset lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
            LEFT JOIN asset_registry r ON h.asset_id = r.canonical_id
            LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
            WHERE h.is_shadow = FALSE AND {where}""").fetchone()
        self._totals[kind] = value_in_r(self.ctx, row[0], row[1:])
        return self._val(self._totals[kind])

    def source_value(self, source: str, cny: float) -> float:
        """One source's investable value in R (the freshness table)."""
        if self.identity:
            return cny
        if self._sources is None:
            rows = self.db.execute(f"""
                WITH {_LATEST}
                SELECT h.source_system, SUM(h.market_value){r_sums_sql(self.ctx)}
                FROM holdings h JOIN latest_per_asset lpa ON h.asset_id = lpa.asset_id AND h.snapshot_date = lpa.latest_date
                LEFT JOIN asset_registry r ON h.asset_id = r.canonical_id
                LEFT JOIN taxonomy_classes tc ON r.asset_class = tc.name
                WHERE h.is_shadow = FALSE AND {_REBALANCEABLE}
                GROUP BY h.source_system""").fetchall()
            self._sources = {row[0]: value_in_r(self.ctx, row[1], row[2:]) for row in rows}
        part = self._sources.get(source)
        return cny if part is None else self._val(part)

    # -- liabilities (the newest balance-sheet row) -----------------------------------------------

    def latest_liabilities(self) -> Optional[Tuple[Optional[date], float, float]]:
        """``(≈ month-end date, long-term, short-term)`` from the newest balance-sheet row.

        Leaf liability columns only, never the workbook's own total. CNY: the stored figures, skipping the
        native siblings (``_USD``/``_HKD``). R: ``liability_leaves_in_r`` (native sibling first); a leaf
        unknown in R makes its term unknown.
        """
        try:
            row = self.db.execute(
                "SELECT snapshot_date, payload FROM balance_sheet_monthly "
                "WHERE snapshot_date IS NOT NULL ORDER BY snapshot_date DESC LIMIT 1").fetchone()
        except Exception:
            return None
        if not row or not row[1]:
            return None
        payload = row[1] if isinstance(row[1], dict) else json.loads(row[1])
        label = _as_date(row[0])
        if self.identity:
            leaves = []
            for column, value in payload.items():
                name = str(column)
                if name.endswith(("_USD", "_HKD")) or not name.startswith(LIABILITY_PREFIXES):
                    continue
                try:
                    amount = float(value)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(amount):
                    leaves.append((name, amount))
        else:
            leaves = [(name, self._val(part))
                      for name, part in liability_leaves_in_r(payload, label, self.ctx).items()]
            leaves = [(name, amount) for name, amount in leaves if amount is not None]
        if not leaves:
            return None
        long_term = short_term = 0.0
        for name, amount in leaves:
            if name.startswith("短期负债"):
                short_term += amount
            else:
                long_term += amount
        if label and label.day == 1:
            label = month_end(label)
        return label, long_term, short_term

    # -- allocation tables (sections 1.2, 1.3) ----------------------------------------------------

    def allocation_rows(self, rows: List[dict], *, sub: bool = False) -> List[list]:
        """The table cells of ``build_context_allocation`` rows; a class or share unknown in R prints
        ``unknown (reason)``."""
        out = []
        for row in rows:
            drift, reason = row["drift_pct"], row.get("pct_reason")
            cells = [self.fmt(row["current_value"], row.get("value_reason")),
                     self.pct_text(row["current_pct"], reason), self.pct_text(row["target_pct"])]
            if sub:
                out.append([row["top_class"], row["asset_class"], *cells, self.pct_text(drift, reason)])
                continue
            status = ('Increase' if drift < -2 else 'Reduce' if drift > 2 else 'Aligned') if drift is not None \
                else (self.money.unknown(reason) if reason else 'No target')
            out.append([row["asset_class"], *cells, self.pct_text(drift, reason), status])
        return out
