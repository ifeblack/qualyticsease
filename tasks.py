"""
Tasks: parse natural language with Claude (Eisenhower priority, due date), CRUD, overdue reschedule.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from claude_client import build_system_prompt, chat
from db import create_task, get_profile, get_supabase, get_tasks_for_date


PRIORITY_ORDER = ("urgent_important", "important", "urgent", "neither")


def parse_task_from_message(text: str, profile: Optional[dict] = None) -> dict[str, Any]:
    """
    Use Claude to extract title, optional due_date (YYYY-MM-DD), and priority (Eisenhower).
    Returns dict with title, due_date (or None), priority (one of PRIORITY_ORDER).
    """
    system = build_system_prompt(profile, "User is adding a task. Extract structured data only.")
    prompt = (
        "From this message, extract a task. Reply with exactly three lines:\n"
        "TITLE: <the task in a few words>\n"
        "DUE: <date as YYYY-MM-DD or \"none\">\n"
        "PRIORITY: <one of urgent_important, important, urgent, neither>\n"
        "Message: " + text[:500]
    )
    reply = chat(prompt, system, max_tokens=150)
    title = "Task"
    due_date = None
    priority = "neither"
    for line in reply.strip().split("\n"):
        line = line.strip()
        if line.upper().startswith("TITLE:"):
            title = line[6:].strip() or "Task"
        elif line.upper().startswith("DUE:"):
            val = line[4:].strip().upper()
            if val != "NONE" and len(val) >= 10:
                due_date = val[:10]
        elif line.upper().startswith("PRIORITY:"):
            val = line[9:].strip().lower()
            if val in PRIORITY_ORDER:
                priority = val
    return {"title": title, "due_date": due_date, "priority": priority}


def reschedule_overdue(user_id: str) -> list[dict]:
    """Move overdue tasks to today and return list of rescheduled tasks (for notification)."""
    today = date.today().isoformat()
    sb = get_supabase()
    overdue = sb.table("tasks").select("*").eq("user_id", user_id).lt("due_date", today).is_("completed_at", "null").execute()
    if not overdue.data:
        return []
    rescheduled = []
    for t in overdue.data:
        sb.table("tasks").update({"due_date": today}).eq("id", t["id"]).execute()
        rescheduled.append({**t, "new_due_date": today})
    return rescheduled
