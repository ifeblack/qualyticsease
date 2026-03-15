"""Supabase client and DB helpers. Uses service key for server-side access."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, List, Optional
from uuid import UUID

from supabase import Client, create_client

from config import SUPABASE_SERVICE_KEY, SUPABASE_URL

_client: Optional[Client] = None


def get_supabase() -> Client:
    global _client
    if _client is None:
        if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
            raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set")
        _client = create_client(SUPABASE_URL, SUPABASE_SERVICE_KEY)
    return _client


def get_user_by_telegram_id(telegram_id: int) -> Optional[dict[str, Any]]:
    sb = get_supabase()
    r = sb.table("users").select("*").eq("telegram_id", telegram_id).maybe_single().execute()
    return r.data if r.data else None


def get_or_create_user(telegram_id: int) -> dict[str, Any]:
    user = get_user_by_telegram_id(telegram_id)
    if user:
        return user
    sb = get_supabase()
    r = sb.table("users").insert({"telegram_id": telegram_id}).select("*").single().execute()
    return r.data


def get_profile(user_id: UUID | str) -> Optional[dict[str, Any]]:
    sb = get_supabase()
    r = sb.table("profiles").select("*").eq("user_id", str(user_id)).maybe_single().execute()
    return r.data


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def update_user(user_id: UUID | str, data: dict[str, Any]) -> dict[str, Any]:
    sb = get_supabase()
    data = {**data, "updated_at": _now_iso()}
    r = sb.table("users").update(data).eq("id", str(user_id)).select("*").single().execute()
    return r.data


def upsert_profile(user_id: UUID | str, data: dict[str, Any]) -> dict[str, Any]:
    sb = get_supabase()
    existing = get_profile(user_id)
    data["updated_at"] = _now_iso()
    if existing:
        r = sb.table("profiles").update(data).eq("user_id", str(user_id)).select("*").single().execute()
    else:
        data["user_id"] = str(user_id)
        r = sb.table("profiles").insert(data).select("*").single().execute()
    return r.data


def get_unsolicited_count(user_id: UUID | str, date: str) -> int:
    """Date as YYYY-MM-DD."""
    sb = get_supabase()
    r = sb.table("message_counts").select("count").eq("user_id", str(user_id)).eq("date", date).maybe_single().execute()
    return (r.data.get("count") or 0) if r.data else 0


def get_alarm_state(user_id: UUID | str) -> Optional[dict[str, Any]]:
    sb = get_supabase()
    r = sb.table("alarm_state").select("*").eq("user_id", str(user_id)).maybe_single().execute()
    return r.data


def set_alarm_wake_sent(user_id: UUID | str) -> None:
    sb = get_supabase()
    sb.table("alarm_state").update({"last_wake_sent_at": _now_iso(), "updated_at": _now_iso()}).eq("user_id", str(user_id)).execute()


def set_alarm_acknowledged(user_id: UUID | str) -> None:
    sb = get_supabase()
    sb.table("alarm_state").update({"acknowledged_at": _now_iso(), "updated_at": _now_iso()}).eq("user_id", str(user_id)).execute()


def set_alarm_backup_sms_sent(user_id: UUID | str) -> None:
    sb = get_supabase()
    sb.table("alarm_state").update({"backup_sms_sent_at": _now_iso(), "updated_at": _now_iso()}).eq("user_id", str(user_id)).execute()


def upsert_alarm_state(user_id: UUID | str, target_wake_time: str) -> dict[str, Any]:
    """target_wake_time as 'HH:MM' or time iso."""
    sb = get_supabase()
    r = sb.table("alarm_state").upsert({"user_id": str(user_id), "target_wake_time": target_wake_time, "updated_at": _now_iso()}, on_conflict="user_id").select("*").single().execute()
    return r.data


def get_users_with_wake_time() -> list[dict[str, Any]]:
    """Users who have completed onboarding and have wake_time set (for scheduler)."""
    sb = get_supabase()
    users = sb.table("users").select("id, telegram_id").not_.is_("onboarding_completed_at", "null").execute()
    if not users.data:
        return []
    profiles = sb.table("profiles").select("user_id, wake_time").in_("user_id", [u["id"] for u in users.data]).execute()
    by_id = {p["user_id"]: p for p in (profiles.data or [])}
    result = []
    for u in users.data:
        p = by_id.get(u["id"])
        if p and p.get("wake_time"):
            result.append({**u, "wake_time": p["wake_time"]})
    return result


def get_day_plan(user_id: UUID | str, plan_date: str) -> Optional[dict[str, Any]]:
    sb = get_supabase()
    r = sb.table("day_plans").select("*").eq("user_id", str(user_id)).eq("date", plan_date).maybe_single().execute()
    return r.data


def upsert_day_plan(user_id: UUID | str, plan_date: str, plan_json: dict, wake_ack_at: Optional[str] = None, deviations: Optional[dict] = None) -> dict[str, Any]:
    sb = get_supabase()
    row = {"user_id": str(user_id), "date": plan_date, "plan_json": plan_json, "updated_at": _now_iso()}
    if wake_ack_at is not None:
        row["wake_ack_at"] = wake_ack_at
    if deviations is not None:
        row["deviations"] = deviations
    r = sb.table("day_plans").upsert(row, on_conflict="user_id,date").select("*").single().execute()
    return r.data


def get_tasks_for_date(user_id: UUID | str, plan_date: str, limit: int = 10) -> list[dict[str, Any]]:
    sb = get_supabase()
    r = sb.table("tasks").select("*").eq("user_id", str(user_id)).eq("due_date", plan_date).is_("completed_at", "null").order("priority").limit(limit).execute()
    return r.data or []


def create_task(user_id: UUID | str, title: str, priority: str = "neither", due_date: Optional[str] = None) -> dict[str, Any]:
    sb = get_supabase()
    row = {"user_id": str(user_id), "title": title, "priority": priority, "source": "inbox"}
    if due_date:
        row["due_date"] = due_date
    r = sb.table("tasks").insert(row).select("*").single().execute()
    return r.data


def list_tasks(user_id: UUID | str, plan_date: Optional[str] = None, include_completed: bool = False) -> list[dict[str, Any]]:
    sb = get_supabase()
    q = sb.table("tasks").select("*").eq("user_id", str(user_id))
    if plan_date:
        q = q.eq("due_date", plan_date)
    if not include_completed:
        q = q.is_("completed_at", "null")
    r = q.order("due_date").order("priority").limit(50).execute()
    return r.data or []


def mark_task_done(task_id: UUID | str, user_id: UUID | str) -> bool:
    sb = get_supabase()
    r = sb.table("tasks").update({"completed_at": _now_iso()}).eq("id", str(task_id)).eq("user_id", str(user_id)).execute()
    return bool(r.data)


def upsert_goals_tracking(user_id: UUID | str, plan_date: str, target_type: str, hit: bool) -> None:
    sb = get_supabase()
    sb.table("goals_tracking").upsert(
        {"user_id": str(user_id), "date": plan_date, "target_type": target_type, "hit": hit},
        on_conflict="user_id,date,target_type",
    ).execute()


def get_goals_tracking_last_n_days(user_id: UUID | str, target_type: str, days: int = 3) -> list[dict[str, Any]]:
    from datetime import date, timedelta
    sb = get_supabase()
    end = date.today()
    start = end - timedelta(days=days)  # yesterday back to days ago
    r = sb.table("goals_tracking").select("date, hit").eq("user_id", str(user_id)).eq("target_type", target_type).gte("date", start.isoformat()).lt("date", end.isoformat()).order("date", desc=True).limit(days).execute()
    return r.data or []


def get_finance(user_id: UUID | str) -> Optional[dict[str, Any]]:
    sb = get_supabase()
    r = sb.table("finance").select("*").eq("user_id", str(user_id)).maybe_single().execute()
    return r.data


def update_finance(user_id: UUID | str, data: dict[str, Any]) -> dict[str, Any]:
    sb = get_supabase()
    data["updated_at"] = _now_iso()
    r = sb.table("finance").update(data).eq("user_id", str(user_id)).select("*").single().execute()
    return r.data


def get_bills(user_id: UUID | str) -> list[dict[str, Any]]:
    sb = get_supabase()
    r = sb.table("bills").select("*").eq("user_id", str(user_id)).execute()
    return r.data or []


def add_bill(user_id: UUID | str, name: str, amount: float, due_day: int, recurrence: str = "monthly") -> dict[str, Any]:
    sb = get_supabase()
    r = sb.table("bills").insert({"user_id": str(user_id), "name": name, "amount": amount, "due_day": due_day, "recurrence": recurrence}).select("*").single().execute()
    return r.data


def get_overdue_tasks(user_id: UUID | str, before_date: str) -> list[dict[str, Any]]:
    sb = get_supabase()
    r = sb.table("tasks").select("*").eq("user_id", str(user_id)).lt("due_date", before_date).is_("completed_at", "null").execute()
    return r.data or []


def increment_unsolicited_count(user_id: UUID | str, date: str) -> int:
    sb = get_supabase()
    cur = get_unsolicited_count(user_id, date)
    new_count = cur + 1
    row = {"user_id": str(user_id), "date": date, "count": new_count, "updated_at": _now_iso()}
    r = sb.table("message_counts").select("id").eq("user_id", str(user_id)).eq("date", date).maybe_single().execute()
    if r.data:
        sb.table("message_counts").update(row).eq("user_id", str(user_id)).eq("date", date).execute()
    else:
        sb.table("message_counts").insert(row).execute()
    return new_count
