"""Central SATY Assistant Orchestrator coordinating Brain, Memory, Voice, Automation, Vision, and Integrations."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Optional

from backend.automation.application_control import execute_close_application
from backend.automation.applications import (
    APP_CATALOG,
    execute_approved_command,
    open_application,
    open_folder,
    read_selected_file,
    request_approved_command,
)
from backend.automation.browser import open_website, search_google, search_youtube
from backend.automation.intent_router import PCIntentRouter, TOOL_DEFINITIONS, execute_tool
from backend.automation.permissions import assert_read_only_allowed, get_pc_history
from backend.automation.system_control import (
    capture_screenshot,
    get_system_telemetry,
    get_volume_status,
    request_screenshot_confirmation,
    set_mute,
    set_volume,
)
from backend.automation.windows_control import execute_power_action
from backend.config import get_settings
from backend.core.brain import AIBrain, LLMConfigOverride
from backend.core.memory import MemoryManager
from backend.core.personality import SIGNATURE_RESPONSE, get_time_greeting
from backend.database.sqlite_db import SQLiteDatabase
from backend.integrations.briefing import generate_daily_briefing
from backend.integrations.calendar_reminders import AssistantScheduleManager
from backend.integrations.email_client import (
    execute_send_email,
    fetch_recent_emails,
    request_send_email_confirmation,
)
from backend.integrations.news import get_top_news
from backend.integrations.weather import get_weather
from backend.utils.audit_log import log_audit_event
from backend.utils.security import SecurityViolationError, get_security_manager
from backend.vision.camera import get_webcam_manager
from backend.vision.image_analysis import analyze_image_with_saty
from backend.voice.speech_to_text import SpeechToTextEngine
from backend.voice.text_to_speech import TextToSpeechEngine
from backend.voice.wake_word import VoiceCommandDeduplicator, WakeWordDetector

StreamCallback = Callable[[str], Awaitable[None]]


class SatyAssistant:
    """High-level coordinator for SATY's capabilities and safety gates."""

    def __init__(self, db: Optional[SQLiteDatabase] = None) -> None:
        self.settings = get_settings()
        self.db = db or SQLiteDatabase()
        self.memory = MemoryManager(self.db)
        self.schedule = AssistantScheduleManager(self.db)
        self.brain = AIBrain(self.settings)
        self.wake_word = WakeWordDetector()
        self.voice_dedup = VoiceCommandDeduplicator(cooldown_seconds=3.0)
        self.stt = SpeechToTextEngine()
        self.tts = TextToSpeechEngine()
        self.security = get_security_manager()
        self.webcam = get_webcam_manager()
        self.pc_router = PCIntentRouter()

    async def process_message(
        self,
        raw_text: str,
        conversation_id: Optional[str] = None,
        speak: bool = True,
        image_bytes: Optional[bytes] = None,
        image_mime: str = "image/jpeg",
        llm_override: Optional[LLMConfigOverride] = None,
        on_token: Optional[StreamCallback] = None,
        voice_override: Optional[str] = None,
        is_voice: bool = False,
    ) -> Dict[str, Any]:
        """Process a user prompt or voice transcript end-to-end."""
        self.security.assert_active()
        cleaned = self.security.sanitize_user_text(raw_text)
        if not cleaned and not image_bytes:
            return {"ok": False, "reply": "I didn't catch anything, Sir.", "state": "idle"}

        if is_voice and self.voice_dedup.is_duplicate(conversation_id or "default", cleaned):
            return {
                "ok": True,
                "duplicate_ignored": True,
                "conversation_id": conversation_id,
                "reply": "",
                "audio": None,
                "action_result": {"type": "duplicate_ignored"},
            }

        # Strip wake phrase if present (e.g. "Hey SATY, good morning")
        wake_match = self.wake_word.detect(cleaned)
        user_command = wake_match.remainder if wake_match.detected else cleaned
        if wake_match.detected and not user_command and not image_bytes:
            reply = f"{SIGNATURE_RESPONSE} How may I assist you?"
            cid = self.memory.ensure_conversation(conversation_id, default_title="Voice Session")
            self.memory.add_message(cid, "user", cleaned)
            self.memory.add_message(cid, "assistant", reply)
            audio = await self.tts.synthesize_mp3(reply, voice=voice_override) if speak else None
            return {
                "ok": True,
                "conversation_id": cid,
                "reply": reply,
                "wake_detected": True,
                "audio": audio,
                "action_result": None,
            }

        effective_text = user_command or "Analyze this image."
        cid = self.memory.ensure_conversation(
            conversation_id,
            default_title=effective_text[:48] or "SATY Session",
        )
        # Rename auto-created title if it's the first message
        existing_msgs = self.memory.get_messages(cid, limit=2)
        if not existing_msgs and effective_text:
            self.memory.update_conversation_title(cid, effective_text[:52])

        self.memory.add_message(cid, "user", cleaned)

        action_result: Optional[Dict[str, Any]] = None
        reply_text: Optional[str] = None

        if image_bytes:
            analysis = await analyze_image_with_saty(
                image_bytes=image_bytes,
                prompt=effective_text,
                mime_type=image_mime,
                brain=self.brain,
                override=llm_override,
            )
            action_result = {"type": "image_analysis", "data": analysis}
            reply_text = analysis.get("analysis") or analysis.get("error") or "Image analyzed."
        else:
            routed = await self._try_route_intent(effective_text)
            if routed is not None:
                reply_text = routed["reply"]
                action_result = routed.get("action_result")

        if reply_text is None:
            history = [
                {"role": m["role"], "content": m["content"]}
                for m in self.memory.get_messages(cid, limit=20)[:-1]
            ]
            memories = self.memory.search_relevant_memories(effective_text, limit=10)

            cfg = self.brain.resolve_config(llm_override)
            if self.brain.is_configured(llm_override) and cfg["provider"] not in ("anthropic", "gemini"):
                tool_out = await self.brain.generate_with_tools(
                    user_message=effective_text,
                    history=history,
                    tools=TOOL_DEFINITIONS,
                    tool_executor=execute_tool,
                    memories=memories,
                    override=llm_override,
                )
                reply_text = tool_out["reply"] or SIGNATURE_RESPONSE
                if tool_out.get("tool_results"):
                    action_result = {"type": "tool_calls", "data": tool_out["tool_results"]}
                    for tr in tool_out["tool_results"]:
                        res_data = tr.get("result") or {}
                        if res_data.get("requires_confirmation"):
                            action_result = {"type": "confirmation_required", "data": res_data}
                            break
                if on_token is not None:
                    await on_token(reply_text)
            else:
                chunks: list[str] = []
                async for token in self.brain.stream_reply(
                    user_message=effective_text,
                    history=history,
                    memories=memories,
                    override=llm_override,
                ):
                    chunks.append(token)
                    if on_token is not None:
                        await on_token(token)
                reply_text = "".join(chunks).strip() or SIGNATURE_RESPONSE
        elif on_token is not None:
            await on_token(reply_text)

        self.memory.add_message(
            cid,
            "assistant",
            reply_text,
            metadata={"action_result": action_result} if action_result else {},
        )

        audio = await self.tts.synthesize_mp3(reply_text, voice=voice_override) if speak else None
        return {
            "ok": True,
            "conversation_id": cid,
            "reply": reply_text,
            "wake_detected": wake_match.detected,
            "audio": audio,
            "action_result": action_result,
        }

    async def _try_route_intent(self, text: str) -> Optional[Dict[str, Any]]:
        """Match safe, deterministic desktop automation & assistant intents."""
        lower = text.strip().lower()

        # 1. Exact/clear greetings (handle "Hey SATY, good morning" warmly & briskly)
        if re.fullmatch(r"(good morning|good afternoon|good evening|hello|hi|hey)( saty)?[!.]*", lower):
            return {
                "reply": f"{get_time_greeting()} {SIGNATURE_RESPONSE}",
                "action_result": {"type": "greeting"},
            }

        # 2. Memory save command: "remember that ..." or "remember my <k> is <v>"
        mem_match = re.match(r"^(?:please\s+)?remember\s+(?:that\s+)?(.+)$", text.strip(), re.IGNORECASE)
        if mem_match:
            fact = mem_match.group(1).strip()
            kv = re.match(r"^(?:my\s+)?([^=]{2,50}?)\s+(?:is|are|=)\s+(.+)$", fact, re.IGNORECASE)
            if kv:
                saved = self.memory.save_memory(key=kv.group(1).strip(), value=kv.group(2).strip(), category="preference")
            else:
                saved = self.memory.save_memory(key=fact[:60], value=fact, category="note")
            return {
                "reply": f"Understood, Sir. I have committed '{saved['key']}: {saved['value']}' to persistent memory.",
                "action_result": {"type": "memory_saved", "data": saved},
            }

        # 3. Reminders: "remind me to <task>"
        rem_match = re.match(r"^(?:please\s+)?remind\s+me\s+(?:to\s+)?(.+)$", text.strip(), re.IGNORECASE)
        if rem_match:
            title = rem_match.group(1).strip()
            created = self.schedule.add_reminder(title=title)
            return {
                "reply": f"Reminder logged, Sir: '{created['title']}'.",
                "action_result": {"type": "reminder_created", "data": created},
            }

        if any(p in lower for p in ("list reminders", "my reminders", "show reminders")):
            rems = self.schedule.list_reminders(include_completed=False)
            if not rems:
                return {"reply": "You have no pending reminders, Sir.", "action_result": {"type": "reminders", "data": []}}
            lines = "; ".join(f"{i+1}. {r['title']}" for i, r in enumerate(rems[:6]))
            return {"reply": f"Pending reminders: {lines}.", "action_result": {"type": "reminders", "data": rems}}

        # 4. Daily briefing
        if any(p in lower for p in ("daily briefing", "morning briefing", "give me a briefing", "briefing")):
            brief = await generate_daily_briefing(self.schedule)
            return {"reply": brief["summary_text"], "action_result": {"type": "briefing", "data": brief}}

        # 5. Weather
        weather_match = re.match(r"^(?:what(?:'s| is) the )?weather(?:\s+in\s+([a-zA-Z\s,.-]+))?\??$", lower)
        if weather_match or "weather forecast" in lower:
            city = weather_match.group(1).strip() if weather_match and weather_match.group(1) else None
            w = await get_weather(city=city)
            if w.get("ok"):
                reply = (
                    f"Current weather in {w['city']}, Sir: {w['temperature_c']}°C, "
                    f"{w['condition']}, feels like {w['feels_like_c']}°C, humidity {w['humidity']}%, wind {w['wind_kmh']} km/h."
                )
            else:
                reply = w.get("error", "Weather service is unavailable right now, Sir.")
            return {"reply": reply, "action_result": {"type": "weather", "data": w}}

        # 6. News
        if any(p in lower for p in ("top news", "latest news", "tech news", "news headlines", "read the news")):
            news = await get_top_news(limit=5)
            if news.get("ok") and news.get("articles"):
                titles = " | ".join(a["title"] for a in news["articles"][:4])
                reply = f"Here are the latest headlines, Sir: {titles}."
            else:
                reply = news.get("error", "News feed is currently unavailable, Sir.")
            return {"reply": reply, "action_result": {"type": "news", "data": news}}

        # 7. Emails
        if any(p in lower for p in ("check email", "check my email", "read emails", "inbox")):
            res = fetch_recent_emails(limit=5)
            if res.get("ok"):
                if not res["emails"]:
                    reply = "Your inbox has no recent messages, Sir."
                else:
                    summary = "; ".join(f"{e['subject']} (from {e['from']})" for e in res["emails"][:3])
                    reply = f"Recent inbox messages: {summary}."
            else:
                reply = res.get("message", "Email is not configured.")
            return {"reply": reply, "action_result": {"type": "email_inbox", "data": res}}

        # 8. System status
        if any(p in lower for p in ("system status", "system info", "system health", "cpu usage", "battery status")):
            t = get_system_telemetry()
            batt_str = (
                f" Battery at {t['battery']['percent']}% ({'charging' if t['battery']['power_plugged'] else 'on battery'})."
                if t.get("battery")
                else ""
            )
            reply = (
                f"System diagnostics for {t['hostname']}, Sir: CPU at {t['cpu_percent']}%, "
                f"Memory at {t['memory_percent']}% ({t['memory_used_gb']}/{t['memory_total_gb']} GB), "
                f"Disk C: at {t['disk_percent']}% ({t['disk_free_gb']} GB free).{batt_str}"
            )
            return {"reply": reply, "action_result": {"type": "telemetry", "data": t}}

        # 9. Volume control
        vol_match = re.search(r"(?:set\s+)?volume\s+(?:to\s+)?(\d{1,3})\s*%?", lower)
        if vol_match:
            res = set_volume(int(vol_match.group(1)))
            return {"reply": res["message"], "action_result": {"type": "volume", "data": res}}
        if lower in ("mute", "mute audio", "mute volume", "mute sound"):
            res = set_mute(True)
            return {"reply": res["message"], "action_result": {"type": "volume", "data": res}}
        if lower in ("unmute", "unmute audio", "unmute volume", "unmute sound"):
            res = set_mute(False)
            return {"reply": res["message"], "action_result": {"type": "volume", "data": res}}

        # 10. Search Google / YouTube
        yt_match = re.match(r"^(?:search\s+youtube\s+(?:for\s+)?|youtube\s+search\s+)(.+)$", text.strip(), re.IGNORECASE)
        if yt_match:
            res = search_youtube(yt_match.group(1))
            return {"reply": res["message"], "action_result": {"type": "browser", "data": res}}

        g_match = re.match(r"^(?:search\s+(?:google\s+)?(?:for\s+)?|google\s+)(.+)$", text.strip(), re.IGNORECASE)
        if g_match:
            res = search_google(g_match.group(1))
            return {"reply": res["message"], "action_result": {"type": "browser", "data": res}}

        # 11. Screenshot / screen analysis (requires explicit confirmation)
        if any(p in lower for p in ("take screenshot", "take a screenshot", "capture screen", "analyze screen", "analyze my screen")):
            res = request_screenshot_confirmation()
            return {"reply": res["message"], "action_result": {"type": "confirmation_required", "data": res}}

        # 12. Webcam activation/deactivation (requires explicit permission)
        if any(p in lower for p in ("enable webcam", "turn on webcam", "activate webcam", "start camera", "open camera")):
            pending = self.security.create_confirmation(
                action_type="activate_webcam",
                description="Activate your laptop webcam via OpenCV.",
                payload={"device_index": 0},
                risk_level="medium",
            )
            return {
                "reply": "Webcam access is disabled by default. Please confirm permission to activate the camera, Sir.",
                "action_result": {
                    "type": "confirmation_required",
                    "data": {"requires_confirmation": True, "confirmation": pending.to_dict()},
                },
            }
        if any(p in lower for p in ("disable webcam", "turn off webcam", "deactivate webcam", "stop camera", "close camera")):
            res = self.webcam.deactivate()
            return {"reply": res["message"], "action_result": {"type": "webcam", "data": res}}

        # 13. Open folder (full PC navigation with protected-path guard)
        folder_match = re.match(r"^open\s+folder\s+(.+)$", text.strip(), re.IGNORECASE)
        if folder_match:
            pc_folder = self.pc_router.route(text)
            if pc_folder is not None:
                return pc_folder
            try:
                res = open_folder(folder_match.group(1))
                return {"reply": res["message"], "action_result": {"type": "folder", "data": res}}
            except (SecurityViolationError, FileNotFoundError) as exc:
                return {"reply": str(exc), "action_result": {"type": "security_notice"}}

        # 14. Read file (supports full PC readable files & PDFs while blocking protected OS/credential stores)
        file_match = re.match(r"^read\s+file\s+(.+)$", text.strip(), re.IGNORECASE)
        if file_match:
            from backend.automation.filesystem import read_file_content

            target_raw = file_match.group(1).strip()
            try:
                if Path(target_raw.strip('"').strip("'")).exists():
                    res = read_file_content(target_raw)
                else:
                    res = read_selected_file(target_raw)
                if res.get("ok"):
                    reply = f"Contents of {res['name']}:\n```\n{res['content'][:1500]}\n```"
                else:
                    reply = res["message"]
                return {"reply": reply, "action_result": {"type": "file_read", "data": res}}
            except (SecurityViolationError, FileNotFoundError) as exc:
                return {"reply": str(exc), "action_result": {"type": "security_notice"}}

        # 15. Open app or website
        open_match = re.match(r"^(?:open|launch)\s+(.+)$", text.strip(), re.IGNORECASE)
        if open_match:
            target = open_match.group(1).strip()
            target_lower = target.lower()
            if target_lower in ("google", "youtube", "github", "gmail", "wikipedia", "reddit") or (
                "." in target_lower
                and not Path(target).suffix.lower() in (".py", ".cpp", ".pdf", ".docx", ".pptx", ".txt", ".md", ".html")
                and any(target_lower.endswith(tld) for tld in (".com", ".org", ".net", ".io", ".ai", ".dev", ".edu"))
            ):
                try:
                    res = open_website(target)
                    return {"reply": res["message"], "action_result": {"type": "browser", "data": res}}
                except SecurityViolationError as exc:
                    return {"reply": str(exc), "action_result": {"type": "security_notice"}}

        # 16. Approved diagnostic commands
        cmd_match = re.match(r"^run\s+(?:command\s+)?(whoami|hostname|ipconfig|systeminfo|python_version)$", lower)
        if cmd_match:
            res = request_approved_command(cmd_match.group(1))
            return {"reply": res["message"], "action_result": {"type": "confirmation_required", "data": res}}

        # 17. Full PC Access & Windows Automation NLU Router
        pc_routed = self.pc_router.route(text)
        if pc_routed is not None:
            return pc_routed

        return None

    def execute_confirmation(self, confirmation_id: str, approved: bool) -> Dict[str, Any]:
        """Resolve and execute a pending user-confirmed sensitive action."""
        item = self.security.resolve_confirmation(confirmation_id, approved=approved)
        if not item:
            return {"ok": False, "message": "Confirmation request not found."}
        if item.status == "expired":
            return {"ok": False, "message": "Confirmation request has expired."}
        if not approved:
            return {"ok": True, "status": "denied", "message": "Action cancelled as requested, Sir."}

        self.security.assert_active()
        action_type = item.action_type
        payload = item.payload

        if action_type == "take_screenshot":
            result = capture_screenshot()
        elif action_type == "run_approved_command":
            result = execute_approved_command(payload["command_key"])
        elif action_type == "open_application":
            result = open_application(payload["app_name"], bypass_confirmation=True)
        elif action_type == "send_email":
            result = execute_send_email(payload["to"], payload["subject"], payload["body"])
        elif action_type == "activate_webcam":
            result = self.webcam.activate(explicit_permission=True, device_index=payload.get("device_index", 0))
        elif action_type in ("delete_file", "move_or_rename_file", "modify_file", "run_code_file"):
            assert_read_only_allowed(action_type, str(payload))
        elif action_type == "close_app":
            result = execute_close_application(payload["process_name"], payload.get("label", ""))
        elif action_type in ("lock_pc", "shutdown_pc", "restart_pc"):
            result = execute_power_action(payload["action"])
        else:
            return {"ok": False, "message": f"Unknown confirmation action type: {action_type}"}

        self.security.mark_executed(confirmation_id)
        log_audit_event("confirmed_action_executed", "success", {"action_type": action_type}, risk_level=item.risk_level)
        return {"ok": bool(result.get("ok", True)), "status": "executed", "result": result}
