"""Deterministic flow classifier (rules R0-R3); never touches manual tags."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Optional

from src.services._north_star_flows import facade
from src.services.money.reporting import ReportingContext


def classify_flows_heuristic(db, dry_run: bool = False, *, ctx: Optional[ReportingContext] = None) -> dict:
    """Tag high-confidence flows by ordered deterministic rules; never touch manual rows.

    Rule precedence (internal-transfer rules run BEFORE external):
      R0 security_transfer_pair  → internal_transfer (cross-source ACAT leg pair, ≤7-day window)
      R1 same_day_transfer_pair  → internal_transfer (matched transfer_in/transfer_out same-day)
      R2 money_market_move       → internal_transfer (SGOV/liquidity same-day switch)
      R3 rsu_vest                → external_contribution (transaction_type='vest')
      Residual                   → left unclassified (never guessed)

    Rows tagged_by='manual' are never overwritten. A row already tagged by an
    earlier rule in this same run is also never re-tagged by a later rule
    (counted the same as a manual skip) — R0 runs before R1/R2 specifically so
    a cross-source ACAT pair that also happens to be same-day/same-amount
    isn't double-processed.
    When dry_run=True: runs the full matching logic but does NOT write to the DB.
    USD amounts use the stored "today" rate (ctx.usd_cny_today(), money-conversion-layer.md A5).
    """
    f = facade()
    fx_rate = f.ensure_context(db, ctx).usd_cny_today()
    # V81: manual_keys lives in nk: space (see _manual_key_set) so the
    # 'never overwrite a manual tag' check below still works once tags are
    # keyed by the stable natural key instead of a transactions.id that
    # regenerates on every sync.
    manual_keys = f._manual_key_set(db)
    tagged = 0
    skipped_manual = 0
    tagged_pairs: list[tuple[str, str]] = []
    tagged_this_run: set[tuple[str, str]] = set()

    def _tag(
        source_table: str, row_key: Any, flow_date: Any, note: str,
        classification: str, amount_cny: float, rule_id: Optional[str],
    ) -> None:
        nonlocal tagged, skipped_manual
        key = (source_table, str(row_key))
        if key in manual_keys or key in tagged_this_run:
            skipped_manual += 1
            return
        if not dry_run:
            f._upsert_tag(
                db, source_table, str(row_key), classification, "heuristic",
                amount_cny, flow_date, note, rule_id=rule_id,
            )
        tagged_pairs.append((source_table, str(row_key)))
        tagged_this_run.add(key)
        tagged += 1

    # ── R0: security_transfer_pair (cross-source ACAT, windowed) ────────────
    # Schwab's 'Security Transfer' action (V79, src.database.mapping_seeds)
    # resolves to transfer_out/transfer_in by quantity sign at the reader
    # hook — the counterpart IBKR leg is typically already transfer_in/out on
    # a DIFFERENT date (source-lag, not same-day), so R1's exact-date grouping
    # cannot match them. Matches on asset_id + |quantity| (not amount — both
    # legs are always ~$0) within a 7-day window, cross-source.
    # source_system + amount_gross are selected (in addition to the matching
    # fields already needed) so each leg's V81 natural key can be composed
    # here rather than re-querying (design: rules already have the row
    # fields in hand).
    transfer_leg_rows = db.execute(
        """
        SELECT id, transaction_date, asset_id, transaction_type, quantity,
               source_system, amount_gross
        FROM transactions
        WHERE is_provisional = FALSE
          AND LOWER(transaction_type) IN ('transfer_in', 'transfer_out')
          AND ABS(COALESCE(amount_net, 0)) < 0.005
          AND ABS(COALESCE(quantity, 0)) > 0.0001
        ORDER BY transaction_date ASC, id ASC
        """
    ).fetchall()
    legs_in: list[dict] = []
    legs_out: list[dict] = []
    for tx_id, tx_date, asset_id, tx_type, quantity, source_system, amount_gross in transfer_leg_rows:
        nk = f.compose_natural_key(source_system, tx_date, asset_id, tx_type, amount_gross)
        # A manually-tagged leg must not be used as a pairing candidate at
        # all — tagging its partner 'internal_transfer' would assert a pair
        # relationship the owner may have manually overridden to something
        # else entirely (e.g. external_contribution). manual_keys is fixed
        # for this whole run, so this filter is sufficient (R0 runs first).
        if ("transactions", nk) in manual_keys:
            continue
        leg = {"id": tx_id, "date": tx_date, "asset_id": asset_id, "qty": abs(float(quantity or 0.0)), "nk": nk}
        (legs_in if (tx_type or "").lower() == "transfer_in" else legs_out).append(leg)

    used_transfer_legs: set = set()
    for leg_in in legs_in:
        if leg_in["id"] in used_transfer_legs or leg_in["date"] is None:
            continue
        candidates = [
            o for o in legs_out
            if o["id"] not in used_transfer_legs
            and o["date"] is not None
            and o["asset_id"] == leg_in["asset_id"]
            and abs(o["qty"] - leg_in["qty"]) <= 1e-6
            and abs((o["date"] - leg_in["date"]).days) <= 7
        ]
        if not candidates:
            continue
        # Greedy: pair with the nearest date when more than one candidate matches.
        match = min(candidates, key=lambda o: abs((o["date"] - leg_in["date"]).days))
        used_transfer_legs.add(leg_in["id"])
        used_transfer_legs.add(match["id"])
        _tag("transactions", leg_in["nk"], leg_in["date"],
             "heuristic: cross-source security transfer pair (ACAT)",
             "internal_transfer", 0.0, "security_transfer_pair")
        _tag("transactions", match["nk"], match["date"],
             "heuristic: cross-source security transfer pair (ACAT)",
             "internal_transfer", 0.0, "security_transfer_pair")

    # ── R1: same_day_transfer_pair ───────────────────────────────────────────
    transfer_rows = db.execute(
        """
        SELECT id, transaction_date, asset_id, transaction_type, amount_net,
               amount_gross, source_system
        FROM transactions
        WHERE is_provisional = FALSE AND LOWER(transaction_type) IN ('transfer_in', 'transfer_out')
        ORDER BY transaction_date ASC, id ASC
        """
    ).fetchall()
    by_date: dict[Any, list[dict]] = defaultdict(list)
    for tx_id, tx_date, asset_id, tx_type, amount_net, amount_gross, source_system in transfer_rows:
        nk = f.compose_natural_key(source_system, tx_date, asset_id, tx_type, amount_gross)
        by_date[tx_date].append({
            "id": tx_id, "type": (tx_type or "").lower(), "amount": float(amount_net or 0.0), "nk": nk,
        })

    for tx_date, legs in by_date.items():
        ins = [leg for leg in legs if leg["type"] == "transfer_in"]
        outs = [leg for leg in legs if leg["type"] == "transfer_out"]
        used: set = set()
        for leg_in in ins:
            match = next(
                (o for o in outs if o["id"] not in used
                 and abs(abs(o["amount"]) - abs(leg_in["amount"])) <= f._AMOUNT_TOLERANCE_CNY),
                None,
            )
            if match is None:
                continue
            used.add(match["id"])
            _tag("transactions", leg_in["nk"], tx_date,
                 "heuristic: matched transfer_in/transfer_out pair",
                 "internal_transfer", 0.0, "same_day_transfer_pair")
            _tag("transactions", match["nk"], tx_date,
                 "heuristic: matched transfer_in/transfer_out pair",
                 "internal_transfer", 0.0, "same_day_transfer_pair")

    # ── R2: money_market_move ────────────────────────────────────────────────
    bs_rows = db.execute(
        """
        SELECT id, transaction_date, asset_id, transaction_type, amount_net,
               amount_gross, source_system
        FROM transactions
        WHERE is_provisional = FALSE AND LOWER(transaction_type) IN ('buy', 'sell')
        ORDER BY transaction_date ASC, id ASC
        """
    ).fetchall()
    by_date_bs: dict[Any, list[dict]] = defaultdict(list)
    for tx_id, tx_date, asset_id, tx_type, amount_net, amount_gross, source_system in bs_rows:
        nk = f.compose_natural_key(source_system, tx_date, asset_id, tx_type, amount_gross)
        by_date_bs[tx_date].append({
            "id": tx_id, "asset_id": asset_id, "type": (tx_type or "").lower(),
            "amount": float(amount_net or 0.0), "nk": nk,
        })

    for tx_date, legs in by_date_bs.items():
        liquidity_legs = [leg for leg in legs if f._is_liquidity_asset(leg["asset_id"])]
        other_legs = [leg for leg in legs if not f._is_liquidity_asset(leg["asset_id"])]
        used2: set = set()
        for liq in liquidity_legs:
            tolerance = max(f._AMOUNT_TOLERANCE_CNY, abs(liq["amount"]) * f._AMOUNT_TOLERANCE_PCT)
            match = next(
                (o for o in other_legs if o["id"] not in used2
                 and o["type"] != liq["type"]
                 and abs(abs(o["amount"]) - abs(liq["amount"])) <= tolerance),
                None,
            )
            if match is None:
                continue
            used2.add(match["id"])
            _tag("transactions", liq["nk"], tx_date,
                 "heuristic: SGOV/money-market same-day switch",
                 "internal_transfer", 0.0, "money_market_move")
            _tag("transactions", match["nk"], tx_date,
                 "heuristic: SGOV/money-market same-day switch",
                 "internal_transfer", 0.0, "money_market_move")

    # ── R3: rsu_vest ─────────────────────────────────────────────────────────
    # No separate 'already tagged by R1/R2' pre-check needed: R0-R2 only ever
    # process transfer_in/transfer_out/buy/sell rows, R3 only processes
    # 'vest' rows — disjoint transaction_type sets by construction — and
    # _tag()'s own tagged_this_run/manual_keys check (now in nk: space)
    # already guards against any accidental overlap.
    vest_rows = db.execute(
        """
        SELECT id, transaction_date, asset_id, transaction_type, amount_net,
               amount_gross, currency, source_system
        FROM transactions
        WHERE is_provisional = FALSE AND LOWER(transaction_type) = 'vest'
        ORDER BY transaction_date ASC, id ASC
        """
    ).fetchall()
    for tx_id, tx_date, asset_id, tx_type, amount_net, amount_gross, currency, source_system in vest_rows:
        nk = f.compose_natural_key(source_system, tx_date, asset_id, tx_type, amount_gross)
        real_amount = f._amount_to_cny(amount_net, currency, fx_rate)
        _tag("transactions", nk, tx_date,
             "heuristic: RSU vest inflow",
             "external_contribution", real_amount, "rsu_vest")

    # ── Candidate / unclassified count ───────────────────────────────────────
    candidates = f._candidate_universe(db, fx_rate)
    tagged_keys = f._existing_tag_keys(db)
    unclassified_count = sum(1 for key in candidates if key not in tagged_keys)

    # Collect tagged_ids from DB when not dry_run
    tagged_ids: list[int] = []
    if not dry_run and tagged_pairs:
        for src_table, src_key in tagged_pairs:
            id_row = db.execute(
                "SELECT id FROM cash_flow_tags WHERE source_table = ? AND source_row_key = ?",
                [src_table, src_key],
            ).fetchone()
            if id_row is not None:
                tagged_ids.append(id_row[0])

    return {
        "tagged": tagged,
        "skipped_manual": skipped_manual,
        "unclassified_count": unclassified_count,
        "tagged_ids": tagged_ids,
        "dry_run": dry_run,
        "would_tag": tagged if dry_run else None,
    }
