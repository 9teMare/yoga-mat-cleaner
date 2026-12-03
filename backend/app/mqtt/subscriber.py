"""Incoming MQTT messages: route by topic, validate against the schema, hand off to the asyncio loop."""

import asyncio
import json
import logging
from typing import Awaitable, Callable

from pydantic import BaseModel, ValidationError

from app.config import Settings
from app.models.schemas import AckMessage, AvailabilityMessage, EventMessage, StateMessage, TelemetryMessage

log = logging.getLogger(__name__)

Handler = Callable[[BaseModel, bool], Awaitable[None]]


class Subscriber:
    def __init__(self, settings: Settings, loop: asyncio.AbstractEventLoop, handlers: dict[str, tuple[type[BaseModel], Handler]]):
        """handlers: message_type -> (pydantic model, async handler(msg, retained))."""
        self.settings = settings
        self.loop = loop
        self.handlers = handlers

    def dispatch(self, topic: str, payload: bytes, retained: bool) -> None:
        """Called from the paho network thread."""
        parts = topic.split("/")
        if len(parts) != 3 or parts[0] != self.settings.topic_prefix:
            log.warning("ignoring unexpected topic %s", topic)
            return
        _, device_id, msg_type = parts
        entry = self.handlers.get(msg_type)
        if entry is None:
            return
        model, handler = entry
        try:
            data = json.loads(payload.decode("utf-8"))
            msg = model.model_validate(data)
        except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as e:
            log.warning("invalid %s message from %s: %s | payload=%r", msg_type, device_id, e, payload[:300])
            return
        if getattr(msg, "device_id", None) != device_id:
            log.warning("device_id mismatch on %s: payload says %s", topic, getattr(msg, "device_id", None))
            return
        fut = asyncio.run_coroutine_threadsafe(handler(msg, retained), self.loop)
        fut.add_done_callback(_log_exception)


def _log_exception(fut) -> None:
    if fut.exception() is not None:
        log.error("handler failed", exc_info=fut.exception())


def build_handlers(device_service, cleaning_service) -> dict[str, tuple[type[BaseModel], Handler]]:
    return {
        "ack": (AckMessage, cleaning_service.handle_ack),
        "state": (StateMessage, device_service.handle_state),
        "telemetry": (TelemetryMessage, device_service.handle_telemetry),
        "event": (EventMessage, device_service.handle_event),
        "availability": (AvailabilityMessage, device_service.handle_availability),
    }
