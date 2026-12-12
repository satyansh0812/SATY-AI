"""Configurable AI Brain supporting multiple LLM providers, streaming, and vision."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any, AsyncIterator, Dict, List, Optional

import httpx

from backend.config import Settings, get_settings
from backend.core.personality import SIGNATURE_RESPONSE, build_system_prompt, get_time_greeting


@dataclass
class LLMConfigOverride:
    provider: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    base_url: Optional[str] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None


class AIBrain:
    """Provider-agnostic LLM client with streaming and multimodal support."""

    DEFAULT_BASE_URLS = {
        "openai": "https://api.openai.com/v1",
        "groq": "https://api.groq.com/openai/v1",
        "openrouter": "https://openrouter.ai/api/v1",
        "ollama": "http://localhost:11434/v1",
        "anthropic": "https://api.anthropic.com/v1",
        "gemini": "https://generativelanguage.googleapis.com/v1beta",
    }

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()

    def resolve_config(self, override: Optional[LLMConfigOverride] = None) -> Dict[str, Any]:
        s = self.settings
        provider = (override.provider if override and override.provider else s.llm_provider).strip().lower()
        api_key = (override.api_key if override and override.api_key is not None else s.llm_api_key).strip()
        model = (override.model if override and override.model else s.llm_model).strip()
        base_url = (override.base_url if override and override.base_url else s.llm_base_url).strip()
        if not base_url:
            base_url = self.DEFAULT_BASE_URLS.get(provider, self.DEFAULT_BASE_URLS["openai"])
        temperature = override.temperature if override and override.temperature is not None else s.llm_temperature
        max_tokens = override.max_tokens if override and override.max_tokens is not None else s.llm_max_tokens

        return {
            "provider": provider,
            "api_key": api_key,
            "model": model,
            "base_url": base_url.rstrip("/"),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }

    def is_configured(self, override: Optional[LLMConfigOverride] = None) -> bool:
        cfg = self.resolve_config(override)
        if cfg["provider"] == "ollama":
            return bool(cfg["model"])
        return bool(cfg["api_key"])

    async def generate_reply(
        self,
        user_message: str,
        history: List[Dict[str, str]],
        memories: Optional[List[Dict[str, str]]] = None,
        image_bytes: Optional[bytes] = None,
        image_mime: str = "image/jpeg",
        override: Optional[LLMConfigOverride] = None,
    ) -> str:
        """Generate a complete assistant reply."""
        chunks: list[str] = []
        async for token in self.stream_reply(
            user_message=user_message,
            history=history,
            memories=memories,
            image_bytes=image_bytes,
            image_mime=image_mime,
            override=override,
        ):
            chunks.append(token)
        return "".join(chunks).strip()

    async def generate_with_tools(
        self,
        user_message: str,
        history: List[Dict[str, str]],
        tools: List[Dict[str, Any]],
        tool_executor: Any,
        memories: Optional[List[Dict[str, str]]] = None,
        override: Optional[LLMConfigOverride] = None,
    ) -> Dict[str, Any]:
        """Execute structured OpenAI-compatible function/tool calling when configured."""
        cfg = self.resolve_config(override)
        if not self.is_configured(override) or cfg["provider"] in ("anthropic", "gemini"):
            text = await self.generate_reply(user_message, history, memories=memories, override=override)
            return {"reply": text, "tool_results": []}

        system_prompt = build_system_prompt(memories)
        messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for item in history[-14:]:
            if item.get("role") in ("user", "assistant"):
                messages.append({"role": item["role"], "content": item.get("content", "")})
        messages.append({"role": "user", "content": user_message})

        headers = {"Content-Type": "application/json"}
        if cfg["api_key"]:
            headers["Authorization"] = f"Bearer {cfg['api_key']}"

        url = f"{cfg['base_url']}/chat/completions"
        tool_results: List[Dict[str, Any]] = []

        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                for _ in range(3):
                    payload = {
                        "model": cfg["model"],
                        "messages": messages,
                        "tools": tools,
                        "tool_choice": "auto",
                        "temperature": cfg["temperature"],
                        "max_tokens": cfg["max_tokens"],
                    }
                    resp = await client.post(url, headers=headers, json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                    msg = data["choices"][0]["message"]
                    tool_calls = msg.get("tool_calls") or []
                    if not tool_calls:
                        return {"reply": (msg.get("content") or "").strip(), "tool_results": tool_results}

                    messages.append(msg)
                    for tc in tool_calls:
                        fn_name = tc["function"]["name"]
                        raw_args = tc["function"].get("arguments") or "{}"
                        try:
                            args = json.loads(raw_args)
                        except json.JSONDecodeError:
                            args = {}
                        try:
                            result = tool_executor(fn_name, args)
                        except Exception as exc:
                            result = {"ok": False, "error": str(exc)}
                        tool_results.append({"tool": fn_name, "args": args, "result": result})
                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": json.dumps(result, ensure_ascii=False)[:6000],
                            }
                        )

            return {"reply": SIGNATURE_RESPONSE, "tool_results": tool_results}
        except Exception:
            text = await self.generate_reply(user_message, history, memories=memories, override=override)
            return {"reply": text, "tool_results": tool_results}

    async def stream_reply(
        self,
        user_message: str,
        history: List[Dict[str, str]],
        memories: Optional[List[Dict[str, str]]] = None,
        image_bytes: Optional[bytes] = None,
        image_mime: str = "image/jpeg",
        override: Optional[LLMConfigOverride] = None,
    ) -> AsyncIterator[str]:
        """Stream tokens from the configured LLM provider, or fall back cleanly if unconfigured."""
        cfg = self.resolve_config(override)
        if not self.is_configured(override):
            yield self._local_fallback_reply(user_message, memories, has_image=image_bytes is not None)
            return

        system_prompt = build_system_prompt(memories)
        provider = cfg["provider"]

        try:
            if provider == "anthropic":
                async for tok in self._stream_anthropic(cfg, system_prompt, history, user_message, image_bytes, image_mime):
                    yield tok
            elif provider == "gemini":
                async for tok in self._stream_gemini(cfg, system_prompt, history, user_message, image_bytes, image_mime):
                    yield tok
            else:
                # OpenAI-compatible: openai, groq, openrouter, ollama, custom
                async for tok in self._stream_openai_compatible(cfg, system_prompt, history, user_message, image_bytes, image_mime):
                    yield tok
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text[:300] if exc.response is not None else str(exc)
            yield (
                f"My apologies, Sir. The {provider} interface returned HTTP "
                f"{exc.response.status_code if exc.response else 'error'}: {detail}"
            )
        except Exception as exc:
            yield f"My apologies, Sir. I encountered an AI provider connectivity issue: {exc}"

    async def _stream_openai_compatible(
        self,
        cfg: Dict[str, Any],
        system_prompt: str,
        history: List[Dict[str, str]],
        user_message: str,
        image_bytes: Optional[bytes],
        image_mime: str,
    ) -> AsyncIterator[str]:
        messages: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for item in history[-16:]:
            role = item.get("role", "user")
            if role in ("user", "assistant"):
                messages.append({"role": role, "content": item.get("content", "")})

        if image_bytes:
            b64 = base64.b64encode(image_bytes).decode("ascii")
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": user_message or "Analyze this image."},
                        {"type": "image_url", "image_url": {"url": f"data:{image_mime};base64,{b64}"}},
                    ],
                }
            )
        else:
            messages.append({"role": "user", "content": user_message})

        headers = {"Content-Type": "application/json"}
        if cfg["api_key"]:
            headers["Authorization"] = f"Bearer {cfg['api_key']}"

        payload = {
            "model": cfg["model"],
            "messages": messages,
            "temperature": cfg["temperature"],
            "max_tokens": cfg["max_tokens"],
            "stream": True,
        }

        url = f"{cfg['base_url']}/chat/completions"
        async with httpx.AsyncClient(timeout=60.0) as client:
            async with client.stream("POST", url, headers=headers, json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                        delta = chunk["choices"][0].get("delta", {})
                        content = delta.get("content")
                        if content:
                            yield content
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue

    async def _stream_anthropic(
        self,
        cfg: Dict[str, Any],
        system_prompt: str,
        history: List[Dict[str, str]],
        user_message: str,
        image_bytes: Optional[bytes],
        image_mime: str,
    ) -> AsyncIterator[str]:
        messages: List[Dict[str, Any]] = []
        for item in history[-16:]:
            role = item.get("role", "user")
            if role in ("user", "assistant"):
                messages.append({"role": role, "content": item.get("content", "")})

        if image_bytes:
            b64 = base64.b64encode(image_bytes).decode("ascii")
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {"type": "base64", "media_type": image_mime, "data": b64},
                        },
                        {"type": "text", "text": user_message or "Analyze this image."},
                    ],
                }
            )
        else:
            messages.append({"role": "user", "content": user_message})

        headers = {
            "Content-Type": "application/json",
            "x-api-key": cfg["api_key"],
            "anthropic-version": "2023-06-01",
        }
        payload = {
            "model": cfg["model"],
            "system": system_prompt,
            "messages": messages,
            "max_tokens": cfg["max_tokens"],
            "temperature": cfg["temperature"],
            "stream": True,
        }
        url = f"{cfg['base_url']}/messages"
        async with httpx.AsyncClient(timeout=60.0) as client:
            async with client.stream("POST", url, headers=headers, json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    try:
                        evt = json.loads(data_str)
                        if evt.get("type") == "content_block_delta":
                            text = evt.get("delta", {}).get("text")
                            if text:
                                yield text
                    except json.JSONDecodeError:
                        continue

    async def _stream_gemini(
        self,
        cfg: Dict[str, Any],
        system_prompt: str,
        history: List[Dict[str, str]],
        user_message: str,
        image_bytes: Optional[bytes],
        image_mime: str,
    ) -> AsyncIterator[str]:
        contents: List[Dict[str, Any]] = []
        for item in history[-16:]:
            role = "model" if item.get("role") == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": item.get("content", "")}]})

        user_parts: List[Dict[str, Any]] = [{"text": user_message or "Analyze this image."}]
        if image_bytes:
            user_parts.append(
                {
                    "inline_data": {
                        "mime_type": image_mime,
                        "data": base64.b64encode(image_bytes).decode("ascii"),
                    }
                }
            )
        contents.append({"role": "user", "parts": user_parts})

        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": contents,
            "generationConfig": {
                "temperature": cfg["temperature"],
                "maxOutputTokens": cfg["max_tokens"],
            },
        }
        url = f"{cfg['base_url']}/models/{cfg['model']}:streamGenerateContent?alt=sse&key={cfg['api_key']}"
        async with httpx.AsyncClient(timeout=60.0) as client:
            async with client.stream("POST", url, json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    try:
                        chunk = json.loads(line[5:].strip())
                        candidates = chunk.get("candidates", [])
                        if candidates:
                            parts = candidates[0].get("content", {}).get("parts", [])
                            for part in parts:
                                if "text" in part:
                                    yield part["text"]
                    except json.JSONDecodeError:
                        continue

    @staticmethod
    def _local_fallback_reply(
        user_message: str,
        memories: Optional[List[Dict[str, str]]] = None,
        has_image: bool = False,
    ) -> str:
        lower = user_message.strip().lower()
        if any(g in lower for g in ("good morning", "good afternoon", "good evening", "hello", "hi saty", "hey saty")):
            return (
                f"{get_time_greeting()} {SIGNATURE_RESPONSE} "
                "Local automation, system telemetry, memory, reminders, weather, and news modules are ready. "
                "To enable full generative AI dialogue, please add an `LLM_API_KEY` in `.env` or Settings."
            )
        if "who are you" in lower or "your name" in lower:
            return (
                f"I am SATY, your personal AI desktop assistant built for Satyansh. {SIGNATURE_RESPONSE}"
            )
        if has_image:
            return (
                "I have received the image and extracted local visual telemetry, Sir. "
                "For rich semantic visual reasoning, configure a multimodal `LLM_API_KEY` (OpenAI, Gemini, or Anthropic) in Settings."
            )
        mem_hint = ""
        if memories:
            mem_hint = f" I currently hold {len(memories)} approved memory entries on file."
        return (
            f"{SIGNATURE_RESPONSE} My local command router is active, though no cloud/local LLM API key is currently configured.{mem_hint} "
            "You can still ask me for system status, volume control, opening apps/websites, weather, news, reminders, or daily briefings—or configure `LLM_API_KEY` in `.env` (or switch provider to Ollama) for open-ended reasoning."
        )
