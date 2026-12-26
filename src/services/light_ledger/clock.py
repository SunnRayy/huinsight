"""The owner's "today" (light-web-ledger.md §2.1).

The cloud container runs on UTC, eight hours behind the owner: between midnight and 08:00 a trade made today would
be refused as "in the future". So every date guard uses the owner's timezone, ``Asia/Shanghai`` unless
``UIS_OWNER_TIMEZONE`` names another one.
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

DEFAULT_TIMEZONE = "Asia/Shanghai"
TIMEZONE_ENV = "UIS_OWNER_TIMEZONE"


def app_timezone() -> ZoneInfo:
    name = (os.getenv(TIMEZONE_ENV) or "").strip() or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(name)
    except Exception:
        logger.warning("%s is not a known timezone; using %s", TIMEZONE_ENV, DEFAULT_TIMEZONE)
        return ZoneInfo(DEFAULT_TIMEZONE)


def app_today() -> date:
    return datetime.now(app_timezone()).date()
