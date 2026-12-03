"""Mock ESP32 device: speaks protocol v1.0 exactly like the real firmware should.

Use it to develop/test the backend + dashboard before hardware is ready, and as a
reference for the hardware engineer.

    python tools/mock_device.py --device-id yoga-001 --speed 10       # reads backend/.env for broker
    python tools/mock_device.py --host localhost --port 1883 --no-tls  # local broker

All progress / sensor values are SIMULATED and flagged as such.
"""

import argparse
import json
import os
import random
import ssl
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path

import certifi
import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.models.schemas import ALLOWED_ACTIONS, MODE_SECONDS, Action, DeviceStatus, Mode  # noqa: E402

PROTOCOL_VERSION = "1.0"
# Nominal 10 / 20 / 30 s (the estimate users see). Each run takes nominal + 0..2 s (QUICK 10-12 s, ...).
EXTRA_SECONDS = (0.0, 2.0)
PREPARE_SECONDS = 1.5
STALE_COMMAND_SECONDS = 30
HEARTBEAT_SECONDS = 30


class MockDevice:
    def __init__(self, args):
        self.args = args
        self.id = args.device_id
        self.base = f"{args.prefix}/{self.id}"
        self.lock = threading.RLock()

        self.status = DeviceStatus.IDLE
        self.mode = Mode.STANDARD
        self.elapsed = 0.0  # seconds of cleaning done
        self.actual = float(MODE_SECONDS[self.mode.value])  # this run's real duration (randomised at START)
        self.prepare_left = 0.0
        self.error_code = 0
        self.water_level = 100.0
        self.recent_cmds: OrderedDict[str, tuple[str, str]] = OrderedDict()  # command_id -> (result, message)

        self.client = mqtt.Client(CallbackAPIVersion.VERSION2, client_id=self.id, clean_session=True, protocol=mqtt.MQTTv311)
        if args.username:
            self.client.username_pw_set(args.username, args.password)
        if args.tls:
            self.client.tls_set(ca_certs=args.ca_cert or certifi.where(), tls_version=ssl.PROTOCOL_TLS_CLIENT)
        # LWT: broker publishes this (retained) if we vanish without a clean disconnect.
        self.client.will_set(f"{self.base}/availability", json.dumps({"device_id": self.id, "status": "OFFLINE", "timestamp": 0}), qos=1, retain=True)
        self.client.reconnect_delay_set(1, 30)
        self.client.on_connect = self.on_connect
        self.client.on_disconnect = lambda *a: print("[mqtt] disconnected, will reconnect")
        self.client.on_message = self.on_message

    # ------------------------------------------------------------ publishing
    def pub(self, kind: str, payload: dict, qos: int, retain: bool = False):
        self.client.publish(f"{self.base}/{kind}", json.dumps(payload), qos=qos, retain=retain)

    def publish_state(self):
        with self.lock:
            nominal = MODE_SECONDS[self.mode.value]
            frac = min(1.0, self.elapsed / self.actual) if self.actual else 0.0
            progress = 100 if self.status == DeviceStatus.COMPLETED else int(min(99, frac * 100))
            # estimate starts at the nominal time and reaches 0 together with the (random) actual end
            remaining = 0 if self.status in (DeviceStatus.COMPLETED, DeviceStatus.IDLE, DeviceStatus.STOPPED) else round(nominal * (1 - frac))
            self.pub("state", {
                "protocol_version": PROTOCOL_VERSION, "device_id": self.id, "timestamp": int(time.time()),
                "status": self.status.value, "mode": self.mode.value, "progress": progress,
                "remaining_time": max(0, remaining), "error_code": self.error_code, "simulated": True,
            }, qos=1, retain=True)

    def publish_telemetry(self):
        with self.lock:
            running = self.status == DeviceStatus.RUNNING
            self.pub("telemetry", {
                "protocol_version": PROTOCOL_VERSION, "device_id": self.id, "timestamp": int(time.time()),
                "sensors": {"water_level": round(self.water_level), "temperature": round(30 + random.random() * 6, 1), "motor_running": running},
                "simulated_sensors": ["water_level", "temperature"],
            }, qos=0)

    def publish_event(self, event: str, message: str = "", **data):
        self.pub("event", {"protocol_version": PROTOCOL_VERSION, "device_id": self.id, "timestamp": int(time.time()),
                           "event": event, "message": message, "data": data}, qos=1)

    def ack(self, command_id: str, result: str, message: str):
        self.pub("ack", {"protocol_version": PROTOCOL_VERSION, "command_id": command_id, "device_id": self.id,
                         "result": result, "message": message, "timestamp": int(time.time())}, qos=1)

    # ------------------------------------------------------------ MQTT callbacks
    def on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            print(f"[mqtt] connect failed: {reason_code}")
            return
        print(f"[mqtt] connected as {self.id}")
        client.subscribe(f"{self.base}/command", qos=1)
        self.pub("availability", {"device_id": self.id, "status": "ONLINE", "timestamp": int(time.time())}, qos=1, retain=True)
        self.publish_state()

    def on_message(self, client, userdata, msg):
        try:
            cmd = json.loads(msg.payload)
            command_id = str(cmd["command_id"])
        except Exception as e:
            print(f"[cmd] unparseable command dropped: {e}")
            return
        with self.lock:
            # 1) duplicate -> re-send the original ACK, do NOT execute again
            if command_id in self.recent_cmds:
                self.ack(command_id, *self.recent_cmds[command_id])
                return
            result, message = self.execute(cmd)
            self.recent_cmds[command_id] = (result, message)
            while len(self.recent_cmds) > 32:
                self.recent_cmds.popitem(last=False)
        print(f"[cmd] {cmd.get('action')} {cmd.get('parameters')} -> {result}: {message}")
        self.ack(command_id, result, message)
        self.publish_state()

    def execute(self, cmd: dict) -> tuple[str, str]:
        if cmd.get("device_id") != self.id:
            return "REJECTED", "device_id mismatch"
        ts = cmd.get("timestamp", 0)
        if isinstance(ts, int) and ts > 0 and time.time() - ts > STALE_COMMAND_SECONDS:
            return "REJECTED", f"stale command ({int(time.time() - ts)}s old)"
        try:
            action = Action(cmd.get("action"))
        except ValueError:
            return "REJECTED", f"unknown action {cmd.get('action')}"
        if action not in ALLOWED_ACTIONS[self.status]:
            return "REJECTED", f"{action.value} not allowed in {self.status.value}"
        params = cmd.get("parameters") or {}

        if action in (Action.START, Action.SET_MODE):
            try:
                self.mode = Mode(params.get("mode"))
            except ValueError:
                return "REJECTED", f"invalid mode {params.get('mode')}"
            if action == Action.SET_MODE:
                return "ACCEPTED", f"mode set to {self.mode.value}"
            if self.water_level < 10:
                return "REJECTED", "water level too low"
            self.status, self.elapsed, self.prepare_left, self.error_code = DeviceStatus.PREPARING, 0.0, PREPARE_SECONDS, 0
            self.actual = MODE_SECONDS[self.mode.value] + random.uniform(*EXTRA_SECONDS)
            print(f"[run] {self.mode.value}: nominal {MODE_SECONDS[self.mode.value]}s, actual {self.actual:.1f}s")
            self.publish_event("CLEANING_STARTED", mode=self.mode.value)
            return "ACCEPTED", "Command accepted"
        if action == Action.STOP:
            if self.status == DeviceStatus.ERROR:
                self.status, self.error_code = DeviceStatus.IDLE, 0
                return "ACCEPTED", "error cleared"
            if self.status in (DeviceStatus.PREPARING, DeviceStatus.RUNNING, DeviceStatus.PAUSED):
                self.status = DeviceStatus.STOPPED
                self.publish_event("CLEANING_STOPPED", "stopped by remote command")
            return "ACCEPTED", "stopped"
        if action == Action.PAUSE:
            self.status = DeviceStatus.PAUSED
            return "ACCEPTED", "paused"
        if action == Action.RESUME:
            self.status = DeviceStatus.RUNNING
            return "ACCEPTED", "resumed"
        return "ACCEPTED", "status published"  # GET_STATUS

    # ------------------------------------------------------------ main loop
    def run(self):
        self.client.connect_async(self.args.host, self.args.port, keepalive=30)
        self.client.loop_start()
        last_state = last_tel = 0.0
        last_tick = time.time()
        try:
            while True:
                time.sleep(0.25)
                now = time.time()
                dt = (now - last_tick) * self.args.speed
                last_tick = now
                changed = False
                with self.lock:
                    if self.status == DeviceStatus.PREPARING:
                        self.prepare_left -= dt
                        if self.prepare_left <= 0:
                            self.status, changed = DeviceStatus.RUNNING, True
                    elif self.status == DeviceStatus.RUNNING:
                        self.elapsed += dt
                        self.water_level = max(0.0, self.water_level - 0.02 * dt)
                        if self.elapsed >= self.actual:
                            self.status, changed = DeviceStatus.COMPLETED, True
                            self.publish_event("CLEANING_COMPLETED", mode=self.mode.value)
                    running = self.status in (DeviceStatus.PREPARING, DeviceStatus.RUNNING)
                # progress every 1 s while running (runs are only 10-30 s), heartbeat every 30 s otherwise
                if changed or now - last_state >= (1 if running else HEARTBEAT_SECONDS):
                    self.publish_state()
                    last_state = now
                if now - last_tel >= (2 if running else 10):
                    self.publish_telemetry()
                    last_tel = now
        except KeyboardInterrupt:
            # Clean shutdown: publish OFFLINE ourselves (LWT only fires on unexpected disconnects).
            self.pub("availability", {"device_id": self.id, "status": "OFFLINE", "timestamp": int(time.time())}, qos=1, retain=True)
            time.sleep(0.3)
            self.client.disconnect()
            self.client.loop_stop()


def load_env(path: Path) -> dict[str, str]:
    env = {}
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def main():
    env = {**load_env(Path(__file__).resolve().parents[1] / ".env"), **os.environ}
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--device-id", default="yoga-001")
    p.add_argument("--host", default=env.get("MQTT_HOST", "localhost"))
    p.add_argument("--port", type=int, default=int(env.get("MQTT_PORT", 8883)))
    p.add_argument("--username", default=env.get("MOCK_MQTT_USERNAME", env.get("MQTT_USERNAME", "")))
    p.add_argument("--password", default=env.get("MOCK_MQTT_PASSWORD", env.get("MQTT_PASSWORD", "")))
    p.add_argument("--ca-cert", default=env.get("MQTT_CA_CERT", ""))
    p.add_argument("--no-tls", dest="tls", action="store_false", default=env.get("MQTT_TLS", "true").lower() == "true")
    p.add_argument("--prefix", default=env.get("TOPIC_PREFIX", "yoga-cleaner"))
    p.add_argument("--speed", type=float, default=1.0, help="time multiplier, e.g. 10 = cleaning runs 10x faster")
    MockDevice(p.parse_args()).run()


if __name__ == "__main__":
    main()
