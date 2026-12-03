"""Voice endpoint: audio (wav) or text -> ASR -> MCP agent -> TTS."""

import asyncio
import base64
import json
import re
import logging
import time
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse

from app.voice.mimo import MimoError

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/voice", tags=["voice"])

MAX_AUDIO_BYTES = 7 * 1024 * 1024  # MiMo limit is 10 MB after base64 (~7.5 MB raw)


@router.get("/status")
def voice_status(request: Request):
    s = request.app.state.settings
    return {"enabled": request.app.state.mimo.enabled, "voice": s.mimo_tts_voice, "chat_model": s.mimo_chat_model}


@router.post("/chat")
async def voice_chat(
    request: Request,
    audio: Optional[UploadFile] = File(None, description="16 kHz mono WAV (或 mp3)"),
    text: Optional[str] = Form(None, description="直接输入文字（不走语音识别）"),
    history: Optional[str] = Form(None, description='JSON: [{"role":"user|assistant","content":"..."}]'),
    device_id: Optional[str] = Form(None),
    tts: bool = Form(True),
):
    mimo = request.app.state.mimo
    agent = request.app.state.voice_agent
    if not mimo.enabled:
        raise HTTPException(503, "语音助手未配置：请在 backend/.env 设置 MIMO_API_KEY")
    timings: dict[str, int] = {}
    t0 = time.perf_counter()

    transcript = (text or "").strip()
    if audio is not None:
        data = await audio.read()
        if len(data) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "语音太长")
        mime = "audio/mpeg" if (audio.content_type or "").endswith(("mpeg", "mp3")) else "audio/wav"
        try:
            transcript = await mimo.transcribe(data, mime)
        except MimoError as e:
            log.warning("ASR failed: %s", e)
            raise HTTPException(502, f"语音识别失败：{e}")
        timings["asr_ms"] = int((time.perf_counter() - t0) * 1000)
    if not transcript:
        return {"transcript": "", "reply": "没听清，请再说一次。", "actions": [], "audio": None, "timings": timings}

    try:
        hist = json.loads(history) if history else []
        if not isinstance(hist, list):
            hist = []
    except json.JSONDecodeError:
        hist = []

    t1 = time.perf_counter()
    try:
        result = await agent.run(transcript, hist, device_id)
    except MimoError as e:
        log.warning("LLM failed: %s", e)
        raise HTTPException(502, f"大模型调用失败：{e}")
    timings["llm_ms"] = int((time.perf_counter() - t1) * 1000)

    audio_out = None
    tts_error = None
    if tts:
        t2 = time.perf_counter()
        try:
            wav = await mimo.synthesize(result["reply"], "wav")
            audio_out = {"mime": "audio/wav", "data": base64.b64encode(wav).decode()}
        except MimoError as e:  # a failed TTS should not lose the text answer
            log.warning("TTS failed: %s", e)
            tts_error = str(e)
        timings["tts_ms"] = int((time.perf_counter() - t2) * 1000)
    timings["total_ms"] = int((time.perf_counter() - t0) * 1000)
    log.info("voice: %r -> %r %s", transcript, result["reply"], timings)

    return {
        "transcript": transcript,
        "reply": result["reply"],
        "actions": result["actions"],
        "audio": audio_out,
        "tts_error": tts_error,
        "timings": timings,
    }


class SentenceSplitter:
    """Cuts streamed text into TTS segments at sentence ends. The first segment may also end at a comma
    (once it has a few characters) so speech starts as early as possible."""

    END = re.compile(r"[。！？!?；;\n]")
    SOFT = re.compile(r"[，,：:]")

    def __init__(self) -> None:
        self.buf = ""
        self.first = True

    def feed(self, text: str) -> list[str]:
        self.buf += text
        segs = []
        while True:
            m = self.END.search(self.buf)
            if self.first and not m:
                soft = self.SOFT.search(self.buf)
                m = soft if soft and soft.end() >= 8 else None
            if not m:
                return segs
            seg, self.buf = self.buf[: m.end()].strip(), self.buf[m.end():]
            if seg:
                segs.append(seg)
                self.first = False

    def flush(self) -> list[str]:
        seg, self.buf = self.buf.strip(), ""
        return [seg] if seg else []


def _parse_history(history: Optional[str]) -> list:
    try:
        hist = json.loads(history) if history else []
        return hist if isinstance(hist, list) else []
    except json.JSONDecodeError:
        return []


