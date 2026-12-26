"""The exceptions of the D1 valuation engine (docs/api-specs/valuation-d1-engine.md, A6).

Each carries a code from the spec, never a raw message: the raw cause goes to the log (AGENTS.md Rule 12).
"""
from __future__ import annotations


class D1ValidationError(ValueError):
    """Input the owner can correct. ``code`` is one of the 422 codes of A6."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class D1FetchError(RuntimeError):
    """One source failed. ``code`` is a ``D1ErrorCode`` of A2."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


class D1RefreshInProgress(RuntimeError):
    """Another D1 refresh holds the lock."""


class D1RateLimited(RuntimeError):
    """The 60-second or the daily limit. ``retry_after`` is in seconds."""

    def __init__(self, retry_after: int):
        super().__init__(f"retry after {retry_after}s")
        self.retry_after = retry_after
