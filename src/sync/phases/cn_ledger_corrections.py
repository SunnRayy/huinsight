"""CN Funds ledger corrections: rows the workbook corrected, archived only with the owner's approval.

BACKLOG D1, spec docs/api-specs/cn-ledger-corrections.md. The CN import is append-only (a changed
row may be a different order), so a corrected row in 基金交易记录 is added next to the old one. A
DB row is *superseded* when the workbook just read carries its ``source_event_key`` but no row equal
to it in every identity field, while another DB row with that key does equal a workbook row (its
replacement). The sync only records the list; the owner archives from it. A row whose replacement
cannot be told (B32) is listed as "needs_choice" with its candidates; the owner picks one to archive it.
"""
from __future__ import annotations

import json
import logging
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

SOURCE = 'CN_Fund_Excel'
# Same fields, same order, as the identity tuple in _ingest._replace_transactions.
IDENTITY_FIELDS = (
    'transaction_date', 'asset_id', 'transaction_type', 'quantity', 'price_unit', 'amount_gross',
    'amount_net', 'commission_fee', 'currency', 'account', 'memo', 'source_event_key',
    'raw_business_type', 'confirmation_status', 'counterparty',
)
_ARCHIVE_COLUMNS = (
    'id', 'transaction_date', 'asset_id', 'asset_name', 'transaction_type', 'quantity', 'price_unit',
    'amount_gross', 'amount_net', 'commission_fee', 'currency', 'account', 'memo', 'source_system',
    'verified', 'created_at', 'is_provisional', 'raw_business_type', 'confirmation_status',
    'counterparty', 'source_event_key', 'bank_receipt', 'tax_withheld_shares',
)

# Why a corrected row has no single replacement (B32); stored in cn_ledger_unclear.reason.
NO_FIT = 'no_fit'                      # no row of the same type, account and direction appended after it
SEVERAL_FITS = 'several_fits'          # several fit, and another corrected row of the same kind competes
LATER_OTHER_KIND = 'later_other_kind'  # a later row of a kind no corrected row has may be this row re-typed
UNCLEAR_TABLE = 'cn_ledger_unclear'    # V224


def _has_table(connector, name: str) -> bool:
    return connector.execute('SELECT 1 FROM information_schema.tables WHERE table_name = ?',
                             [name]).fetchone() is not None


def _same(left: str, right: str) -> str:
    return ' AND '.join(f'{left}.{f} IS NOT DISTINCT FROM {right}.{f}' for f in IDENTITY_FIELDS)


