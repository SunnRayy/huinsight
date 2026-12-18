"""B32: a corrected CN ledger row whose replacement is unclear is listed ("needs_choice") with its
candidates, and archived only once the owner picks one of them (the owner 12-11: an unlisted corrected row
is never archived, so the old and the new row both count). Spec: docs/api-specs/cn-ledger-corrections.md.
In-memory or temp DuckDB; synthetic funds only.
"""
import json
from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from src.sources.hooks.cn_fund import cn_fund_transactions_from_sheet
from src.sync.phases._ingest import _normalize_transactions_df, _replace_transactions
from src.sync.phases.cn_ledger_corrections import ArchiveRefused, archive, pending

HEADER = ['交易日期', '基金代码', '基金名称', '操作类型', '交易金额', '交易份额', '交易时基金单位净值',
          '手续费', '交易原因', '原始业务类型', '确认状态', '关联银行卡', '确认金额']
DAY = (2021, 8, 11)
CARD_A = (DAY, '000001', '现金分红', 800.00, 0, None, '现金分红', 'card A')
CARD_A_FIXED = (DAY, '000001', '现金分红', 900.00, 0, None, '现金分红', 'card A')
CARD_B = (DAY, '000001', '现金分红', 150.00, 0, None, '现金分红', 'card B')
CARD_B_FIXED = (DAY, '000001', '现金分红', 190.00, 0, None, '现金分红', 'card B')
NAV_OLD = ((2026, 9, 11), '000002', '红利再投资', 0, 500, 1.2000, '红利再投资', '')
NAV_NEW = ((2026, 9, 11), '000002', '红利再投资', 0, 500, 1.2100, '红利再投资', '')


@pytest.fixture
def db():
    """In-memory DuckDB with schema.sql (never the canonical DB)."""
    con = duckdb.connect(':memory:')
    con.execute(Path('src/database/schema.sql').read_text())
    yield con
    con.close()


def sync(db, *rows):
    """Import workbook rows (day, code, type, amount, units, nav, reason, card); 原始业务类型/确认金额 empty."""
    data = [[datetime(*day), code, 'Synthetic Fund', kind, amount, units, nav, 0, reason, None, '成功', card, None]
            for day, code, kind, amount, units, nav, reason, card in rows]
    _replace_transactions(db, _normalize_transactions_df(
        cn_fund_transactions_from_sheet(pd.DataFrame(data, columns=HEADER), {}), 'CN_Fund_Excel'))


def ids(db):
    return [r[0] for r in db.execute(
        "SELECT id FROM transactions WHERE source_system = 'CN_Fund_Excel' ORDER BY id").fetchall()]


def both_fixed(db):
    """Two same-key siblings corrected at once (several fits, a rival each); one clear NAV correction."""
    sync(db, CARD_A, CARD_B, NAV_OLD)
    old_a, old_b, nav_old = ids(db)
    sync(db, CARD_A_FIXED, CARD_B_FIXED, NAV_NEW)
    fixed_a, fixed_b, nav_new = ids(db)[3:]
    return old_a, old_b, nav_old, fixed_a, fixed_b, nav_new


def test_an_unclear_row_is_stored_with_its_reason_and_candidates(db):
    old_a, old_b, _, fixed_a, fixed_b, _ = both_fixed(db)
    stored = db.execute('SELECT transaction_id, reason, candidate_ids FROM cn_ledger_unclear '
                        'ORDER BY transaction_id').fetchall()
    assert [(t, r, json.loads(c)) for t, r, c in stored] == [
        (old_a, 'several_fits', [fixed_a, fixed_b]), (old_b, 'several_fits', [fixed_a, fixed_b])]


