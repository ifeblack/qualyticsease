"""
APScheduler: wake messages at user wake time, 5-min backup SMS check, morning briefing, evening wrap-up.
Runs in a background thread; uses sync Telegram API for wake so we don't need the async loop.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from alarm import get_alarm_state_for_backup_check, send_backup_sms, send_telegram_message, send_wake_message
from commute import pre_commute_alert
from db import get_alarm_state, get_profile, get_users_with_wake_time
from policy import can_send_unsolicited, record_unsolicited_sent
from schedule_engine import get_evening_wrap_up_for_user
from tasks import reschedule_overdue
from persona import get_slip_intervention_message, should_send_slip
from finance import bills_due_in_3_days, get_pay_yourself_first_message

logger = logging.getLogger(__name__)

LAGOS = ZoneInfo("Africa/Lagos")


def _today_lagos() -> date:
    return datetime.now(LAGOS).date()


def _wake_job() -> None:
    """Run every minute: for each user whose Lagos time just hit their wake_time, send wake if not already sent today."""
    today = _today_lagos().isoformat()
    from db import upsert_goals_tracking
    for row in get_users_with_wake_time():
        user_id = row["id"]
        telegram_id = row["telegram_id"]
        wake_time = row.get("wake_time")  # e.g. "06:30:00"
        if not wake_time:
            continue
        state = get_alarm_state(user_id)
        if state and state.get("last_wake_sent_at"):
            # Already sent; check if it was today (compare dates)
            sent = state["last_wake_sent_at"]
            if isinstance(sent, str) and sent.startswith(today):
                continue
        # Parse wake_time to hour, minute
        try:
            if isinstance(wake_time, str):
                parts = wake_time.split(":")
                hour, minute = int(parts[0]), int(parts[1]) if len(parts) > 1 else 0
            else:
                continue
        except (ValueError, TypeError):
            continue
        now_lagos = datetime.now(LAGOS)
        if now_lagos.hour == hour and now_lagos.minute == minute:
            from db import upsert_alarm_state
            upsert_alarm_state(user_id, wake_time)  # ensure row exists before update
            send_wake_message(telegram_id, user_id)
            upsert_goals_tracking(user_id, today, "wake", False)  # missed until ack
            logger.info("Wake sent to user %s", user_id)


def _backup_sms_job() -> None:
    """Run every minute: send backup SMS for any user who didn't ack within 5 min."""
    for row in get_alarm_state_for_backup_check():
        send_backup_sms(row["telegram_id"], row["user_id"])
        logger.info("Backup SMS sent for user %s", row["user_id"])


def _pre_commute_job() -> None:
    """Run every 5 min: 30 min before each user's work start, check traffic and alert if heavy."""
    now_lagos = datetime.now(LAGOS)
    sb = __import__("db").get_supabase()
    users = sb.table("users").select("id, telegram_id").not_.is_("onboarding_completed_at", "null").execute()
    if not users.data:
        return
    profiles = sb.table("profiles").select("user_id, work_start_time, home_address, work_address").in_("user_id", [u["id"] for u in users.data]).execute()
    by_uid = {p["user_id"]: p for p in (profiles.data or [])}
    for u in users.data:
        p = by_uid.get(u["id"])
        if not p or not p.get("home_address") or not p.get("work_address") or not p.get("work_start_time"):
            continue
        try:
            start_parts = str(p["work_start_time"]).split(":")
            wh, wm = int(start_parts[0]), int(start_parts[1]) if len(start_parts) > 1 else 0
            work_start_min = wh * 60 + wm
            target_min = work_start_min - 30  # 30 min before work
            now_min = now_lagos.hour * 60 + now_lagos.minute
            if not (0 <= (now_min - target_min) < 5):
                continue
        except (ValueError, TypeError):
            continue
        allowed, _ = can_send_unsolicited(u["telegram_id"])
        if not allowed:
            continue
        alert = pre_commute_alert(p["home_address"], p["work_address"])
        if alert:
            send_telegram_message(u["telegram_id"], alert["message"])
            record_unsolicited_sent(u["telegram_id"])
            logger.info("Pre-commute alert sent to %s", u["id"])


def _salary_day_job() -> None:
    """Run daily: on each user's salary day, send pay-yourself-first message."""
    today = _today_lagos().day
    sb = __import__("db").get_supabase()
    r = sb.table("finance").select("user_id").eq("salary_day", today).execute()
    if not r.data:
        return
    for row in r.data:
        u = sb.table("users").select("id, telegram_id").eq("id", row["user_id"]).single().execute()
        if not u.data:
            continue
        allowed, _ = can_send_unsolicited(u.data["telegram_id"])
        if not allowed:
            continue
        msg = get_pay_yourself_first_message(row["user_id"])
        send_telegram_message(u.data["telegram_id"], msg)
        record_unsolicited_sent(u.data["telegram_id"])
        logger.info("Pay-yourself-first sent to %s", row["user_id"])


