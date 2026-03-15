"""
Resumable onboarding flow. Each step saves to Supabase immediately.
Step 0 = not started; 1..14 = steps; after 14 we set onboarding_completed_at.
"""
from __future__ import annotations

import re
from datetime import datetime, time, timezone
from typing import Any, Optional

from db import get_profile, get_supabase, update_user, upsert_profile


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

# Step index -> (prompt, field key in profile/finance, parser)
# Parser returns (value to store, None) or (None, error_message)
ONBOARDING_STEPS = [
    (1, "What are your 90-day goals? (You can list 2–3 things you want to achieve.)", "goals_90_day", "text"),
    (2, "Daily targets: How many hours of sleep do you aim for? Any fitness or work focus?", "daily_targets_sleep", "daily_targets"),  # we'll store sleep as int, rest in text fields
    (3, "What time do you want to wake up? (e.g. 6:30 or 6am)", "wake_time", "time"),
    (4, "What time do you aim to be in bed? (e.g. 22:30 or 10:30pm)", "sleep_target", "time"),
    (5, "Work schedule: What time do you start and end work? (e.g. 9am - 5pm)", "work_start_time", "work_times"),
    (6, "Where do you live and where do you work? (Home address, then work address — we use this for commute alerts.)", "home_address", "addresses"),
    (7, "Roughly when do you eat breakfast, lunch, dinner? And which day do you usually do market/shopping? (e.g. Saturday)", "meal_times", "meal_market"),
    (8, "Which days do you go to the gym or work out? (e.g. Mon Wed Fri)", "gym_days", "gym_days"),
    (9, "Backup contact: Who should we call/SMS if you don't respond to your alarm? Give their phone number (e.g. +234...). Please make sure you've told them first.", "backup_contact_phone", "phone"),
    (10, "Any key relationships you want to stay on top of? (e.g. family, close friends — we'll remind you to reach out.)", "key_relationships", "text"),
    (11, "Diet: any preferences, allergies, or budget per meal? (e.g. no shellfish, 2000 NGN per meal)", "dietary_prefs", "diet"),
    (12, "Who do you want to channel? Name someone you admire — real or fictional (e.g. Harvey Specter, Kobe Bryant). ease will use their voice to motivate you.", "persona_name", "text"),
    (13, "Complete this: \"I am the kind of person who...\" (One sentence. ease will use it when you're about to slip.)", "identity_statement", "text"),
    (14, "Finance: What's your monthly net salary in Naira? And which day of the month do you get paid? (e.g. 500000, 25)", "monthly_salary_ngn", "salary"),
]

TOTAL_STEPS = len(ONBOARDING_STEPS)
FINAL_STEP = ONBOARDING_STEPS[-1][0]


