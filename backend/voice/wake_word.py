"""Wake-word detection, command extraction, and duplicate voice-command prevention."""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Dict, Iterable, Optional

from backend.config import get_settings


@dataclass
class WakeWordMatch:
    detected: bool
    wake_phrase: str
    remainder: str


class WakeWordDetector:
    """Detects wake phrases like 'Hey SATY' at the start of utterances without corrupting file paths."""

    PREFIX_PHRASES = (
        "hey saty",
        "hey sati",
        "hey satti",
        "hey satya",
        "ok saty",
        "okay saty",
    )

    def __init__(self, primary_wake_word: Optional[str] = None, aliases: Optional[Iterable[str]] = None) -> None:
        settings = get_settings()
        base = (primary_wake_word or settings.saty_wake_word).strip().lower()
        phrases = [base] if base else []
        for alias in (aliases or self.PREFIX_PHRASES):
            a = alias.strip().lower()
            if a and a not in phrases:
                phrases.append(a)
        # Longest phrases first so 'hey saty' matches before shorter phrases
        self.phrases = sorted(phrases, key=len, reverse=True)

    @staticmethod
    def _normalize(text: str) -> str:
        cleaned = re.sub(r"[^\w\s]", " ", text.lower())
        return re.sub(r"\s+", " ", cleaned).strip()

    def detect(self, transcript: str) -> WakeWordMatch:
        """Detect wake phrase at the beginning of a command, preserving paths and punctuation in the remainder."""
        raw = (transcript or "").strip()
        if not raw:
            return WakeWordMatch(detected=False, wake_phrase="", remainder="")

        # Match wake phrase ONLY at the beginning of the utterance (optional leading punctuation/filler)
        for phrase in self.phrases:
            words = r"\s+".join(re.escape(w) for w in phrase.split())
            pat = rf"^\s*(?:{words})(?:[\s,.:;!?]+|$)"
            m = re.match(pat, raw, flags=re.IGNORECASE)
            if m:
                return WakeWordMatch(
                    detected=True,
                    wake_phrase=phrase,
                    remainder=raw[m.end():].strip(),
                )

        # Bare 'saty' only counts as wake word if at the very start (e.g. "SATY, where is my PackWise project?")
        m_bare = re.match(r"^\s*saty(?:[\s,.:;!?]+|$)", raw, flags=re.IGNORECASE)
        if m_bare:
            return WakeWordMatch(
                detected=True,
                wake_phrase="saty",
                remainder=raw[m_bare.end():].strip(),
            )

        return WakeWordMatch(detected=False, wake_phrase="", remainder=raw)


class VoiceCommandDeduplicator:
    """Prevents duplicate execution of identical voice commands within a cooldown window."""

    def __init__(self, cooldown_seconds: float = 3.0) -> None:
        self.cooldown_seconds = cooldown_seconds
        self._lock = threading.Lock()
        self._recent: Dict[str, tuple[str, float]] = {}

    @staticmethod
    def _norm(text: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", text.lower())).strip()

    def is_duplicate(self, session_key: str, transcript: str) -> bool:
        """Return True if the same normalized command was already accepted within cooldown_seconds."""
        norm = self._norm(transcript)
        if not norm:
            return False
        now = time.monotonic()
        with self._lock:
            prev = self._recent.get(session_key)
            if prev and prev[0] == norm and (now - prev[1]) < self.cooldown_seconds:
                return True
            self._recent[session_key] = (norm, now)
            return False

    def clear(self, session_key: Optional[str] = None) -> None:
        with self._lock:
            if session_key is None:
                self._recent.clear()
            else:
                self._recent.pop(session_key, None)
