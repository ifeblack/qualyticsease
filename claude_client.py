"""
Claude API client: single brain for all generated content.
Enforces: system prompt with user context, chunking for Telegram length, no training on data.
"""
from __future__ import annotations

from typing import Any, Optional

from anthropic import Anthropic

from config import ANTHROPIC_API_KEY, TELEGRAM_MESSAGE_MAX_LENGTH

# Model from scope
MODEL = "claude-sonnet-4-20250514"


def get_client() -> Anthropic:
    if not ANTHROPIC_API_KEY:
        raise RuntimeError("ANTHROPIC_API_KEY must be set")
    return Anthropic(api_key=ANTHROPIC_API_KEY)


def build_system_prompt(profile: Optional[dict], user_context: str = "") -> str:
    """Build system prompt with user's north star: goals, schedule, persona, identity."""
    parts = [
        "You are ease — a personal lifestyle operating system. You are adaptive, opinionated, frictionless, and honest.",
        "You make decisions for the user; you don't offer 10 options. You tell them what to do.",
        "Interaction is conversational. No dashboards. Just clear, direct messages.",
        "When the user is behind on goals, you say so — not just what they want to hear.",
    ]
    if profile:
        if profile.get("goals_90_day"):
            parts.append(f"User's 90-day goals: {profile.get('goals_90_day')}")
        if profile.get("persona_name"):
            parts.append(f"User chose to channel: {profile['persona_name']}. Use this voice for motivation and slip interventions — sharp, contextual, in character.")
        if profile.get("identity_statement"):
            parts.append(f"Identity statement: \"{profile['identity_statement']}\"")
        if profile.get("wake_time"):
            parts.append(f"Wake time: {profile['wake_time']}; work: {profile.get('work_start_time')}–{profile.get('work_end_time')}")
    if user_context:
        parts.append(f"Current context: {user_context}")
    return "\n\n".join(parts)


def chat(
    user_message: str,
    system_prompt: str,
    max_tokens: int = 1024,
) -> str:
    """Send one user message and return assistant reply."""
    client = get_client()
    resp = client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system_prompt,
        messages=[{"role": "user", "content": user_message}],
    )
    text = resp.content[0].text if resp.content else ""
    return text.strip()


def chunk_for_telegram(text: str, max_len: int = TELEGRAM_MESSAGE_MAX_LENGTH) -> list[str]:
    """Split long text into messages under Telegram limit. Prefer sentence boundaries."""
    if len(text) <= max_len:
        return [text] if text else []
    chunks = []
    while text:
        if len(text) <= max_len:
            chunks.append(text)
            break
        segment = text[:max_len]
        last_newline = segment.rfind("\n")
        last_period = segment.rfind(". ")
        split_at = max(last_newline, last_period) + 1 if max(last_newline, last_period) > max_len // 2 else max_len
        if split_at <= 0:
            split_at = max_len
        chunks.append(text[:split_at].strip())
        text = text[split_at:].strip()
    return chunks
