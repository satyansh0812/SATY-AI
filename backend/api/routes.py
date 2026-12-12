"""REST API endpoints for SATY desktop assistant."""

from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from backend.api.schemas import (
    AutomationActionRequest,
    CalendarEventCreateRequest,
    ChatRequest,
    ConfirmationResolveRequest,
    EmailSendRequest,
    MemoryCreateRequest,
    PCAppActionRequest,
    PCCodeSearchRequest,
    PCDeleteRequest,
    PCFileAskRequest,
    PCFilePathRequest,
    PCFileSearchRequest,
    PCIndexRefreshRequest,
    PCModifyRequest,
    PCMoveRequest,
    PCMultiReadRequest,
    PCOpenRequest,
    PCProjectSearchRequest,
    ReminderCreateRequest,
    RuntimeSettingsUpdate,
    TTSRequest,
    VolumeRequest,
)
from backend.automation.application_control import (
    check_application_running,
    discover_installed_applications,
    launch_application,
    list_running_applications,
    request_close_application,
    resolve_application,
    switch_to_application,
)
from backend.automation.applications import (
    list_supported_apps,
    open_application,
    open_folder,
    read_selected_file,
)
from backend.automation.browser import open_website, search_google, search_youtube
from backend.automation.file_search import get_file_search_index
from backend.automation.filesystem import (
    explain_source_code,
    find_recent_files,
    get_file_metadata,
    list_drives,
    list_folder,
    open_folder_in_explorer,
    read_file_content,
    read_multiple_files,
    request_delete_file,
    request_modify_file,
    request_move_or_rename,
    smart_open_file,
    summarize_extracted_content,
)
from backend.automation.permissions import get_pc_history, get_read_only_status
from backend.automation.system_control import (
    get_system_telemetry,
    get_volume_status,
    request_screenshot_confirmation,
    set_mute,
    set_volume,
)
from backend.automation.windows_control import (
    get_full_system_status,
    open_windows_utility,
    request_power_action,
)
from backend.core.assistant import SatyAssistant
from backend.core.brain import LLMConfigOverride
from backend.integrations.briefing import generate_daily_briefing
from backend.integrations.email_client import (
    email_status,
    fetch_recent_emails,
    request_send_email_confirmation,
)
from backend.integrations.news import get_top_news
from backend.integrations.weather import get_weather
from backend.utils.security import SecurityViolationError
from backend.vision.image_analysis import analyze_image_with_saty
from backend.voice.speech_to_text import list_audio_input_devices
from backend.voice.text_to_speech import TextToSpeechEngine


