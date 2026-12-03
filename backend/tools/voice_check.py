"""Check MiMo voice pipeline with your real key (reads backend/.env):  TTS -> ASR round trip, then chat + tool call.

    cd backend && .venv/bin/python tools/voice_check.py
    .venv/bin/python tools/voice_check.py --say "现在清洁到哪了"     # custom sentence
"""

import argparse
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import get_settings  # noqa: E402
from app.voice.mimo import MimoClient, MimoError  # noqa: E402

TOOL = {
    "type": "function",
    "function": {
        "name": "get_device_status",
        "description": "查询瑜伽垫清洁机当前状态",
        "parameters": {"type": "object", "properties": {}},
    },
}


async def main(sentence: str) -> int:
    s = get_settings()
    print(f"base_url={s.mimo_base_url}  key={'(empty!)' if not s.mimo_api_key else s.mimo_api_key[:5] + '…'}")
    print(f"models: chat={s.mimo_chat_model} asr={s.mimo_asr_model} tts={s.mimo_tts_model} voice={s.mimo_tts_voice}\n")
    m = MimoClient(s)
    ok = True
    try:
        t = time.perf_counter()
        wav = await m.synthesize(sentence)
        Path("voice_check.wav").write_bytes(wav)
        print(f"[1/3] TTS  ✅ {len(wav)} bytes in {time.perf_counter() - t:.1f}s -> backend/voice_check.wav")
    except MimoError as e:
        print(f"[1/3] TTS  ❌ {e}")
        wav, ok = None, False

    if wav:
        try:
            t = time.perf_counter()
            text = await m.transcribe(wav, "audio/wav")
            print(f"[2/3] ASR  ✅ {text!r} in {time.perf_counter() - t:.1f}s")
        except MimoError as e:
            print(f"[2/3] ASR  ❌ {e}")
            ok = False
    else:
        print("[2/3] ASR  ⏭  skipped (no TTS audio)")

    try:
        t = time.perf_counter()
        msg = await m.chat([{"role": "user", "content": sentence}], [TOOL])
        calls = msg.get("tool_calls") or []
        if calls:
            print(f"[3/3] LLM  ✅ tool call {calls[0]['function']['name']}({calls[0]['function'].get('arguments')}) in {time.perf_counter() - t:.1f}s")
        else:
            print(f"[3/3] LLM  ⚠️  no tool call, replied: {msg.get('content')!r}")
    except MimoError as e:
        print(f"[3/3] LLM  ❌ {e}")
        ok = False
    await m.close()
    print("\nALL OK" if ok else "\nSOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--say", default="帮我看一下清洁机现在是什么状态")
    sys.exit(asyncio.run(main(p.parse_args().say)))
