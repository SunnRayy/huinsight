"""build_compass_allocation: a failed inner query fails the call (B65)."""
from __future__ import annotations

import pytest


def _make_db_mock(monkeypatch, raise_on: str):
    """Return a minimal db mock whose .execute() raises RuntimeError on the first
    call that matches `raise_on` substring in the SQL."""

    class _MockDB:
        def execute(self, sql: str, *args, **kwargs):
            if raise_on in sql:
                raise RuntimeError("injected test error")
            return self  # chainable

        def fetchall(self):
            return []

    return _MockDB()


@pytest.mark.parametrize("failing_sql", ["risk_profile_allocations", "latest_per_asset", "tc.parent_id = parent.id"])
def test_a_failed_query_raises(monkeypatch, failing_sql):
    """Not an empty allocation, and not "no targets set" (AGENTS.md Rule 12; the route answers 5xx)."""
    from src.services.compass_allocation import build_compass_allocation

    with pytest.raises(RuntimeError, match="injected"):
        build_compass_allocation(_make_db_mock(monkeypatch, failing_sql), include_non_rebalanceable=True)
