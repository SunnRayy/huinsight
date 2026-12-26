"""Memo Import Confirmation Desk domain service package (Phase 3B P17)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional


class MemoImportError(ValueError):
    """Base domain error for memo-import operations (safe for write_in_thread refused=)."""

    def __init__(
        self,
        code: str,
        message: Optional[str] = None,
        *,
        status_code: int = 422,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message or code)
        self.code = code
        self.status_code = status_code
        self.extra: Dict[str, Any] = extra or {}


class MemoImportPayloadTooLargeError(MemoImportError):
    def __init__(self, code: str = "ERR_MEMO_PAYLOAD_TOO_LARGE", message: Optional[str] = None) -> None:
        super().__init__(code, message, status_code=413)


class MemoImportValidationError(MemoImportError):
    def __init__(
        self,
        code: str,
        message: Optional[str] = None,
        *,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(code, message, status_code=422, extra=extra)


class MemoImportNotFoundError(MemoImportError):
    def __init__(self, code: str = "ERR_BATCH_NOT_FOUND", message: Optional[str] = None) -> None:
        super().__init__(code, message, status_code=404)


class MemoImportConflictError(MemoImportError):
    def __init__(
        self,
        code: str = "ERR_BATCH_NOT_PENDING",
        message: Optional[str] = None,
        *,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(code, message, status_code=409, extra=extra)


class ApplyStaleDiffError(MemoImportConflictError):
    def __init__(self, message: str = "Live strategy rules changed since this batch was reviewed") -> None:
        super().__init__("ERR_APPLY_STALE_DIFF", message)


class ApplyPreflightError(MemoImportValidationError):
    def __init__(
        self,
        failed_items: List[Dict[str, Any]],
        message: str = "One or more selected items failed live preflight validation",
    ) -> None:
        super().__init__("ERR_APPLY_PREFLIGHT_FAILED", message, extra={"failed_items": failed_items})
        self.failed_items = failed_items


class UndoConcurrentEditError(MemoImportConflictError):
    def __init__(
        self,
        conflicts: List[Dict[str, Any]],
        message: str = "Live rows changed or are referenced since apply; pass force=true to override",
    ) -> None:
        super().__init__("ERR_UNDO_CONCURRENT_EDIT", message, extra={"conflicts": conflicts})
        self.conflicts = conflicts


class MemoNoProposalsExtractedError(MemoImportValidationError):
    def __init__(
        self,
        *,
        run_meta: Optional[Dict[str, Any]] = None,
        warnings: Optional[List[str]] = None,
        message: str = "No actionable strategy proposals were extracted from the supplied memos",
    ) -> None:
        super().__init__(
            "ERR_MEMO_NO_PROPOSALS_EXTRACTED",
            message,
            extra={"run_meta": run_meta, "warnings": list(warnings or [])},
        )
        self.run_meta = run_meta
        self.warnings = list(warnings or [])


__all__ = [
    "ApplyPreflightError",
    "ApplyStaleDiffError",
    "MemoImportConflictError",
    "MemoImportError",
    "MemoImportNotFoundError",
    "MemoImportPayloadTooLargeError",
    "MemoImportValidationError",
    "MemoNoProposalsExtractedError",
    "UndoConcurrentEditError",
]
