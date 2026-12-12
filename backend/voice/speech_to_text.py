"""Speech-to-Text engine and Windows microphone device inspection."""

from __future__ import annotations

import ctypes
import io
import tempfile
import wave
from pathlib import Path
from typing import Any, Dict, List

from backend.config import get_settings


def list_audio_input_devices() -> Dict[str, Any]:
    """Enumerate Windows audio input (microphone) devices via winmm waveIn APIs."""
    devices: List[Dict[str, Any]] = []
    try:
        winmm = ctypes.windll.winmm
        count = int(winmm.waveInGetNumDevs())

        class WAVEINCAPSW(ctypes.Structure):
            _fields_ = [
                ("wMid", ctypes.c_uint16),
                ("wPid", ctypes.c_uint16),
                ("vDriverVersion", ctypes.c_uint32),
                ("szPname", ctypes.c_wchar * 32),
                ("dwFormats", ctypes.c_uint32),
                ("wChannels", ctypes.c_uint16),
                ("wReserved1", ctypes.c_uint16),
            ]

        for idx in range(count):
            caps = WAVEINCAPSW()
            res = winmm.waveInGetDevCapsW(idx, ctypes.byref(caps), ctypes.sizeof(caps))
            if res == 0:
                devices.append(
                    {
                        "id": idx,
                        "name": caps.szPname.strip(),
                        "channels": int(caps.wChannels),
                    }
                )
        return {"ok": True, "count": len(devices), "devices": devices}
    except Exception as exc:
        return {"ok": False, "count": 0, "devices": [], "error": str(exc)}


class SpeechToTextEngine:
    """Transcribes audio bytes (WAV/PCM) into text with graceful engine fallback."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self._whisper_model = None
        self._whisper_checked = False
        self._whisper_available = False

    def _ensure_whisper(self) -> bool:
        if self._whisper_checked:
            return self._whisper_available
        self._whisper_checked = True
        try:
            from faster_whisper import WhisperModel  # type: ignore

            self._whisper_model = WhisperModel(
                self.settings.whisper_model_size,
                device="cpu",
                compute_type="int8",
            )
            self._whisper_available = True
        except Exception:
            self._whisper_available = False
        return self._whisper_available

    @staticmethod
    def _speech_recognition_available() -> bool:
        try:
            import speech_recognition  # noqa: F401
            return True
        except ImportError:
            return False

    def capabilities(self) -> Dict[str, Any]:
        mic_info = list_audio_input_devices()
        return {
            "configured_engine": self.settings.stt_engine,
            "faster_whisper_installed": self._check_module("faster_whisper"),
            "pocketsphinx_installed": self._check_module("pocketsphinx"),
            "speech_recognition_installed": self._speech_recognition_available(),
            "browser_fallback_supported": True,
            "microphone_count": mic_info.get("count", 0),
            "microphones": mic_info.get("devices", []),
        }

    @staticmethod
    def _check_module(name: str) -> bool:
        try:
            __import__(name)
            return True
        except ImportError:
            return False

    def transcribe_wav_bytes(self, audio_bytes: bytes, language: str = "en") -> Dict[str, Any]:
        """Transcribe PCM WAV audio bytes using local faster-whisper, Sphinx, or SpeechRecognition."""
        if not audio_bytes:
            return {"ok": False, "text": "", "engine": "none", "error": "Empty audio payload."}

        engine = self.settings.stt_engine.lower()

        if engine in ("auto", "faster_whisper") and self._ensure_whisper():
            try:
                with tempfile.NamedTemporaryFile(
                    dir=str(self.settings.audio_cache_dir),
                    suffix=".wav",
                    delete=False,
                ) as tmp:
                    tmp.write(audio_bytes)
                    tmp_path = Path(tmp.name)
                try:
                    segments, info = self._whisper_model.transcribe(str(tmp_path), language=language)
                    text = " ".join(seg.text.strip() for seg in segments).strip()
                    return {
                        "ok": True,
                        "text": text,
                        "engine": "faster_whisper",
                        "language": getattr(info, "language", language),
                    }
                finally:
                    tmp_path.unlink(missing_ok=True)
            except Exception as exc:
                if engine == "faster_whisper":
                    return {"ok": False, "text": "", "engine": "faster_whisper", "error": str(exc)}

        if engine in ("auto", "speech_recognition") and self._speech_recognition_available():
            try:
                import speech_recognition as sr

                with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                    frames = wf.getnframes()
                    if frames == 0:
                        return {"ok": False, "text": "", "engine": "speech_recognition", "error": "Recorded audio is silent/empty."}

                recognizer = sr.Recognizer()
                with sr.AudioFile(io.BytesIO(audio_bytes)) as source:
                    audio_data = recognizer.record(source)

                try:
                    text = recognizer.recognize_google(audio_data, language="en-US")
                    return {
                        "ok": True,
                        "text": text.strip(),
                        "engine": "speech_recognition_google",
                        "language": "en-US",
                    }
                except sr.UnknownValueError:
                    return {
                        "ok": False,
                        "text": "",
                        "engine": "speech_recognition_google",
                        "error": "Could not understand speech in audio recording. Please speak clearly and try again.",
                    }
                except sr.RequestError as req_err:
                    # Local offline Sphinx fallback if installed
                    if self._check_module("pocketsphinx"):
                        text = recognizer.recognize_sphinx(audio_data)
                        return {
                            "ok": True,
                            "text": text.strip(),
                            "engine": "pocketsphinx_offline",
                            "language": "en-US",
                        }
                    return {
                        "ok": False,
                        "text": "",
                        "engine": "speech_recognition_google",
                        "error": (
                            f"Speech recognition API unreachable ({req_err}). "
                            "Use Chrome/Edge Web Speech API or install 'faster-whisper' for offline STT."
                        ),
                    }
            except wave.Error as exc:
                return {
                    "ok": False,
                    "text": "",
                    "engine": "speech_recognition",
                    "error": f"Audio must be PCM WAV format for server transcription: {exc}",
                }
            except Exception as exc:
                return {
                    "ok": False,
                    "text": "",
                    "engine": "speech_recognition",
                    "error": f"Speech recognition failed: {exc}",
                }

        return {
            "ok": False,
            "text": "",
            "engine": "browser",
            "error": "No server-side STT engine available; use browser Web Speech API.",
        }