@router.post("/stream")
async def voice_stream(
    request: Request,
    audio: Optional[UploadFile] = File(None),
    text: Optional[str] = Form(None),
    history: Optional[str] = Form(None),
    device_id: Optional[str] = Form(None),
    tts: bool = Form(True),
):
    """Same pipeline as /chat but streamed as NDJSON, one event per line, so the phone can show each stage early:

    {"type":"transcript","text"}  ->  {"type":"reply","text","actions"}
    ->  {"type":"audio","data":<base64 PCM16LE 24kHz mono>} x N  ->  {"type":"done","timings"}
    errors: {"type":"error","stage":"asr|llm","message"}, {"type":"tts_error","message"} (text reply still valid)
    """
    mimo = request.app.state.mimo
    agent = request.app.state.voice_agent
    if not mimo.enabled:
        raise HTTPException(503, "语音助手未配置：请在 backend/.env 设置 MIMO_API_KEY")
    raw = await audio.read() if audio is not None else None
    if raw is not None and len(raw) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "语音太长")
    mime = "audio/mpeg" if audio is not None and (audio.content_type or "").endswith(("mpeg", "mp3")) else "audio/wav"
    hist = _parse_history(history)

    def ev(obj: dict) -> bytes:
        return (json.dumps(obj, ensure_ascii=False) + "\n").encode()

    async def gen():
        t0 = time.perf_counter()
        ms = lambda: int((time.perf_counter() - t0) * 1000)  # noqa: E731
        timings: dict[str, int] = {}
        out: asyncio.Queue = asyncio.Queue()  # events for the client, in order
        END = object()

        async def tts_worker(segments: asyncio.Queue) -> None:
            """Synthesize sentences one after another; sentence N+1 is fetched while N is still playing on the phone."""
            while (seg := await segments.get()) is not None:
                try:
                    async for pcm in mimo.synthesize_stream(seg):
                        timings.setdefault("tts_first_ms", ms())
                        await out.put({"type": "audio", "data": base64.b64encode(pcm).decode()})
                except MimoError as e:
                    log.warning("TTS failed: %s", e)
                    await out.put({"type": "tts_error", "message": str(e)})
                    while await segments.get() is not None:  # drain; keep the text answer
                        pass
                    return

        async def produce() -> None:
            try:
                transcript = (text or "").strip()
                if raw is not None:
                    try:
                        transcript = await mimo.transcribe(raw, mime)
                    except MimoError as e:
                        log.warning("ASR failed: %s", e)
                        await out.put({"type": "error", "stage": "asr", "message": f"语音识别失败：{e}"})
                        return
                    timings["asr_ms"] = ms()
                await out.put({"type": "transcript", "text": transcript})

                segments: asyncio.Queue = asyncio.Queue()
                worker = asyncio.create_task(tts_worker(segments)) if tts else None
                splitter = SentenceSplitter()
                t1 = ms()
                if not transcript:
                    final = {"text": "没听清，请再说一次。", "actions": []}
                    await out.put({"type": "reply_delta", "text": final["text"]})
                    splitter.feed(final["text"])
                else:
                    final = None
                    try:
                        async for ev in agent.run_stream(transcript, hist, device_id):
                            if ev["type"] == "delta":
                                timings.setdefault("llm_first_ms", ms() - t1)
                                await out.put({"type": "reply_delta", "text": ev["text"]})
                                for seg in splitter.feed(ev["text"]):
                                    await segments.put(seg)
                            else:
                                final = ev
                    except MimoError as e:
                        log.warning("LLM failed: %s", e)
                        await out.put({"type": "error", "stage": "llm", "message": f"大模型调用失败：{e}"})
                        await segments.put(None)
                        if worker:
                            await worker
                        return
                    timings["llm_ms"] = ms() - t1
                for seg in splitter.flush():
                    await segments.put(seg)
                await segments.put(None)
                await out.put({"type": "reply", "text": final["text"], "actions": final["actions"]})
                if worker:
                    await worker
                timings["total_ms"] = ms()
                log.info("voice(stream): %r -> %r %s", transcript, final["text"], timings)
                await out.put({"type": "done", "timings": timings})
            except Exception as e:  # never leave the client hanging
                log.exception("voice stream failed")
                await out.put({"type": "error", "stage": "server", "message": f"服务器错误：{e}"})
            finally:
                await out.put(END)

        task = asyncio.create_task(produce())
        try:
            while (item := await out.get()) is not END:
                yield ev(item)
        finally:
            if not task.done():  # client disconnected
                task.cancel()

    return StreamingResponse(
        gen(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},  # don't let nginx buffer the stream
    )
