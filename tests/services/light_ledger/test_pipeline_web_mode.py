"""What the pipeline does with a ledger kept on the web (docs/api-specs/light-web-ledger.md §3.3 item 4)."""
from __future__ import annotations

from datetime import date

import pytest

from src.financial_analysis.flow_rules import source_completeness
from src.financial_analysis.month_end import _inputs
from src.services.price_freshness import _NOT_LIVE_PRICE_SOURCES
from src.services.source_freshness import get_sources_freshness
from src.sync import orchestrator
from src.sync.phases._common import SyncResult
from src.sync.phases._shadow import _shadow_stale_non_tradable_holdings, _shadow_stale_reader_holdings
from src.validation import data_integrity_gate as gate
from src.validation import sync_audit
from tests.services.light_ledger import _fixture as F
from tests.services.light_ledger import _ledgers as L

READERS = [("gold", orchestrator._run_gold_reader, L.GOLD), ("rsu", orchestrator._run_rsu_reader, L.RSU)]


@pytest.fixture
def books(db):
    L.seed_ledgers(db)
    return db


@pytest.fixture
def web(books):
    L.to_web(books, L.GOLD, L.RSU)
    return books


def table(db, name):
    return db.execute(f"SELECT * FROM {name} ORDER BY id").fetchall()


@pytest.fixture
def no_file_read(monkeypatch):
    def read(*_args, **_kwargs):
        raise AssertionError("the workbook was read")

    monkeypatch.setattr(orchestrator, "sync_gold", read)
    monkeypatch.setattr(orchestrator, "sync_rsu", read)


# ── the reader steps ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("key, run, source", READERS)
def test_the_workbook_is_not_read_and_nothing_moves(web, no_file_read, key, run, source, enabled):
    before = table(web, "holdings"), table(web, "transactions")
    result = SyncResult(success=True)
    assert run(web, {"source_registry": {key: {"enabled": enabled}}}, result) == (0, 0)
    assert (table(web, "holdings"), table(web, "transactions")) == before      # no new snapshot date either
    (step,) = result.steps
    assert (step.name, step.status, step.error, step.critical) == (
        f"{key}_reader", "skipped", "web_ledger_authoritative", False)
    assert result.empty_verified_sources == set() and result.warnings == [] and result.success and not result.degraded


@pytest.mark.parametrize("on_the_web", [True, False])
def test_the_rsu_command_reads_the_workbook_only_while_it_is_the_source(books, monkeypatch, capsys, on_the_web):
    import main

    if on_the_web:
        L.to_web(books, L.RSU)
    reads = []
    monkeypatch.setattr(main, "load_config", lambda path: {"database": {"path": ":memory:"}})
    monkeypatch.setattr(main, "DatabaseConnector", lambda path: books)
    monkeypatch.setattr(main, "bootstrap_database", lambda connector: None)
    monkeypatch.setattr("src.sync.rsu_sync.sync_rsu", lambda config: reads.append(config) or {})
    monkeypatch.setattr("sys.argv", ["main.py", "--sync-rsu"])
    main.main()
    assert len(reads) == (0 if on_the_web else 1)
    assert ("kept on the web" in capsys.readouterr().out) is on_the_web


@pytest.mark.parametrize("key, run, source", READERS)
def test_a_missing_ledger_row_is_put_back(web, no_file_read, key, run, source):
    entry = L.post(web, L.gold("2026-06-05") if key == "gold" else L.rsu("2026-06-05"))["entry"]["id"]
    web.execute("UPDATE transactions SET quantity = quantity + 1 WHERE source_event_key = ?", [f"web:{entry}"])
    result = SyncResult(success=True)
    assert run(web, {}, result) == (0, 1)
    assert L.tx(web, entry)[3] == 10 and result.steps[-1].status == "skipped"


def test_a_failed_projection_is_reported_and_the_sync_goes_on(web, no_file_read, monkeypatch):
    from src.services.light_ledger import projection

    def broken(*_args, **_kwargs):
        raise RuntimeError("locked")

    monkeypatch.setattr(projection, "project_source_to_pipeline", broken)
    result = SyncResult(success=True)
    assert orchestrator._run_gold_reader(web, {}, result) == (0, 0)
    assert result.degraded and result.success and "Gold_Excel web ledger error" in result.warnings[0]
    assert result.empty_verified_sources == set()


def test_the_workbook_is_read_until_the_cut_over(books, monkeypatch):
    calls = []
    monkeypatch.setattr(orchestrator, "sync_gold", lambda *a, **k: calls.append(1) or {})
    orchestrator._run_gold_reader(books, {"source_registry": {"gold": {"enabled": True}}}, SyncResult(success=True))
    F.before_v234(books)
    orchestrator._run_gold_reader(books, {"source_registry": {"gold": {"enabled": True}}}, SyncResult(success=True))
    assert calls == [1, 1]


def test_the_sweeps_leave_a_sold_out_web_position_to_check_six(web):
    L.post(web, L.gold("2026-06-14", qty=8))
    L.post(web, L.gold("2026-06-15", "sell", 80, 620))
    _shadow_stale_reader_holdings(web)
    _shadow_stale_non_tradable_holdings(web)
    assert gate._check_shadow_mutual_exclusion(web).passed
    assert gate._check_reader_rows_not_all_shadowed(web).passed


