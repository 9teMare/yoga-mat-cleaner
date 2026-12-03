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

    async def _call(self, method, path, body):
        path, _, qs = path.partition("?")
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
            "path": path, "raw_path": path.encode(), "query_string": qs.encode(), "root_path": "",
            "headers": [(b"host", b"test"), (b"content-type", b"application/json")],
            "client": ("127.0.0.1", 1), "server": ("test", 80),
        }
        sent, done = [False], asyncio.Event()
        data = json.dumps(body).encode() if body is not None else b""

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

    def _run(self, method, path, body=None):
        return asyncio.run_coroutine_threadsafe(self._call(method, path, body), self.loop).result(15)

    def get(self, path):
        return self._run("GET", path)

    def post(self, path, json=None):
        return self._run("POST", path, json)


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

        # LWT -> offline
        BACKEND_DISPATCH("yoga-cleaner/yoga-001/availability", json.dumps({"device_id": "yoga-001", "status": "OFFLINE", "timestamp": 0}).encode(), True)
        assert wait_for(lambda: not c.get("/api/devices/yoga-001").json()["online"])

        cmds = c.get("/api/devices/yoga-001/commands").json()
        assert {x["result"] for x in cmds} >= {"ACCEPTED", "TIMEOUT"}, cmds
    print("ALL LOOPBACK CHECKS PASSED")


if __name__ == "__main__":
    main_test()
