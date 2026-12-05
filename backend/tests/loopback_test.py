"""End-to-end loopback test without a broker: backend <-> MockDevice with MQTT replaced by an in-process fake.

    cd backend && .venv/bin/python tests/loopback_test.py
"""

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
os.environ["DB_PATH"] = str(Path(tempfile.mkdtemp()) / "test.db")
os.environ["MQTT_TLS"] = "false"
os.environ["ACK_TIMEOUT_SECONDS"] = "1"

import app.main as main  # noqa: E402
import contextlib  # noqa: E402
import asyncio  # noqa: E402
from mock_device import MockDevice  # noqa: E402
from app.models.schemas import DeviceStatus  # noqa: E402

DEVICE = None
BACKEND_DISPATCH = None


class FakeBackendMqtt:
    def __init__(self, settings, on_message):
        global BACKEND_DISPATCH
        BACKEND_DISPATCH = on_message
        self.connected = True

    def start(self):
        pass

    def stop(self):
        pass

    def publish(self, topic, payload, qos, retain=False):
        assert not retain, "commands must never be retained"
        msg = SimpleNamespace(topic=topic, payload=payload.encode(), retain=False)
        threading.Thread(target=DEVICE.on_message, args=(None, None, msg)).start()
        return True


class FakeDeviceMqtt:
    def publish(self, topic, payload, qos=0, retain=False):
        BACKEND_DISPATCH(topic, payload.encode(), retain)


main.MqttClient = FakeBackendMqtt


class Resp:
    def __init__(self, status_code, body):
        self.status_code, self.text = status_code, body

    def json(self):
        return json.loads(self.text)


