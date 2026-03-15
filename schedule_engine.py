"""
Daily schedule engine: morning briefing, evening wrap-up, real-time reschedule.
Uses Claude to generate plan text; persists to day_plans.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional

from claude_client import build_system_prompt, chat, chunk_for_telegram
from db import get_day_plan, get_profile, get_tasks_for_date, get_user_by_telegram_id, upsert_day_plan


def _profile_context(profile: Optional[dict]) -> str:
    if not profile:
        return "No profile yet."
    parts = []
    if profile.get("wake_time"):
        parts.append(f"Wake: {profile['wake_time']}, Work: {profile.get('work_start_time')}–{profile.get('work_end_time')}")
    if profile.get("home_address"):
        parts.append(f"Home: {profile['home_address']}, Work: {profile.get('work_address', '')}")
    if profile.get("goals_90_day"):
        parts.append(f"Goals: {profile['goals_90_day']}")
    return " | ".join(parts) if parts else "No schedule set."


def build_morning_briefing(
    user_id: str,
    profile: Optional[dict],
    plan_date: str,
    tasks: list[dict],
    persona_line: bool = True,
) -> tuple[str, str]:
    """
    Generate morning briefing text and optional persona line.
    Returns (briefing_text, persona_line).
    """
    context = _profile_context(profile)
    tasks_str = "\n".join([f"- {t.get('title', '')} ({t.get('priority', '')})" for t in tasks[:3]]) if tasks else "No tasks due today."
    user_context = f"Today is {plan_date}. Top tasks: {tasks_str}. Build a short, actionable daily plan: time blocks, meals, commute reminder. Be direct and specific."
    system = build_system_prompt(profile, user_context)
    prompt = (
        "Generate a morning briefing for today. Include:\n"
        "1. A short greeting and today's focus.\n"
        "2. Time blocks (e.g. 6:30–7 breakfast, 7:30 leave for work, 9–5 work, 6–7 dinner).\n"
        "3. Top 3 tasks to do today.\n"
        "4. One commute reminder (when to leave based on work start).\n"
        "Keep it concise and scannable. No bullet numbers in output, just clear lines."
    )
    briefing = chat(prompt, system, max_tokens=600)
    if persona_line and profile and profile.get("persona_name"):
        persona_prompt = (
            f"Write exactly one short, sharp motivational line in the voice of {profile['persona_name']} "
            "for someone about to start this day. Context: they have the plan above. Be direct and in character. One sentence only."
        )
        line = chat(persona_prompt, system, max_tokens=80)
        return briefing, line.strip()
    return briefing, ""


def build_evening_wrap_up(
    user_id: str,
    profile: Optional[dict],
    plan_date: str,
    day_plan: Optional[dict],
    tomorrow_date: str,
) -> str:
    """Generate evening wrap-up: what was done, what was missed, adjusted plan for tomorrow."""
    context = _profile_context(profile)
    plan_summary = (day_plan.get("plan_json") or {}) if day_plan else {}
    if isinstance(plan_summary, str):
        plan_summary = {}
    system = build_system_prompt(profile, f"Today was {plan_date}. Plan was: {plan_summary}")
    prompt = (
        "Generate a short evening wrap-up (8pm message). Include:\n"
        "1. What was done today (infer from a generic day; we don't have real completion data yet).\n"
        "2. What was missed or deferred.\n"
        "3. One line on tomorrow's focus.\n"
        "Keep it to 4–6 short lines. Tone: honest and supportive."
    )
    return chat(prompt, system, max_tokens=400)


def recalculate_plan(
    user_id: str,
    profile: Optional[dict],
    plan_date: str,
    reason: str,
    current_plan: Optional[dict],
) -> tuple[str, dict]:
    """
    Recalculate remainder of day given a deviation (e.g. left work late, skipped meal).
    Returns (explanation_message, new_plan_json).
    """
    system = build_system_prompt(profile, f"Today is {plan_date}. User reported: {reason}")
    prompt = (
        "The user's day has changed. Recalculate the rest of their day from now. "
        "Return:\n1. A short plain-language explanation of what changed and why (2–3 sentences).\n"
        "2. Then the revised plan for the remainder of the day (time blocks and tasks). "
        "Be specific and actionable."
    )
    reply = chat(prompt, system, max_tokens=500)
    # Store as plan_json; we don't have structured output so store reply as content
    plan_json = {"recalculated_at": datetime.now(timezone.utc).isoformat(), "reason": reason, "content": reply}
    return reply, plan_json


def get_morning_briefing_for_user(telegram_id: int) -> list[str]:
    """
    Build and return morning briefing messages (chunked for Telegram).
    Caller should check can_send_unsolicited and record_unsolicited_sent.
    Persists plan to day_plans.
    """
    user = get_user_by_telegram_id(telegram_id)
    if not user:
        return []
    profile = get_profile(user["id"])
    if not profile or not user.get("onboarding_completed_at"):
        return []
    today = date.today().isoformat()
    tasks = get_tasks_for_date(user["id"], today, limit=3)
    briefing, persona_line = build_morning_briefing(str(user["id"]), profile, today, tasks)
    full = briefing
    if persona_line:
        full += "\n\n— " + persona_line
    # Persist to day_plans
    upsert_day_plan(user["id"], today, {"briefing": briefing, "persona_line": persona_line})
    return chunk_for_telegram(full)


def get_evening_wrap_up_for_user(telegram_id: int) -> list[str]:
    """Build and return evening wrap-up messages (chunked)."""
    user = get_user_by_telegram_id(telegram_id)
    if not user:
        return []
    profile = get_profile(user["id"])
    if not profile:
        return []
    today = date.today().isoformat()
    from datetime import timedelta
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    day_plan = get_day_plan(user["id"], today)
    text = build_evening_wrap_up(str(user["id"]), profile, today, day_plan, tomorrow)
    return chunk_for_telegram(text)
