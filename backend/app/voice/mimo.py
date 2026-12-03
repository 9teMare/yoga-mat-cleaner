"""Xiaomi MiMo client: ASR, chat (tool calling) and TTS — all via the OpenAI-compatible /chat/completions.

Docs: https://mimo.mi.com/llms.txt
  ASR  model mimo-v2.5-asr : user content = [{type: input_audio, input_audio: {data: "data:audio/wav;base64,..."}}]
  TTS  model mimo-v2.5-tts : user = style instruction, assistant = text to speak; audio={format, voice};
                             response choices[0].message.audio.data (base64)
  Chat model mimo-v2.6-flash: OpenAI tools; thinking={"type": "disabled"} for low latency
"""

import base64
import json
import logging
from typing import Any, AsyncIterator, Optional

import httpx

from app.config import Settings

log = logging.getLogger(__name__)


class MimoError(Exception):
    pass


class MimoClient:
    def __init__(self, settings: Settings):
        self.s = settings
        self._http = httpx.AsyncClient(
            base_url=settings.mimo_base_url.rstrip("/"),
            headers={"api-key": settings.mimo_api_key, "Content-Type": "application/json"},
            timeout=settings.mimo_timeout_seconds,
        )

    @property
    def enabled(self) -> bool:
        return bool(self.s.mimo_api_key)

    async def close(self) -> None:
        await self._http.aclose()

    async def _completions(self, body: dict[str, Any]) -> dict[str, Any]:
        if not self.enabled:
            raise MimoError("未配置 MIMO_API_KEY")
        try:
            r = await self._http.post("/chat/completions", json=body)
        except httpx.HTTPError as e:
            raise MimoError(f"MiMo 网络错误: {e.__class__.__name__}: {e}") from e
        if r.status_code != 200:
            raise MimoError(f"MiMo {body.get('model')} HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        if not data.get("choices"):
            raise MimoError(f"MiMo {body.get('model')} 返回为空: {str(data)[:300]}")
        return data

    # ------------------------------------------------------------------ ASR
    async def transcribe(self, audio: bytes, mime: str = "audio/wav", language: str = "zh") -> str:
        b64 = base64.b64encode(audio).decode()
        data = await self._completions(
            {
                "model": self.s.mimo_asr_model,
                "messages": [
                    {"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": f"data:{mime};base64,{b64}"}}]}
                ],
                "asr_options": {"language": language},
            }
        )
        return (data["choices"][0]["message"].get("content") or "").strip()

    # ------------------------------------------------------------------ chat
    async def chat(self, messages: list[dict[str, Any]], tools: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.s.mimo_chat_model,
            "messages": messages,
            "thinking": {"type": "disabled"},  # voice needs low latency; also avoids reasoning_content pass-back
            "max_completion_tokens": 512,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        data = await self._completions(body)
        return data["choices"][0]["message"]

    # ------------------------------------------------------------------ TTS
    async def synthesize(self, text: str, fmt: str = "wav") -> bytes:
        data = await self._completions(
            {
                "model": self.s.mimo_tts_model,
                "messages": [
                    {"role": "user", "content": self.s.mimo_tts_style},
                    {"role": "assistant", "content": text},
                ],
                "audio": {"format": fmt, "voice": self.s.mimo_tts_voice},
            }
        )
        audio = (data["choices"][0]["message"].get("audio") or {}).get("data")
        if not audio:
            raise MimoError("MiMo TTS 未返回音频")
        return base64.b64decode(audio)

    async def synthesize_stream(self, text: str) -> AsyncIterator[bytes]:
        """Streaming TTS: yields raw PCM16LE mono 24 kHz chunks as soon as MiMo produces them."""
        if not self.enabled:
            raise MimoError("未配置 MIMO_API_KEY")
        body = {
            "model": self.s.mimo_tts_model,
            "messages": [
                {"role": "user", "content": self.s.mimo_tts_style},
                {"role": "assistant", "content": text},
            ],
            "audio": {"format": "pcm16", "voice": self.s.mimo_tts_voice},
            "stream": True,
        }
        try:
            async with self._http.stream("POST", "/chat/completions", json=body) as r:
                if r.status_code != 200:
                    raise MimoError(f"MiMo TTS HTTP {r.status_code}: {(await r.aread())[:300]!r}")
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        obj = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    for choice in obj.get("choices") or []:
                        audio = (choice.get("delta") or {}).get("audio") or {}
                        if audio.get("data"):
                            yield base64.b64decode(audio["data"])
        except httpx.HTTPError as e:
            raise MimoError(f"MiMo TTS 网络错误: {e.__class__.__name__}: {e}") from e


    async def chat_stream(self, messages: list[dict[str, Any]], tools: Optional[list[dict[str, Any]]] = None) -> AsyncIterator[dict[str, Any]]:
        """Streaming chat. Yields {"type": "delta", "text"} for content tokens as they arrive, then exactly one
        {"type": "message", "message": {...}} with the assembled assistant message (content + tool_calls)."""
        if not self.enabled:
            raise MimoError("未配置 MIMO_API_KEY")
        body: dict[str, Any] = {
            "model": self.s.mimo_chat_model,
            "messages": messages,
            "thinking": {"type": "disabled"},
            "max_completion_tokens": 512,
            "stream": True,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        content: list[str] = []
        calls: dict[int, dict[str, Any]] = {}
        try:
            async with self._http.stream("POST", "/chat/completions", json=body) as r:
                if r.status_code != 200:
                    raise MimoError(f"MiMo {self.s.mimo_chat_model} HTTP {r.status_code}: {(await r.aread())[:300]!r}")
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        obj = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    for choice in obj.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            content.append(delta["content"])
                            yield {"type": "delta", "text": delta["content"]}
                        for tc in delta.get("tool_calls") or []:
                            slot = calls.setdefault(tc.get("index", 0), {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                            if tc.get("id"):
                                slot["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            slot["function"]["name"] += fn.get("name") or ""
                            slot["function"]["arguments"] += fn.get("arguments") or ""
        except httpx.HTTPError as e:
            raise MimoError(f"MiMo 网络错误: {e.__class__.__name__}: {e}") from e
        msg: dict[str, Any] = {"role": "assistant", "content": "".join(content) or None}
        if calls:
            msg["tool_calls"] = [calls[i] for i in sorted(calls)]
        yield {"type": "message", "message": msg}
