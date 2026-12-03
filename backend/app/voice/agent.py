"""Voice agent: transcript -> MiMo LLM with MCP tools -> short spoken reply.

Latency design:
- Streaming: text deltas are emitted as the LLM produces them so TTS can start on the first sentence.
- Control commands: the LLM calls the tool, then a second (also streamed) round phrases the reply from the
  real tool result / device ACK.
- One LLM round for status questions: live state is prefetched via MCP and handed to the model.
- Prompt-cache friendly: the system prompt and tool list are static; time + live state ride on the latest user turn.
"""

import json
import logging
import re
import time
from typing import Any, AsyncIterator, Optional

from mcp.client import Client

from app.mcp_server import mcp_server
from app.voice.mimo import MimoClient

log = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 4

SYSTEM_PROMPT = """你是"小净"，瑜伽垫清洁机的语音助手。用户通过语音和你说话，你的回复会被转成语音播放。

规则：
1. 用户消息开头的【实时信息】是系统刚读取的真实设备状态。回答状态、进度、剩余时间等问题时直接使用它，不要调用工具。
2. 开始、停止、暂停、继续等控制操作必须调用对应工具；调用工具时不要输出任何文字。查询清洁记录调用 get_cleaning_history。
   工具返回 ok=true 时才能说"已经开始/已停止"等；否则根据 error 或 message 如实、口语化地说明原因（例如设备离线、正在清洁中不能重新开始）。
3. 回复口语化、简短，一到两句话，最多 40 个字。不要使用 Markdown、列表、表情符号、英文缩写。
4. 清洁时长很短：快速约 10 秒、标准约 20 秒、深度约 30 秒。时间用"大约几秒"，进度用"百分之几十"。
5. 用户说"开始清洁"没说模式时用 STANDARD；"快一点/快速"用 QUICK；"深度/彻底"用 DEEP_CLEAN。
6. 数据标记为模拟（simulated）时不必强调，除非用户问到数据真实性。
7. 和清洁机无关的问题，简短友好地回答一句。"""

def _to_openai_tools(tools) -> list[dict[str, Any]]:
    return [{"type": "function", "function": {"name": t.name, "description": t.description or "", "parameters": t.input_schema}} for t in tools]


def _clean_for_speech(text: str) -> str:
    text = re.sub(r"[*#`>_~]|\[(.*?)\]\(.*?\)", lambda m: m.group(1) or "", text)
    return re.sub(r"\s+", " ", text).strip()


def _text_of(result) -> str:
    return "\n".join(c.text for c in result.content if getattr(c, "type", "") == "text")


class VoiceAgent:
    def __init__(self, mimo: MimoClient):
        self.mimo = mimo

    async def run(self, text: str, history: Optional[list[dict[str, str]]] = None, device_id: Optional[str] = None) -> dict[str, Any]:
        """Non-streaming convenience wrapper."""
        out: dict[str, Any] = {"reply": "", "actions": []}
        async for ev in self.run_stream(text, history, device_id):
            if ev["type"] == "done":
                out = {"reply": ev["text"], "actions": ev["actions"]}
        return out

    async def run_stream(self, text: str, history: Optional[list[dict[str, str]]] = None, device_id: Optional[str] = None) -> AsyncIterator[dict[str, Any]]:
        """Yields {"type":"delta","text"} while the reply is being produced, then {"type":"done","text","actions"}."""
        actions: list[dict[str, Any]] = []
        async with Client(mcp_server) as mcp:
            tools = _to_openai_tools((await mcp.list_tools()).tools)
            live = _text_of(await mcp.call_tool("list_devices", {})) or "无设备"

            messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
            for h in (history or [])[-6:]:
                if h.get("role") in ("user", "assistant") and h.get("content"):
                    messages.append({"role": h["role"], "content": str(h["content"])[:300]})
            context = f"现在时间 {time.strftime('%Y-%m-%d %H:%M')}。" + (f"用户正在查看设备 {device_id}。" if device_id else "")
            messages.append({"role": "user", "content": f"【实时信息】{context}设备状态：{live}\n【用户说】{text}"})

            spoken: list[str] = []
            for _ in range(MAX_TOOL_ROUNDS):
                msg: dict[str, Any] = {}
                async for ev in self.mimo.chat_stream(messages, tools):
                    if ev["type"] == "delta":
                        spoken.append(ev["text"])
                        yield {"type": "delta", "text": ev["text"]}
                    else:
                        msg = ev["message"]
                calls = msg.get("tool_calls") or []
                if not calls:
                    reply = _clean_for_speech("".join(spoken)) or "好的。"
                    yield {"type": "done", "text": reply, "actions": actions}
                    return

                messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls", "reasoning_content")})
                for call in calls:
                    name = call["function"]["name"]
                    try:
                        args = json.loads(call["function"].get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    result = await mcp.call_tool(name, args)
                    out = _text_of(result)
                    log.info("tool %s(%s) -> %s", name, args, out[:200])
                    actions.append({"tool": name, "args": args, "is_error": bool(result.is_error), "result": _safe_json(out)})
                    messages.append({"role": "tool", "tool_call_id": call.get("id") or name, "content": out})
                # next round: the LLM phrases the answer from the tool results (streamed as well)

        yield {"type": "done", "text": "这个有点复杂，我没能完成，请换个说法。", "actions": actions}


def _safe_json(s: str) -> Any:
    try:
        return json.loads(s)
    except (json.JSONDecodeError, TypeError):
        return s
