"""Bearer tokens that already passed bcrypt, remembered for a few minutes.

Every request used to pay a full ``bcrypt.checkpw``. The key binds the stored password hash, the token version and
a digest of the token, so a password change or logout-all stops every cached entry from matching at once, even if
``clear()`` were never called. The digest uses a random key made at process start: a memory dump holds no token,
and a caller cannot aim at a key. Only successes are stored, so a wrong token always costs a full check.
"""
from __future__ import annotations

import hmac
import secrets
import threading
import time
from collections import OrderedDict
from typing import Tuple

MAX_ENTRIES = 64
TTL_SECONDS = 300.0

_Key = Tuple[str, int, bytes]
_PROCESS_KEY = secrets.token_bytes(32)
_entries: "OrderedDict[_Key, float]" = OrderedDict()  # key -> monotonic expiry
_lock = threading.Lock()


def _key(password_hash: str, token_version: int, token: str) -> _Key:
    return password_hash, token_version, hmac.digest(_PROCESS_KEY, token.encode("utf-8"), "sha256")


def contains(password_hash: str, token_version: int, token: str) -> bool:
    key = _key(password_hash, token_version, token)
    with _lock:
        expiry = _entries.get(key)
        if expiry is None:
            return False
        if expiry <= time.monotonic():
            del _entries[key]
            return False
        _entries.move_to_end(key)
        return True


def remember(password_hash: str, token_version: int, token: str) -> None:
    """Call only after ``bcrypt.checkpw`` returned True for exactly these values."""
    key = _key(password_hash, token_version, token)
    with _lock:
        _entries[key] = time.monotonic() + TTL_SECONDS
        _entries.move_to_end(key)
        while len(_entries) > MAX_ENTRIES:
            _entries.popitem(last=False)


def clear() -> None:
    """Forget every verified token (password change, logout-all, tests)."""
    with _lock:
        _entries.clear()


def size() -> int:
    with _lock:
        return len(_entries)
