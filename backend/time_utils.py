"""Shared timezone and timestamp helpers (UTC storage, Beijing calendar days)."""
from datetime import date, datetime, timedelta, timezone

BEIJING_TZ = timezone(timedelta(hours=8))


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def beijing_today() -> date:
    return datetime.now(BEIJING_TZ).date()