def test_the_file_audit_leaves_web_ledgers_out(web, monkeypatch):
    """Their workbooks are old copies: comparing them would report differences that are none."""
    read = []
    for name, module in (("schwab", "schwab_sync"), ("cn_fund", "cn_fund_sync"), ("gold", "gold_sync"),
                         ("insurance", "insurance_sync"), ("rsu", "rsu_sync")):
        monkeypatch.setattr(f"src.sync.{module}.sync_{name}", lambda config, _n=name: read.append(_n) or {})
    sync_audit.run_on_demand_audit(web, {})
    assert read == ["schwab", "cn_fund", "insurance"]


def test_an_own_price_does_not_count_as_live():
    assert "web_ledger" in _NOT_LIVE_PRICE_SOURCES


# ── freshness ────────────────────────────────────────────────────────────────

def test_a_web_ledger_is_never_stale(web):
    L.post(web, L.gold("2026-06-05"))
    late = date(2027, 6, 1)
    fresh = get_sources_freshness(web, {"source_registry": {"gold": {"enabled": False}}}, today=late)
    gold, rsu = fresh["gold"], fresh["rsu"]
    assert (gold.stale_status, gold.file_stale, gold.web_managed, gold.data_through) == (
        "exempt", False, True, "2026-06-05")
    assert (rsu.stale_status, rsu.web_managed, rsu.data_through) == ("exempt", True, "2026-05-31")   # the cut-over
    assert fresh["schwab"].web_managed is False


def test_freshness_of_a_workbook_is_unchanged(books):
    before = {k: v.to_dict() for k, v in get_sources_freshness(books, {}, today=F.TODAY).items()}
    assert before["gold"]["web_managed"] is False and before["gold"]["stale_status"] != "exempt"
    F.before_v234(books)
    assert {k: v.to_dict() for k, v in get_sources_freshness(books, {}, today=F.TODAY).items()} == before


# ── completeness of a month (TWR) ────────────────────────────────────────────

JUNE, MAY = date(2026, 6, 30), date(2026, 5, 31)


def done(db, source, end):
    return source_completeness(db, source, end) == (None, None)


def test_a_quiet_month_is_not_complete_by_itself(web):
    blocker, review = source_completeness(web, L.GOLD, JUNE)
    assert (blocker["action_hint"], review["reason"], review["event_key"]) == (
        "confirm_no_activity_or_upload", "no_activity_unconfirmed", "no-activity:Gold_Excel:2026-06")
    web.execute("INSERT INTO external_flow_decisions (event_key, decision) VALUES (?, 'internal')",
                [review["event_key"]])
    assert done(web, L.GOLD, JUNE) and not done(web, L.RSU, JUNE)


@pytest.mark.parametrize("day", ["2026-06-05", "2026-06-15"])
def test_an_entry_in_the_month_completes_it(web, day):
    L.post(web, L.gold(day))
    assert done(web, L.GOLD, JUNE) and not done(web, L.RSU, JUNE)


def test_typing_an_old_trade_later_does_not_complete_the_months_between(db):
    """The holdings row carries the day of typing, and must not pass for a reading of the ledger."""
    L.seed_ledgers(db)
    L.to_web(db, L.GOLD, day=date(2026, 4, 30))
    L.post(db, L.gold("2026-05-04"))
    assert L.rows(db, L.GOLD, L.PAPER)[0][0] == F.TODAY
    db.execute("UPDATE holdings SET snapshot_date = '2026-07-20' WHERE snapshot_date = ?", [F.TODAY])
    assert not done(db, L.GOLD, JUNE)


def test_what_the_workbook_had_shown_still_counts(web):
    assert done(web, L.GOLD, MAY) and done(web, L.RSU, MAY)            # the reader's row of 2026-06-10
    web.execute("UPDATE holdings SET created_at = '2030-01-01'")        # as if typed on the web
    assert not done(web, L.GOLD, MAY)


def test_completeness_of_a_workbook_is_unchanged(books):
    before = [source_completeness(books, s, e) for s in (L.GOLD, L.RSU) for e in (MAY, JUNE)]
    F.before_v234(books)
    assert [source_completeness(books, s, e) for s in (L.GOLD, L.RSU) for e in (MAY, JUNE)] == before


def test_the_month_end_list_offers_an_entry_instead_of_an_upload(web, monkeypatch):
    monkeypatch.setattr("src.financial_analysis.flow_coverage.carried_sources", lambda *_: [L.GOLD, L.RSU])
    L.post(web, L.gold("2026-06-05"))
    gold, rsu = [i for i in _inputs(web, JUNE, []) if i["code"] == "source"]
    assert (gold["done"], gold["action"], gold["web_managed"], gold["latest_date"]) == (
        True, "log_web_entry", True, "2026-06-10")
    assert (rsu["done"], rsu["action"], rsu["upload"], rsu["event_key"]) == (
        False, "confirm_no_activity", None, "no-activity:RSU_Excel:2026-06")
