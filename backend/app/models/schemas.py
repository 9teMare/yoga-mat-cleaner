"""MQTT message schemas (protocol v1.0) and REST API models.

These Pydantic models ARE the protocol contract. docs/硬件对接文档.md mirrors them.
"""

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

PROTOCOL_VERSION = "1.0"
DEVICE_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


class Mode(str, Enum):
    QUICK = "QUICK"
    STANDARD = "STANDARD"
    DEEP_CLEAN = "DEEP_CLEAN"


# Nominal cleaning time per mode (seconds). Shown to users as the estimate; the device's actual run time
# varies around it. Prices/labels for the user flow and the voice assistant read from here.
MODE_SECONDS: dict[str, int] = {"QUICK": 10, "STANDARD": 20, "DEEP_CLEAN": 30}


class Action(str, Enum):
    START = "START"
    STOP = "STOP"
    PAUSE = "PAUSE"
    RESUME = "RESUME"
    SET_MODE = "SET_MODE"
    GET_STATUS = "GET_STATUS"


class DeviceStatus(str, Enum):
    IDLE = "IDLE"
    PREPARING = "PREPARING"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    STOPPED = "STOPPED"
    ERROR = "ERROR"


class AckResult(str, Enum):
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


class Availability(str, Enum):
    ONLINE = "ONLINE"
    OFFLINE = "OFFLINE"


# Which actions are valid in which device state. The device enforces the same table;
# the backend pre-checks it to give the user fast feedback.
ALLOWED_ACTIONS: dict[DeviceStatus, set[Action]] = {
    DeviceStatus.IDLE: {Action.START, Action.STOP, Action.SET_MODE, Action.GET_STATUS},
    DeviceStatus.PREPARING: {Action.STOP, Action.GET_STATUS},
    DeviceStatus.RUNNING: {Action.STOP, Action.PAUSE, Action.GET_STATUS},
    DeviceStatus.PAUSED: {Action.STOP, Action.RESUME, Action.GET_STATUS},
    DeviceStatus.COMPLETED: {Action.START, Action.STOP, Action.SET_MODE, Action.GET_STATUS},
    DeviceStatus.STOPPED: {Action.START, Action.STOP, Action.SET_MODE, Action.GET_STATUS},
    DeviceStatus.ERROR: {Action.STOP, Action.GET_STATUS},  # STOP = try to clear the error
}

ERROR_CODES: dict[int, str] = {
    0: "正常",
    1: "急停按下",
    2: "水位过低",
    3: "电机故障",
    4: "水泵故障",
    5: "温度过高",
    6: "门/盖未关闭",
    99: "未知错误",
}


# ---------------------------------------------------------------------------
# MQTT messages
# ---------------------------------------------------------------------------

class _DeviceMsg(BaseModel):
    model_config = ConfigDict(extra="ignore")
    device_id: str = Field(pattern=DEVICE_ID_PATTERN)
    timestamp: int = Field(ge=0)


class CommandMessage(_DeviceMsg):
    """Backend -> Device, topic {prefix}/{id}/command, QoS 1, not retained."""
    protocol_version: str = PROTOCOL_VERSION
    command_id: str
    action: Action
    parameters: dict[str, Any] = Field(default_factory=dict)


class AckMessage(_DeviceMsg):
    """Device -> Backend, topic {prefix}/{id}/ack, QoS 1."""
    protocol_version: str = PROTOCOL_VERSION
    command_id: str
    result: AckResult
    message: str = ""


class StateMessage(_DeviceMsg):
    """Device -> Backend, topic {prefix}/{id}/state, QoS 1, retained."""
    protocol_version: str = PROTOCOL_VERSION
    status: DeviceStatus
    mode: Optional[Mode] = None
    progress: int = Field(default=0, ge=0, le=100)
    remaining_time: int = Field(default=0, ge=0)
    error_code: int = 0
    # True when progress/remaining_time are not backed by real hardware logic.
    simulated: bool = False


class TelemetryMessage(_DeviceMsg):
    """Device -> Backend, topic {prefix}/{id}/telemetry, QoS 0. Only report sensors that exist."""
    protocol_version: str = PROTOCOL_VERSION
    sensors: dict[str, float | int | bool | str] = Field(default_factory=dict)
    # Names of sensors in `sensors` whose values are fake/demo data.
    simulated_sensors: list[str] = Field(default_factory=list)


class EventMessage(_DeviceMsg):
    """Device -> Backend, topic {prefix}/{id}/event, QoS 1."""
    protocol_version: str = PROTOCOL_VERSION
    event: str
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


class AvailabilityMessage(_DeviceMsg):
    """Device (or broker via LWT) -> Backend, topic {prefix}/{id}/availability, QoS 1, retained."""
    status: Availability
    # LWT payload is fixed at connect time, so its timestamp may be stale/0. Don't trust it.
    timestamp: int = Field(default=0, ge=0)


# ---------------------------------------------------------------------------
# REST API
# ---------------------------------------------------------------------------

class CommandRequest(BaseModel):
    action: Action
    parameters: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_mode(self) -> "CommandRequest":
        if self.action in (Action.START, Action.SET_MODE):
            mode = self.parameters.get("mode")
            if mode not in Mode.__members__:
                raise ValueError(f"parameters.mode is required for {self.action.value}: one of {list(Mode.__members__)}")
        return self


class CommandResponse(BaseModel):
    command_id: str
    device_id: str
    action: Action
    # ACCEPTED / REJECTED / FAILED from the device, or TIMEOUT if no ACK within ack_timeout.
    result: str
    message: str = ""