def _parse_time(s: str) -> Optional[time]:
    s = s.strip().lower().replace(" ", "")
    # 6:30, 6am, 18:00, 10:30pm
    m = re.match(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", s)
    if not m:
        m = re.match(r"^(\d{1,2}):(\d{2})$", s.strip())
        if m:
            h, mi = int(m.group(1)), int(m.group(2))
            if 0 <= h <= 23 and 0 <= mi <= 59:
                return time(h, mi)
        return None
    h = int(m.group(1))
    mi = int(m.group(2)) if m.group(2) else 0
    if m.group(3) == "pm" and h < 12:
        h += 12
    elif m.group(3) == "am" and h == 12:
        h = 0
    if 0 <= h <= 23 and 0 <= mi <= 59:
        return time(h, mi)
    return None


def _parse_work_times(s: str) -> tuple[Optional[time], Optional[time]]:
    # "9am - 5pm" or "9:00 - 17:00"
    parts = re.split(r"\s*[-–]\s*", s.strip(), 1)
    if len(parts) != 2:
        return None, None
    start = _parse_time(parts[0].strip())
    end = _parse_time(parts[1].strip())
    return start, end


def _parse_salary(s: str) -> tuple[Optional[float], Optional[int]]:
    # "500000, 25" or "500000 25"
    s = s.strip().replace(",", " ")
    parts = s.split()
    if not parts:
        return None, None
    try:
        salary = float(parts[0].replace(",", ""))
        day = int(parts[1]) if len(parts) > 1 else None
        if day is not None and (day < 1 or day > 28):
            day = None
        return salary, day
    except ValueError:
        return None, None


def get_next_step(profile: Optional[dict]) -> int:
    if not profile:
        return 1
    step = (profile.get("onboarding_step") or 0)
    if step >= FINAL_STEP:
        return FINAL_STEP
    return step + 1 if step > 0 else 1


def get_step_prompt(step: int) -> str:
    for s, prompt, _, _ in ONBOARDING_STEPS:
        if s == step:
            return prompt
    return "You're all set. Send /help to see commands."


def parse_step_response(step: int, text: str) -> tuple[dict[str, Any], Optional[str]]:
    """Return (data to save, error_message). data keys are profile/finance field names."""
    text = (text or "").strip()
    if not text:
        return {}, "Please reply with something."
    for s, _, field, kind in ONBOARDING_STEPS:
        if s != step:
            continue
        if kind == "text":
            return {field: text}, None
        if kind == "time":
            t = _parse_time(text)
            if t is None:
                return {}, "Please send a time like 6:30 or 6am."
            return {field: t.isoformat()}, None
        if kind == "work_times":
            start, end = _parse_work_times(text)
            if start is None or end is None:
                return {}, "Please send start and end like 9am - 5pm."
            return {"work_start_time": start.isoformat(), "work_end_time": end.isoformat()}, None
        if kind == "addresses":
            parts = [p.strip() for p in text.split(";") if p.strip()]
            if len(parts) >= 2:
                return {"home_address": parts[0], "work_address": parts[1]}, None
            if len(parts) == 1:
                return {"home_address": parts[0], "work_address": ""}, None
            return {}, "Please send: Home address; Work address"
        if kind == "meal_market":
            # Store as JSON for now: {"meal_times": "free text", "market_day": 6}
            day = None
            for d, name in [(0, "monday"), (1, "tuesday"), (2, "wednesday"), (3, "thursday"), (4, "friday"), (5, "saturday"), (6, "sunday")]:
                if name in text.lower() or (name[:3] in text.lower()):
                    day = d
                    break
            if day is None and "sat" in text.lower():
                day = 5
            if day is None and "sun" in text.lower():
                day = 6
            return {"meal_times": {"raw": text}, "market_day": day if day is not None else 5}, None
        if kind == "gym_days":
            days = []
            for i, name in enumerate(["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]):
                if name[:3] in text.lower() or name in text.lower():
                    days.append(i)
            return {"gym_days": days if days else [0, 2, 4]}, None  # default Mon Wed Fri
        if kind == "phone":
            digits = re.sub(r"\D", "", text)
            if len(digits) >= 10:
                return {field: text.strip(), "backup_contact_consent_at": _now_iso()}, None  # noqa: F821
            return {}, "Please send a valid phone number (e.g. +234...)."
        if kind == "diet":
            return {"dietary_prefs": text}, None
        if kind == "daily_targets":
            # Extract sleep number if present
            sleep = None
            for m in re.finditer(r"\b(\d{1,2})\s*(?:hrs?|hours?)\b", text.lower()):
                sleep = int(m.group(1))
                break
            if sleep is None:
                for m in re.finditer(r"\b(\d{1,2})\b", text):
                    sleep = int(m.group(1))
                    if 4 <= sleep <= 12:
                        break
            return {"daily_targets_sleep": sleep or 7, "daily_targets_fitness": text, "daily_targets_work": text}, None
        if kind == "salary":
            salary, day = _parse_salary(text)
            if salary is None or salary <= 0:
                return {}, "Please send your monthly net salary and pay day (e.g. 500000, 25)."
            return {"finance": {"monthly_salary_ngn": salary, "salary_day": day or 25}}, None
        return {field: text}, None
    return {}, None


def save_step(user_id: str, step: int, data: dict[str, Any]) -> None:
    sb = get_supabase()
    if "finance" in data:
        finance = data.pop("finance")
        from finance import compute_budget_split
        split = compute_budget_split(float(finance.get("monthly_salary_ngn") or 0))
        finance["budget_split_json"] = split
        finance["emergency_fund_target"] = split.get("emergency_fund_target")
        sb.table("finance").upsert({"user_id": user_id, **finance}, on_conflict="user_id").execute()
    profile_data = {k: v for k, v in data.items() if k != "finance"}
    if profile_data:
        profile_data["onboarding_step"] = step
        upsert_profile(user_id, profile_data)


def complete_onboarding(user_id: str) -> None:
    update_user(user_id, {"onboarding_completed_at": _now_iso()})


def get_onboarding_status(profile: Optional[dict], user: dict) -> tuple[bool, int, str]:
    """Returns (completed, current_step, message)."""
    completed = bool(user.get("onboarding_completed_at"))
    if completed:
        return True, FINAL_STEP, "You're all set. Send /help to see commands."
    step = get_next_step(profile)
    prompt = get_step_prompt(step)
    return False, step, prompt
