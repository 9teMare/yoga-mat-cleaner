"""WebSocket endpoint: dashboards receive {"type", "device_id", "data"} pushes.

type = state | telemetry | availability | event | command
"""

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter()


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    bc = ws.app.state.broadcaster
    await bc.connect(ws)
    try:
        while True:
            await ws.receive_text()  # we don't expect client messages; this just keeps the socket open
    except WebSocketDisconnect:
        pass
    finally:
        await bc.disconnect(ws)
