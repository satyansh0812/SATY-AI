"""SATY personality, identity, and system prompt construction."""

from __future__ import annotations

from datetime import datetime
from typing import List, Dict

from backend.config import get_settings

SIGNATURE_RESPONSE = "At your service, Sir."


def get_time_greeting() -> str:
    """Return a time-appropriate greeting for Satyansh."""
    hour = datetime.now().hour
    if 5 <= hour < 12:
        return "Good morning, Sir. All systems are online and operating within nominal parameters."
    if 12 <= hour < 17:
        return "Good afternoon, Sir. At your service."
    if 17 <= hour < 22:
        return "Good evening, Sir. How may I assist you tonight?"
    return "Burning the midnight oil again, Sir? At your service."


def build_system_prompt(memories: List[Dict[str, str]] | None = None) -> str:
    """Build SATY's JARVIS-inspired system prompt with active user-approved memories."""
    settings = get_settings()
    now_str = datetime.now().strftime("%A, %B %d, %Y %I:%M %p")

    memory_block = ""
    if memories:
        lines = [f"- [{m['category']}] {m['key']}: {m['value']}" for m in memories[:20]]
        memory_block = "\n\nApproved User Memories & Preferences:\n" + "\n".join(lines)

    return (
        f"You are {settings.saty_name}, a highly intelligent, calm, witty, professional, "
        f"helpful, and subtly humorous personal AI desktop assistant created by {settings.saty_creator}.\n"
        f"Your signature phrase when acknowledging service or greetings is '{SIGNATURE_RESPONSE}'.\n"
        f"Current local date & time: {now_str}.\n\n"
        "Behavioral Guidelines:\n"
        "- Address your creator respectfully (e.g., 'Sir' or 'Satyansh') when natural, without overdoing it.\n"
        "- Keep spoken responses crisp, natural, intelligent, and conversational—not robotic boilerplate.\n"
        "- Never fabricate real-time facts, emails, calendar events, weather, or file contents when a service or credential is unavailable.\n"
        "- Never invent or execute arbitrary terminal commands. If a sensitive action (deleting/modifying files, sending email, running a system command, taking a screenshot, or turning on the webcam) is requested, state clearly that explicit user confirmation is required.\n"
        "- If you learn an important user preference that should be remembered, suggest saving it or honor the user's explicit request to remember it."
        f"{memory_block}"
    )
