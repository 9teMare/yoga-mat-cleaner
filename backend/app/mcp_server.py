"""MCP server exposing the cleaning machine as tools.

- The voice agent talks to it in-process (mcp.client.Client(mcp_server)) — real MCP protocol, no network hop.
- External MCP clients (Claude Desktop, Cursor, ...) can use it over Streamable HTTP at /mcp/
  when MCP_TOKEN is set (Authorization: Bearer <MCP_TOKEN>).
"""

import time
from typing import Annotated, Any, Literal, Optional

from mcp.server.mcpserver import MCPServer
from pydantic import Field

from app.models.schemas import ERROR_CODES, MODE_SECONDS, Action, CommandRequest
from app.services.cleaning_service import CommandError

MODE_CN = {"QUICK": "快速", "STANDARD": "标准", "DEEP_CLEAN": "深度清洁"}
STATUS_CN = {
    "IDLE": "待机",
    "PREPARING": "准备中",
    "RUNNING": "清洁中",
    "PAUSED": "已暂停",
    "COMPLETED": "清洁完成",
    "STOPPED": "已停止",
    "ERROR": "故障",
}
RESULT_CN = {"ACCEPTED": "设备已执行", "REJECTED": "设备拒绝", "FAILED": "设备执行失败", "TIMEOUT": "设备无响应"}

mcp_server = MCPServer(
    "yoga-mat-cleaner",
    instructions="控制和查询瑜伽垫清洁机。设备只有一台时可以省略 device_id。",
)

_services: dict[str, Any] = {}


def bind_services(device_service, cleaning_service) -> None:
    _services["devices"] = device_service
    _services["cleaning"] = cleaning_service


DeviceIdArg = Annotated[Optional[str], Field(description="设备 ID，例如 yoga-001。只有一台设备时可省略")]


def _resolve(device_id: Optional[str]) -> str:
    devices = _services["devices"].list_snapshots()
    if device_id:
        if not any(d["device_id"] == device_id for d in devices):
            raise ValueError(f"没有设备 {device_id}，可用设备: {[d['device_id'] for d in devices]}")
        return device_id
    if len(devices) == 1:
        return devices[0]["device_id"]
    online = [d["device_id"] for d in devices if d["online"]]
    if len(online) == 1:
        return online[0]
    raise ValueError(f"有多台设备，请指定 device_id: {[d['device_id'] for d in devices]}")


def _describe(snap: dict[str, Any]) -> dict[str, Any]:
    s = snap.get("state") or {}
    t = snap.get("telemetry") or {}
    out: dict[str, Any] = {
        "device_id": snap["device_id"],
        "online": snap["online"],
        "status": s.get("status"),
        "status_cn": STATUS_CN.get(s.get("status", ""), "未知") if snap["online"] else "离线",
        "mode": MODE_CN.get(s.get("mode") or "", s.get("mode")),
        "progress_percent": s.get("progress"),
        "remaining_seconds": s.get("remaining_time") or 0,
        "error": ERROR_CODES.get(s.get("error_code", 0)) if s.get("error_code") else None,
        "progress_is_simulated": s.get("simulated", False),
    }
    if not snap["online"] and snap.get("last_seen"):
        out["offline_for_minutes"] = round((time.time() - snap["last_seen"]) / 60)
    if t.get("sensors"):
        out["sensors"] = t["sensors"]
        out["simulated_sensors"] = t.get("simulated_sensors", [])
    return out


async def _command(device_id: Optional[str], action: Action, parameters: Optional[dict] = None) -> dict[str, Any]:
    did = _resolve(device_id)
    try:
        r = await _services["cleaning"].send_command(did, CommandRequest(action=action, parameters=parameters or {}))
    except CommandError as e:
        return {"ok": False, "device_id": did, "error": e.detail}
    return {
        "ok": r.result == "ACCEPTED",
        "device_id": did,
        "result": r.result,
        "result_cn": RESULT_CN.get(r.result, r.result),
        "message": r.message,
    }


@mcp_server.tool()
def list_devices() -> list[dict[str, Any]]:
    """列出所有清洁机及其在线状态、当前状态和进度。"""
    return [_describe(d) for d in _services["devices"].list_snapshots()]


@mcp_server.tool()
def get_device_status(device_id: DeviceIdArg = None) -> dict[str, Any]:
    """查询清洁机当前状态：是否在线、状态、模式、进度百分比、预计剩余秒数、故障和传感器读数。"""
    return _describe(_services["devices"].snapshot(_resolve(device_id)))


@mcp_server.tool()
async def start_cleaning(
    mode: Annotated[Literal["QUICK", "STANDARD", "DEEP_CLEAN"], Field(description=f"QUICK=快速约{MODE_SECONDS['QUICK']}秒, STANDARD=标准约{MODE_SECONDS['STANDARD']}秒, DEEP_CLEAN=深度约{MODE_SECONDS['DEEP_CLEAN']}秒")] = "STANDARD",
    device_id: DeviceIdArg = None,
) -> dict[str, Any]:
    """开始清洁瑜伽垫。仅在待机/完成/已停止状态下可用。"""
    return await _command(device_id, Action.START, {"mode": mode})


@mcp_server.tool()
async def stop_cleaning(device_id: DeviceIdArg = None) -> dict[str, Any]:
    """停止当前清洁；设备处于故障状态时会尝试清除故障。"""
    return await _command(device_id, Action.STOP)


@mcp_server.tool()
async def pause_cleaning(device_id: DeviceIdArg = None) -> dict[str, Any]:
    """暂停正在进行的清洁。"""
    return await _command(device_id, Action.PAUSE)


@mcp_server.tool()
async def resume_cleaning(device_id: DeviceIdArg = None) -> dict[str, Any]:
    """继续已暂停的清洁。"""
    return await _command(device_id, Action.RESUME)


@mcp_server.tool()
def get_cleaning_history(
    limit: Annotated[int, Field(ge=1, le=20, description="返回最近几次")] = 5,
    device_id: DeviceIdArg = None,
) -> list[dict[str, Any]]:
    """查询最近的清洁记录（开始时间、模式、结果、用时）。"""
    did = _resolve(device_id)
    out = []
    for s in _services["devices"].db.list_sessions(did, limit):
        out.append(
            {
                "started_at": time.strftime("%m-%d %H:%M", time.localtime(s["started_at"])),
                "mode": MODE_CN.get(s["mode"] or "", s["mode"]),
                "result": {"COMPLETED": "完成", "STOPPED": "手动停止", "ERROR": "故障", "INTERRUPTED": "异常中断"}.get(s["result"], "进行中"),
                "seconds": round((s["ended_at"] or time.time()) - s["started_at"]),
                "final_progress": s["final_progress"],
            }
        )
    return out
