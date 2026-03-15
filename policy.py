"""
Message policy: max 5 unsolicited per day, quiet hours (no non-alarm messages).
Alarms are always allowed.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from config import DEFAULT_QUIET_HOURS_END, DEFAULT_QUIET_HOURS_START, MAX_UNSOLICITED_MESSAGES_PER_DAY
from db import get_user_by_telegram_id, get_unsolicited_count
from db import increment_unsolicited_count as _increment_unsolicited


def is_quiet_hours(user: dict, now: datetime | None = None) -> bool:
    """True if we should not send non-alarm messages."""
    now = now or datetime.now(timezone.utc)
    start = user.get("quiet_hours_start", DEFAULT_QUIET_HOURS_START)
    end = user.get("quiet_hours_end", DEFAULT_QUIET_HOURS_END)
    hour = now.hour
    if start > end:  # e.g. 23–6
        return hour >= start or hour < end
    return start <= hour < end


def can_send_unsolicited(telegram_id: int) -> tuple[bool, str]:
    """
    Returns (allowed, reason). If not allowed, reason explains why.
    Alarms bypass this (caller checks is_alarm).
    """
    user = get_user_by_telegram_id(telegram_id)
    if not user:
        return True, ""
    if user.get("pause_until"):
        until = user["pause_until"]
        if isinstance(until, str):
            try:
                until = datetime.fromisoformat(until.replace("Z", "+00:00"))
            except ValueError:
                return False, "paused"
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) < until:
            return False, "paused"
    if is_quiet_hours(user):
        return False, "quiet_hours"
    today = date.today().isoformat()
    count = get_unsolicited_count(user["id"], today)
    if count >= MAX_UNSOLICITED_MESSAGES_PER_DAY:
        return False, "daily_cap"
    return True, ""


def record_unsolicited_sent(telegram_id: int) -> None:
    """Call after sending an unsolicited message (so we don't exceed 5/day)."""
    user = get_user_by_telegram_id(telegram_id)
    if not user:
        return
    today = date.today().isoformat()
    _increment_unsolicited(user["id"], today)
