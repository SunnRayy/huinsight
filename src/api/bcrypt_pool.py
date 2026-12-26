"""Password hashing checks on their own two threads.

``bcrypt.checkpw`` takes about a quarter of a second of CPU. On the event loop it stalls every request; in the
default executor it queues behind slow jobs (an LLM memo parse holds a thread for minutes). Two threads also cap
how much CPU a flood of login attempts can take.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

import bcrypt

MAX_WORKERS = 2
_POOL = ThreadPoolExecutor(max_workers=MAX_WORKERS, thread_name_prefix="uis-bcrypt")


async def run(fn: Callable[..., Any], *args: Any) -> Any:
    """``fn(*args)`` on a bcrypt thread."""
    return await asyncio.get_running_loop().run_in_executor(_POOL, fn, *args)


async def checkpw(password: bytes, password_hash: bytes) -> bool:
    return await run(lambda: bcrypt.checkpw(password, password_hash))
