"""CN Funds ledger corrections (BACKLOG D1): synthetic workbook rows through the real ingest.

Spec: docs/api-specs/cn-ledger-corrections.md. In-memory DuckDB with schema.sql; synthetic funds only.
"""
from datetime import datetime
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from src.sources.hooks.cn_fund import cn_fund_transactions_from_sheet
from src.sync.phases._ingest import _normalize_transactions_df, _replace_transactions
from src.sync.phases.cn_ledger_corrections import ArchiveRefused, archive, pending, record_superseded

@pytest.fixture
def flow_db():
    """In-memory DuckDB with schema.sql (never the canonical DB)."""
    con = duckdb.connect(':memory:')
    con.execute(Path('src/database/schema.sql').read_text())
    yield con
    con.close()


HEADER = ['交易日期', '基金代码', '基金名称', '操作类型', '交易金额', '交易份额', '交易时基金单位净值',
          '手续费', '交易原因', '原始业务类型', '确认状态', '关联银行卡', '确认金额']


def ledger(*rows):
    """Workbook rows: (day, units, nav) reinvestments of one synthetic fund."""
    data = [[datetime(2026, 9, day), '999999', 'Synthetic Fund', '红利再投资', 0, units, nav, 0,
             'Dividend Reinvestment', '红利再投资', '成功', '', 0] for day, units, nav in rows]
    return _normalize_transactions_df(
        cn_fund_transactions_from_sheet(pd.DataFrame(data, columns=HEADER), {}), 'CN_Fund_Excel')


def ids(db):
    return [r[0] for r in db.execute(
        "SELECT id FROM transactions WHERE source_system = 'CN_Fund_Excel' ORDER BY id").fetchall()]


def test_a_corrected_nav_lists_the_old_row_with_its_replacement(flow_db):
    _replace_transactions(flow_db, ledger((11, 500, 1.2345), (12, 100, 1.1)))
    _replace_transactions(flow_db, ledger((11, 500, 1.2456), (12, 100, 1.1)))   # the owner fixed the NAV
    old, other, new = ids(flow_db)
    [item] = pending(flow_db)
    assert (item['transaction_id'], item['replacement_id'], item['fund_code']) == (old, new, '999999')
    assert item['changed'] == [{'field': 'price_unit', 'before': 1.2345, 'after': 1.2456}]


def test_identical_orders_sharing_a_key_are_never_listed(flow_db):
    batch = ledger((11, 500, 1.2345), (11, 500, 1.2345))
    for _ in range(2):
        _replace_transactions(flow_db, batch)
    assert pending(flow_db) == []


def test_a_row_deleted_from_the_workbook_is_not_a_correction(flow_db):
    _replace_transactions(flow_db, ledger((11, 500, 1.2345), (12, 100, 1.1)))
    _replace_transactions(flow_db, ledger((12, 100, 1.1)))
    assert pending(flow_db) == []


def test_a_sync_without_keyed_cn_rows_keeps_the_list(flow_db):
    _replace_transactions(flow_db, ledger((11, 500, 1.2345)))
    _replace_transactions(flow_db, ledger((11, 500, 1.2456)))
    assert record_superseded(flow_db, []) == -1 and len(pending(flow_db)) == 1


def test_archive_moves_the_row_and_its_links_to_the_replacement(flow_db):
    _replace_transactions(flow_db, ledger((11, 500, 1.2345)))
    _replace_transactions(flow_db, ledger((11, 500, 1.2456)))
    old, new = ids(flow_db)
    flow_db.execute("INSERT INTO trade_logs (id, log_date, asset_id, action, linked_transaction_id) "
                    "VALUES (1, '2026-09-11', 'CN_FUND_999999', 'buy', ?)", [old])

    assert archive(flow_db, [old]) == 1
    assert ids(flow_db) == [new] and pending(flow_db) == []
    assert flow_db.execute("SELECT linked_transaction_id FROM trade_logs").fetchone()[0] == new
    kept = flow_db.execute("SELECT id, price_unit, replacement_id FROM cn_ledger_archived_transactions").fetchall()
    assert [(i, float(p), r) for i, p, r in kept] == [(old, 1.2345, new)]


def test_archive_refuses_a_row_that_is_not_pending_and_changes_nothing(flow_db):
    _replace_transactions(flow_db, ledger((11, 500, 1.2345)))
    _replace_transactions(flow_db, ledger((11, 500, 1.2456)))
    old, new = ids(flow_db)
    with pytest.raises(ArchiveRefused):
        archive(flow_db, [old, new])
    assert ids(flow_db) == [old, new]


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


def test_routes_list_then_archive_and_refuse_an_unlisted_id(flow_db, monkeypatch):
    _replace_transactions(flow_db, ledger((11, 500, 1.2345)))
    _replace_transactions(flow_db, ledger((11, 500, 1.2456)))
    old, new = ids(flow_db)
    client = _client(flow_db, monkeypatch)
    listed = client.get("/data-sources/cn-ledger-corrections").json()
    assert listed["count"] == 1 and listed["items"][0]["transaction_id"] == old
    refused = client.post("/data-sources/cn-ledger-corrections/archive", json={"transaction_ids": [new]})
    assert refused.status_code == 422 and ids(flow_db) == [old, new]
    done = client.post("/data-sources/cn-ledger-corrections/archive", json={"transaction_ids": [old]})
    assert done.json() == {"archived": 1} and ids(flow_db) == [new]
    assert client.get("/data-sources/cn-ledger-corrections").json()["count"] == 0