def record_superseded(connector, identities: Sequence[tuple]) -> int:
    """Replace the pending list from the keyed CN rows a sync just read. Returns its size.

    ``identities`` are the workbook rows as _replace_transactions matched them. The temp table takes
    the transactions column types, so equality is the same as the import's own exact-match query.
    The list is the clear rows (cn_ledger_superseded) plus the unclear ones (cn_ledger_unclear, V224).
    """
    keyed = [i for i in identities if i[IDENTITY_FIELDS.index('source_event_key')] is not None]
    if not keyed:
        return -1          # nothing keyed was read: keep the previous list
    cols = ', '.join(IDENTITY_FIELDS)
    # A session temp table (no DDL outside migrations beyond this, AGENTS.md Rule 6): emptied before use.
    connector.execute(f'CREATE TEMP TABLE IF NOT EXISTS _cn_incoming AS SELECT {cols} FROM transactions WHERE FALSE')
    connector.execute('DELETE FROM _cn_incoming')
    connector.executemany(f"INSERT INTO _cn_incoming ({cols}) VALUES ({', '.join('?' for _ in IDENTITY_FIELDS)})",
                          [list(i) for i in keyed])
    # A pre-V224 DB cannot hold unclear rows: they stay off the list (logged), as before B32.
    keep_unclear = _has_table(connector, UNCLEAR_TABLE)
    try:
        chosen, unresolved = _pair_replacements(connector)
        connector.execute('BEGIN TRANSACTION')
        try:
            connector.execute('DELETE FROM cn_ledger_superseded')
            if keep_unclear:
                connector.execute(f'DELETE FROM {UNCLEAR_TABLE}')
            if chosen:
                connector.executemany(
                    'INSERT INTO cn_ledger_superseded (transaction_id, replacement_id, source_event_key, '
                    'detected_at) VALUES (?, ?, ?, CAST(CURRENT_TIMESTAMP AS TIMESTAMP))', chosen)
            if keep_unclear and unresolved:
                connector.executemany(
                    f'INSERT INTO {UNCLEAR_TABLE} (transaction_id, source_event_key, reason, candidate_ids, '
                    'detected_at) VALUES (?, ?, ?, ?, CAST(CURRENT_TIMESTAMP AS TIMESTAMP))',
                    [(old_id, key, reason, json.dumps(candidates))
                     for old_id, reason, key, candidates in unresolved])
            connector.execute('COMMIT')
        except Exception:
            connector.execute('ROLLBACK')
            raise
    finally:
        connector.execute('DELETE FROM _cn_incoming')
    if unresolved:
        # Never paired with a guess (B32): the owner chooses among the candidates when archiving.
        logger.warning('CN ledger: %d corrected row(s) %s, replacement unclear: %s', len(unresolved),
                       'wait for the owner to choose the replacement' if keep_unclear
                       else 'left off the list (no V224 table)',
                       [(old_id, reason) for old_id, reason, _, _ in unresolved][:20])
    count = connector.execute('SELECT COUNT(*) FROM cn_ledger_superseded').fetchone()[0]
    if keep_unclear:
        count += connector.execute(f'SELECT COUNT(*) FROM {UNCLEAR_TABLE}').fetchone()[0]
    if count:
        logger.warning('CN ledger: %d row(s) corrected in the workbook wait for the owner to archive', count)
    return int(count)


# Type, account and direction a replacement must share with the row it corrects (B32).
_SIGNATURE = ('transaction_type', 'account', 'COALESCE(SIGN(quantity), 0)', 'COALESCE(SIGN(amount_net), 0)')


def _pair_replacements(connector) -> Tuple[List[tuple], List[Tuple[int, str, str, List[int]]]]:
    """(transaction_id, replacement_id, key) per superseded row, plus (id, reason, key, candidate ids)
    for rows left unpaired; the candidates are every row of the key that matches the workbook.

    The frozen CN key reduces to (date, fund, units) when 原始业务类型 and 确认金额 are empty, so
    different real rows can share it (same-day dividends to two cards; a money-market buy and sell).
    A key whose matched rows are all equal keeps the original rule, MIN(id). When they differ, the
    replacement is a matched row of the same type, account and direction appended after the old row
    (the import is append-only); of several, the newest. Any pairing that would be a guess leaves
    the row unpaired: another superseded row of the same kind competes for several fits, or a row
    appended after the fit has a kind no superseded row here has (it may be this row re-typed).
    """
    sig = ', '.join(_SIGNATURE)
    n = len(_SIGNATURE)
    by_key: Dict[str, List[tuple]] = defaultdict(list)
    for row in connector.execute(f"""
            SELECT id, source_event_key, {sig}, {', '.join(IDENTITY_FIELDS)}
            FROM transactions r
            WHERE r.source_system = '{SOURCE}' AND r.source_event_key IS NOT NULL
              AND EXISTS (SELECT 1 FROM _cn_incoming i WHERE {_same('r', 'i')})""").fetchall():
        by_key[row[1]].append((int(row[0]), tuple(row[2:2 + n]), tuple(row[2 + n:])))
    old_rows = [(int(r[0]), r[1], tuple(r[2:])) for r in connector.execute(f"""
            SELECT id, source_event_key, {sig}
            FROM transactions t
            WHERE t.source_system = '{SOURCE}'
              AND t.source_event_key IN (SELECT source_event_key FROM _cn_incoming)
              AND NOT EXISTS (SELECT 1 FROM _cn_incoming i WHERE {_same('t', 'i')})
            ORDER BY id""").fetchall() if r[1] in by_key]
    rivals: Dict[tuple, int] = defaultdict(int)
    kinds: Dict[str, set] = defaultdict(set)
    for _, key, signature in old_rows:
        rivals[(key, signature)] += 1
        kinds[key].add(signature)

    chosen: List[tuple] = []
    unresolved: List[Tuple[int, str, str, List[int]]] = []
    for old_id, key, signature in old_rows:
        group = by_key[key]
        if len({identity for _, _, identity in group}) == 1:
            chosen.append((old_id, min(m_id for m_id, _, _ in group), key))     # the rule before B32
            continue
        candidates = sorted(m_id for m_id, _, _ in group)
        fits = [m_id for m_id, m_sig, _ in group if m_sig == signature and m_id > old_id]
        if not fits:
            unresolved.append((old_id, NO_FIT, key, candidates))
        elif len(fits) > 1 and rivals[(key, signature)] > 1:
            unresolved.append((old_id, SEVERAL_FITS, key, candidates))
        elif any(m_id > max(fits) and m_sig not in kinds[key] for m_id, m_sig, _ in group):
            # A row appended later, of a kind no old row here has, may be this row with its type,
            # account or sign corrected; the fit may then be an unchanged sibling.
            unresolved.append((old_id, LATER_OTHER_KIND, key, candidates))
        else:
            chosen.append((old_id, max(fits), key))
    return chosen, unresolved


