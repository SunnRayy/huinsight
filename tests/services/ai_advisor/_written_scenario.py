"""The generators and their stored rows on the Tier D fixture, with the LLM, the market data and the clock mocked
(text-outputs-currency.md T11, T17 item 10; WS-5e 5e-5).

``run(client, monkeypatch, currency=None)`` generates a brief, a review and an asset analysis through the routes
(``?currency=`` when given) and returns every body the read routes serve for them plus the prompts the mocked
LLM received. Used by ``test_written_currency.py`` (and, with no currency, to capture the CNY goldens at HEAD
before session 5e-5 changed any source file).
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from types import SimpleNamespace

import pandas as pd

from src.services.ai_advisor.prompts import BRIEF_SECTION_IDS, REVIEW_SECTION_IDS

BRIEF_CONFIG = {
    "tiers": {"identity": {"enabled": True, "detail": "summary"},
              "portfolio": {"enabled": True, "detail": "detailed"},
              "market": {"enabled": False, "detail": "summary"},
              "strategy": {"enabled": False, "detail": "summary"},
              "transactions": {"enabled": False, "detail": "summary", "timeframe": "14d"}},
    "include_realtime": False, "include_valuation_context": False, "include_technical_context": False,
    "include_rule_exceptions": False,
}
ANALYSIS_KEYS = ("summary", "valuation_judgment", "rule_bucket", "operation_signal", "falsification_conditions",
                 "validity_period", "confidence", "sizing_suggestion", "risk_factors", "portfolio_alignment")


class FakeLLM:
    """Records every prompt; answers a complete payload for the report type."""

    prompts: list = []

    def __init__(self, *args, **kwargs):
        self._max_tokens = 4096

    def complete(self, system_prompt, user_prompt, expect_json=True, report_type=None, **kwargs):
        FakeLLM.prompts.append((report_type, user_prompt))
        if report_type == "brief":
            payload = {key: "Stay the course." for key in BRIEF_SECTION_IDS}
        elif report_type == "review":
            payload = {key: "Reviewed." for key in REVIEW_SECTION_IDS}
        elif report_type == "analysis":
            payload = {key: "x" for key in ANALYSIS_KEYS}
            payload.update(operation_signal="hold", confidence=0.6, falsification_conditions=["a"],
                           risk_factors=["b"])
        else:
            payload = {}
        return SimpleNamespace(content=json.dumps(payload), content_json=payload, model_used="fake/model",
                               usage={})


def _ohlcv(code: str, days: int = 60) -> pd.DataFrame:
    start = date(2026, 9, 1)
    rows = [{"date": start + timedelta(days=i), "open": 100 + i * 0.1, "high": 101 + i * 0.1,
             "low": 99 + i * 0.1, "close": 100.5 + i * 0.1, "volume": 1000 + i, "pct_chg": 0.1,
             "source": "fake"} for i in range(days)]
    return pd.DataFrame(rows)


class FakeMarket:
    def get_ohlcv(self, code, days=60):
        return _ohlcv(code, days)


def patch_generators(monkeypatch) -> None:
    from src.api.routes import ai_advisor as routes

    FakeLLM.prompts = []
    monkeypatch.setattr(routes, "_llm_not_configured_response", lambda: None)
    monkeypatch.setattr("src.services.ai_advisor.brief_generator.LLMClient", FakeLLM)
    monkeypatch.setattr("src.services.ai_advisor.review_generator.LLMClient", FakeLLM)
    monkeypatch.setattr("src.analysis.pipeline.LLMClient", FakeLLM)
    monkeypatch.setattr("src.analysis.pipeline.MarketDataService", FakeMarket)
    monkeypatch.setattr("src.analysis.pipeline._fetch_valuation_snapshot", lambda *a, **k: None)


def run(client, monkeypatch, currency: str | None = None, asset: str = "US_STK_VTI") -> dict:
    """Generate through the routes, then read everything back. ``{name: (status, body)}``."""
    patch_generators(monkeypatch)
    q = f"?currency={currency}" if currency else ""
    out: dict = {}
    brief = {"context_config": BRIEF_CONFIG, "language": "en"}
    review = {"questions_answers": [], "period_start": "2026-10-01", "period_end": "2026-10-31",
              "context_config": BRIEF_CONFIG, "language": "en"}
    for name, path, body in (("brief_generate", f"/ai-advisor/brief/generate{q}", brief),
                             ("review_generate", f"/ai-advisor/review/generate{q}", review),
                             ("analyze", f"/ai-advisor/analyze{q}", {"asset_code": asset})):
        resp = client.post(path, json=body)
        out[name] = (resp.status_code, resp.json())
    ids = {name: out[name][1].get("id") for name in out if isinstance(out[name][1], dict)}
    reads = [("brief_latest", "/ai-advisor/brief/latest"), ("brief_history", "/ai-advisor/brief/history"),
             ("review_latest", "/ai-advisor/review/latest"), ("review_history", "/ai-advisor/review/history"),
             ("analyze_history", "/ai-advisor/analyze/history")]
    reads += [("brief_by_id", f"/ai-advisor/brief/{ids['brief_generate']}"),
              ("review_by_id", f"/ai-advisor/review/{ids['review_generate']}"),
              ("analyze_by_id", f"/ai-advisor/analyze/{ids['analyze']}")]
    for name, path in reads:
        resp = client.get(path)
        out[name] = (resp.status_code, resp.json())
    out["prompts"] = (200, [list(p) for p in FakeLLM.prompts])
    return out


VOLATILE = {"created_at", "generated_at", "updated_at"}


def scrub(body):
    """The body without timestamps (the clock is frozen for ``date`` and ``datetime``, not for the DB's defaults)."""
    if isinstance(body, dict):
        return {k: scrub(v) for k, v in body.items() if k not in VOLATILE}
    if isinstance(body, list):
        return [scrub(v) for v in body]
    return body
