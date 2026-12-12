"""Centralized configuration for SATY backend using Pydantic Settings."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    model_config = SettingsConfigDict(
        env_file=str(ROOT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Identity
    saty_name: str = Field(default="SATY")
    saty_creator: str = Field(default="Satyansh")
    saty_wake_word: str = Field(default="hey saty")
    saty_host: str = Field(default="127.0.0.1")
    saty_port: int = Field(default=8000)
    saty_frontend_origin: str = Field(default="http://localhost:5173")

    # LLM Provider
    llm_provider: str = Field(default="openai")
    llm_api_key: str = Field(default="")
    llm_model: str = Field(default="gpt-4o-mini")
    llm_base_url: str = Field(default="")
    llm_temperature: float = Field(default=0.6)
    llm_max_tokens: int = Field(default=1024)

    # Vision Model
    vision_provider: str = Field(default="")
    vision_api_key: str = Field(default="")
    vision_model: str = Field(default="")

    # Voice
    stt_engine: str = Field(default="auto")
    whisper_model_size: str = Field(default="base")
    tts_engine: str = Field(default="edge_tts")
    tts_voice: str = Field(default="en-GB-RyanNeural")
    tts_rate: str = Field(default="+0%")

    # Security
    saty_allow_webcam: bool = Field(default=False)
    saty_require_confirmation: bool = Field(default=True)
    saty_allowed_dirs: str = Field(
        default=r"C:\Users\%USERNAME%\Desktop,C:\Users\%USERNAME%\Documents,C:\Users\%USERNAME%\Downloads,C:\SATY\data"
    )

    # Integrations
    weather_city: str = Field(default="New Delhi")
    weather_lat: float = Field(default=28.6139)
    weather_lon: float = Field(default=77.2090)
    openweather_api_key: str = Field(default="")

    news_api_key: str = Field(default="")
    news_rss_url: str = Field(default="https://feeds.bbci.co.uk/news/technology/rss.xml")

    email_imap_host: str = Field(default="")
    email_imap_port: int = Field(default=993)
    email_smtp_host: str = Field(default="")
    email_smtp_port: int = Field(default=587)
    email_address: str = Field(default="")
    email_password: str = Field(default="")

    # Storage
    saty_db_path: str = Field(default="data/saty_memory.db")
    saty_log_path: str = Field(default="data/logs/saty_audit.log")

    @property
    def db_path(self) -> Path:
        p = Path(self.saty_db_path)
        return p if p.is_absolute() else ROOT_DIR / p

    @property
    def log_path(self) -> Path:
        p = Path(self.saty_log_path)
        return p if p.is_absolute() else ROOT_DIR / p

    @property
    def data_dir(self) -> Path:
        return ROOT_DIR / "data"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def screenshots_dir(self) -> Path:
        return self.data_dir / "screenshots"

    @property
    def audio_cache_dir(self) -> Path:
        return self.data_dir / "audio_cache"

    @property
    def allowed_directories(self) -> List[Path]:
        dirs: List[Path] = []
        for raw in self.saty_allowed_dirs.split(","):
            cleaned = os.path.expandvars(raw.strip())
            if cleaned:
                dirs.append(Path(cleaned).resolve())
        return dirs

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.screenshots_dir.mkdir(parents=True, exist_ok=True)
        self.audio_cache_dir.mkdir(parents=True, exist_ok=True)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    settings = Settings()
    settings.ensure_directories()
    return settings