class AsgiClient:
    """In-process HTTP client: calls the ASGI app directly (no sockets) on a background event loop."""

    def __init__(self, loop):
        self.loop = loop

    async def _call(self, method, path, body, form=None, headers=None):
        path, _, qs = path.partition("?")
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
            "path": path, "raw_path": path.encode(), "query_string": qs.encode(), "root_path": "",
            "headers": [(b"host", b"test"), (b"content-type", b"application/json")],
            "client": ("127.0.0.1", 1), "server": ("test", 80),
        }
        if headers:
            scope["headers"] = scope["headers"] + [(k.lower().encode(), v.encode()) for k, v in headers.items()]
        sent, done = [False], asyncio.Event()
        data = json.dumps(body).encode() if body is not None else b""
        if form is not None:
            from urllib.parse import urlencode
            data = urlencode(form).encode()
            scope["headers"] = [(b"host", b"test"), (b"content-type", b"application/x-www-form-urlencoded")] + [
                (k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]

        async def receive():
            if not sent[0]:
                sent[0] = True
                return {"type": "http.request", "body": data, "more_body": False}
            await done.wait()
            return {"type": "http.disconnect"}

        out = {"status": 0, "body": b""}

        async def send(msg):
            if msg["type"] == "http.response.start":
                out["status"] = msg["status"]
            elif msg["type"] == "http.response.body":
                out["body"] += msg.get("body", b"")

        await main.app(scope, receive, send)
        done.set()
        return Resp(out["status"], out["body"].decode())

    def _run(self, method, path, body=None, form=None, headers=None):
        return asyncio.run_coroutine_threadsafe(self._call(method, path, body, form, headers), self.loop).result(15)

    def post_form(self, path, form):
        return self._run("POST", path, form=form)

    def get(self, path, headers=None):
        return self._run("GET", path, headers=headers)

    def post(self, path, json=None, headers=None):
        return self._run("POST", path, json, headers=headers)


class FakeWS:
    def __init__(self):
        self.messages = []

    async def send_text(self, text):
        self.messages.append(json.loads(text))


@contextlib.contextmanager
def running_server():
    loop = asyncio.new_event_loop()
    stop = None
    ready = threading.Event()

    async def runner():
        nonlocal stop
        stop = asyncio.Event()
        async with main.lifespan(main.app):
            ready.set()
            await stop.wait()

    t = threading.Thread(target=lambda: loop.run_until_complete(runner()), daemon=True)
    t.start()
    assert ready.wait(10)
    try:
        yield AsgiClient(loop)
    finally:
        loop.call_soon_threadsafe(stop.set)
        t.join(5)


def wait_for(pred, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def main_test():
    global DEVICE
    args = SimpleNamespace(device_id="yoga-001", prefix="yoga-cleaner", username="", password="", tls=False, ca_cert="", speed=1)
    DEVICE = MockDevice(args)
    DEVICE.client = FakeDeviceMqtt()

    with running_server() as c:
        assert c.get("/api/health").json()["mqtt_connected"] is True
        dev = c.get("/api/devices/yoga-001").json()
        assert dev["online"] is False, dev

        # offline device -> 409
        r = c.post("/api/devices/yoga-001/commands", json={"action": "START", "parameters": {"mode": "QUICK"}})
        assert r.status_code == 409, r.text

        # device connects: ONLINE + state
        DEVICE.on_connect(SimpleNamespace(subscribe=lambda *a, **k: None), None, None, SimpleNamespace(is_failure=False), None)
        assert wait_for(lambda: c.get("/api/devices/yoga-001").json()["online"])
        assert wait_for(lambda: (c.get("/api/devices/yoga-001/state").json()["state"] or {}).get("status") == "IDLE")

        ws = FakeWS()
        main.app.state.broadcaster._clients.add(ws)
        # bad request: START without mode -> 422
        assert c.post("/api/devices/yoga-001/commands", json={"action": "START"}).status_code == 422

        r = c.post("/api/devices/yoga-001/commands", json={"action": "START", "parameters": {"mode": "QUICK"}})
        assert r.status_code == 200 and r.json()["result"] == "ACCEPTED", r.text
        assert wait_for(lambda: {"command", "state", "event"} <= {m["type"] for m in ws.messages}), ws.messages
        assert wait_for(lambda: c.get("/api/devices/yoga-001/state").json()["state"]["status"] == "PREPARING")
        assert c.get("/api/devices/yoga-001/history").json()[0]["result"] is None  # session open

        # PAUSE while PREPARING -> backend rejects before sending
        r = c.post("/api/devices/yoga-001/commands", json={"action": "PAUSE"})
        assert r.status_code == 409, r.text

        # duplicate command_id -> device re-ACKs, does not re-execute
        before = DEVICE.status
        dup = {"protocol_version": "1.0", "command_id": "cmd-dup", "device_id": "yoga-001",
               "action": "STOP", "parameters": {}, "timestamp": int(time.time())}
        DEVICE.on_message(None, None, SimpleNamespace(payload=json.dumps(dup).encode()))
        assert DEVICE.status.value == "STOPPED"
        DEVICE.status = before  # pretend it never happened, then replay same id
        DEVICE.on_message(None, None, SimpleNamespace(payload=json.dumps(dup).encode()))
        assert DEVICE.status == before, "duplicate command was executed twice"

        # stale command rejected
        stale = {**dup, "command_id": "cmd-stale", "timestamp": int(time.time()) - 120}
        DEVICE.on_message(None, None, SimpleNamespace(payload=json.dumps(stale).encode()))
        assert DEVICE.recent_cmds["cmd-stale"][0] == "REJECTED"

        # STOP via API -> session closed as STOPPED
        r = c.post("/api/devices/yoga-001/commands", json={"action": "STOP"})
        assert r.json()["result"] == "ACCEPTED", r.text
        assert wait_for(lambda: c.get("/api/devices/yoga-001/history").json()[0]["result"] == "STOPPED")

        # complete a run
        c.post("/api/devices/yoga-001/commands", json={"action": "START", "parameters": {"mode": "QUICK"}})
        with DEVICE.lock:
            DEVICE.status = DeviceStatus.COMPLETED
        DEVICE.publish_state()
        assert wait_for(lambda: c.get("/api/devices/yoga-001/history").json()[0]["result"] == "COMPLETED")
        assert c.get("/api/devices/yoga-001/state").json()["state"]["progress"] == 100

        # telemetry + events
        DEVICE.publish_telemetry()
        assert wait_for(lambda: c.get("/api/devices/yoga-001/state").json()["telemetry"] is not None)
        assert any(e["event"] == "CLEANING_STARTED" for e in c.get("/api/devices/yoga-001/events").json())

        # ACK timeout: device silent
        DEVICE.on_message, real = (lambda *a: None), DEVICE.on_message
        r = c.post("/api/devices/yoga-001/commands", json={"action": "GET_STATUS"})
        assert r.json()["result"] == "TIMEOUT", r.text
        DEVICE.on_message = real

        # invalid payload / device_id mismatch are dropped, not crash
        BACKEND_DISPATCH("yoga-cleaner/yoga-001/state", b"{not json", False)
        BACKEND_DISPATCH("yoga-cleaner/yoga-001/state", json.dumps({"device_id": "evil", "timestamp": 1, "status": "IDLE"}).encode(), False)

        # ---------------- MCP tools + voice agent (fake MiMo) ----------------
        from mcp.client import Client as McpClient
        from app.mcp_server import mcp_server
        from app.voice.agent import VoiceAgent

        DEVICE.on_message = real
        with DEVICE.lock:
            DEVICE.status = DeviceStatus.IDLE
        DEVICE.publish_state()
        assert wait_for(lambda: c.get("/api/devices/yoga-001/state").json()["state"]["status"] == "IDLE")

        async def mcp_checks():
            async with McpClient(mcp_server) as m:
                names = {t.name for t in (await m.list_tools()).tools}
                assert {"list_devices", "get_device_status", "start_cleaning", "stop_cleaning", "get_cleaning_history"} <= names, names
                st = json.loads((await m.call_tool("get_device_status", {})).content[0].text)
                assert st["status"] == "IDLE" and st["online"], st
                r = await m.call_tool("start_cleaning", {"mode": "DEEP_CLEAN"})
                res = json.loads(r.content[0].text)
                assert res["ok"] and res["result"] == "ACCEPTED", res
                bad = await m.call_tool("start_cleaning", {"mode": "NOPE"})
                assert bad.is_error
                hist = (await m.call_tool("get_cleaning_history", {"limit": 3})).content
                assert hist and "mode" in json.loads(hist[0].text), hist

        asyncio.run_coroutine_threadsafe(mcp_checks(), c.loop).result(20)
        assert wait_for(lambda: c.get("/api/devices/yoga-001/state").json()["state"]["mode"] == "DEEP_CLEAN")

        class FakeMimo:
            """Streams like MiMo: control -> tool call, then a 2nd round phrasing the tool result; status -> text."""
            enabled = True
            def __init__(self):
                self.calls = []
            async def chat_stream(self, messages, tools=None):
                self.calls.append(messages)
                assert tools and any(t["function"]["name"] == "stop_cleaning" for t in tools)
                system = messages[0]["content"]
                assert system.startswith("你是") and "现在时间" not in system and '"device_id"' not in system  # static => cacheable
                if messages[-1]["role"] == "tool":
                    res = json.loads(messages[-1]["content"])
                    text = "好的，已经停下来了。" if res["ok"] else "没停成功。"
                    for t in [text[:3], text[3:]]:
                        yield {"type": "delta", "text": t}
                    yield {"type": "message", "message": {"role": "assistant", "content": text}}
                    return
                user = messages[-1]["content"]
                assert user.startswith("【实时信息】") and '"device_id": "yoga-001"' in user, user
                if "停" in user.split("【用户说】")[1]:
                    yield {"type": "message", "message": {"role": "assistant", "content": None, "tool_calls": [
                        {"id": "call_1", "type": "function", "function": {"name": "stop_cleaning", "arguments": "{}"}}]}}
                else:
                    for t in ["现在", "是深度清洁，", "进度很快。"]:
                        yield {"type": "delta", "text": t}
                    yield {"type": "message", "message": {"role": "assistant", "content": "现在是深度清洁，进度很快。"}}

        fake = FakeMimo()
        out = asyncio.run_coroutine_threadsafe(VoiceAgent(fake).run("帮我停下来", [{"role": "user", "content": "你好"}]), c.loop).result(20)
        assert out["reply"] == "好的，已经停下来了。", out          # phrased by the LLM's 2nd round
        assert len(fake.calls) == 2, len(fake.calls)
        assert fake.calls[1][-2]["tool_calls"][0]["id"] == "call_1" and fake.calls[1][-1]["role"] == "tool"
        assert out["actions"][0]["tool"] == "stop_cleaning" and out["actions"][0]["result"]["ok"], out
        assert wait_for(lambda: c.get("/api/devices/yoga-001/state").json()["state"]["status"] == "STOPPED")
        out2 = asyncio.run_coroutine_threadsafe(VoiceAgent(fake).run("现在怎么样"), c.loop).result(20)
        assert out2 == {"reply": "现在是深度清洁，进度很快。", "actions": []}, out2
        assert c.get("/api/voice/status").json()["enabled"] is False  # no key configured in tests

        # ---------------- streaming voice endpoint + streaming TTS parsing ----------------
        import base64 as _b64
        import httpx
        from app.voice.mimo import MimoClient

        sse = (
            'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n'
            f'data: {{"choices":[{{"delta":{{"audio":{{"data":"{_b64.b64encode(b"\x01\x00\x02\x00").decode()}"}}}}}}]}}\n\n'
            f'data: {{"choices":[{{"delta":{{"audio":{{"data":"{_b64.b64encode(b"\x03\x00").decode()}"}}}}}}]}}\n\n'
            "data: [DONE]\n\n"
        )
        seen_body = {}

        def handler(req):
            seen_body.update(json.loads(req.content))
            return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

        mc = MimoClient(main.settings.model_copy(update={"mimo_api_key": "tp-test"}))
        mc._http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://x/v1")

        async def collect():
            return [c async for c in mc.synthesize_stream("你好")]

        chunks = asyncio.run_coroutine_threadsafe(collect(), c.loop).result(10)
        assert chunks == [b"\x01\x00\x02\x00", b"\x03\x00"], chunks
        assert seen_body["stream"] is True and seen_body["audio"]["format"] == "pcm16"
        assert seen_body["messages"][1] == {"role": "assistant", "content": "你好"}

        # streamed chat: content deltas + a tool call split across chunks must be reassembled
        chat_sse = "".join("data: " + json.dumps(o, ensure_ascii=False) + "\n\n" for o in [
            {"choices": [{"delta": {"role": "assistant", "content": ""}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_9", "type": "function", "function": {"name": "start_", "arguments": ""}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "cleaning", "arguments": "{\"mode\": "}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "\"QUICK\"}"}}]}}]},
        ]) + "data: [DONE]\n\n"
        mc._http = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, text=chat_sse)), base_url="https://x/v1")

        async def collect_chat():
            return [e async for e in mc.chat_stream([{"role": "user", "content": "快速清洁"}], [])]

        evs = asyncio.run_coroutine_threadsafe(collect_chat(), c.loop).result(10)
        assert [e["type"] for e in evs] == ["message"], evs
        tc = evs[0]["message"]["tool_calls"][0]
        assert tc["id"] == "call_9" and tc["function"] == {"name": "start_cleaning", "arguments": '{"mode": "QUICK"}'}, tc

        class FakeMimoFull:
            enabled = True
            def __init__(self):
                self.system = None
                self.user = None
                self.tts_inputs = []
            async def chat_stream(self, messages, tools=None):
                self.system, self.user = messages[0]["content"], messages[-1]["content"]
                for t in ["清洁机现在是待机状态，", "随时可以开始。"]:
                    yield {"type": "delta", "text": t}
                yield {"type": "message", "message": {"role": "assistant", "content": "清洁机现在是待机状态，随时可以开始。"}}
            async def synthesize_stream(self, text):
                self.tts_inputs.append(text)
                yield b"\x00\x00" * 10
                yield b"\x00\x00" * 5

        fm = FakeMimoFull()
        main.app.state.mimo, main.app.state.voice_agent = fm, VoiceAgent(fm)
        r = c.post_form("/api/voice/stream", {"text": "现在什么状态", "device_id": "yoga-001"})
        assert r.status_code == 200, r.text
        events = [json.loads(line) for line in r.text.splitlines() if line.strip()]
        types = [e["type"] for e in events]
        assert types[0] == "transcript" and types[-2:] == ["reply", "done"], types
        assert types.count("reply_delta") == 2 and types.count("audio") == 4, types
        # first sentence is already being synthesized before the LLM finished
        assert types.index("audio") < types.index("reply"), types
        assert fm.tts_inputs == ["清洁机现在是待机状态，", "随时可以开始。"], fm.tts_inputs
        reply_ev = next(e for e in events if e["type"] == "reply")
        assert reply_ev["text"] == "清洁机现在是待机状态，随时可以开始。" and reply_ev["actions"] == []
        assert "【实时信息】" in fm.user and '"device_id": "yoga-001"' in fm.user and "现在时间" not in fm.system and '"device_id"' not in fm.system
        assert {"llm_first_ms", "tts_first_ms", "total_ms"} <= set(events[-1]["timings"]), events[-1]

        # ---------------- end-user flow: login -> reserve -> pay (mock) -> start -> complete ----------------
        assert c.get("/api/u/config").json() == {"wechat_login": False, "mock_login": True, "payment_mode": "mock"}
        assert c.post("/api/u/login/wechat", {"code": "x"}).status_code == 400  # WeChat not configured in tests
        t1 = c.post("/api/u/login/guest", {"client_id": "phone-aaaaaaaa"}).json()["token"]
        t2 = c.post("/api/u/login/guest", {"client_id": "phone-bbbbbbbb"}).json()["token"]
        H1, H2 = {"Authorization": f"Bearer {t1}"}, {"Authorization": f"Bearer {t2}"}
        me1 = c.get("/api/u/me", headers=H1).json()
        assert me1["provider"] == "guest" and me1["is_member"] is False, me1
        assert c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "QUICK"}).status_code == 401
        assert c.get("/api/u/me", headers={"Authorization": "Bearer forged.sig"}).status_code == 401

        m = c.get("/api/u/machines/yoga-001", headers=H1).json()
        assert m["available"] and [x["price_cents"] for x in m["modes"]] == [300, 500, 800], m
        assert [x["your_price_cents"] for x in m["modes"]] == [300, 500, 800] and not m["is_member"] and m["currency"] == "CNY"
        assert [p["product"] for p in m["products"]] == ["pack5", "pack10", "monthly"] and m["wallet"]["credits_left"] == 0
        o = c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "QUICK"}, headers=H1).json()
        assert o["status"] == "CREATED" and o["amount_cents"] == 300, o
        r = c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "STANDARD"}, headers=H2)
        assert r.status_code == 409 and "他人" in r.json()["detail"], r.text      # machine reserved by user 1
        o_again = c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "DEEP_CLEAN"}, headers=H1).json()
        assert o_again["id"] == o["id"] and o_again["amount_cents"] == 800        # same reservation, new mode
        assert c.get(f"/api/u/orders/{o['id']}", headers=H2).status_code == 404   # not your order
        assert c.post(f"/api/u/orders/{o['id']}/mock-pay", headers=H2).status_code == 404

        paid = c.post(f"/api/u/orders/{o['id']}/mock-pay", headers=H1).json()
        assert paid["status"] == "RUNNING", paid
        assert wait_for(lambda: c.get("/api/devices/yoga-001/state").json()["state"]["status"] == "PREPARING")
        assert c.get("/api/devices/yoga-001/state").json()["state"]["mode"] == "DEEP_CLEAN"
        assert not c.get("/api/u/machines/yoga-001", headers=H2).json()["available"]
        assert c.post(f"/api/u/orders/{o['id']}/cancel", headers=H1).status_code == 409
        with DEVICE.lock:
            DEVICE.status = DeviceStatus.COMPLETED
        DEVICE.publish_state()
        assert wait_for(lambda: c.get(f"/api/u/orders/{o['id']}", headers=H1).json()["status"] == "COMPLETED")
        assert c.post(f"/api/u/orders/{o['id']}/mock-pay", headers=H1).json()["status"] == "COMPLETED"  # idempotent
        summ = c.get(f"/api/u/orders/{o['id']}", headers=H1).json()["summary"]
        assert summ["my_completed"] == 1 and summ["venue_rank_today"] == 1 and summ["venue_name"] == "科创瑜伽馆", summ
        assert summ["duration_seconds"] >= 0 and summ["claim"] is None, summ   # no efficacy claim unless configured
        assert c.get("/api/u/orders", headers=H1).json()[0]["id"] == o["id"]

        # ---- rating + venues / cleanliness score
        assert c.post(f"/api/u/orders/{o['id']}/rating", {"stars": 6}, headers=H1).status_code == 422
        assert c.post(f"/api/u/orders/{o['id']}/rating", {"stars": 5}, headers=H2).status_code == 404
        rated = c.post(f"/api/u/orders/{o['id']}/rating", {"stars": 5, "comment": "很干净"}, headers=H1).json()
        assert rated["rating"] == 5 and rated["rating_comment"] == "很干净", rated

        near = c.get("/api/u/venues?lat=22.5405&lng=113.9534").json()
        assert near["located"] and near["venues"][0]["id"] == "v-home", near["venues"][0]
        dists = [v["distance_km"] for v in near["venues"]]
        assert dists == sorted(dists) and dists[0] < 0.01, dists
        home = near["venues"][0]
        assert home["demo"] is False and home["machines"] == 1 and home["rating_avg"] == 5.0 and home["completed_7d"] >= 1, home
        assert home["score"] is not None and 0 <= home["score"] <= 100 and home["stars"] == round(home["score"] / 20, 1), home
        assert all(v["demo"] for v in near["venues"][1:])
        demo_scores = {v["id"]: v["score"] for v in near["venues"][1:]}
        assert all(isinstance(x, int) and 0 <= x <= 100 for x in demo_scores.values()), demo_scores
        again = {v["id"]: v["score"] for v in c.get("/api/u/venues?lat=22.5405&lng=113.9534").json()["venues"][1:]}
        assert again == demo_scores, "demo scores must be stable between refreshes"
        assert c.get("/api/u/venues").json()["located"] is False          # no location -> default centre
        assert c.get("/api/u/venues?lat=999&lng=1").status_code == 422
        det = c.get("/api/u/venues/v-home").json()
        assert [b["key"] for b in det["score_breakdown"]] == ["frequency", "completion", "availability", "rating"]
        assert det["devices"][0]["device_id"] == "yoga-001", det
        assert "devices" not in c.get("/api/u/venues/v-demo-1").json()   # demo venues have no orderable machines
        assert c.get("/api/u/venues/nope").status_code == 404
        mv = c.get("/api/u/machines/yoga-001").json()["venue"]
        assert mv["id"] == "v-home" and mv["name"] == "科创瑜伽馆" and mv["stars"] == home["stars"] and mv["venue_count"] == 6, mv

        # unpaid reservation expires and frees the machine
        o2 = c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "QUICK"}, headers=H2).json()
        main.app.state.db.update_order(o2["id"], expires_at=time.time() - 1)
        assert c.get("/api/u/machines/yoga-001", headers=H1).json()["available"]
        assert c.get(f"/api/u/orders/{o2['id']}", headers=H2).json()["status"] == "EXPIRED"
        assert c.post(f"/api/u/orders/{o2['id']}/mock-pay", headers=H2).status_code in (200, 409)

        # device rejects START after payment -> refunded
        DEVICE.water_level = 0
        o3 = c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "QUICK"}, headers=H1).json()
        r3 = c.post(f"/api/u/orders/{o3['id']}/mock-pay", headers=H1).json()
        assert r3["status"] == "REFUNDED" and "water" in r3["message"], r3
        DEVICE.water_level = 100

        # admin views
        assert any(x["id"] == o["id"] for x in c.get("/api/orders").json())
        st = c.get("/api/stats").json()
        assert st["payment_mode"] == "mock" and set(st) == {"payment_mode", "today", "week", "total"}, st
        tot = st["total"]
        assert tot["revenue_cents"] == 800 and tot["paid_orders"] == 1 and tot["refunds"] >= 1, tot   # refunded order not counted
        assert tot["completed"] >= 2 and tot["cleanings"] >= tot["completed"] and tot["cleaning_seconds"] >= 0, tot
        assert st["today"]["revenue_cents"] == 800 and st["week"] == st["today"]
        assert c.get("/api/stats?device_id=nope").json()["total"]["revenue_cents"] == 0
        qr = c.get("/api/devices/yoga-001/qrcode.svg")
        assert qr.status_code == 200 and "<svg" in qr.text
        assert c.get("/api/devices/yoga-001/wxacode.png").status_code == 400      # WeChat not configured

        # ---- guest -> member (50% off), order merge, overseas pricing
        g_orders = len(c.get("/api/u/orders", headers=H1).json())
        mem = c.post("/api/u/login/mock", {"client_id": "phone-aaaaaaaa", "provider": "apple"}, headers=H1).json()
        assert mem["user"]["is_member"] and mem["user"]["provider"] == "mock_apple" and mem["merged_orders"] == g_orders, mem
        HM = {"Authorization": f"Bearer {mem['token']}"}
        assert len(c.get("/api/u/orders", headers=HM).json()) == g_orders           # guest history kept
        assert c.get("/api/u/orders", headers=H1).json() == []                       # moved away from the guest
        e1 = c.post("/api/u/login/mock", {"client_id": "phone-cccccccc", "provider": "email", "email": "Amy@Example.com", "nickname": "amy"}).json()
        e2 = c.post("/api/u/login/mock", {"client_id": "phone-dddddddd", "provider": "email", "email": "amy@example.com"}).json()
        assert e1["user"]["id"] == e2["user"]["id"] and e1["user"]["nickname"] == "amy", (e1, e2)   # same email = same account
        assert c.post("/api/u/login/mock", {"client_id": "phone-cccccccc", "provider": "email", "email": "not-an-email"}).status_code == 422
        mm = c.get("/api/u/machines/yoga-001", headers=HM).json()
        assert mm["is_member"] and [x["your_price_cents"] for x in mm["modes"]] == [300, 500, 800], mm   # no member discount any more
        ov = c.get("/api/u/machines/yoga-001?region=oversea", headers=HM).json()
        assert ov["currency"] == "USD" and [x["price_cents"] for x in ov["modes"]] == [200, 300, 400]
        assert [x["your_price_cents"] for x in ov["modes"]] == [200, 300, 400] and ov["modes"][0]["label_en"] == "Quick", ov
        assert ov["venue"]["name_en"] == "KeChuang Yoga" and ov["venue"]["grade_key"] in ("excellent", "good", "fair", "poor", "none")
        om = c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "QUICK", "region": "oversea"}, headers=HM).json()
        assert om["amount_cents"] == 200 and om["currency"] == "USD" and om["region"] == "oversea", om
        assert c.post(f"/api/u/orders/{om['id']}/mock-pay", headers=HM).json()["status"] == "RUNNING"
        with DEVICE.lock:
            DEVICE.status = DeviceStatus.COMPLETED
        DEVICE.publish_state()
        assert wait_for(lambda: c.get(f"/api/u/orders/{om['id']}", headers=HM).json()["status"] == "COMPLETED")
        assert c.get(f"/api/u/orders/{om['id']}", headers=HM).json()["machine"]["currency"] == "USD"
        st2 = c.get("/api/stats").json()["total"]
        assert st2["revenue_by_currency"] == {"CNY": 800, "USD": 200} and st2["revenue_cents"] == 800, st2   # never mix currencies
        assert c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "QUICK", "region": "mars"}, headers=HM).status_code == 422

        # ---------------- NFC studio mats: studio mat free (billed to studio) vs personal mat paid ----------------
        with DEVICE.lock:
            DEVICE.status = DeviceStatus.IDLE
        DEVICE.publish_state()
        assert wait_for(lambda: c.get("/api/devices/yoga-001/state").json()["state"]["status"] == "IDLE")
        info = c.get("/api/u/machines/yoga-001/mat").json()
        assert info["simulate"] and len(info["studio_mats"]) == 12 and info["detection"] is None, info
        tag3 = info["studio_mats"][2]["tag"]
        HG = H2  # a guest
        det = c.post("/api/u/machines/yoga-001/simulate-mat", {"tag": tag3}).json()
        assert det["kind"] == "studio" and det["label"] == "公用垫 #03", det
        so = c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "QUICK"}, headers=HG).json()
        assert so["status"] == "RUNNING" and so["amount_cents"] == 0 and so["billed_to"] == "venue" and so["mat_tag"] == tag3, so
        assert c.get("/api/u/machines/yoga-001/mat").json()["detection"] is None          # consumed by the order
        with DEVICE.lock:
            DEVICE.status = DeviceStatus.COMPLETED
        DEVICE.publish_state()
        assert wait_for(lambda: c.get(f"/api/u/orders/{so['id']}", headers=HG).json()["status"] == "COMPLETED")
        m3 = next(m for m in c.get("/api/venues/v-home/mats").json() if m["tag"] == tag3)
        assert m3["clean_count"] == 1 and m3["last_cleaned_at"], m3                         # per-mat cleaning log
        stn = c.get("/api/stats").json()["total"]
        assert stn["studio_cleans"] == 1 and stn["studio_fee_by_currency"] == {"CNY": 50}, stn
        assert stn["revenue_by_currency"] == {"CNY": 800, "USD": 200}, stn                 # studio clean is not user revenue
        vd = c.get("/api/u/venues/v-home").json()["studio_mats"]
        assert vd["count"] == 12 and vd["cleaned_today"] == 1 and vd["last_cleaned_at"], vd

        # another studio's tagged mat -> cleaned as a personal mat (user pays)
        main.app.state.db.add_mat("04:FF:00:11:22:33:44", "v-demo-1", "公用垫 #01")
        assert c.post("/api/u/machines/yoga-001/simulate-mat", {"tag": "04:FF:00:11:22:33:44"}).json()["kind"] == "foreign"
        fo = c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "QUICK"}, headers=HG).json()
        assert fo["status"] == "CREATED" and fo["amount_cents"] == 300 and fo["billed_to"] == "user", fo
        c.post(f"/api/u/orders/{fo['id']}/cancel", headers=HG)

        # no tag -> personal mat; real hardware path: MQTT event MAT_DETECTED
        assert c.post("/api/u/machines/yoga-001/simulate-mat", {"tag": None}).json()["kind"] == "personal"
        BACKEND_DISPATCH("yoga-cleaner/yoga-001/event", json.dumps({"protocol_version": "1.0", "device_id": "yoga-001", "timestamp": int(time.time()),
                         "event": "MAT_DETECTED", "message": "", "data": {"tag": tag3}}).encode(), False)
        assert wait_for(lambda: (c.get("/api/u/machines/yoga-001/mat").json()["detection"] or {}).get("kind") == "studio")
        main.app.state.mat_service._detections["yoga-001"]["at"] -= 999                     # stale reading expires
        assert c.get("/api/u/machines/yoga-001/mat").json()["detection"] is None
        new = c.post("/api/venues/v-home/mats").json()
        assert new["label"] == "公用垫 #13" and len(c.get("/api/venues/v-home/mats").json()) == 13
        assert c.post("/api/venues/nope/mats").status_code == 404

        # ---------------- prepaid passes: credit packs / monthly replace the member discount ----------------
        assert c.post("/api/u/passes", {"product": "pack5"}, headers=HG).status_code == 403          # guests must sign in
        w = c.post("/api/u/passes", {"product": "pack5"}, headers=HM).json()["wallet"]
        assert w == {"credits_left": 5, "monthly_until": None}, w
        assert c.get("/api/u/passes", headers=HM).json()["wallet"]["credits_left"] == 5
        assert c.get("/api/u/passes?region=oversea", headers=HM).json()["wallet"]["credits_left"] == 0   # wallets are per region
        with DEVICE.lock:
            DEVICE.status = DeviceStatus.IDLE
        DEVICE.publish_state()
        assert wait_for(lambda: c.get("/api/devices/yoga-001/state").json()["state"]["status"] == "IDLE")
        po = c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "DEEP_CLEAN"}, headers=HM).json()
        assert po["status"] == "RUNNING" and po["amount_cents"] == 0 and po["billed_to"] == "pass" and po["pay_channel"] == "credit", po
        assert c.get("/api/u/machines/yoga-001", headers=HM).json()["wallet"]["credits_left"] == 4
        with DEVICE.lock:
            DEVICE.status = DeviceStatus.COMPLETED
        DEVICE.publish_state()
        assert wait_for(lambda: c.get(f"/api/u/orders/{po['id']}", headers=HM).json()["status"] == "COMPLETED")
        # machine refuses to start -> the credit comes back
        DEVICE.water_level = 0
        pf = c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "QUICK"}, headers=HM).json()
        assert pf["status"] == "REFUNDED" and "退回" in pf["message"], pf
        DEVICE.water_level = 100
        assert c.get("/api/u/passes", headers=HM).json()["wallet"]["credits_left"] == 4
        # studio mat still wins over credits (free for the user, no credit used)
        c.post("/api/u/machines/yoga-001/simulate-mat", {"tag": tag3})
        sm = c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "QUICK"}, headers=HM).json()
        assert sm["billed_to"] == "venue", sm
        with DEVICE.lock:
            DEVICE.status = DeviceStatus.COMPLETED
        DEVICE.publish_state()
        assert wait_for(lambda: c.get(f"/api/u/orders/{sm['id']}", headers=HM).json()["status"] == "COMPLETED")
        assert c.get("/api/u/passes", headers=HM).json()["wallet"]["credits_left"] == 4
        # monthly pass: used before credits; renewing extends it
        w1 = c.post("/api/u/passes", {"product": "monthly"}, headers=HM).json()["wallet"]
        w2 = c.post("/api/u/passes", {"product": "monthly"}, headers=HM).json()["wallet"]
        assert round((w2["monthly_until"] - w1["monthly_until"]) / 86400) == 30, (w1, w2)
        mo = c.post("/api/u/orders", {"device_id": "yoga-001", "mode": "STANDARD"}, headers=HM).json()
        assert mo["pay_channel"] == "monthly" and mo["amount_cents"] == 0, mo
        assert c.get("/api/u/passes", headers=HM).json()["wallet"]["credits_left"] == 4               # monthly first
        with DEVICE.lock:
            DEVICE.status = DeviceStatus.COMPLETED
        DEVICE.publish_state()
        assert wait_for(lambda: c.get(f"/api/u/orders/{mo['id']}", headers=HM).json()["status"] == "COMPLETED")
        stp = c.get("/api/stats").json()["total"]
        assert stp["passes_sold"] == 3 and stp["revenue_by_currency"]["CNY"] == 800 + 2000 + 4900 * 2, stp   # pass sales = revenue
        assert c.post("/api/u/passes", {"product": "lifetime"}, headers=HM).status_code == 422

        # LWT -> offline
        BACKEND_DISPATCH("yoga-cleaner/yoga-001/availability", json.dumps({"device_id": "yoga-001", "status": "OFFLINE", "timestamp": 0}).encode(), True)
        assert wait_for(lambda: not c.get("/api/devices/yoga-001").json()["online"])

        cmds = c.get("/api/devices/yoga-001/commands").json()
        assert {x["result"] for x in cmds} >= {"ACCEPTED", "TIMEOUT"}, cmds
    print("ALL LOOPBACK CHECKS PASSED")


if __name__ == "__main__":
    main_test()
