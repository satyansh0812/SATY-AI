"""Comprehensive tests for Voice Pipeline, App Launching without LLM, Multi-Format Readers, and Read-Only Security."""

from __future__ import annotations

import csv
import io
import wave
from pathlib import Path

import fitz  # PyMuPDF
import openpyxl
import pytest
from docx import Document
from fastapi.testclient import TestClient
from pptx import Presentation

from backend.automation.application_control import launch_application, resolve_application
from backend.automation.file_search import FileSearchIndex
from backend.automation.filesystem import (
    explain_source_code,
    read_file_content,
    read_multiple_files,
    summarize_extracted_content,
)
from backend.automation.intent_router import PCIntentRouter
from backend.core.assistant import SatyAssistant
from backend.database.sqlite_db import SQLiteDatabase
from backend.main import create_app
from backend.voice.speech_to_text import SpeechToTextEngine, list_audio_input_devices
from backend.voice.text_to_speech import TextToSpeechEngine
from backend.voice.wake_word import VoiceCommandDeduplicator, WakeWordDetector


# ------------------------------------------------------------------
# 1. VOICE TESTS
# ------------------------------------------------------------------
def test_microphone_discovery_and_stt_validation():
    mic_info = list_audio_input_devices()
    assert "devices" in mic_info
    assert isinstance(mic_info["devices"], list)

    stt = SpeechToTextEngine()
    caps = stt.capabilities()
    assert caps["browser_fallback_supported"] is True

    empty = stt.transcribe_wav_bytes(b"")
    assert empty["ok"] is False

    # Valid empty PCM WAV header should cleanly report silent audio rather than crashing
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"")
    silent = stt.transcribe_wav_bytes(buf.getvalue())
    assert silent["ok"] is False


def test_wake_word_and_duplicate_command_prevention():
    det = WakeWordDetector()
    m = det.detect("Hey SATY, open WhatsApp")
    assert m.detected is True
    assert m.remainder == "open WhatsApp"

    # File paths containing 'SATY' must NOT be mangled by wake-word stripping
    m_path = det.detect(r"Delete file C:\SATY\README.md")
    assert m_path.detected is False
    assert m_path.remainder == r"Delete file C:\SATY\README.md"

    dedup = VoiceCommandDeduplicator(cooldown_seconds=5.0)
    assert dedup.is_duplicate("sess1", "Open WhatsApp") is False
    assert dedup.is_duplicate("sess1", "open whatsapp!") is True
    assert dedup.is_duplicate("sess2", "open whatsapp") is False


