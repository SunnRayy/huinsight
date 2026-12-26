"""Process checks of a trade (PRD 2026-07-07, F1.2): the write behind
PUT /ai-advisor/trades/{id}/process-checks and the process fields of POST .../verify.

Three checks, each tri-state (True / False / NULL = not checked):
  - process_authorized     — trade falls within an approved memo / standing rule
  - process_params_ok      — quantity/price/laddering conform to protocol
  - process_data_verified  — same-day data re-verification was performed

Process verification is out of the UI (Program RVW D8); its columns and this write stay. The
scoring readers were removed with their routes on 2026-11-16 (RVW WS-8), and the pure scoring
functions left without a caller (PASS/FAIL status, display state, outcome info, default
suggestions) on 2026-12-25 (BACKLOG P8 (4)). ADR-022 describes the scoring rules.
"""
from __future__ import annotations

from typing import Any, Optional


def set_process_checks(
    db: Any,
    trade_id: int,
    authorized: Optional[bool] = None,
    params_ok: Optional[bool] = None,
    data_verified: Optional[bool] = None,
    notes: Optional[str] = None,
) -> None:
    """Set the F1.2 process-check booleans for one trade_logs row.

    Partial-update semantics: None means "leave unchanged" (COALESCE), matching
    a toggle-UI that sends only the field just flipped. process_checked_at is
    always stamped to now. Does not touch verification_status/verdict — process
    checks are an independent lifecycle from the legacy verify/reopen flow.
    """
    db.execute(
        """
        UPDATE trade_logs
        SET process_authorized = COALESCE(?, process_authorized),
            process_params_ok = COALESCE(?, process_params_ok),
            process_data_verified = COALESCE(?, process_data_verified),
            process_checked_at = CURRENT_TIMESTAMP,
            process_notes = COALESCE(?, process_notes)
        WHERE id = ?
        """,
        [authorized, params_ok, data_verified, notes, trade_id],
    )