def _number(value: Any) -> Any:
    try:
        return float(value) if value is not None and not isinstance(value, (str, bool)) else value
    except (TypeError, ValueError):
        return value


def _changed(old: Sequence[Any], new: Sequence[Any]) -> List[Dict[str, Any]]:
    return [dict(field=f, before=_number(a), after=_number(b))
            for f, a, b in zip(IDENTITY_FIELDS, old, new) if a != b]


_FUND_NAME = """COALESCE((SELECT h.asset_name FROM holdings h
                          WHERE h.asset_id = t.asset_id AND h.asset_name IS NOT NULL
                            AND h.asset_name <> h.asset_id
                          ORDER BY h.snapshot_date DESC LIMIT 1), t.asset_name)"""


def _base_item(detected_at: Any, fund_name: Any, record: Dict[str, Any]) -> Dict[str, Any]:
    return dict(detected_at=detected_at.isoformat() if detected_at else None,
                transaction_date=record['transaction_date'].isoformat(),
                fund_code=str(record['asset_id'])[-6:], fund_name=fund_name,
                transaction_type=record['transaction_type'], quantity=_number(record['quantity']))


def pending(db) -> List[Dict[str, Any]]:
    """The pending list (read-only): clear rows with what changed against their replacement, and
    unclear rows (``needs_choice``) with their reason and candidate replacements."""
    n = len(IDENTITY_FIELDS)
    old_cols = ', '.join(f't.{f}' for f in IDENTITY_FIELDS)
    try:
        rows = db.execute(f"""
            SELECT s.transaction_id, s.replacement_id, s.detected_at, {_FUND_NAME},
                   {old_cols}, {', '.join(f'r.{f}' for f in IDENTITY_FIELDS)}
            FROM cn_ledger_superseded s
            JOIN transactions t ON t.id = s.transaction_id
            JOIN transactions r ON r.id = s.replacement_id""").fetchall()
    except Exception as exc:      # pre-V220 DB or a read-only copy without the table
        logger.debug('cn_ledger_superseded unavailable: %s', exc)
        return []
    keyed: List[Tuple[tuple, Dict[str, Any]]] = []
    for row in rows:
        old, new = row[4:4 + n], row[4 + n:4 + 2 * n]
        record = dict(zip(IDENTITY_FIELDS, old))
        item = dict(transaction_id=int(row[0]), replacement_id=int(row[1]), status='ready',
                    **_base_item(row[2], row[3], record), changed=_changed(old, new))
        keyed.append(((record['transaction_date'], record['asset_id'], int(row[0])), item))
    for sort_key, item in _unclear_items(db):
        keyed.append((sort_key, item))
    keyed.sort(key=lambda pair: pair[0])
    return [item for _, item in keyed]


