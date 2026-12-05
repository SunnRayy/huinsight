"""CNY text goldens of ``render_context`` on the Tier D fixture (text-outputs-currency.md T17 item 9; WS-5e 5e-4).

The files in ``golden/`` were captured at HEAD ``ee718fa4``, before session 5e-4 changed any source file:
Brief and Review configs, EN and zh-CN, summary / detailed / full, every tier enabled. In the CNY view the
text must stay identical apart from the T10.2 amounts line (one line at the top of the text). Recapture,
with the lead's OK and a diff that shows only that line:
``UIS_CAPTURE_CONTEXT_GOLDENS=1 pytest tests/services/ai_advisor/test_context_cny_golden.py -n 0``.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.api import _tier_d_fixture as td

GOLDEN_DIR = Path(__file__).parent / "golden"
CAPTURE = os.environ.get("UIS_CAPTURE_CONTEXT_GOLDENS") == "1"
TIERS = ("identity", "portfolio", "market", "strategy", "transactions")
CASES = [(kind, lang, detail) for kind in ("brief", "review") for lang in ("en", "zh-CN")
         for detail in ("summary", "detailed", "full")]


def config_for(kind: str, detail: str) -> dict:
    from src.services.ai_advisor.review_generator import review_context_config

    tiers = {t: {"enabled": True, "detail": detail} for t in TIERS}
    tiers["transactions"]["timeframe"] = "all"
    tiers["strategy"]["timeframe"] = "all"
    cfg = {"tiers": tiers, "include_realtime": False, "include_valuation_context": True,
           "include_technical_context": True, "include_non_rebalanceable": True}
    return review_context_config(cfg) if kind == "review" else cfg


def render_text(kind: str, lang: str, detail: str, *, currency: str | None = None) -> str:
    """The rendered context on the fixture DB (the caller has isolated it)."""
    from src.services.ai_advisor import context_builder as cbm

    cb = cbm.ContextBuilder()
    try:
        cbm.use_language(cb, lang)
        if currency is not None:
            cbm.use_currency(cb, currency)
        return cbm.render_context(cb, config_for(kind, detail), language=lang)
    finally:
        cb.close()


def golden_path(kind: str, lang: str, detail: str) -> Path:
    return GOLDEN_DIR / f"render_{kind}_{lang}_{detail}.txt"


@pytest.fixture(scope="module")
def tier_d_db(tmp_path_factory):
    return td.build_db(tmp_path_factory.mktemp("ctx_golden"))


@pytest.fixture
def isolated(tier_d_db, monkeypatch):
    td.client_for(monkeypatch, tier_d_db)      # isolate + warm-up + frozen clock
    return tier_d_db


def strip_amounts_line(text: str, lang: str) -> str:
    """The text without the T10.2 line (its first line, present once the session has added it)."""
    first, _, rest = text.partition("\n")
    return rest.lstrip("\n") if first.startswith(("Amounts in ", "金额单位：")) else text


def stable_rows(text: str) -> str:
    """Rows of a table that tie on market value come out in either order (the builder's ORDER BY has no
    tie-break); each run of consecutive table rows is compared sorted."""
    out, run = [], []
    for line in text.split("\n") + [""]:
        if line.startswith("|"):
            run.append(line)
            continue
        out += run[:2] + sorted(run[2:]) if run else []
        run = []
        out.append(line)
    return "\n".join(out[:-1])


@pytest.mark.parametrize("kind,lang,detail", CASES)
def test_cny_text_matches_the_golden(isolated, kind, lang, detail):
    text = render_text(kind, lang, detail)
    path = golden_path(kind, lang, detail)
    if CAPTURE:
        GOLDEN_DIR.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    golden = path.read_text(encoding="utf-8")
    assert stable_rows(strip_amounts_line(text, lang)) == stable_rows(golden)
    assert text.count("\n") - golden.count("\n") in (0, 1, 2)
