"""One definition of "a decision" and one hit rate (Program RVW, decision D3).

Every backend surface that counts decisions or reports a hit rate goes through
this module, so the same data cannot produce two different numbers.

A decision
----------
A ``trade_logs`` row is a decision when at least one of these holds:

1. **Memo link** — ``linked_memo_id IS NOT NULL``. Written only by AI Advisor →
   Record Trade (``POST /ai-advisor/trades``) when the owner picks a strategy
   memo. ``suggestion_source = 'memo'`` is NOT a memo link: that label is set by
   the ticker-matching heuristic in ``match_trades_to_insights``.
2. **Stated reason** — a non-blank ``decision_reason`` that the owner typed.
   Two importer patterns are excluded:

   * ``suggestion_source = 'imported'``: the label the trade linker's backfill
     (``src/sync/trade_linker.py``) gives every row it creates from a broker or
     ledger fill; that writer copies ``transactions.memo`` into
     ``decision_reason`` ("快速取现", a broker security description, ...).
   * a ``decision_reason`` equal to the linked transaction's ``memo``: catches
     backfilled rows whose ``suggestion_source`` was later relabelled from
     ``'imported'`` to ``'memo'`` or a model name by ``match_trades_to_insights``.

   Known gap: a relabelled importer row whose transaction link was later reset
   to NULL cannot be told apart from an owner-typed reason.
3. **Owner verdict** — a ``verification_result`` the owner wrote (non-blank and
   not the auto-scoring marker). See "Owner vs auto verdicts" below. The
   verdict label itself may still be pending (``pending_window``): the owner
   has judged the trade in words and the scorer fills the label at maturity.

A bulk-imported fill with none of the three is not a decision, whatever its
``linked_transaction_id``, ``suggestion_source`` or auto-assigned verdict.

Owner vs auto verdicts
----------------------
``trade_logs.verdict`` alone does not say who judged the trade. The provenance
is in ``verification_result``:

* ``POST /ai-advisor/trades/{id}/verify`` refuses a blank narrative, so every
  owner verdict carries the owner's text there;
* ``score_all_trades`` writes the literal ``'auto: price-based verdict at +30d'``
  when it assigns a price-based verdict to a row with no narrative
  (``AUTO_VERDICT_PREFIX`` below). It never overwrites a narrative.

So: owner verdict = ``verification_result`` non-blank and not starting with
``auto:``. A verdict with a NULL ``verification_result`` (only possible from
legacy or hand-written rows) is treated as not the owner's.

The hit rate
------------
Good calls over decisive verdicts (good_call, regret, missed_opportunity,
bullet_dodged), as a percentage rounded to 0.1. Neutral (outcome inside the
asset-class band at +30 days) is reported beside it and is never in the
denominator. With no decisive verdict the rate is ``None`` — unknown, not 0.
Verdict vocabulary is the one ``decision_scorer`` writes and
``POST /ai-advisor/trades/{id}/verify`` accepts.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Mapping, Optional

VERDICT_GOOD_CALL = "good_call"
VERDICT_REGRET = "regret"
VERDICT_MISSED_OPPORTUNITY = "missed_opportunity"
VERDICT_BULLET_DODGED = "bullet_dodged"
VERDICT_NEUTRAL = "neutral"

VERDICT_DECISIVE = (
    VERDICT_GOOD_CALL,
    VERDICT_REGRET,
    VERDICT_MISSED_OPPORTUNITY,
    VERDICT_BULLET_DODGED,
)
VERDICTS_ALL = VERDICT_DECISIVE + (VERDICT_NEUTRAL,)

# Written by score_all_trades into verification_result when it auto-verdicts a
# row that has no owner narrative.
AUTO_VERDICT_PREFIX = "auto:"
# suggestion_source written by the trade linker's backfill for importer rows.
IMPORTER_SOURCE = "imported"


# ── Scope predicate ──────────────────────────────────────────────────────────


def _q(alias: str) -> str:
    """Column qualifier. Always qualified: the reason leg has a correlated
    subquery over ``transactions``, where a bare column name could bind to the
    wrong table."""
    return f"{alias or 'trade_logs'}."


def memo_linked_sql(alias: str = "t") -> str:
    return f"({_q(alias)}linked_memo_id IS NOT NULL)"


def owner_reason_sql(alias: str = "t", *, check_transaction_memo: bool = True) -> str:
    p = _q(alias)
    parts = [
        f"NULLIF(TRIM({p}decision_reason), '') IS NOT NULL",
        f"LOWER(TRIM(COALESCE({p}suggestion_source, ''))) <> '{IMPORTER_SOURCE}'",
    ]
    if check_transaction_memo:
        parts.append(
            "NOT EXISTS (SELECT 1 FROM transactions _dd_tx "
            f"WHERE _dd_tx.id = {p}linked_transaction_id "
            f"AND TRIM(COALESCE(_dd_tx.memo, '')) = TRIM({p}decision_reason))"
        )
    return "(" + " AND ".join(parts) + ")"


def owner_verdict_sql(alias: str = "t") -> str:
    p = _q(alias)
    return (
        f"(NULLIF(TRIM({p}verification_result), '') IS NOT NULL "
        f"AND LOWER(TRIM({p}verification_result)) NOT LIKE '{AUTO_VERDICT_PREFIX}%')"
    )


def decision_scope_sql(
    alias: str = "t",
    *,
    include_linked_memo: bool = True,
    check_transaction_memo: bool = True,
) -> str:
    """SQL predicate over ``trade_logs`` selecting real decisions (D3).

    Assumes the full schema (``trade_logs.linked_memo_id``, ``transactions.memo``).
    Use :func:`decision_scope_for` when the database may be older or minimal.
    """
    legs = []
    if include_linked_memo:
        legs.append(memo_linked_sql(alias))
    legs.append(owner_reason_sql(alias, check_transaction_memo=check_transaction_memo))
    legs.append(owner_verdict_sql(alias))
    return "(" + " OR ".join(legs) + ")"


def _columns(db: Any, table: str) -> set[str]:
    try:
        rows = db.execute(f"PRAGMA table_info('{table}')").fetchall()
    except Exception:
        return set()
    return {str(r[1]).lower() for r in rows}


def _schema_flags(db: Any) -> dict[str, bool]:
    trade_cols = _columns(db, "trade_logs")
    tx_cols = _columns(db, "transactions")
    return {
        "include_linked_memo": "linked_memo_id" in trade_cols,
        "check_transaction_memo": (
            "linked_transaction_id" in trade_cols and {"id", "memo"} <= tx_cols
        ),
    }


def decision_scope_for(db: Any, alias: str = "t") -> str:
    """:func:`decision_scope_sql`, adapted to the columns this database has.

    A database without ``trade_logs.linked_memo_id`` has no memo links; one
    without ``transactions.memo`` has no importer memo to compare against.
    """
    return decision_scope_sql(alias, **_schema_flags(db))


def owner_reason_for(db: Any, alias: str = "t") -> str:
    """:func:`owner_reason_sql` (the stated-reason leg alone), adapted like
    :func:`decision_scope_for`. True when ``decision_reason`` is the owner's
    typed reason, not an importer memo."""
    return owner_reason_sql(
        alias, check_transaction_memo=_schema_flags(db)["check_transaction_memo"]
    )


# ── Who judged a trade ──────────────────────────────────────────────────────

VERDICT_BY_OWNER = "owner"
VERDICT_BY_AUTO = "auto"


def verdict_by_sql(alias: str = "t") -> str:
    """``'owner'`` when the owner wrote a verdict narrative (even if the label is
    still pending), ``'auto'`` for any other row carrying a verdict label (the
    scorer's marker, or a legacy label with no text — not the owner's, see the
    module docstring), NULL when there is neither."""
    p = _q(alias)
    return (
        f"(CASE WHEN {owner_verdict_sql(alias)} THEN '{VERDICT_BY_OWNER}' "
        f"WHEN {p}verdict IS NOT NULL THEN '{VERDICT_BY_AUTO}' END)"
    )


# ── Verdict window (maturity) ───────────────────────────────────────────────

# A trade is judged on its price move at +30 days: the scorer only auto-verdicts
# a trade this old, and GET /ai-advisor/trades/pending-verification marks it
# "matured" from then on.
VERDICT_WINDOW_DAYS = 30


def verdict_window_passed(log_date: date, today: date) -> bool:
    """True once the verification window of a trade made on ``log_date`` has
    passed (the trade can be judged on its +30-day outcome)."""
    return (today - log_date).days >= VERDICT_WINDOW_DAYS


def verdict_due_cutoff(today: date) -> date:
    """Latest ``log_date`` whose window has passed by ``today``; the SQL form of
    :func:`verdict_window_passed` is ``log_date <= verdict_due_cutoff(today)``."""
    return today - timedelta(days=VERDICT_WINDOW_DAYS)


# ── Hit rate ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class HitRate:
    good_calls: int
    decisive: int
    neutral: int
    rate: Optional[float]  # percent, 0.1 precision; None when decisive == 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "rate": self.rate,
            "good_calls": self.good_calls,
            "decisive": self.decisive,
            "neutral": self.neutral,
        }


def hit_rate(counts: Mapping[str, Any]) -> HitRate:
    """Good calls over decisive verdicts. ``counts`` maps verdict → count;
    missing keys and None count as 0. Neutral is reported, never divided by."""

    def n(key: str) -> int:
        return int(counts.get(key) or 0)

    good = n(VERDICT_GOOD_CALL)
    decisive = sum(n(v) for v in VERDICT_DECISIVE)
    rate = round(good / decisive * 100, 1) if decisive > 0 else None
    return HitRate(good_calls=good, decisive=decisive, neutral=n(VERDICT_NEUTRAL), rate=rate)


# ── Counting decisions ──────────────────────────────────────────────────────


def decision_verdict_counts(
    db: Any,
    start: Optional[date] = None,
    end: Optional[date] = None,
) -> dict[str, int]:
    """Verdict counts over decisions whose ``log_date`` is in [start, end].

    Either bound may be None (open). Returns every verdict key plus
    ``decisions`` (all decisions in the window) and ``unjudged`` (decisions with
    no verdict yet). Read-only.
    """
    scope = decision_scope_for(db, "t")
    where = [scope]
    params: list[Any] = []
    if start is not None:
        where.append("t.log_date >= ?")
        params.append(start)
    if end is not None:
        where.append("t.log_date <= ?")
        params.append(end)
    verdict_cols = ",\n            ".join(
        f"COUNT(*) FILTER (WHERE t.verdict = '{v}')" for v in VERDICTS_ALL
    )
    row = db.execute(
        f"""
        SELECT
            COUNT(*),
            COUNT(*) FILTER (WHERE t.verdict IS NULL),
            {verdict_cols}
        FROM trade_logs t
        WHERE {' AND '.join(where)}
        """,
        params,
    ).fetchone()
    row = row or (0,) * (2 + len(VERDICTS_ALL))
    counts = {"decisions": int(row[0] or 0), "unjudged": int(row[1] or 0)}
    for i, verdict in enumerate(VERDICTS_ALL):
        counts[verdict] = int(row[2 + i] or 0)
    return counts


def decision_hit_rate(
    db: Any,
    start: Optional[date] = None,
    end: Optional[date] = None,
) -> HitRate:
    return hit_rate(decision_verdict_counts(db, start, end))


# verification_status values for which POST /ai-advisor/trades/{id}/verify accepts a
# verdict. Unmatched decisions can be judged directly without a broker match; only
# verification_blocked stays non-verifiable until reopened.
VERIFIABLE_STATUSES = ("pending", "pending_window", "unmatched")


def trade_currency_sql(
    db: Any,
    alias: str = "t",
    *,
    include_asset_fallback: bool = True,
) -> str:
    """SQL expression resolving a ``trade_logs`` row's currency from DB provenance.

    Chain (never defaults to CNY when truly unknown — text-outputs-currency.md T8):
      1. ``t.currency`` (explicit trade currency)
      2. ``transactions.currency`` for ``t.linked_transaction_id``
      3. latest non-blank ``holdings.currency`` for ``t.asset_id`` (if ``include_asset_fallback``)
      4. ``asset_registry.base_currency`` ONLY when no holdings exist for ``t.asset_id``
         (``asset_registry.base_currency`` defaults to ``'CNY'`` even for USD holdings)
      5. ``NULL`` if none of the above exists.
    """
    p = _q(alias)
    trade_cols = _columns(db, "trade_logs")
    legs: list[str] = []
    if "currency" in trade_cols:
        legs.append(f"NULLIF(TRIM({p}currency), '')")
    tx_cols = _columns(db, "transactions")
    if "linked_transaction_id" in trade_cols and {"id", "currency"} <= tx_cols:
        legs.append(
            f"(SELECT NULLIF(TRIM(_tc_tx.currency), '') FROM transactions _tc_tx "
            f"WHERE _tc_tx.id = {p}linked_transaction_id LIMIT 1)"
        )
    if include_asset_fallback and "asset_id" in trade_cols:
        h_cols = _columns(db, "holdings")
        has_holdings = {"asset_id", "currency", "snapshot_date"} <= h_cols
        if has_holdings:
            shadow_order = "COALESCE(_tc_h.is_shadow, FALSE) ASC, " if "is_shadow" in h_cols else ""
            legs.append(
                f"(SELECT NULLIF(TRIM(_tc_h.currency), '') FROM holdings _tc_h "
                f"WHERE _tc_h.asset_id = {p}asset_id AND NULLIF(TRIM(_tc_h.currency), '') IS NOT NULL "
                f"ORDER BY {shadow_order}_tc_h.snapshot_date DESC LIMIT 1)"
            )
        ar_cols = _columns(db, "asset_registry")
        if {"canonical_id", "base_currency"} <= ar_cols:
            no_hold = (
                f" AND NOT EXISTS (SELECT 1 FROM holdings _tc_he WHERE _tc_he.asset_id = {p}asset_id)"
                if "asset_id" in h_cols
                else ""
            )
            legs.append(
                f"(SELECT NULLIF(TRIM(_tc_ar.base_currency), '') FROM asset_registry _tc_ar "
                f"WHERE _tc_ar.canonical_id = {p}asset_id{no_hold} LIMIT 1)"
            )
    if not legs:
        return "NULL"
    expr = legs[0] if len(legs) == 1 else f"COALESCE({', '.join(legs)})"
    return f"UPPER({expr})"


def decision_verdict_queue(db: Any, today: date) -> dict[str, int]:
    """Decisions waiting for a verdict label, all time.

    ``awaiting_verdict``: no verdict label yet (the ``unjudged`` count of
    :func:`decision_verdict_counts`). ``due_for_verdict``: of those, the ones whose
    verdict window has passed by ``today`` AND that the verify form accepts — the
    number a "ready now" link can actually deliver. ``due_not_verifiable``: window
    passed but the form refuses them (``verification_blocked``).
    Read-only.
    """
    scope = decision_scope_for(db, "t")
    if "verification_status" in _columns(db, "trade_logs"):
        statuses = ", ".join(f"'{v}'" for v in VERIFIABLE_STATUSES)
        verifiable = f"COALESCE(t.verification_status, 'pending') IN ({statuses})"
    else:
        verifiable = "TRUE"
    row = db.execute(
        f"""
        SELECT
            COUNT(*) FILTER (WHERE t.verdict IS NULL),
            COUNT(*) FILTER (WHERE t.verdict IS NULL AND t.log_date <= ? AND {verifiable}),
            COUNT(*) FILTER (WHERE t.verdict IS NULL AND t.log_date <= ? AND NOT ({verifiable}))
        FROM trade_logs t
        WHERE {scope}
        """,
        [verdict_due_cutoff(today), verdict_due_cutoff(today)],
    ).fetchone()
    row = row or (0, 0, 0)
    return {
        "awaiting_verdict": int(row[0] or 0),
        "due_for_verdict": int(row[1] or 0),
        "due_not_verifiable": int(row[2] or 0),
    }


def decision_summary(db: Any) -> dict[str, Any]:
    """All-time decision count and hit rate — the block every surface reports."""
    counts = decision_verdict_counts(db)
    return {"decision_count": counts["decisions"], "decision_hit_rate": hit_rate(counts).as_dict()}
