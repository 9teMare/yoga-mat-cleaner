"""Sending commands and correlating ACKs by command_id."""

import asyncio
import logging
import time
import uuid

from app.config import Settings
from app.database.db import Database
from app.models.schemas import (
    ALLOWED_ACTIONS,
    AckMessage,
    CommandMessage,
    CommandRequest,
    CommandResponse,
    DeviceStatus,
)
from app.mqtt.publisher import Publisher
from app.services.broadcaster import Broadcaster
from app.services.device_service import DeviceService

log = logging.getLogger(__name__)


class CommandError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class CleaningService:
    def __init__(self, db: Database, devices: DeviceService, publisher: Publisher, broadcaster: Broadcaster, settings: Settings):
        self.db = db
        self.devices = devices
        self.publisher = publisher
        self.bc = broadcaster
        self.settings = settings
        self._pending: dict[str, asyncio.Future[AckMessage]] = {}

    async def send_command(self, device_id: str, req: CommandRequest) -> CommandResponse:
        snap = self.devices.snapshot(device_id)
        if snap is None:
            raise CommandError(404, f"unknown device {device_id}")
        if not snap["online"]:
            raise CommandError(409, "device is offline")
        if snap["state"]:
            status = DeviceStatus(snap["state"]["status"])
            if req.action not in ALLOWED_ACTIONS[status]:
                raise CommandError(409, f"{req.action.value} not allowed while device is {status.value}")

        command_id = f"cmd-{uuid.uuid4().hex[:12]}"
        msg = CommandMessage(
            command_id=command_id,
            device_id=device_id,
            action=req.action,
            parameters=req.parameters,
            timestamp=int(time.time()),
        )
        self.db.insert_command(command_id, device_id, req.action.value, req.parameters)
        fut: asyncio.Future[AckMessage] = asyncio.get_running_loop().create_future()
        self._pending[command_id] = fut

        try:
            if not self.publisher.publish_command(msg):
                self.db.update_command(command_id, "FAILED", "MQTT publish failed (broker disconnected?)", acked=False)
                raise CommandError(503, "MQTT broker not connected")
            await self.bc.broadcast("command", device_id, {"command_id": command_id, "action": req.action.value, "result": "PENDING"})
            try:
                ack = await asyncio.wait_for(fut, timeout=self.settings.ack_timeout_seconds)
                result, message = ack.result.value, ack.message
            except asyncio.TimeoutError:
                result, message = "TIMEOUT", f"no ACK within {self.settings.ack_timeout_seconds:g}s"
        finally:
            self._pending.pop(command_id, None)

        self.db.update_command(command_id, result, message, acked=result != "TIMEOUT")
        await self.bc.broadcast(
            "command", device_id, {"command_id": command_id, "action": req.action.value, "result": result, "message": message}
        )
        return CommandResponse(command_id=command_id, device_id=device_id, action=req.action, result=result, message=message)

    async def handle_ack(self, msg: AckMessage, retained: bool) -> None:
        fut = self._pending.get(msg.command_id)
        if fut is not None and not fut.done():
            fut.set_result(msg)
            return
        # Late ACK (after timeout) or ACK for a command we didn't send in this process: just record it.
        log.info("late/unknown ACK %s from %s: %s", msg.command_id, msg.device_id, msg.result.value)
        self.db.update_command(msg.command_id, msg.result.value, msg.message + " (late ACK)", acked=True)
        await self.bc.broadcast(
            "command", msg.device_id, {"command_id": msg.command_id, "result": msg.result.value, "message": msg.message, "late": True}
        )
