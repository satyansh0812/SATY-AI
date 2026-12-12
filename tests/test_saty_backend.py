"""Comprehensive test suite for SATY backend core, security, memory, vision, and API."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.core.assistant import SatyAssistant
from backend.core.memory import MemoryManager
from backend.database.sqlite_db import SQLiteDatabase
from backend.main import create_app
from backend.utils.security import SecurityViolationError, get_security_manager
from backend.vision.camera import WebcamManager
from backend.vision.image_analysis import inspect_image_opencv
from backend.voice.wake_word import WakeWordDetector


@pytest.fixture()
def temp_db(tmp_path: Path) -> SQLiteDatabase:
    return SQLiteDatabase(db_path=tmp_path / "test_saty.db")


@pytest.fixture(autouse=True)
def reset_security_state():
    sec = get_security_manager()
    sec.reset_emergency_stop()
    yield
    sec.reset_emergency_stop()


def test_wake_word_detection():
    detector = WakeWordDetector(primary_wake_word="hey saty")
    m1 = detector.detect("Hey SATY, good morning")
    assert m1.detected is True
    assert m1.remainder == "good morning"

    m2 = detector.detect("hey saty")
    assert m2.detected is True
    assert m2.remainder == ""

    m3 = detector.detect("what is the CPU usage")
    assert m3.detected is False
    assert m3.remainder == "what is the CPU usage"


def test_memory_crud_and_search(temp_db: SQLiteDatabase):
    mem = MemoryManager(temp_db)
    conv = mem.create_conversation("Morning Check")
    mem.add_message(conv["id"], "user", "Hey SATY, good morning")
    mem.add_message(conv["id"], "assistant", "Good morning, Sir. At your service, Sir.")

    msgs = mem.get_messages(conv["id"])
    assert len(msgs) == 2
    assert msgs[0]["role"] == "user"

    saved = mem.save_memory("editor", "VS Code", category="preference")
    assert saved["key"] == "editor"
    hits = mem.search_relevant_memories("What editor do I prefer?")
    assert any(h["key"] == "editor" for h in hits)

    assert mem.delete_memory(saved["id"]) is True
    assert mem.delete_conversation(conv["id"]) is True


def test_security_path_and_emergency_stop():
    sec = get_security_manager()
    safe = sec.validate_safe_path(r"C:\SATY\data")
    assert str(safe).lower().endswith("data")

    with pytest.raises(SecurityViolationError):
        sec.validate_safe_path(r"C:\Windows\System32\drivers\etc\hosts")

    sec.trigger_emergency_stop("Unit test halt")
    with pytest.raises(SecurityViolationError):
        sec.assert_active()
    sec.reset_emergency_stop()
    sec.assert_active()


def test_webcam_permission_gate():
    cam = WebcamManager()
    assert cam.is_enabled is False
    with pytest.raises(SecurityViolationError):
        cam.activate(explicit_permission=False)
    frame_res = cam.capture_frame(save=False)
    assert frame_res["ok"] is False
    deact = cam.deactivate()
    assert deact["enabled"] is False


def test_opencv_image_inspection():
    img = Image.new("RGB", (120, 80), color=(0, 200, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    res = inspect_image_opencv(buf.getvalue())
    assert res["ok"] is True
    assert res["width"] == 120
    assert res["height"] == 80
    assert res["lighting"] in ("dark", "balanced", "bright")


def test_api_endpoints_and_websocket(tmp_path: Path):
    app = create_app()
    # Swap assistant DB to isolated temp SQLite DB for clean testing
    db = SQLiteDatabase(db_path=tmp_path / "api_test.db")
    app.state.assistant.db = db
    app.state.assistant.memory = MemoryManager(db)
    app.state.assistant.schedule.db = db

    with TestClient(app) as client:
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        assert r_health.json()["name"] == "SATY"
        assert r_health.json()["creator"] == "Satyansh"

        r_chat = client.post(
            "/api/chat",
            json={"message": "Hey SATY, good morning", "speak": False},
        )
        assert r_chat.status_code == 200
        body = r_chat.json()
        assert body["ok"] is True
        assert body["wake_detected"] is True
        assert "At your service, Sir." in body["reply"]
        conv_id = body["conversation_id"]

        # Memory via chat command
        r_mem = client.post(
            "/api/chat",
            json={"message": "remember that favorite beverage is espresso", "conversation_id": conv_id, "speak": False},
        )
        assert r_mem.status_code == 200
        memories = client.get("/api/memories").json()["memories"]
        assert any("espresso" in m["value"] for m in memories)

        # Reminders CRUD
        rem = client.post("/api/integrations/reminders", json={"title": "Review SATY telemetry"}).json()["reminder"]
        assert len(client.get("/api/integrations/reminders").json()["reminders"]) == 1
        assert client.delete(f"/api/integrations/reminders/{rem['id']}").status_code == 200

        # Confirmation gate for screenshot
        r_shot = client.post("/api/automation/execute", json={"action": "screenshot", "target": ""})
        assert r_shot.status_code == 200
        shot_json = r_shot.json()
        assert shot_json["requires_confirmation"] is True
        cid = shot_json["confirmation"]["confirmation_id"]
        r_deny = client.post(f"/api/confirmations/{cid}", json={"approved": False})
        assert r_deny.status_code == 200
        assert r_deny.json()["status"] == "denied"

        # Emergency stop enforcement
        assert client.post("/api/emergency-stop").status_code == 200
        assert client.post("/api/chat", json={"message": "hello", "speak": False}).status_code == 403
        assert client.post("/api/emergency-stop/reset").status_code == 200

        # WebSocket check
        with client.websocket_connect("/ws") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "connected"
            ws.send_json({"type": "ping"})
            assert ws.receive_json()["type"] == "pong"
            ws.send_json({"type": "chat", "message": "Hey SATY, system status", "speak": False})
            seen_response = False
            for _ in range(10):
                evt = ws.receive_json()
                if evt["type"] == "response":
                    seen_response = True
                    assert "CPU" in evt["reply"]
                    break
            assert seen_response
