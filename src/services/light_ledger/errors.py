"""One refusal type for the light web ledger. A route maps ``status`` and ``code`` to the Rule 12 body.

Raise it before the first write only: ``write_in_thread(refused=(LedgerError,))`` treats it as "nothing stored"
and does not mark the database dirty (light-web-ledger.md §3.1).
"""
from __future__ import annotations

from typing import Any, Dict


class LedgerError(Exception):
    """A refused request: ``code`` for the client, ``status`` as the HTTP class, ``detail`` the figures behind it."""

    def __init__(self, status: int, code: str, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.detail: Dict[str, Any] = detail


def not_found(code: str, message: str, **detail: Any) -> LedgerError:
    return LedgerError(404, code, message, **detail)


def conflict(code: str, message: str, **detail: Any) -> LedgerError:
    return LedgerError(409, code, message, **detail)


def invalid(code: str, message: str, **detail: Any) -> LedgerError:
    return LedgerError(422, code, message, **detail)