@pytest.mark.asyncio
async def test_local_voice_commands_without_llm_key(tmp_path: Path, monkeypatch):
    db = SQLiteDatabase(db_path=tmp_path / "voice_no_llm.db")
    assistant = SatyAssistant(db=db)
    assistant.settings.llm_api_key = ""  # Explicitly absent LLM API key!

    # Mock launch_application so we don't pop GUI windows during pytest while verifying exact routing
    launched = []
    monkeypatch.setattr(
        "backend.automation.intent_router.resolve_application",
        lambda name: {"ok": True, "name": "WhatsApp", "target": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App", "launch_kind": "uwp_appid"},
    )
    monkeypatch.setattr(
        "backend.automation.intent_router.launch_application",
        lambda name, file_or_folder=None: launched.append(name) or {"ok": True, "app": "WhatsApp", "message": "Launched WhatsApp, Sir."},
    )

    r1 = await assistant.process_message("Hey SATY, open WhatsApp", speak=False, is_voice=True)
    assert r1["ok"] is True
    assert "Launched WhatsApp" in r1["reply"]
    assert "no cloud/local LLM API key" not in r1["reply"]
    assert launched == ["WhatsApp"]

    # Duplicate voice command immediately after is prevented
    r_dup = await assistant.process_message("Hey SATY, open WhatsApp", speak=False, is_voice=True)
    assert r_dup.get("duplicate_ignored") is True

    # RAM query works without LLM key
    r_ram = await assistant.process_message("Tell me how much RAM is being used", speak=False)
    assert "RAM is at" in r_ram["reply"]


@pytest.mark.asyncio
async def test_tts_playback_and_fallback(monkeypatch):
    tts = TextToSpeechEngine()
    # Test offline fallback path when edge_tts is unavailable
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "edge_tts":
            raise RuntimeError("Simulated offline network")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    res = await tts.synthesize_mp3("At your service, Sir.")
    assert res["engine"] in ("pyttsx3", "browser_fallback")


# ------------------------------------------------------------------
# 2. APPLICATION LAUNCHING & AMBIGUITY TESTS (WITHOUT LLM KEY)
# ------------------------------------------------------------------
def test_app_resolution_whatsapp_chrome_vscode_missing_and_ambiguous(monkeypatch):
    mock_installed = [
        {"name": "WhatsApp", "key": "whatsapp", "launch_target": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App", "launch_kind": "uwp_appid", "source": "windows_start_apps"},
        {"name": "Google Chrome", "key": "google chrome", "launch_target": r"C:\Program Files\Google\Chrome\Application\chrome.exe", "launch_kind": "exe", "source": "registry_app_paths"},
        {"name": "Visual Studio Code", "key": "visual studio code", "launch_target": r"C:\Users\sysy7\AppData\Local\Programs\Microsoft VS Code\Code.exe", "launch_kind": "exe", "source": "start_menu"},
        {"name": "Calculator", "key": "calculator", "launch_target": "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App", "launch_kind": "uwp_appid", "source": "windows_start_apps"},
        {"name": "Python 3.12", "key": "python 3.12", "launch_target": "python312.exe", "launch_kind": "exe", "source": "start_menu"},
        {"name": "Python 3.14", "key": "python 3.14", "launch_target": "python314.exe", "launch_kind": "exe", "source": "start_menu"},
    ]

    wa = resolve_application("WhatsApp", installed_override=mock_installed)
    assert wa["ok"] is True
    assert wa["launch_kind"] == "uwp_appid"

    wa_alias = resolve_application("WA", installed_override=mock_installed)
    assert wa_alias["ok"] is True
    assert wa_alias["name"] == "WhatsApp"

    ch = resolve_application("Chrome", installed_override=mock_installed)
    assert ch["ok"] is True and ch["name"] == "Google Chrome"

    vsc = resolve_application("VS Code", installed_override=mock_installed)
    assert vsc["ok"] is True and vsc["name"] == "Visual Studio Code"

    calc = resolve_application("Calculator", installed_override=mock_installed)
    assert calc["ok"] is True

    amb = resolve_application("Python", installed_override=mock_installed)
    assert amb["ok"] is False and amb["ambiguous"] is True and len(amb["candidates"]) == 2

    missing = launch_application("NonExistentApp999", installed_override=mock_installed)
    assert missing["ok"] is False
    assert "Sir, I couldn't locate NonExistentApp999 on this computer. Would you like me to check whether it is installed?" == missing["message"]


# ------------------------------------------------------------------
# 3. MULTI-FORMAT DOCUMENT READING TESTS
# ------------------------------------------------------------------
def test_read_all_document_formats(tmp_path: Path):
    # TXT
    txt_p = tmp_path / "notes.txt"
    txt_p.write_text("Data Visualization Question Bank\n1. Explain scatter plots.", encoding="utf-8")
    r_txt = read_file_content(str(txt_p))
    assert r_txt["ok"] and "scatter plots" in r_txt["content"]

    # PDF (real text PDF via PyMuPDF)
    pdf_p = tmp_path / "dv_bank.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Data Visualization Questions: Histogram vs Bar Chart.")
    doc.save(str(pdf_p))
    doc.close()
    r_pdf = read_file_content(str(pdf_p))
    assert r_pdf["ok"] and not r_pdf["ocr_required"]
    assert "Histogram" in r_pdf["content"]
    assert "dv_bank.pdf" in summarize_extracted_content(r_pdf)

    # Scanned/Image PDF (empty text layer -> OCR notice)
    scan_pdf = tmp_path / "scanned.pdf"
    doc2 = fitz.open()
    doc2.new_page()
    doc2.save(str(scan_pdf))
    doc2.close()
    r_scan = read_file_content(str(scan_pdf))
    assert r_scan["ok"] and r_scan["ocr_required"] is True
    assert "OCR" in r_scan["message"]

    # DOCX
    docx_p = tmp_path / "syllabus.docx"
    d = Document()
    d.add_paragraph("Unit 3: Dynamic Programming and Greedy Algorithms")
    d.save(str(docx_p))
    r_docx = read_file_content(str(docx_p))
    assert r_docx["ok"] and "Dynamic Programming" in r_docx["content"]

    # PPTX
    pptx_p = tmp_path / "slides.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "TRACE-X Architecture"
    prs.save(str(pptx_p))
    r_pptx = read_file_content(str(pptx_p))
    assert r_pptx["ok"] and "TRACE-X Architecture" in r_pptx["content"]

    # CSV
    csv_p = tmp_path / "metrics.csv"
    with csv_p.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Model", "Accuracy"])
        w.writerow(["SATY-v2", "99.1%"])
    r_csv = read_file_content(str(csv_p))
    assert r_csv["ok"] and "SATY-v2" in r_csv["content"]

    # XLSX
    xlsx_p = tmp_path / "grades.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Subject", "Credits"])
    ws.append(["ADS", 4])
    wb.save(str(xlsx_p))
    r_xlsx = read_file_content(str(xlsx_p))
    assert r_xlsx["ok"] and "ADS" in r_xlsx["content"]

    # Source Code + Explain
    cpp_p = tmp_path / "Program14.cpp"
    cpp_p.write_text("#include <iostream>\nvoid heapify(int a[], int n, int i) {}\nint main() { return 0; }", encoding="utf-8")
    r_cpp = read_file_content(str(cpp_p))
    assert r_cpp["ok"]
    explained = explain_source_code(r_cpp)
    assert "heapify" in explained

    # Multi-file read
    multi = read_multiple_files([str(txt_p), str(csv_p)])
    assert multi["count"] == 2 and all(f["ok"] for f in multi["files"])


def test_drive_selectable_indexing_and_voice_devices_api(tmp_path: Path):
    app = create_app()
    idx = FileSearchIndex(index_db_path=tmp_path / "test_idx.db")
    sample = tmp_path / "hello.txt"
    sample.write_text("hello", encoding="utf-8")
    res = idx.refresh_index(roots=[tmp_path])
    assert res["indexed_count"] >= 1
    assert idx.get_progress()["running"] is False

    with TestClient(app) as client:
        vdev = client.get("/api/voice/devices")
        assert vdev.status_code == 200
        assert "microphones" in vdev.json()
        assert "stt" in vdev.json()

        # Test PCIntentRouter handles delete refusal in chat without LLM key
        chat_del = client.post("/api/chat", json={"message": f"Delete file {sample}", "speak": False})
        assert chat_del.status_code == 200
        assert "Read-Only Security Policy" in chat_del.json()["reply"]
        assert sample.exists()