def build_api_router(assistant: SatyAssistant) -> APIRouter:
    router = APIRouter(prefix="/api")

    # ------------------------------------------------------------------
    # Health & Telemetry
    # ------------------------------------------------------------------
    @router.get("/health")
    async def health():
        s = assistant.settings
        return {
            "ok": True,
            "name": s.saty_name,
            "creator": s.saty_creator,
            "wake_word": s.saty_wake_word,
            "emergency_stopped": assistant.security.emergency_stopped,
            "llm_configured": assistant.brain.is_configured(),
            "llm_provider": s.llm_provider,
            "llm_model": s.llm_model,
            "stt": assistant.stt.capabilities(),
            "tts_engine": s.tts_engine,
            "tts_voice": s.tts_voice,
            "webcam": assistant.webcam.status(),
        }

    @router.get("/telemetry")
    async def telemetry():
        return {
            "telemetry": get_system_telemetry(),
            "volume": get_volume_status(),
            "webcam": assistant.webcam.status(),
            "emergency_stopped": assistant.security.emergency_stopped,
        }

    # ------------------------------------------------------------------
    # Chat & Conversations
    # ------------------------------------------------------------------
    @router.post("/chat")
    async def chat(req: ChatRequest):
        try:
            override = None
            if req.llm_override:
                override = LLMConfigOverride(
                    provider=req.llm_override.provider,
                    model=req.llm_override.model,
                    base_url=req.llm_override.base_url,
                    temperature=req.llm_override.temperature,
                )
            return await assistant.process_message(
                raw_text=req.message,
                conversation_id=req.conversation_id,
                speak=req.speak,
                llm_override=override,
                voice_override=req.voice,
                is_voice=req.is_voice,
            )
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.get("/conversations")
    async def list_conversations():
        return {"conversations": assistant.memory.list_conversations()}

    @router.get("/conversations/{conv_id}")
    async def get_conversation(conv_id: str):
        conv = assistant.memory.get_conversation(conv_id)
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {"conversation": conv, "messages": assistant.memory.get_messages(conv_id)}

    @router.delete("/conversations/{conv_id}")
    async def delete_conversation(conv_id: str):
        deleted = assistant.memory.delete_conversation(conv_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {"ok": True}

    # ------------------------------------------------------------------
    # Persistent Memories
    # ------------------------------------------------------------------
    @router.get("/memories")
    async def list_memories(category: str | None = None):
        return {"memories": assistant.memory.list_memories(category=category)}

    @router.post("/memories")
    async def create_memory(req: MemoryCreateRequest):
        item = assistant.memory.save_memory(
            key=req.key,
            value=req.value,
            category=req.category,
            source="user_approved",
        )
        return {"ok": True, "memory": item}

    @router.delete("/memories/{memory_id}")
    async def delete_memory(memory_id: int):
        deleted = assistant.memory.delete_memory(memory_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Memory not found.")
        return {"ok": True}

    # ------------------------------------------------------------------
    # Security Confirmations & Emergency Stop
    # ------------------------------------------------------------------
    @router.get("/confirmations")
    async def list_confirmations():
        return {"confirmations": assistant.security.list_pending()}

    @router.post("/confirmations/{confirmation_id}")
    async def resolve_confirmation(confirmation_id: str, req: ConfirmationResolveRequest):
        try:
            return assistant.execute_confirmation(confirmation_id, approved=req.approved)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/emergency-stop")
    async def emergency_stop():
        assistant.security.trigger_emergency_stop("Activated via REST API")
        assistant.webcam.deactivate()
        return {"ok": True, "emergency_stopped": True}

    @router.post("/emergency-stop/reset")
    async def emergency_stop_reset():
        assistant.security.reset_emergency_stop()
        return {"ok": True, "emergency_stopped": False}

    # ------------------------------------------------------------------
    # Automation
    # ------------------------------------------------------------------
    @router.get("/automation/apps")
    async def supported_apps():
        return {"apps": list_supported_apps()}

    @router.post("/automation/volume")
    async def control_volume(req: VolumeRequest):
        try:
            if req.muted is not None:
                return set_mute(req.muted)
            if req.level is not None:
                return set_volume(req.level)
            return get_volume_status()
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/automation/execute")
    async def run_automation(req: AutomationActionRequest):
        try:
            action = req.action.strip().lower()
            if action == "open_app":
                return open_application(req.target)
            if action == "open_website":
                return open_website(req.target)
            if action == "search_google":
                return search_google(req.target)
            if action == "search_youtube":
                return search_youtube(req.target)
            if action == "open_folder":
                return open_folder(req.target)
            if action == "read_file":
                return read_selected_file(req.target)
            if action == "screenshot":
                return request_screenshot_confirmation()
            raise HTTPException(status_code=400, detail=f"Unsupported automation action: {req.action}")
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    # ------------------------------------------------------------------
    # Full PC Access & Windows Control Module
    # ------------------------------------------------------------------
    @router.get("/pc/overview")
    async def pc_overview():
        try:
            status = get_full_system_status()
            history = get_pc_history()
            idx = get_file_search_index()
            return {
                "ok": True,
                "drives": status["drives"],
                "telemetry": status["telemetry"],
                "volume": status["volume"],
                "running_apps": list_running_applications(limit=25),
                "recently_accessed": history.get_recently_accessed(limit=15),
                "recent_actions": history.get_recent_actions(limit=20),
                "pending_confirmations": assistant.security.list_pending(),
                "index_stats": idx.stats(),
                "index_progress": idx.get_progress(),
                "read_only": get_read_only_status(),
            }
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.get("/pc/read-only-status")
    async def pc_read_only_status():
        return get_read_only_status()

    @router.get("/pc/index/progress")
    async def pc_index_progress():
        return get_file_search_index().get_progress()

    @router.get("/pc/drives")
    async def pc_drives():
        try:
            return {"ok": True, "drives": list_drives()}
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.get("/pc/folder")
    async def pc_list_folder(path: str = "documents", recursive: bool = False):
        try:
            return list_folder(path, recursive=recursive)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.get("/pc/file/metadata")
    async def pc_file_metadata(path: str):
        try:
            return get_file_metadata(path)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.get("/pc/file/read")
    async def pc_read_file(path: str):
        try:
            return read_file_content(path)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.get("/pc/recent")
    async def pc_recent_files(days: int = 14, category: str | None = None, extension: str | None = None):
        try:
            return {"ok": True, "files": find_recent_files(days=days, category=category, extension=extension)}
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/pc/search")
    async def pc_search_files(req: PCFileSearchRequest):
        try:
            idx = get_file_search_index()
            return idx.search_files(
                query=req.query,
                extension=req.extension,
                category=req.category,
                folder_hint=req.folder_hint,
                only_dirs=req.only_dirs,
                content_keywords=req.content_keywords,
                sort_by_recent=req.sort_by_recent,
                limit=req.limit,
            )
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/pc/projects")
    async def pc_find_projects(req: PCProjectSearchRequest):
        try:
            return get_file_search_index().find_projects(query=req.query, limit=req.limit)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/pc/index/refresh")
    async def pc_refresh_index(req: PCIndexRefreshRequest | None = None):
        try:
            drives = req.drives if req else None
            return get_file_search_index().refresh_index(drives=drives)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/pc/file/summarize")
    async def pc_summarize_file(req: PCFilePathRequest):
        try:
            res = read_file_content(req.path)
            return {"ok": res.get("ok", False), "summary": summarize_extracted_content(res), "file": res}
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.post("/pc/file/explain")
    async def pc_explain_code(req: PCFilePathRequest):
        try:
            res = read_file_content(req.path)
            return {"ok": res.get("ok", False), "explanation": explain_source_code(res), "file": res}
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.post("/pc/files/read-multiple")
    async def pc_read_multiple(req: PCMultiReadRequest):
        try:
            return read_multiple_files(req.paths)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/pc/code/search")
    async def pc_search_code(req: PCCodeSearchRequest):
        try:
            return get_file_search_index().search_code_symbol(
                symbol=req.symbol, extension=req.extension, folder_hint=req.folder_hint
            )
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/pc/file/ask")
    async def pc_ask_about_file(req: PCFileAskRequest):
        try:
            res = read_file_content(req.path)
            if not res.get("ok"):
                return res
            if res.get("ocr_required"):
                return {"ok": False, "ocr_required": True, "answer": res["message"]}
            content = res.get("content") or ""
            if assistant.brain.is_configured():
                ans = await assistant.brain.generate_reply(
                    user_message=f"Answer the question strictly using this extracted file content from {res['name']}:\n\n{content[:12000]}\n\nQuestion: {req.question}",
                    history=[],
                )
            else:
                # Grounded local keyword matching over actual file lines
                q_tokens = [t.lower() for t in req.question.split() if len(t) > 2]
                lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
                scored = sorted(
                    ((sum(1 for t in q_tokens if t in ln.lower()), ln) for ln in lines),
                    key=lambda x: x[0],
                    reverse=True,
                )
                hits = [ln for score, ln in scored[:5] if score > 0]
                ans = (
                    f"Relevant excerpts from `{res['name']}`:\n" + "\n".join(f"- {h}" for h in hits)
                    if hits
                    else f"No direct lines matching '{req.question}' were found in `{res['name']}`."
                )
            return {"ok": True, "path": res["path"], "answer": ans}
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.post("/pc/open")
    async def pc_open_target(req: PCOpenRequest):
        try:
            if req.app_name:
                app_res = resolve_application(req.app_name)
                if not app_res.get("ok"):
                    return app_res
                return smart_open_file(req.path, app_exe=app_res["target"], app_label=app_res["name"], intent=req.intent)
            return smart_open_file(req.path, intent=req.intent)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.get("/pc/apps/installed")
    async def pc_installed_apps():
        return {"ok": True, "apps": discover_installed_applications()}

    @router.get("/pc/apps/running")
    async def pc_running_apps():
        try:
            return {"ok": True, "apps": list_running_applications(limit=40)}
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/pc/apps/launch")
    async def pc_launch_app(req: PCAppActionRequest):
        try:
            return launch_application(req.app_name, file_or_folder=req.file_or_folder)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/pc/apps/switch")
    async def pc_switch_app(req: PCAppActionRequest):
        try:
            return switch_to_application(req.app_name)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/pc/apps/close")
    async def pc_close_app(req: PCAppActionRequest):
        try:
            return request_close_application(req.app_name)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.get("/pc/apps/check")
    async def pc_check_app(app_name: str):
        try:
            return check_application_running(app_name)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/pc/file/delete")
    async def pc_delete_file(req: PCDeleteRequest):
        try:
            return request_delete_file(req.path)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.post("/pc/file/move")
    async def pc_move_file(req: PCMoveRequest):
        try:
            return request_move_or_rename(req.src_path, req.dst_path)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.post("/pc/file/modify")
    async def pc_modify_file(req: PCModifyRequest):
        try:
            return request_modify_file(req.path, req.content, req.mode)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/pc/utility/{utility_name}")
    async def pc_open_utility(utility_name: str):
        try:
            return open_windows_utility(utility_name)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/pc/power/{action}")
    async def pc_power_action(action: str):
        try:
            return request_power_action(action)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    # ------------------------------------------------------------------
    # Voice (STT / TTS)
    # ------------------------------------------------------------------
    @router.post("/voice/stt")
    async def transcribe_audio(file: UploadFile = File(...)):
        audio_bytes = await file.read()
        return assistant.stt.transcribe_wav_bytes(audio_bytes)

    @router.post("/voice/tts")
    async def synthesize_speech(req: TTSRequest):
        return await assistant.tts.synthesize_mp3(req.text, voice=req.voice, rate=req.rate)

    @router.get("/voice/voices")
    async def list_voices():
        return {"voices": TextToSpeechEngine.RECOMMENDED_VOICES, "current": assistant.settings.tts_voice}

    @router.get("/voice/devices")
    async def voice_devices():
        return {
            "microphones": list_audio_input_devices(),
            "stt": assistant.stt.capabilities(),
            "tts_engine": assistant.settings.tts_engine,
            "tts_voice": assistant.settings.tts_voice,
        }

    # ------------------------------------------------------------------
    # Vision (Permission-gated Webcam & Image Analysis)
    # ------------------------------------------------------------------
    @router.get("/vision/webcam/status")
    async def webcam_status():
        return assistant.webcam.status()

    @router.post("/vision/webcam/activate")
    async def webcam_activate(explicit_permission: bool = False):
        try:
            return assistant.webcam.activate(explicit_permission=explicit_permission)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/vision/webcam/deactivate")
    async def webcam_deactivate():
        return assistant.webcam.deactivate()

    @router.post("/vision/webcam/capture")
    async def webcam_capture(prompt: str = "Describe what you see through the webcam."):
        try:
            frame = assistant.webcam.capture_frame(save=True)
            if not frame.get("ok"):
                return frame
            analysis = await analyze_image_with_saty(
                image_bytes=frame["image_bytes"],
                prompt=prompt,
                mime_type="image/jpeg",
                brain=assistant.brain,
            )
            return {
                "ok": True,
                "image_base64": frame["image_base64"],
                "saved_path": frame.get("saved_path"),
                "analysis": analysis,
            }
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    @router.post("/vision/analyze")
    async def analyze_uploaded_image(
        file: UploadFile = File(...),
        prompt: str = Form(default="Describe what you see in this image and note key details."),
        conversation_id: str | None = Form(default=None),
    ):
        try:
            raw = await file.read()
            if len(raw) > 10 * 1024 * 1024:
                raise HTTPException(status_code=413, detail="Image exceeds 10 MB limit.")
            mime = file.content_type or "image/jpeg"
            return await assistant.process_message(
                raw_text=prompt,
                conversation_id=conversation_id,
                speak=False,
                image_bytes=raw,
                image_mime=mime,
            )
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    # ------------------------------------------------------------------
    # Personal Assistant Integrations
    # ------------------------------------------------------------------
    @router.get("/integrations/weather")
    async def weather(city: str | None = None):
        return await get_weather(city=city)

    @router.get("/integrations/news")
    async def news(limit: int = 5):
        return await get_top_news(limit=max(1, min(15, limit)))

    @router.get("/integrations/briefing")
    async def briefing():
        return await generate_daily_briefing(assistant.schedule)

    @router.get("/integrations/reminders")
    async def list_reminders(include_completed: bool = False):
        return {"reminders": assistant.schedule.list_reminders(include_completed=include_completed)}

    @router.post("/integrations/reminders")
    async def create_reminder(req: ReminderCreateRequest):
        return {"ok": True, "reminder": assistant.schedule.add_reminder(req.title, req.due_at, req.notes)}

    @router.patch("/integrations/reminders/{reminder_id}")
    async def toggle_reminder(reminder_id: int, completed: bool = True):
        ok = assistant.schedule.complete_reminder(reminder_id, completed=completed)
        if not ok:
            raise HTTPException(status_code=404, detail="Reminder not found.")
        return {"ok": True}

    @router.delete("/integrations/reminders/{reminder_id}")
    async def delete_reminder(reminder_id: int):
        ok = assistant.schedule.delete_reminder(reminder_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Reminder not found.")
        return {"ok": True}

    @router.get("/integrations/events")
    async def list_events():
        return {"events": assistant.schedule.list_events()}

    @router.post("/integrations/events")
    async def create_event(req: CalendarEventCreateRequest):
        return {
            "ok": True,
            "event": assistant.schedule.add_event(
                req.title, req.start_time, req.end_time, req.location, req.notes
            ),
        }

    @router.delete("/integrations/events/{event_id}")
    async def delete_event(event_id: int):
        ok = assistant.schedule.delete_event(event_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Event not found.")
        return {"ok": True}

    @router.get("/integrations/email/status")
    async def get_email_status():
        return email_status()

    @router.get("/integrations/email/inbox")
    async def get_email_inbox(limit: int = 5):
        return fetch_recent_emails(limit=max(1, min(20, limit)))

    @router.post("/integrations/email/send")
    async def request_email_send(req: EmailSendRequest):
        try:
            return request_send_email_confirmation(req.to, req.subject, req.body)
        except SecurityViolationError as exc:
            raise HTTPException(status_code=403, detail=str(exc))

    # ------------------------------------------------------------------
    # Runtime Settings (never exposes secret values)
    # ------------------------------------------------------------------
    @router.get("/settings")
    async def get_runtime_settings():
        s = assistant.settings
        return {
            "saty_name": s.saty_name,
            "saty_creator": s.saty_creator,
            "saty_wake_word": s.saty_wake_word,
            "llm_provider": s.llm_provider,
            "llm_model": s.llm_model,
            "llm_base_url": s.llm_base_url,
            "llm_temperature": s.llm_temperature,
            "api_key_configured": bool(s.llm_api_key),
            "tts_voice": s.tts_voice,
            "tts_rate": s.tts_rate,
            "weather_city": s.weather_city,
            "saty_require_confirmation": s.saty_require_confirmation,
            "allowed_directories": [str(p) for p in s.allowed_directories],
        }

    @router.patch("/settings")
    async def update_runtime_settings(req: RuntimeSettingsUpdate):
        s = assistant.settings
        if req.llm_provider is not None:
            s.llm_provider = req.llm_provider.strip().lower()
        if req.llm_model is not None:
            s.llm_model = req.llm_model.strip()
        if req.llm_base_url is not None:
            s.llm_base_url = req.llm_base_url.strip()
        if req.llm_temperature is not None:
            s.llm_temperature = req.llm_temperature
        if req.tts_voice is not None:
            s.tts_voice = req.tts_voice.strip()
        if req.tts_rate is not None:
            s.tts_rate = req.tts_rate.strip()
        if req.saty_wake_word is not None:
            s.saty_wake_word = req.saty_wake_word.strip().lower()
            assistant.wake_word = assistant.wake_word.__class__(primary_wake_word=s.saty_wake_word)
        if req.weather_city is not None:
            s.weather_city = req.weather_city.strip()
        return {"ok": True, "settings": await get_runtime_settings()}

    return router
