"""Pydantic request and response schemas for SATY API."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class LLMOverrideSchema(BaseModel):
    provider: Optional[str] = None
    model: Optional[str] = None
    base_url: Optional[str] = None
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=8000)
    conversation_id: Optional[str] = None
    speak: bool = True
    voice: Optional[str] = None
    is_voice: bool = False
    llm_override: Optional[LLMOverrideSchema] = None


class MemoryCreateRequest(BaseModel):
    category: str = Field(default="preference", max_length=40)
    key: str = Field(..., min_length=1, max_length=120)
    value: str = Field(..., min_length=1, max_length=2000)


class ReminderCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    due_at: Optional[str] = None
    notes: str = Field(default="", max_length=500)


class CalendarEventCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    start_time: str = Field(..., min_length=1, max_length=64)
    end_time: Optional[str] = None
    location: str = Field(default="", max_length=200)
    notes: str = Field(default="", max_length=500)


class ConfirmationResolveRequest(BaseModel):
    approved: bool


class VolumeRequest(BaseModel):
    level: Optional[int] = Field(default=None, ge=0, le=100)
    muted: Optional[bool] = None


class AutomationActionRequest(BaseModel):
    action: str
    target: str = ""


class EmailSendRequest(BaseModel):
    to: str = Field(..., min_length=3, max_length=200)
    subject: str = Field(..., min_length=1, max_length=200)
    body: str = Field(..., min_length=1, max_length=8000)


class TTSRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    voice: Optional[str] = None
    rate: Optional[str] = None


class RuntimeSettingsUpdate(BaseModel):
    llm_provider: Optional[str] = None
    llm_model: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    tts_voice: Optional[str] = None
    tts_rate: Optional[str] = None
    saty_wake_word: Optional[str] = None
    weather_city: Optional[str] = None


class PCFileSearchRequest(BaseModel):
    query: str = ""
    extension: Optional[str] = None
    category: Optional[str] = None
    folder_hint: Optional[str] = None
    content_keywords: Optional[str] = None
    only_dirs: Optional[bool] = None
    sort_by_recent: bool = False
    limit: int = Field(default=25, ge=1, le=100)


class PCProjectSearchRequest(BaseModel):
    query: str = ""
    limit: int = Field(default=15, ge=1, le=50)


class PCOpenRequest(BaseModel):
    path: str = Field(..., min_length=1)
    app_name: Optional[str] = None
    intent: Optional[str] = None


class PCAppActionRequest(BaseModel):
    app_name: str = Field(..., min_length=1)
    file_or_folder: Optional[str] = None


class PCDeleteRequest(BaseModel):
    path: str = Field(..., min_length=1)


class PCMoveRequest(BaseModel):
    src_path: str = Field(..., min_length=1)
    dst_path: str = Field(..., min_length=1)


class PCModifyRequest(BaseModel):
    path: str = Field(..., min_length=1)
    content: str
    mode: str = Field(default="overwrite")


class PCIndexRefreshRequest(BaseModel):
    drives: Optional[List[str]] = None


class PCFilePathRequest(BaseModel):
    path: str = Field(..., min_length=1)


class PCMultiReadRequest(BaseModel):
    paths: List[str] = Field(..., min_length=1, max_length=10)


class PCCodeSearchRequest(BaseModel):
    symbol: str = Field(..., min_length=1)
    extension: Optional[str] = None
    folder_hint: Optional[str] = None


class PCFileAskRequest(BaseModel):
    path: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1, max_length=2000)
