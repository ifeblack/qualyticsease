"""
Persona: goal-slip intervention — after 3 days missed (e.g. wake), send message in persona voice.
"""
from __future__ import annotations

from claude_client import build_system_prompt, chat
from db import get_profile, get_goals_tracking_last_n_days


def get_slip_intervention_message(user_id: str) -> str:
    """Generate one direct, in-character message for 3-day slip. Not cruel."""
    profile = get_profile(user_id)
    persona = (profile or {}).get("persona_name") or "ease"
    system = build_system_prompt(profile, "User has missed their target three days in a row. One sharp, direct message in the persona voice.")
    prompt = (
        f"Write one short message in the voice of {persona} to someone who has missed their wake target three days running. "
        "Direct and sharp, not cruel. The kind of thing this character would say to get them back on track. One or two sentences only."
    )
    return chat(prompt, system, max_tokens=120).strip()


def should_send_slip(user_id: str) -> bool:
    """True if user has 3 consecutive days of missed wake (all hit=false in last 3 days)."""
    rows = get_goals_tracking_last_n_days(user_id, "wake", 3)
    if len(rows) < 3:
        return False
    return all(r.get("hit") is False for r in rows)