def _unclear_items(db) -> List[Tuple[tuple, Dict[str, Any]]]:
    n = len(IDENTITY_FIELDS)
    try:
        rows = db.execute(f"""
            SELECT u.transaction_id, u.reason, u.candidate_ids, u.detected_at, {_FUND_NAME},
                   {', '.join(f't.{f}' for f in IDENTITY_FIELDS)}
            FROM {UNCLEAR_TABLE} u JOIN transactions t ON t.id = u.transaction_id""").fetchall()
    except Exception as exc:      # pre-V224 DB
        logger.debug('%s unavailable: %s', UNCLEAR_TABLE, exc)
        return []
    wanted = sorted({int(c) for row in rows for c in json.loads(row[2])})
    found: Dict[int, tuple] = {}
    if wanted:
        found = {int(r[0]): tuple(r[1:]) for r in db.execute(
            f"SELECT id, {', '.join(IDENTITY_FIELDS)} FROM transactions "
            f"WHERE id IN ({', '.join('?' for _ in wanted)})", wanted).fetchall()}
    out = []
    for row in rows:
        old = row[5:5 + n]
        record = dict(zip(IDENTITY_FIELDS, old))
        candidates = []
        for cid in json.loads(row[2]):
            if int(cid) not in found:
                continue          # gone from the ledger since the sync: not offered
            cand = dict(zip(IDENTITY_FIELDS, found[int(cid)]))
            candidates.append(dict(
                transaction_id=int(cid), transaction_date=cand['transaction_date'].isoformat(),
                transaction_type=cand['transaction_type'], account=cand['account'],
                quantity=_number(cand['quantity']), amount=_number(cand['amount_gross']),
                changed=_changed(old, found[int(cid)])))
        item = dict(transaction_id=int(row[0]), replacement_id=None, status='needs_choice', reason=row[1],
                    **_base_item(row[3], row[4], record), changed=[], candidates=candidates)
        out.append(((record['transaction_date'], record['asset_id'], int(row[0])), item))
    return out


class ArchiveRefused(ValueError):
    """The request named a row that is not in the pending list, or a replacement it may not use."""


def _unclear_candidates(connector, ids: List[int]) -> Dict[int, List[int]]:
    if not _has_table(connector, UNCLEAR_TABLE):
        return {}
    marks = ', '.join('?' for _ in ids)
    return {int(r[0]): [int(c) for c in json.loads(r[1])] for r in connector.execute(
        f'SELECT transaction_id, candidate_ids FROM {UNCLEAR_TABLE} WHERE transaction_id IN ({marks})',
        ids).fetchall()}


