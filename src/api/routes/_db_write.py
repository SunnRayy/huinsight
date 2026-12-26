"""Route-side name of ``src.services.db_write`` (kept so existing imports stay valid).

The code lives in the service layer because ``src/services/intake`` uses it and may not import ``src.api``.
Tests that replace ``mark_dirty`` or ``connect_writable_with_retry`` must do so on ``src.services.db_write``.
"""
from src.services.db_write import _WRITING, write_in_thread, write_path_in_thread

__all__ = ["_WRITING", "write_in_thread", "write_path_in_thread"]
