"""Recording, changing and removing dated flows: every guard of light-web-ledger.md §2.1, and the audit."""
from __future__ import annotations

import json

import pytest

from src.services.light_ledger import manual_flows as service
from src.services.light_ledger.errors import LedgerError
from tests.services.light_ledger import _fixture as f
from tests.services.light_ledger._fixture import WEALTH


def _body(**changes):
    return {"asset_id": WEALTH, "flow_date": "2026-03-10", "direction": "in", "amount": "1200.50", "currency": "CNY",
            "memo": None, **changes}


def _open(db, day="2026-02-28", amount=100_000, **changes):
    return service.create_flow(db, _body(flow_date=day, direction="opening", amount=amount, **changes))["flow"]


def _refused(call, *args):
    with pytest.raises(LedgerError) as caught:
        call(*args)
    return caught.value.status, caught.value.code


def _count(db, table):
    return db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


@pytest.mark.parametrize("changes, expected", [
    ({"asset_id": "NOT_AN_ASSET"}, (404, "ERR_ASSET_NOT_FOUND")),
    ({"asset_id": None}, (404, "ERR_ASSET_NOT_FOUND")),
    ({"asset_id": "CASH_DEMO"}, (422, "ERR_ASSET_NOT_ELIGIBLE")),
    ({"asset_id": "INS_DEMO"}, (422, "ERR_ASSET_NOT_ELIGIBLE")),
    ({"flow_date": "2026-06-16"}, (422, "ERR_FUTURE_DATE")),
    ({"flow_date": "10/03/2026"}, (422, "ERR_INVALID_DATE")),
    ({"direction": "sideways"}, (422, "ERR_INVALID_DIRECTION")),
    ({"currency": "EUR"}, (422, "ERR_INVALID_CURRENCY")),
    ({"amount": 0}, (422, "ERR_INVALID_AMOUNT")),
    ({"amount": -5}, (422, "ERR_INVALID_AMOUNT")),
    ({"amount": "NaN"}, (422, "ERR_INVALID_AMOUNT")),
    ({"amount": "0.004"}, (422, "ERR_INVALID_AMOUNT")),
    ({"memo": "x" * 501}, (422, "ERR_TEXT_TOO_LONG")),
    ({"flow_date": "2026-02-28"}, (422, "ERR_FLOW_BEFORE_OPENING")),
    ({"flow_date": "2026-01-05"}, (422, "ERR_FLOW_BEFORE_OPENING")),
    ({"direction": "opening", "flow_date": "2026-01-05"}, (409, "ERR_OPENING_ALREADY_EXISTS")),
])
def test_a_refused_flow_stores_nothing(db, changes, expected):
    f.register(db, "CASH_DEMO", "Cash")
    f.register(db, "INS_DEMO", "Insurance")
    _open(db)
    assert _refused(service.create_flow, db, _body(**changes)) == expected
    assert (_count(db, "manual_asset_flows"), _count(db, "manual_asset_flow_audit")) == (1, 1)


def test_an_asset_fed_by_a_reader_ledger_is_not_eligible(db):
    db.execute("INSERT INTO transactions (transaction_date, asset_id, asset_name, transaction_type, quantity, "
               "amount_net, currency, source_system) VALUES ('2026-02-01', ?, 'x', 'buy', 1, 130000, 'CNY', "
               "'CN_Fund_Excel')", [WEALTH])
    assert _refused(service.create_flow, db, _body(direction="opening")) == (422, "ERR_ASSET_NOT_ELIGIBLE")


def test_a_flow_needs_an_opening_or_a_logged_cost(db):
    assert _refused(service.create_flow, db, _body()) == (422, "ERR_OPENING_REQUIRED")
    f.logged_cost(db, WEALTH, None, realized=300)              # a profit alone is no opening
    assert _refused(service.create_flow, db, _body()) == (422, "ERR_OPENING_REQUIRED")
    db.execute("UPDATE manual_asset_pnl SET cost_basis_cny = 90000")
    assert _refused(service.create_flow, db, _body(flow_date="2026-01-31")) == (422, "ERR_FLOW_BEFORE_OPENING")
    assert service.create_flow(db, _body())["flow"]["amount"] == 1200.5