def archive(connector, transaction_ids: Iterable[int],
            replacements: Optional[Mapping[int, int]] = None) -> int:
    """Archive pending rows: copy, re-point links to the replacement, then remove. Returns the count.

    ``replacements`` maps an unclear (``needs_choice``) row to the candidate the owner chose; every
    unclear row archived needs one, and it must be one of its candidates. The chosen pair moves into
    cn_ledger_superseded inside the first transaction, so from there on it is archived as a clear row.
    Two transactions, as in V200: DuckDB checks a foreign key against committed state, so the
    trade-log links must move off a row before the row can be removed. Any refusal changes nothing.
    """
    ids = sorted({int(i) for i in transaction_ids})
    if not ids:
        return 0
    choice = {int(k): int(v) for k, v in (replacements or {}).items()}
    stray = sorted(k for k in choice if k not in ids)
    if stray:
        raise ArchiveRefused(f'a replacement was given for a row not being archived: {stray[:5]}')
    marks = ', '.join('?' for _ in ids)
    ready = {int(r[0]): int(r[1]) for r in connector.execute(
        f'SELECT transaction_id, replacement_id FROM cn_ledger_superseded WHERE transaction_id IN ({marks})',
        ids).fetchall()}
    unclear = _unclear_candidates(connector, ids)
    missing = [i for i in ids if i not in ready and i not in unclear]
    if missing:
        raise ArchiveRefused(f'not in the pending list: {missing[:5]}')
    wrong = [i for i in ready if i in choice and choice[i] != ready[i]]
    if wrong:
        raise ArchiveRefused(f'these rows already have their replacement: {wrong[:5]}')
    unchosen = sorted(i for i in unclear if i not in choice)
    if unchosen:
        raise ArchiveRefused(f'choose the replacement first: {unchosen[:5]}')
    outside = sorted(i for i in unclear if choice[i] not in unclear[i])
    if outside:
        raise ArchiveRefused(f'the chosen replacement is not one of the candidates: {outside[:5]}')
    moves = sorted((i, choice[i]) for i in unclear)
    if moves:
        chosen_ids = sorted({r for _, r in moves})
        present = {int(r[0]) for r in connector.execute(
            f"SELECT id FROM transactions WHERE id IN ({', '.join('?' for _ in chosen_ids)})",
            chosen_ids).fetchall()}
        gone = [i for i, r in moves if r not in present]
        if gone:
            raise ArchiveRefused(f'the chosen replacement is no longer in the ledger: {gone[:5]}')
    cols = ', '.join(_ARCHIVE_COLUMNS)
    first = []
    for old_id, replacement_id in moves:
        first += [
            (f"""INSERT INTO cn_ledger_superseded (transaction_id, replacement_id, source_event_key, detected_at)
                 SELECT transaction_id, ?, source_event_key, detected_at FROM {UNCLEAR_TABLE}
                 WHERE transaction_id = ?""", [replacement_id, old_id]),
            (f'DELETE FROM {UNCLEAR_TABLE} WHERE transaction_id = ?', [old_id]),
        ]
    first += [
        (f"""INSERT INTO cn_ledger_archived_transactions ({cols}, replacement_id, archived_at)
             SELECT {', '.join(f't.{c}' for c in _ARCHIVE_COLUMNS)}, s.replacement_id, CURRENT_TIMESTAMP
             FROM transactions t JOIN cn_ledger_superseded s ON s.transaction_id = t.id
             WHERE t.id IN ({marks})
               AND t.id NOT IN (SELECT id FROM cn_ledger_archived_transactions)""", ids),   # a retry after step 2 failed
        (f"""UPDATE trade_logs SET linked_transaction_id = s.replacement_id
             FROM cn_ledger_superseded s
             WHERE trade_logs.linked_transaction_id = s.transaction_id AND s.transaction_id IN ({marks})""", ids),
        (f"""UPDATE holdings SET derived_from_transaction_id = s.replacement_id
             FROM cn_ledger_superseded s
             WHERE holdings.derived_from_transaction_id = s.transaction_id AND s.transaction_id IN ({marks})""", ids),
    ]
    second = [
        (f'DELETE FROM transactions WHERE id IN ({marks})', ids),
        (f'DELETE FROM cn_ledger_superseded WHERE transaction_id IN ({marks})', ids),
    ]
    for batch in (first, second):
        connector.execute('BEGIN TRANSACTION')
        try:
            for sql, params in batch:
                connector.execute(sql, params)
            connector.execute('COMMIT')
        except Exception:
            connector.execute('ROLLBACK')
            raise
    logger.info('CN ledger: archived %d corrected row(s): %s%s', len(ids), ids,
                f'; replacements chosen by the owner: {moves}' if moves else '')
    return len(ids)