def test_pending_lists_unclear_rows_next_to_clear_rows_unchanged(db):
    old_a, old_b, nav_old, fixed_a, fixed_b, nav_new = both_fixed(db)
    items = {i['transaction_id']: i for i in pending(db)}
    assert set(items) == {old_a, old_b, nav_old}
    clear = items[nav_old]
    assert (clear['status'], clear['replacement_id']) == ('ready', nav_new)
    assert clear['changed'] == [{'field': 'price_unit', 'before': 1.2000, 'after': 1.2100}]
    assert 'candidates' not in clear and 'reason' not in clear
    unclear = items[old_a]
    assert (unclear['status'], unclear['replacement_id'], unclear['reason']) == ('needs_choice', None, 'several_fits')
    assert unclear['changed'] == [] and unclear['fund_code'] == '000001'
    [own, sibling] = unclear['candidates']
    assert (own['transaction_id'], own['transaction_type'], own['amount']) == (fixed_a, 'dividend_cash', 900.0)
    assert {c['field'] for c in own['changed']} == {'amount_gross', 'amount_net'}
    assert 'counterparty' in {c['field'] for c in sibling['changed']}       # the other card's row
    assert set(own) == {'transaction_id', 'transaction_date', 'transaction_type', 'account', 'quantity',
                        'amount', 'changed'}


def test_archive_refuses_an_unclear_row_without_a_choice_and_changes_nothing(db):
    old_a, *_ = both_fixed(db)
    before = ids(db)
    with pytest.raises(ArchiveRefused, match='choose the replacement'):
        archive(db, [old_a])
    assert ids(db) == before and len(pending(db)) == 3


def test_archive_refuses_a_replacement_that_is_not_a_candidate(db):
    old_a, _, nav_old, _, _, nav_new = both_fixed(db)
    before = ids(db)
    for bad in (nav_new, nav_old, 10 ** 9):
        with pytest.raises(ArchiveRefused, match='not one of the candidates'):
            archive(db, [old_a], {old_a: bad})
    assert ids(db) == before and len(pending(db)) == 3


def test_archive_refuses_a_choice_for_a_row_not_archived_or_a_clear_row_moved(db):
    old_a, old_b, nav_old, fixed_a, _, nav_new = both_fixed(db)
    before = ids(db)
    with pytest.raises(ArchiveRefused, match='not being archived'):
        archive(db, [nav_old], {old_a: fixed_a})
    with pytest.raises(ArchiveRefused, match='already have their replacement'):
        archive(db, [nav_old], {nav_old: fixed_a})
    assert ids(db) == before
    assert archive(db, [nav_old], {nav_old: nav_new}) == 1       # restating its own replacement is fine


def test_archive_with_a_valid_choice_relinks_like_a_clear_row(db):
    old_a, old_b, nav_old, fixed_a, fixed_b, nav_new = both_fixed(db)
    db.execute("INSERT INTO trade_logs (id, log_date, asset_id, action, linked_transaction_id) "
               "VALUES (1, '2021-08-11', 'CN_FUND_000001', 'buy', ?)", [old_a])

    assert archive(db, [old_a, nav_old], {old_a: fixed_a}) == 2
    assert old_a not in ids(db) and nav_old not in ids(db)
    assert db.execute('SELECT linked_transaction_id FROM trade_logs').fetchone()[0] == fixed_a
    kept = db.execute('SELECT id, replacement_id FROM cn_ledger_archived_transactions ORDER BY id').fetchall()
    assert kept == sorted([(old_a, fixed_a), (nav_old, nav_new)])
    [left] = pending(db)
    assert (left['transaction_id'], left['status']) == (old_b, 'needs_choice')
    assert db.execute('SELECT COUNT(*) FROM cn_ledger_superseded').fetchone()[0] == 0


