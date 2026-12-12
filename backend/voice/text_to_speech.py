"""Text-to-Speech synthesis using Edge TTS with offline Windows SAPI5 (pyttsx3) fallback."""

from __future__ import annotations

import asyncio
import base64
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

from backend.config import get_settings


class TextToSpeechEngine:
    """Synthesizes natural English speech via edge-tts, falling back to offline pyttsx3 WAV."""

    RECOMMENDED_VOICES = [
        {"id": "en-GB-RyanNeural", "label": "Ryan (British Male — JARVIS Style)"},
        {"id": "en-GB-SoniaNeural", "label": "Sonia (British Female)"},
        {"id": "en-US-AndrewNeural", "label": "Andrew (US Male — Warm)"},
        {"id": "en-US-GuyNeural", "label": "Guy (US Male — Crisp)"},
        {"id": "en-US-AriaNeural", "label": "Aria (US Female)"},
    ]

    def __init__(self) -> None:
        self.settings = get_settings()

    @staticmethod
    def clean_for_speech(text: str) -> str:
        """Strip markdown formatting and raw path noise so spoken output sounds natural."""
        cleaned = re.sub(r"```[\s\S]*?```", " code block omitted. ", text)
        cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
        cleaned = re.sub(r"\*\*([^*]+)\*\*", r"\1", cleaned)
        cleaned = re.sub(r"\*([^*]+)\*", r"\1", cleaned)
        cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
        cleaned = re.sub(r"#+ ", "", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned

    def _synthesize_pyttsx3_wav_sync(self, spoken_text: str) -> Optional[bytes]:
        """Offline Windows SAPI5 synthesis via pyttsx3 into SATY's audio_cache directory."""
        try:
            import pyttsx3  # type: ignore

            self.settings.ensure_directories()
            with tempfile.NamedTemporaryFile(
                dir=str(self.settings.audio_cache_dir),
                suffix=".wav",
                delete=False,
            ) as tmp:
                tmp_path = Path(tmp.name)

            try:
                engine = pyttsx3.init()
                engine.setProperty("rate", 178)
                engine.save_to_file(spoken_text[:1800], str(tmp_path))
                engine.runAndWait()
                engine.stop()
                if tmp_path.exists() and tmp_path.stat().st_size > 44:
                    return tmp_path.read_bytes()
                return None
            finally:
                tmp_path.unlink(missing_ok=True)
        except Exception:
            return None

    async def synthesize_mp3(
        self,
        text: str,
        voice: Optional[str] = None,
        rate: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Generate MP3 (Edge TTS) or WAV (offline pyttsx3) base64 payload for browser playback."""
        spoken_text = self.clean_for_speech(text)
        if not spoken_text:
            return {"ok": False, "audio_base64": "", "mime_type": "audio/mpeg", "error": "Empty text."}

        chosen_voice = voice or self.settings.tts_voice
        chosen_rate = rate or self.settings.tts_rate
        engine_pref = self.settings.tts_engine.lower()

        if engine_pref != "pyttsx3":
            try:
                import edge_tts

                communicate = edge_tts.Communicate(spoken_text[:2500], voice=chosen_voice, rate=chosen_rate)
                chunks: list[bytes] = []
                async for chunk in communicate.stream():
                    if chunk.get("type") == "audio" and chunk.get("data"):
                        chunks.append(chunk["data"])

                audio_bytes = b"".join(chunks)
                if audio_bytes:
                    return {
                        "ok": True,
                        "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
                        "mime_type": "audio/mpeg",
                        "voice": chosen_voice,
                        "engine": "edge_tts",
                    }
            except Exception as edge_err:
                # Fall through to offline SAPI5 pyttsx3
                offline_wav = await asyncio.to_thread(self._synthesize_pyttsx3_wav_sync, spoken_text)
                if offline_wav:
                    return {
                        "ok": True,
                        "audio_base64": base64.b64encode(offline_wav).decode("ascii"),
                        "mime_type": "audio/wav",
                        "voice": "Windows SAPI5",
                        "engine": "pyttsx3",
                        "fallback_reason": str(edge_err),
                    }
                return {
                    "ok": False,
                    "audio_base64": "",
                    "mime_type": "audio/mpeg",
                    "voice": chosen_voice,
                    "engine": "browser_fallback",
                    "error": str(edge_err),
                }

        # Explicit pyttsx3 engine mode
        offline_wav = await asyncio.to_thread(self._synthesize_pyttsx3_wav_sync, spoken_text)
        if offline_wav:
            return {
                "ok": True,
                "audio_base64": base64.b64encode(offline_wav).decode("ascii"),
                "mime_type": "audio/wav",
                "voice": "Windows SAPI5",
                "engine": "pyttsx3",
            }
        return {
            "ok": False,
            "audio_base64": "",
            "mime_type": "audio/mpeg",
            "voice": chosen_voice,
            "engine": "browser_fallback",
            "error": "No server TTS engine succeeded; using browser speechSynthesis fallback.",
        }