def test_an_opening_after_an_existing_flow_is_refused(db):
    f.logged_cost(db, WEALTH, 90_000)
    service.create_flow(db, _body(flow_date="2026-02-10"))
    assert _refused(_open, db, "2026-02-10") == (422, "ERR_FLOW_BEFORE_OPENING")
    assert _open(db, "2026-02-09")["direction"] == "opening"


def test_an_update_keeps_every_rule(db):
    opening = _open(db)
    flow = service.create_flow(db, _body())["flow"]
    change = lambda row, **c: service.update_flow(db, row["id"], {**row, **c})  # noqa: E731
    assert _refused(service.update_flow, db, 999, _body()) == (404, "ERR_FLOW_NOT_FOUND")
    assert _refused(lambda: change(flow, asset_id=f.BOND)) == (422, "ERR_IMMUTABLE_FIELD")
    assert _refused(lambda: change(flow, flow_date="2026-02-28")) == (422, "ERR_FLOW_BEFORE_OPENING")
    assert _refused(lambda: change(flow, flow_date="2026-07-01")) == (422, "ERR_FUTURE_DATE")
    assert _refused(lambda: change(flow, direction="opening")) == (409, "ERR_OPENING_ALREADY_EXISTS")
    assert _refused(lambda: change(opening, flow_date="2026-03-10")) == (422, "ERR_FLOW_BEFORE_OPENING")
    assert _refused(lambda: change(opening, direction="in")) == (409, "ERR_OPENING_REQUIRED_FOR_FLOWS")
    stored = change(flow, amount=2_000, memo=" moved ", direction="out")["flow"]
    assert (stored["amount"], stored["memo"], stored["direction"]) == (2_000, "moved", "out")


def test_the_only_opening_cannot_go_while_flows_need_it(db):
    opening = _open(db)
    flow = service.create_flow(db, _body())["flow"]
    assert _refused(service.delete_flow, db, opening["id"]) == (409, "ERR_OPENING_REQUIRED_FOR_FLOWS")
    f.logged_cost(db, WEALTH, 0)                               # not a cost: nothing to fall back to
    assert _refused(service.delete_flow, db, opening["id"]) == (409, "ERR_OPENING_REQUIRED_FOR_FLOWS")
    db.execute("UPDATE manual_asset_pnl SET cost_basis_cny = 90000")
    assert service.delete_flow(db, opening["id"])["deleted"] is True
    assert service.delete_flow(db, flow["id"]) == {"id": flow["id"], "asset_id": WEALTH, "deleted": True}
    assert _refused(service.delete_flow, db, flow["id"]) == (404, "ERR_FLOW_NOT_FOUND")


def test_the_audit_holds_every_change(db):
    opening = _open(db)
    service.update_flow(db, opening["id"], {**opening, "amount": 110_000})
    service.delete_flow(db, opening["id"])
    rows = db.execute("SELECT action, flow_id, old_value, new_value FROM manual_asset_flow_audit ORDER BY id").fetchall()
    assert [(r[0], r[1]) for r in rows] == [(a, opening["id"]) for a in ("create", "update", "delete")]
    amounts = [[None if v is None else json.loads(v)["amount"] for v in r[2:]] for r in rows]
    assert amounts == [[None, 100_000], [100_000, 110_000], [110_000, None]]


def test_a_write_asks_for_the_stored_attribution_months_again(db):
    opening = _open(db, "2026-04-20")
    service.update_flow(db, opening["id"], {**opening, "flow_date": "2026-03-05"})
    hint = json.loads(db.execute("SELECT value FROM sync_state WHERE key = 'attribution_recompute_from'").fetchone()[0])
    assert hint["from"] == "2026-03-01"


def test_a_flow_never_touches_holdings_or_transactions(db):
    f.balances(db, WEALTH, [("2026-02", 100_000)])
    before = db.execute("SELECT * FROM holdings").fetchall()
    _open(db)
    service.create_flow(db, _body())
    assert db.execute("SELECT * FROM holdings").fetchall() == before and _count(db, "transactions") == 0


def test_a_failed_audit_undoes_the_flow(db, monkeypatch):
    def broken(*_a):
        raise RuntimeError("disk full")

    monkeypatch.setattr(service, "_audit", broken)
    with pytest.raises(RuntimeError):
        _open(db)
    assert _count(db, "manual_asset_flows") == 0
