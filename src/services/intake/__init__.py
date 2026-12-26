"""Month-end intake desk core services (P13).

Pure domain services — zero imports from ``src.api`` or ``fastapi``.
"""
from __future__ import annotations

from src.services.intake.classifier import (
    FileClassification,
    classify_file,
    extract_report_date,
    is_single_snapshot_role,
    role_patterns_for,
    validate_commit_filename,
)
from src.services.intake.staging import (
    BatchExpiredError,
    BatchLimitError,
    FileNotInBatchError,
    FileTooLargeError,
    InvalidBatchIdError,
    StagedFile,
    StagingBatch,
    add_file_to_batch,
    create_batch,
    delete_batch,
    get_batch,
    patch_staged_file,
    remove_file_from_batch,
)

__all__ = [
    "BatchExpiredError",
    "BatchLimitError",
    "FileClassification",
    "FileNotInBatchError",
    "FileTooLargeError",
    "InvalidBatchIdError",
    "StagedFile",
    "StagingBatch",
    "add_file_to_batch",
    "classify_file",
    "create_batch",
    "delete_batch",
    "extract_report_date",
    "get_batch",
    "is_single_snapshot_role",
    "patch_staged_file",
    "remove_file_from_batch",
    "role_patterns_for",
    "validate_commit_filename",
]
