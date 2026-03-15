"""
Alarm: send wake message via Telegram; backup SMS via Twilio if no reply in 5 min.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone

import requests

from config import TELEGRAM_BOT_TOKEN, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_PHONE_NUMBER
from db import get_profile, get_supabase, get_user_by_telegram_id, set_alarm_backup_sms_sent, set_alarm_wake_sent

logger = logging.getLogger(__name__)


def send_telegram_message(chat_id: int, text: str) -> bool:
    """Send a message via Telegram Bot API (sync, for use from scheduler thread)."""
    if not TELEGRAM_BOT_TOKEN:
        return False
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    r = requests.post(url, json={"chat_id": chat_id, "text": text}, timeout=10)
    return r.status_code == 200


def send_wake_message(telegram_id: int, user_id: str) -> bool:
    """Send wake message and record last_wake_sent_at."""
    ok = send_telegram_message(telegram_id, "Good morning. Time to wake up. Reply with anything (e.g. \"up\") to start your day.")
    if ok:
        set_alarm_wake_sent(user_id)
    return ok


def send_backup_sms(telegram_id: int, user_id: str) -> bool:
    """Send SMS to backup contact asking them to call the user. Requires Twilio."""
    if not TWILIO_ACCOUNT_SID or not TWILIO_AUTH_TOKEN or not TWILIO_PHONE_NUMBER:
        logger.warning("Twilio not configured; skipping backup SMS")
        return False
    profile = get_profile(user_id)
    if not profile or not profile.get("backup_contact_phone"):
        return False
    to_phone = profile["backup_contact_phone"]
    user = get_user_by_telegram_id(telegram_id)
    name = "Your contact"  # we don't store name in users
    body = f"ease alarm: {name} (Telegram user) did not respond to their wake alarm. Please give them a call."
    try:
        from twilio.rest import Client
        client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
        client.messages.create(body=body, from_=TWILIO_PHONE_NUMBER, to=to_phone)
        set_alarm_backup_sms_sent(user_id)
        return True
    except Exception as e:
        logger.exception("Twilio SMS: %s", e)
        return False


def get_alarm_state_for_backup_check() -> list[dict]:
    """Rows where wake was sent, not ack'd, backup SMS not sent, and >5 min since wake."""
    sb = get_supabase()
    from datetime import timedelta
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    r = sb.table("alarm_state").select("user_id, last_wake_sent_at").not_.is_("last_wake_sent_at", "null").is_("acknowledged_at", "null").is_("backup_sms_sent_at", "null").execute()
    if not r.data:
        return []
    out = []
    for row in r.data:
        if row.get("last_wake_sent_at", "") < cutoff:
            u = sb.table("users").select("id, telegram_id").eq("id", row["user_id"]).single().execute()
            if u.data:
                out.append({"user_id": row["user_id"], "telegram_id": u.data["telegram_id"]})
    return out
