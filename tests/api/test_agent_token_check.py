"""agent_token_check: the one comparison behind the agent sync token (docs/api-specs/agent-sync.md)."""


def test_stored_token_with_trailing_newline_still_matches(monkeypatch):
    """A secret created without `tr -d '\\n'` must not silently disable the feature."""
    from src.api.middleware.auth import agent_token_check

    token = "t" * 40
    monkeypatch.setenv("UIS_AGENT_TOKEN", token + "\n")
    assert agent_token_check({"x-uis-agent-token": token}) == "ok"
    assert agent_token_check({"x-uis-agent-token": token + "x"}) == "unauthorized"
    monkeypatch.setenv("UIS_AGENT_TOKEN", " " * 40)
    assert agent_token_check({"x-uis-agent-token": ""}) == "disabled"
