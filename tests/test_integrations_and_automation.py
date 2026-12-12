"""Additional unit tests for AI Brain, automation safety, schedule, email status, and TTS formatting."""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.automation.applications import open_application, request_approved_command
from backend.automation.browser import validate_http_url
from backend.core.brain import AIBrain, LLMConfigOverride
from backend.database.sqlite_db import SQLiteDatabase
from backend.integrations.calendar_reminders import AssistantScheduleManager
from backend.integrations.email_client import email_status
from backend.utils.security import SecurityViolationError, get_security_manager
from backend.voice.text_to_speech import TextToSpeechEngine


@pytest.fixture(autouse=True)
def reset_security():
    sec = get_security_manager()
    sec.reset_emergency_stop()
    yield
    sec.reset_emergency_stop()


def test_ai_brain_provider_resolution_and_fallback():
    brain = AIBrain()
    cfg = brain.resolve_config(LLMConfigOverride(provider="groq", model="llama-3.3-70b-versatile"))
    assert cfg["provider"] == "groq"
    assert cfg["base_url"] == "https://api.groq.com/openai/v1"

    fallback = brain._local_fallback_reply("Hey SATY, good morning")
    assert "At your service, Sir." in fallback


def test_tts_markdown_cleaning():
    raw = "**System status**: CPU is at `12%`. See [report](https://example.com)."
    cleaned = TextToSpeechEngine.clean_for_speech(raw)
    assert "**" not in cleaned
    assert "`" not in cleaned
    assert "https://example.com" not in cleaned
    assert "System status: CPU is at 12%. See report." == cleaned


def test_browser_url_validation():
    assert validate_http_url("github") == "https://github.com"
    assert validate_http_url("openai.com") == "https://openai.com"
    with pytest.raises(SecurityViolationError):
        validate_http_url("javascript:alert(1)")
    with pytest.raises(SecurityViolationError):
        validate_http_url("file:///C:/Windows/win.ini")


def test_application_and_command_allowlists():
    unknown = open_application("nonexistent_dangerous_binary")
    assert unknown["ok"] is False

    term = open_application("terminal")
    assert term.get("requires_confirmation") is True

    with pytest.raises(SecurityViolationError):
        request_approved_command("del /f /q C:\\*")

    diag = request_approved_command("whoami")
    assert diag.get("requires_confirmation") is True


def test_calendar_and_reminders_persistence(tmp_path: Path):
    db = SQLiteDatabase(db_path=tmp_path / "sched.db")
    sched = AssistantScheduleManager(db)

    rem = sched.add_reminder("Check system logs", due_at="2026-12-06T09:00:00")
    assert rem["completed"] == 0
    assert sched.complete_reminder(rem["id"], True) is True
    assert len(sched.list_reminders(include_completed=False)) == 0
    assert len(sched.list_reminders(include_completed=True)) == 1

    ev = sched.add_event("Architecture Sync", start_time="2026-12-06T10:00:00", location="Desk")
    assert len(sched.list_events()) == 1
    assert sched.delete_event(ev["id"]) is True


def test_email_status_reports_honestly():
    st = email_status()
    assert "missing_env_vars" in st
    assert isinstance(st["configured"], bool)
