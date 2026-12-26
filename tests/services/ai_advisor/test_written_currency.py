"""Generators and stored outputs in the reporting currency (text-outputs-currency.md T10.4, T11; T17 item 10).

Mocked LLM, market data and clock; the Tier D fixture on a temp DB. ``golden/written_cny.json`` was captured at
HEAD ``747ba883``, before session 5e-5 changed any source file: in the CNY view every body equals it apart from
the renames (row 32), the three stored keys and the three read-route keys. Recapture, with the lead's OK:
``UIS_CAPTURE_WRITTEN_GOLDENS=1 pytest tests/services/ai_advisor/test_written_currency.py -n 0``.
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from tests.api import _tier_d_fixture as td
from tests.services.ai_advisor import _written_scenario as sc
from tests.services.ai_advisor.test_context_cny_golden import stable_rows

GOLDEN = Path(__file__).parent / "golden" / "written_cny.json"
CAPTURE = os.environ.get("UIS_CAPTURE_WRITTEN_GOLDENS") == "1"
NEW_KEYS = {"reporting_currency", "fx_rate", "fx_as_of", "written_currency", "written_fx_rate",
            "written_fx_as_of", "value_currency", "run_meta", "primary_model", "fallback_used",
            "duration_ms", "include_rule_exceptions"}


@pytest.fixture(scope="module")
def base_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("written"))


@pytest.fixture
def client(base_db, tmp_path, monkeypatch):
    work = tmp_path / "w.duckdb"
    shutil.copyfile(base_db, work)
    return td.client_for(monkeypatch, work), work


OLD_NOTE = "market_value is normalized to CNY"


def _normalise(body):
    """A CNY body as the golden had it: the 5e-5 additions removed, row 32's key under its old name."""
    if isinstance(body, dict):
        return {("market_value_cny" if k == "market_value" and "quantity" in body else k):
                (OLD_NOTE if v == "market_value is in CNY" else _normalise(v))   # T10.4's note wording
                for k, v in body.items() if k not in NEW_KEYS}
    if isinstance(body, list):
        return [_normalise(v) for v in body]
    return body


def _snapshot(out: dict) -> dict:
    snap = {name: [status, sc.scrub(body)] for name, (status, body) in out.items()}
    for name in ("brief_generate", "review_generate", "brief_by_id", "review_by_id", "brief_latest",
                 "review_latest"):
        body = snap[name][1]
        for key in ("context_config",):       # the stored config of a CNY row: language only, plus the new keys
            if isinstance(body.get(key), dict):
                body[key] = {k: v for k, v in body[key].items() if k not in NEW_KEYS}
    return snap


def _tables_sorted(body):
    """Rows of a table that tie on market value come out in either order (the builder's ORDER BY has no
    tie-break; ``test_context_cny_golden.stable_rows``): every string is compared with its table rows sorted."""
    if isinstance(body, str):
        return stable_rows(body)
    if isinstance(body, dict):
        return {k: _tables_sorted(v) for k, v in body.items()}
    if isinstance(body, list):
        return [_tables_sorted(v) for v in body]
    return body


