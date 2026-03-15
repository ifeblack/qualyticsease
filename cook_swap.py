"""
Cook-or-swap: if arriving home after 8pm, suggest 15-min alternative with similar nutritional value.
"""
from __future__ import annotations

from typing import Optional

from claude_client import build_system_prompt, chat
from db import get_profile


def get_15min_alternative(user_id: str) -> str:
    """Suggest a 15-minute dinner alternative; uses profile dietary prefs."""
    profile = get_profile(user_id)
    prefs = (profile.get("dietary_prefs") or "") + " " + (profile.get("allergies") or "")
    system = build_system_prompt(profile, "User will arrive home late; suggest a quick dinner.")
    prompt = (
        "The user will get home after 8pm and needs a quick dinner. "
        "Suggest one 15-minute meal (or order-in alternative) with similar nutritional value to a normal dinner. "
        "Keep it to 2–3 short lines. Dietary notes: " + (prefs or "none") + "."
    )
    return chat(prompt, system, max_tokens=200).strip()