def _bill_reminder_job() -> None:
    """Run daily: 3 days before a bill is due, remind user."""
    today = _today_lagos().date()
    for user, bill in bills_due_in_3_days(today):
        allowed, _ = can_send_unsolicited(user["telegram_id"])
        if not allowed:
            continue
        msg = f"Reminder: {bill['name']} (₦{bill.get('amount', 0):,.0f}) is due in 3 days (day {bill['due_day']})."
        send_telegram_message(user["telegram_id"], msg)
        record_unsolicited_sent(user["telegram_id"])
        logger.info("Bill reminder sent to %s", user["id"])


def _slip_intervention_job() -> None:
    """Run daily noon: if user missed wake 3 days in a row, send persona slip message."""
    sb = __import__("db").get_supabase()
    users = sb.table("users").select("id, telegram_id").not_.is_("onboarding_completed_at", "null").execute()
    if not users.data:
        return
    for u in users.data:
        if not should_send_slip(u["id"]):
            continue
        allowed, _ = can_send_unsolicited(u["telegram_id"])
        if not allowed:
            continue
        msg = get_slip_intervention_message(u["id"])
        if msg:
            send_telegram_message(u["telegram_id"], msg)
            record_unsolicited_sent(u["telegram_id"])
            logger.info("Slip intervention sent to %s", u["id"])


def _overdue_reschedule_job() -> None:
    """Run daily 6am Lagos: reschedule overdue tasks to today and notify each user."""
    from datetime import date
    today = date.today().isoformat()
    sb = __import__("db").get_supabase()
    users = sb.table("users").select("id, telegram_id").not_.is_("onboarding_completed_at", "null").execute()
    if not users.data:
        return
    for u in users.data:
        rescheduled = reschedule_overdue(u["id"])
        if not rescheduled:
            continue
        allowed, _ = can_send_unsolicited(u["telegram_id"])
        if not allowed:
            continue
        lines = [f"• {t['title']} (was due {t.get('due_date')})" for t in rescheduled]
        msg = "These tasks were overdue and moved to today:\n\n" + "\n".join(lines)
        send_telegram_message(u["telegram_id"], msg)
        record_unsolicited_sent(u["telegram_id"])
        logger.info("Overdue reschedule sent to %s", u["id"])


def _evening_wrap_up_job() -> None:
    """Run at 8pm Lagos: send evening wrap-up to each user (respecting pause/cap)."""
    from db import get_supabase
    sb = get_supabase()
    r = sb.table("users").select("id, telegram_id").not_.is_("onboarding_completed_at", "null").execute()
    if not r.data:
        return
    for user in r.data:
        telegram_id = user["telegram_id"]
        allowed, _ = can_send_unsolicited(telegram_id)
        if not allowed:
            continue
        for chunk in get_evening_wrap_up_for_user(telegram_id):
            send_telegram_message(telegram_id, chunk)
            record_unsolicited_sent(telegram_id)
        logger.info("Evening wrap-up sent to %s", user["id"])


def start_scheduler(bot=None) -> BackgroundScheduler:
    """
    Start APScheduler in background. Pass bot (Telegram Bot instance) if you need to send
    morning/evening from scheduler; for now wake uses sync HTTP.
    """
    sched = BackgroundScheduler(timezone=LAGOS)
    sched.add_job(_wake_job, CronTrigger(minute="*", timezone=LAGOS), id="wake")
    sched.add_job(_backup_sms_job, CronTrigger(minute="*", timezone=LAGOS), id="backup_sms")
    sched.add_job(_pre_commute_job, CronTrigger(minute="*/5", timezone=LAGOS), id="pre_commute")
    sched.add_job(_overdue_reschedule_job, CronTrigger(hour=6, minute=0, timezone=LAGOS), id="overdue")
    sched.add_job(_salary_day_job, CronTrigger(hour=8, minute=0, timezone=LAGOS), id="salary_day")
    sched.add_job(_bill_reminder_job, CronTrigger(hour=9, minute=0, timezone=LAGOS), id="bills")
    sched.add_job(_slip_intervention_job, CronTrigger(hour=12, minute=0, timezone=LAGOS), id="slip")
    sched.add_job(_evening_wrap_up_job, CronTrigger(hour=20, minute=0, timezone=LAGOS), id="evening")
    sched.start()
    logger.info("Scheduler started (wake, backup SMS, evening 8pm)")
    return sched