def _diff(a, b, path="") -> list:
    """Paths (with short values) where two bodies differ, so a failure names the key."""
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b)) for d in _diff(a.get(k), b.get(k), f"{path}/{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in _diff(x, y, f"{path}[{i}]")]
    if a == b:
        return []
    if isinstance(a, str) and isinstance(b, str):   # show the first difference, not the common start
        at = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        return [f"{path} @{at}: {a[max(0, at - 40):at + 80]!r} != {b[max(0, at - 40):at + 80]!r}"]
    return [f"{path}: {str(a)[:120]!r} != {str(b)[:120]!r}"]


def test_cny_generation_matches_the_golden(client, monkeypatch):
    http, _ = client
    snap = _normalise(_snapshot(sc.run(http, monkeypatch)))
    snap = json.loads(json.dumps(snap, ensure_ascii=False, sort_keys=True))
    if CAPTURE:
        GOLDEN.write_text(json.dumps(snap, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    snap = _tables_sorted(snap)
    golden = _tables_sorted(json.loads(GOLDEN.read_text(encoding="utf-8")))
    assert snap.keys() == golden.keys()
    for name in golden:
        assert snap[name] == golden[name], _diff(snap[name], golden[name], name)


# ---------------------------------------------------------------------------------------------------------
# The USD view and the stored rows (T11, T17 item 10)
# ---------------------------------------------------------------------------------------------------------

VTI = td.USD_REVIEW_ASSET
OLD_CONFIG = json.dumps({"tiers": {}, "language": "en"})        # a row written before WS-5e
OLD_CONTENT = json.dumps({"macro_outlook": "Old text, written in CNY."})


def _rows(db_path, sql, params=()):
    import duckdb

    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        return conn.execute(sql, list(params)).fetchall()
    finally:
        conn.close()


def _seed_old_rows(db_path) -> None:
    """Rows as generation wrote them before 5e-5: no currency key (a separate seed, the fixture is shared)."""
    import duckdb

    conn = duckdb.connect(str(db_path))
    try:
        for kind in ("brief", "review"):
            conn.execute("INSERT INTO ai_reports (report_type, title, context_config_json, content_json, "
                         "content_markdown, model_used) VALUES (?, 'old', ?, ?, 'Old text', 'old/model')",
                         [kind, OLD_CONFIG, OLD_CONTENT])
        old_ctx = {"asset_code": VTI, "position": {"quantity": 50.0, "market_value_cny": 72600.0,
                                                   "currency": "USD"}}
        conn.execute("INSERT INTO asset_analyses (asset_code, asset_name, analysis_type, technical_signals, "
                     "llm_analysis, llm_analysis_markdown, portfolio_context, model_used, data_source, "
                     "triggered_by) VALUES (?, ?, 'full', '{}', '{}', 'old', ?, 'old/model', 'x', 'user')",
                     [VTI, VTI, json.dumps(old_ctx)])
    finally:
        conn.close()


def _fill_native(db_path) -> None:
    """Give the native-less USD row its native so that a USD total is known."""
    import duckdb

    conn = duckdb.connect(str(db_path))
    try:
        conn.execute("UPDATE holdings SET market_value_native = 1000.0 WHERE asset_id = ?",
                     [td.NO_NATIVE_ASSET])
    finally:
        conn.close()


def test_brief_in_usd_stores_its_written_currency(client, monkeypatch):
    http, work = client
    _fill_native(work)
    out = sc.run(http, monkeypatch, currency="USD")
    status, body = out["brief_generate"]
    assert status == 200
    cfg = body["context_config"]
    assert (cfg["reporting_currency"], cfg["fx_rate"], cfg["fx_as_of"]) == ("USD", 6.6, "2026-11-20")
    assert cfg["language"] == "en"
    brief_prompt = next(p for kind, p in out["prompts"][1] if kind == "brief")
    assert brief_prompt.startswith("Amounts in USD; USD/CNY 6.6000 (2026-11-20, stored).")
    stored = json.loads(_rows(work, "SELECT context_config_json FROM ai_reports WHERE id = ?",
                              [body["id"]])[0][0])
    assert stored["reporting_currency"] == "USD" and stored["fx_rate"] == 6.6
    for name in ("brief_latest", "brief_by_id"):                    # the read routes: the stored keys
        got = out[name][1]
        assert (got["written_currency"], got["written_fx_rate"], got["written_fx_as_of"]) == \
            ("USD", 6.6, "2026-11-20")
        assert got["content_json"] == body["content_json"] and got["content_markdown"] == body["content_markdown"]
    assert out["brief_history"][1][0]["written_currency"] == "USD"


def test_written_currency_does_not_follow_the_reading_request(client, monkeypatch):
    http, work = client
    _fill_native(work)
    out = sc.run(http, monkeypatch, currency="USD")
    latest = out["brief_latest"][1]
    for query in ("?currency=CNY", "?currency=USD"):
        got = http.get(f"/ai-advisor/brief/latest{query}").json()
        assert {k: v for k, v in got.items() if k.startswith("written_")} == \
            {k: v for k, v in latest.items() if k.startswith("written_")}
        assert got["written_currency"] == "USD"
        assert "reporting_currency" not in got and "currency_meta" not in got   # nothing is served in R


def test_old_rows_read_cny_and_are_returned_as_stored(client, monkeypatch):
    http, work = client
    _seed_old_rows(work)
    before = _rows(work, "SELECT * FROM ai_reports ORDER BY id")
    old_brief_id = before[0][0]
    got = http.get(f"/ai-advisor/brief/{old_brief_id}").json()
    assert (got["written_currency"], got["written_fx_rate"], got["written_fx_as_of"]) == ("CNY", None, None)
    assert got["content_json"] == {"macro_outlook": "Old text, written in CNY."}   # as stored
    assert got["context_config"] == {"tiers": {}, "language": "en"}
    for path in ("/ai-advisor/brief/latest", "/ai-advisor/review/latest"):
        assert http.get(path).json()["written_currency"] == "CNY"
    for path in ("/ai-advisor/brief/history", "/ai-advisor/review/history"):
        assert {r["written_currency"] for r in http.get(path).json()} == {"CNY"}
    analysis = http.get("/ai-advisor/analyze/1").json()
    assert analysis["written_currency"] == "CNY" and analysis["written_fx_rate"] is None
    assert analysis["portfolio_context"]["position"]["market_value_cny"] == 72600.0   # as stored
    assert http.get("/ai-advisor/analyze/history").json()[0]["written_currency"] == "CNY"
    assert _rows(work, "SELECT * FROM ai_reports ORDER BY id") == before            # a read rewrites nothing


def test_generation_and_edit_rewrite_no_stored_row(client, monkeypatch):
    http, work = client
    _seed_old_rows(work)
    _fill_native(work)
    before = {r[0]: r for r in _rows(work, "SELECT * FROM ai_reports")}
    out = sc.run(http, monkeypatch, currency="USD")
    review_id = out["review_generate"][1]["id"]
    after = {r[0]: r for r in _rows(work, "SELECT * FROM ai_reports")}
    assert all(after[i] == row for i, row in before.items())                        # old rows byte-identical
    config_before = after[review_id][3]
    edited = http.put(f"/ai-advisor/review/{review_id}", json={"title": "Edited title"})
    assert edited.status_code == 200 and edited.json()["written_currency"] == "USD"
    assert _rows(work, "SELECT context_config_json FROM ai_reports WHERE id = ?", [review_id])[0][0] == config_before
    assert http.get(f"/ai-advisor/review/{review_id}").json()["written_currency"] == "USD"


def test_review_north_star_block_is_written_in_the_generation_currency(client, monkeypatch):
    http, work = client
    _fill_native(work)
    usd = sc.run(http, monkeypatch, currency="USD")["review_generate"][1]
    ns_lines = usd["content_markdown"].split("\n\n")[0]
    assert "Contributions — YTD: $" in ns_lines and "¥" not in ns_lines
    panel = usd["content_json"]["north_star"]
    assert panel["reporting_currency"] == "USD" and panel["fx_rate"] == 6.6      # stored with the panel
    cny = sc.run(http, monkeypatch)["review_generate"][1]
    assert "Contributions — YTD: ¥" in cny["content_markdown"] and "$" not in cny["content_markdown"].split("\n\n")[0]
    assert cny["content_json"]["north_star"]["reporting_currency"] == "CNY"
    # the USD YTD sum is the CNY sum at the stored path, never a rounded CNY ÷ rate
    assert panel["contributions"]["ytd_sum"] != cny["content_json"]["north_star"]["contributions"]["ytd_sum"]


def test_north_star_markdown_unknown_amounts_say_so():
    from src.services.ai_advisor.context_money import Money
    from src.services.ai_advisor.review_generator import _render_north_star_markdown

    panel = {"contributions": {"ytd_sum": None, "trailing_12m_sum": None, "unavailable_reason": "missing_rate",
                               "unclassified_count": 0},
             "time_in_market": {"insufficient_data": True}, "unforced_errors": [],
             "glide_path": {"insufficient_data": True}}
    text = _render_north_star_markdown(panel, Money(None, "en"))
    assert "YTD: unknown (missing_rate)" in text and "¥0" not in text and "$0" not in text


def test_analysis_in_usd_values_the_asset_natively(client, monkeypatch):
    http, work = client
    _fill_native(work)
    out = sc.run(http, monkeypatch, currency="USD")
    status, body = out["analyze"]
    assert status == 200
    position = body["portfolio_context"]["position"]
    assert position["market_value"] == 11000.0 and position["value_currency"] == "USD"   # 50 × 220, native
    assert "market_value_cny" not in position and "market_value_note" not in position   # R row: no note
    ctx = body["portfolio_context"]
    assert (ctx["reporting_currency"], ctx["fx_rate"], ctx["fx_as_of"]) == ("USD", 6.6, "2026-11-20")
    assert ctx["allocation"]["current_pct"] is not None
    prompt = next(p for kind, p in out["prompts"][1] if kind == "analysis")
    assert "(市值单位: USD)" in prompt and "市值: $11,000" in prompt and "¥" not in prompt
    got = out["analyze_by_id"][1]
    assert got["written_currency"] == "USD" and got["written_fx_rate"] == 6.6
    assert out["analyze_history"][1][0]["written_currency"] == "USD"


def test_analysis_unknown_value_is_unknown_never_zero(client, monkeypatch):
    http, work = client                       # the fixture's native-less USD row makes the USD total unknown
    out = sc.run(http, monkeypatch, currency="USD")
    allocation = out["analyze"][1]["portfolio_context"]["allocation"]
    assert allocation["current_pct"] is None and allocation["current_pct_reason"] == "missing_native"
    prompt = next(p for kind, p in out["prompts"][1] if kind == "analysis")
    assert "占组合 未知（missing_native）" in prompt and "$0" not in prompt and "¥0" not in prompt
    nonat = sc.run(http, monkeypatch, currency="USD", asset=td.NO_NATIVE_ASSET)["analyze"][1]["portfolio_context"]
    assert nonat["position"]["market_value"] is None and nonat["position"]["market_value_reason"] == "missing_native"
    prompt = next(p for kind, p in sc.FakeLLM.prompts if kind == "analysis")
    assert "市值: 未知（missing_native）" in prompt


def test_analysis_of_a_cny_asset_converts_at_todays_rate(client, monkeypatch):
    http, work = client
    _fill_native(work)
    cny = _rows(work, "SELECT market_value FROM holdings WHERE asset_id = ? AND NOT is_shadow",
                [td.CNY_REVIEW_ASSET])[0][0]
    position = sc.run(http, monkeypatch, currency="USD", asset=td.CNY_REVIEW_ASSET)["analyze"][1][
        "portfolio_context"]["position"]
    assert position["value_currency"] == "USD" and position["market_value"] == pytest.approx(float(cny) / 6.6, rel=1e-9)
    assert position["market_value_note"] == "market_value is in USD"                  # the asset's own currency is CNY


def test_old_analysis_shape_still_renders():
    from src.analysis.pipeline import _build_analysis_user_prompt
    from tests.services.test_analysis_generator import _make_signals

    old = {"asset_name": "X", "position": {"quantity": 5.0, "cost_price_unit": 1.0, "market_price_unit": 2.0,
                                           "market_value_cny": 1234.0, "currency": "USD"},
           "allocation": {"current_pct": 12.0, "target_pct": None, "drift_pct": None}}
    prompt = _build_analysis_user_prompt(_make_signals(), old, "X")
    assert "(市值单位: CNY)" in prompt and "市值: ¥1,234" in prompt


def test_an_owner_reviewed_prompt_is_stored_with_the_requested_currency(client, monkeypatch):
    http, work = client
    sc.patch_generators(monkeypatch)
    resp = http.post("/ai-advisor/brief/generate?currency=USD",
                     json={"context_config": sc.BRIEF_CONFIG, "language": "en", "reviewed_context_text": "My text"})
    assert resp.status_code == 200 and resp.json()["context_config"]["reporting_currency"] == "USD"
    assert resp.json()["prompt_text"] == "My text"                                     # the text goes as written
    resp = http.post("/ai-advisor/brief/generate", json={"context_config": sc.BRIEF_CONFIG, "language": "en",
                                                         "reviewed_context_text": "My text"})
    assert resp.json()["context_config"]["reporting_currency"] == "CNY"


def test_unsupported_currency_is_refused_before_the_llm(client, monkeypatch):
    http, work = client
    sc.patch_generators(monkeypatch)
    before = _rows(work, "SELECT COUNT(*) FROM ai_reports")
    for path, body in (("/ai-advisor/brief/generate", {"context_config": sc.BRIEF_CONFIG}),
                       ("/ai-advisor/review/generate", {"questions_answers": [], "period_start": "2026-10-01",
                                                        "period_end": "2026-10-31",
                                                        "context_config": sc.BRIEF_CONFIG}),
                       ("/ai-advisor/brief/generate", {"context_config": sc.BRIEF_CONFIG,
                                                       "reviewed_context_text": "x"})):
        assert http.post(f"{path}?currency=EUR", json=body).status_code == 422
    assert http.post("/ai-advisor/analyze?currency=EUR", json={"asset_code": VTI}).status_code == 422
    assert sc.FakeLLM.prompts == [] and _rows(work, "SELECT COUNT(*) FROM ai_reports") == before


def test_no_stored_rate_serves_the_generation_in_cny(tmp_path, monkeypatch):
    work = td.build_db(tmp_path, with_rates=False)
    http = td.client_for(monkeypatch, work)
    sc.patch_generators(monkeypatch)
    resp = http.post("/ai-advisor/brief/generate?currency=USD",
                     json={"context_config": sc.BRIEF_CONFIG, "language": "en"})
    assert resp.status_code == 200
    assert resp.json()["context_config"]["reporting_currency"] == "CNY"              # rate_unavailable: written CNY
    assert resp.json()["prompt_text"].startswith("Amounts in CNY")


def test_the_scheduled_brief_follows_the_profile(client, monkeypatch):
    http, work = client
    _fill_native(work)
    import duckdb

    conn = duckdb.connect(str(work))
    try:
        if not conn.execute("SELECT id FROM user_profile WHERE id = 1").fetchall():
            conn.execute("INSERT INTO user_profile (id, display_name) VALUES (1, 'Persona')")
        conn.execute("UPDATE user_profile SET reporting_currency = 'USD' WHERE id = 1")
    finally:
        conn.close()
    from src.services.ai_advisor.brief_generator import BriefGenerator

    sc.patch_generators(monkeypatch)
    result = BriefGenerator().generate(sc.BRIEF_CONFIG, db_path=str(work), language="en")   # no currency: a schedule
    assert result.context_config["reporting_currency"] == "USD"


def test_cross_check_and_memo_proposal_store_the_written_currency(client, monkeypatch):
    http, work = client
    _fill_native(work)
    sc.patch_generators(monkeypatch)
    resp = http.post("/ai-advisor/review/cross-check?currency=USD",
                     json={"period_start": "2026-10-01", "period_end": "2026-10-31"})
    assert resp.status_code == 200, resp.text
    cfg = json.loads(_rows(work, "SELECT context_config_json FROM ai_reports WHERE id = ?",
                           [resp.json()["report_id"]])[0][0])
    assert (cfg["reporting_currency"], cfg["fx_rate"], cfg["fx_as_of"]) == ("USD", 6.6, "2026-11-20")
    import duckdb

    conn = duckdb.connect(str(work))
    try:
        conn.execute("INSERT INTO strategy_memos (id, memo_date, title, content) VALUES "
                     "(901, '2026-11-01', 'Memo', 'Hold the core.')")
    finally:
        conn.close()
    resp = http.post("/ai-advisor/memos/901/propose-updates?currency=USD", json={})
    assert resp.status_code == 200, resp.text
    cfg = json.loads(_rows(work, "SELECT context_config_json FROM ai_reports WHERE id = ?",
                           [resp.json()["report_id"]])[0][0])
    assert cfg["reporting_currency"] == "USD" and cfg["memo_id"] == 901
