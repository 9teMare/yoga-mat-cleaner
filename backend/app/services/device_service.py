"""Device registry, latest state/telemetry, online/offline tracking and cleaning-history derivation."""

import asyncio
import json
import logging
import time
from typing import Any, Optional

from app.config import Settings
from app.database.db import Database
from app.models.schemas import (
    ERROR_CODES,
    Availability,
    AvailabilityMessage,
    DeviceStatus,
    EventMessage,
    StateMessage,
    TelemetryMessage,
)
from app.services.broadcaster import Broadcaster

log = logging.getLogger(__name__)

ACTIVE_STATES = {DeviceStatus.PREPARING, DeviceStatus.RUNNING, DeviceStatus.PAUSED}
TERMINAL_RESULT = {
    DeviceStatus.COMPLETED: "COMPLETED",
    DeviceStatus.STOPPED: "STOPPED",
    DeviceStatus.ERROR: "ERROR",
}


class DeviceService:
    def __init__(self, db: Database, broadcaster: Broadcaster, settings: Settings):
        self.db = db
        self.bc = broadcaster
        self.settings = settings
        self.state_listeners: list = []  # async callables (device_id, StateMessage), e.g. order tracking
        self.event_listeners: list = []  # async callables (device_id, EventMessage), e.g. NFC mat detection
        for device_id in settings.device_id_list:
            db.ensure_device(device_id)

    # ------------------------------------------------------------------ queries
    def snapshot(self, device_id: str) -> Optional[dict[str, Any]]:
        row = self.db.get_device(device_id)
        return self._row_to_snapshot(row) if row else None

    def list_snapshots(self) -> list[dict[str, Any]]:
        return [self._row_to_snapshot(r) for r in self.db.list_devices()]

    @staticmethod
    def _row_to_snapshot(row: dict[str, Any]) -> dict[str, Any]:
        state = json.loads(row["state_json"]) if row["state_json"] else None
        if state is not None:
            state["error_message"] = ERROR_CODES.get(state.get("error_code", 0), "未知错误")
        return {
            "device_id": row["device_id"],
            "online": bool(row["online"]),
            "last_seen": row["last_seen"],
            "state": state,
            "telemetry": json.loads(row["telemetry_json"]) if row["telemetry_json"] else None,
        }

    # ------------------------------------------------------------------ helpers
    async def _set_online(self, device_id: str, online: bool, reason: str) -> None:
        row = self.db.get_device(device_id)
        if row is not None and bool(row["online"]) == online:
            return
        self.db.update_device(device_id, online=int(online))
        log.info("device %s -> %s (%s)", device_id, "ONLINE" if online else "OFFLINE", reason)
        await self.bc.broadcast("availability", device_id, {"online": online, "reason": reason})

    async def _touch(self, device_id: str, retained: bool) -> None:
        """Any fresh (non-retained) message proves the device is alive."""
        self.db.ensure_device(device_id)
        if not retained:
            self.db.update_device(device_id, last_seen=time.time())
            await self._set_online(device_id, True, "message received")

    # ------------------------------------------------------------------ MQTT handlers
    async def handle_state(self, msg: StateMessage, retained: bool) -> None:
        await self._touch(msg.device_id, retained)
        data = msg.model_dump(mode="json")
        self.db.update_device(msg.device_id, state_json=json.dumps(data))
        self._track_session(msg)
        snap = self.snapshot(msg.device_id)
        await self.bc.broadcast("state", msg.device_id, snap["state"] if snap else data)
        for listener in self.state_listeners:
            try:
                await listener(msg.device_id, msg)
            except Exception:
                log.exception("state listener failed")

    def _track_session(self, msg: StateMessage) -> None:
        """Derive cleaning history from state transitions (idempotent, safe with retained messages)."""
        open_session = self.db.get_open_session(msg.device_id)
        mode = msg.mode.value if msg.mode else None
        if msg.status in ACTIVE_STATES:
            if open_session is None:
                self.db.open_session(msg.device_id, mode)
            elif open_session["mode"] is None and mode:
                self.db.update_session_mode(open_session["id"], mode)
        elif open_session is not None:
            result = TERMINAL_RESULT.get(msg.status, "INTERRUPTED")  # IDLE mid-run = reboot / lost
            self.db.close_session(open_session["id"], result, msg.progress, msg.error_code)

    async def handle_telemetry(self, msg: TelemetryMessage, retained: bool) -> None:
        await self._touch(msg.device_id, retained)
        data = msg.model_dump(mode="json")
        data["received_at"] = time.time()
        self.db.update_device(msg.device_id, telemetry_json=json.dumps(data))
        await self.bc.broadcast("telemetry", msg.device_id, data)

    async def handle_event(self, msg: EventMessage, retained: bool) -> None:
        await self._touch(msg.device_id, retained)
        self.db.insert_event(msg.device_id, msg.event, msg.message, msg.data, msg.timestamp)
        await self.bc.broadcast("event", msg.device_id, msg.model_dump(mode="json"))
        for listener in self.event_listeners:
            try:
                await listener(msg.device_id, msg)
            except Exception:
                log.exception("event listener failed")

    async def handle_availability(self, msg: AvailabilityMessage, retained: bool) -> None:
        self.db.ensure_device(msg.device_id)
        online = msg.status == Availability.ONLINE
        if online:
            # Start the staleness clock now, even for a retained ONLINE seen at backend startup.
            self.db.update_device(msg.device_id, last_seen=time.time())
        await self._set_online(msg.device_id, online, "availability message" + (" (retained)" if retained else ""))

    # ------------------------------------------------------------------ watchdog
    async def offline_watchdog(self) -> None:
        """Backup for LWT: mark devices offline if they stop sending (heartbeat = state every 30s)."""
        while True:
            await asyncio.sleep(10)
            now = time.time()
            for row in self.db.list_devices():
                if row["online"] and (row["last_seen"] is None or now - row["last_seen"] > self.settings.offline_timeout_seconds):
                    await self._set_online(row["device_id"], False, "heartbeat timeout")
