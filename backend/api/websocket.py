"""Real-time WebSocket communication channel for SATY UI and voice streaming."""

from __future__ import annotations

import asyncio
import json
from typing import Set

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.automation.system_control import get_system_telemetry, get_volume_status
from backend.core.assistant import SatyAssistant
from backend.core.brain import LLMConfigOverride
from backend.utils.security import SecurityViolationError

ws_router = APIRouter()


class ConnectionManager:
    def __init__(self) -> None:
        self.active: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.active.discard(ws)

    async def send_json(self, ws: WebSocket, payload: dict) -> None:
        await ws.send_text(json.dumps(payload, ensure_ascii=False))

    async def broadcast(self, payload: dict) -> None:
        dead = []
        raw = json.dumps(payload, ensure_ascii=False)
        for ws in list(self.active):
            try:
                await ws.send_text(raw)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.active.discard(ws)


ws_manager = ConnectionManager()


def register_ws_routes(assistant: SatyAssistant) -> APIRouter:
    @ws_router.websocket("/ws")
    async def saty_websocket(websocket: WebSocket) -> None:
        await ws_manager.connect(websocket)
        await ws_manager.send_json(
            websocket,
            {
                "type": "connected",
                "state": "error" if assistant.security.emergency_stopped else "idle",
                "emergency_stopped": assistant.security.emergency_stopped,
                "telemetry": get_system_telemetry(),
                "volume": get_volume_status(),
            },
        )

        async def telemetry_loop() -> None:
            while True:
                await asyncio.sleep(3.0)
                await ws_manager.send_json(
                    websocket,
                    {
                        "type": "telemetry",
                        "telemetry": get_system_telemetry(),
                        "volume": get_volume_status(),
                        "webcam": assistant.webcam.status(),
                    },
                )

        telemetry_task = asyncio.create_task(telemetry_loop())

        try:
            while True:
                raw_msg = await websocket.receive_text()
                try:
                    data = json.loads(raw_msg)
                except json.JSONDecodeError:
                    await ws_manager.send_json(websocket, {"type": "error", "message": "Invalid JSON message."})
                    continue

                msg_type = data.get("type", "")

                if msg_type == "ping":
                    await ws_manager.send_json(websocket, {"type": "pong"})
                    continue

                if msg_type == "state":
                    await ws_manager.send_json(
                        websocket,
                        {"type": "state", "state": data.get("state", "idle")},
                    )
                    continue

                if msg_type == "emergency_stop":
                    assistant.security.trigger_emergency_stop("Emergency stop from WebSocket UI")
                    assistant.webcam.deactivate()
                    await ws_manager.broadcast(
                        {
                            "type": "emergency_stop",
                            "state": "error",
                            "emergency_stopped": True,
                            "message": "Emergency stop activated. All automation halted and webcam released.",
                        }
                    )
                    continue

                if msg_type == "interrupt":
                    await ws_manager.send_json(websocket, {"type": "interrupted", "state": "idle"})
                    continue

                if msg_type == "chat":
                    text = data.get("message", "")
                    conv_id = data.get("conversation_id")
                    speak = bool(data.get("speak", True))
                    is_voice = bool(data.get("is_voice", False))
                    voice = data.get("voice")
                    override_raw = data.get("llm_override") or {}
                    override = LLMConfigOverride(
                        provider=override_raw.get("provider"),
                        model=override_raw.get("model"),
                        base_url=override_raw.get("base_url"),
                        temperature=override_raw.get("temperature"),
                    )

                    await ws_manager.send_json(websocket, {"type": "state", "state": "processing"})

                    async def on_token(tok: str) -> None:
                        await ws_manager.send_json(websocket, {"type": "token", "token": tok})

                    try:
                        result = await assistant.process_message(
                            raw_text=text,
                            conversation_id=conv_id,
                            speak=speak,
                            llm_override=override,
                            on_token=on_token,
                            voice_override=voice,
                            is_voice=is_voice,
                        )
                        if result.get("duplicate_ignored"):
                            await ws_manager.send_json(websocket, {"type": "state", "state": "idle"})
                            continue
                        await ws_manager.send_json(
                            websocket,
                            {
                                "type": "response",
                                "conversation_id": result["conversation_id"],
                                "reply": result["reply"],
                                "wake_detected": result.get("wake_detected", False),
                                "audio": result.get("audio"),
                                "action_result": result.get("action_result"),
                                "pending_confirmations": assistant.security.list_pending(),
                            },
                        )
                    except SecurityViolationError as exc:
                        await ws_manager.send_json(
                            websocket,
                            {"type": "error", "state": "error", "message": str(exc)},
                        )
                    except Exception as exc:
                        await ws_manager.send_json(
                            websocket,
                            {"type": "error", "state": "error", "message": f"Processing error: {exc}"},
                        )
        except WebSocketDisconnect:
            pass
        finally:
            telemetry_task.cancel()
            ws_manager.disconnect(websocket)

    return ws_router
