"""Program DCY WS-6 6-4b: a fresh generation answers with the written_* keys its read routes return
(text-outputs-currency.md T11), so the page labels it without reading the row back."""
from tests.services.ai_advisor import _written_scenario as sc
from tests.services.ai_advisor.test_written_currency import _fill_native, base_db, client  # noqa: F401, F811 (fixtures)


def test_generate_responses_carry_the_written_keys(client, monkeypatch):  # noqa: F811
    """A fresh generation answers with the same written_* keys its read routes return (no read-back)."""
    http, work = client
    _fill_native(work)
    sc.patch_generators(monkeypatch)
    usd = ("USD", 6.6, "2026-11-20")
    brief = http.post("/ai-advisor/brief/generate?currency=USD", json={"context_config": sc.BRIEF_CONFIG, "language": "en"})
    review = http.post("/ai-advisor/review/generate?currency=USD",
                       json={"questions_answers": [], "period_start": "2026-10-01", "period_end": "2026-10-31",
                             "context_config": sc.BRIEF_CONFIG, "language": "en"})
    audit = http.post("/ai-advisor/review/cross-check?currency=USD",
                      json={"period_start": "2026-10-01", "period_end": "2026-10-31"})
    for resp in (brief, review, audit):
        assert resp.status_code == 200, resp.text
        out = resp.json()
        assert (out["written_currency"], out["written_fx_rate"], out["written_fx_as_of"]) == usd
    cny = http.post("/ai-advisor/brief/generate", json={"context_config": sc.BRIEF_CONFIG, "language": "en"}).json()
    assert cny["written_currency"] == "CNY"