def test_a_failed_second_step_leaves_the_chosen_row_listed_as_clear(db, monkeypatch):
    """The move into cn_ledger_superseded commits with step 1, so a retry archives it as a clear row."""
    old_a, _, _, fixed_a, _, _ = both_fixed(db)
    real = db.execute

    class Flaky:
        def __init__(self, con):
            self.con = con

        def execute(self, sql, *args):
            if sql.startswith('DELETE FROM transactions'):
                raise RuntimeError('simulated failure')
            return real(sql, *args)

    with pytest.raises(RuntimeError):
        archive(Flaky(db), [old_a], {old_a: fixed_a})
    item = {i['transaction_id']: i for i in pending(db)}[old_a]
    assert (item['status'], item['replacement_id']) == ('ready', fixed_a)
    assert archive(db, [old_a]) == 1 and old_a not in ids(db)


def test_a_pre_v224_db_keeps_the_list_of_clear_rows(db):
    db.execute('ALTER TABLE cn_ledger_unclear RENAME TO not_yet_migrated')
    old_a, old_b, nav_old, *_ = both_fixed(db)
    assert [i['transaction_id'] for i in pending(db)] == [nav_old]
    with pytest.raises(ArchiveRefused, match='not in the pending list'):
        archive(db, [old_a])


def _client(db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from src.api.dependencies import get_db, get_writable_db
    from src.api.routes import cn_ledger
    monkeypatch.setattr(cn_ledger, "mark_dirty", lambda: None)
    app = FastAPI()
    app.include_router(cn_ledger.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_writable_db] = lambda: db
    return TestClient(app)


def test_routes_list_unclear_rows_and_archive_with_a_chosen_replacement(db, monkeypatch):
    old_a, old_b, nav_old, fixed_a, fixed_b, _ = both_fixed(db)
    client = _client(db, monkeypatch)
    listed = client.get("/data-sources/cn-ledger-corrections").json()
    assert listed["count"] == 3
    assert {i["transaction_id"]: i["status"] for i in listed["items"]} == {
        old_a: "needs_choice", old_b: "needs_choice", nav_old: "ready"}
    url = "/data-sources/cn-ledger-corrections/archive"
    refused = client.post(url, json={"transaction_ids": [old_a]})
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "ERR_CN_LEDGER_ARCHIVE_REFUSED"
    refused = client.post(url, json={"transaction_ids": [old_a], "replacements": {str(old_a): nav_old}})
    assert refused.status_code == 422
    done = client.post(url, json={"transaction_ids": [old_a, old_b],
                                  "replacements": {str(old_a): fixed_a, str(old_b): fixed_b}})
    assert done.json() == {"archived": 2}
    assert [i["transaction_id"] for i in client.get("/data-sources/cn-ledger-corrections").json()["items"]] == [nav_old]


def test_v224_migration_creates_the_table_schema_sql_has(tmp_path):
    """V224 on a DB migrated up to the runner's chain (no V224 there yet): same columns as schema.sql."""
    from src.database.connector import DatabaseConnector
    from src.database.schema import initialize_schema

    conn = DatabaseConnector(str(tmp_path / 'v224.duckdb'))
    initialize_schema(conn)
    conn.run_migrations()

    def columns(table):
        return conn.execute("SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                            "WHERE table_name = ? ORDER BY ordinal_position", [table]).fetchall()

    from_schema = columns('cn_ledger_unclear')
    conn.execute('ALTER TABLE cn_ledger_unclear RENAME TO cn_ledger_unclear_from_schema')
    conn.execute('DELETE FROM schema_version WHERE version = 224')
    conn._apply_sql_file(224, '224_cn_ledger_unclear_corrections.sql', 'V224 CN ledger unclear corrections')
    assert conn._migration_failures == []
    assert conn.execute('SELECT 1 FROM schema_version WHERE version = 224').fetchone()
    assert columns('cn_ledger_unclear') == from_schema
    assert [c[0] for c in from_schema] == ['transaction_id', 'source_event_key', 'reason', 'candidate_ids',
                                           'detected_at']
    conn._apply_sql_file(224, '224_cn_ledger_unclear_corrections.sql', 'V224 again')   # recorded: a no-op
    assert conn._migration_failures == []
