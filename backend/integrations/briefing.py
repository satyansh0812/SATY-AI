"""Daily Briefing aggregator combining greeting, weather, schedule, system health, and news."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict

from backend.automation.system_control import get_system_telemetry
from backend.core.personality import get_time_greeting
from backend.integrations.calendar_reminders import AssistantScheduleManager
from backend.integrations.email_client import email_status
from backend.integrations.news import get_top_news
from backend.integrations.weather import get_weather


async def generate_daily_briefing(schedule: AssistantScheduleManager) -> Dict[str, Any]:
    """Assemble an honest, real-data daily briefing."""
    weather = await get_weather()
    news = await get_top_news(limit=4)
    reminders = schedule.list_reminders(include_completed=False)
    events = schedule.list_events(limit=10)
    telemetry = get_system_telemetry()
    mail_info = email_status()

    lines = [
        get_time_greeting(),
        f"Today is {datetime.now().strftime('%A, %B %d, %Y')}.",
    ]

    if weather.get("ok"):
        lines.append(
            f"Weather in {weather['city']}: {weather['temperature_c']}°C ({weather['condition']}), humidity {weather['humidity']}%."
        )
    else:
        lines.append(f"Weather: Unavailable ({weather.get('error', 'service offline')}).")

    lines.append(
        f"System status: CPU at {telemetry['cpu_percent']}%, RAM at {telemetry['memory_percent']}%, Disk at {telemetry['disk_percent']}%."
    )

    if reminders:
        lines.append(f"You have {len(reminders)} pending reminder(s): " + "; ".join(r["title"] for r in reminders[:3]) + ".")
    else:
        lines.append("You have no pending reminders.")

    if events:
        lines.append(f"Upcoming calendar event(s): " + "; ".join(f"{e['title']} ({e['start_time']})" for e in events[:3]) + ".")

    if news.get("ok") and news.get("articles"):
        top_titles = "; ".join(a["title"] for a in news["articles"][:3])
        lines.append(f"Top headlines: {top_titles}.")
    else:
        lines.append("News feed: Currently unavailable.")

    if not mail_info["configured"]:
        lines.append("Email integration is awaiting credentials in .env.")

    return {
        "summary_text": " ".join(lines),
        "weather": weather,
        "news": news,
        "reminders": reminders,
        "events": events,
        "telemetry": telemetry,
        "email": mail_info,
    }
