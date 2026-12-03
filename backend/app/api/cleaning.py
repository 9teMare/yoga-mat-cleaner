"""Sending commands to a device."""

from fastapi import APIRouter, HTTPException, Query, Request

from app.models.schemas import CommandRequest, CommandResponse
from app.services.cleaning_service import CommandError

router = APIRouter(prefix="/api/devices", tags=["cleaning"])


@router.post("/{device_id}/commands", response_model=CommandResponse)
async def send_command(request: Request, device_id: str, body: CommandRequest):
    """Publishes the command and waits up to ACK timeout (5s) for the device ACK.

    result = ACCEPTED / REJECTED / FAILED (from device) or TIMEOUT.
    ACCEPTED only means the device took the command; watch state for progress.
    """
    try:
        return await request.app.state.cleaning_service.send_command(device_id, body)
    except CommandError as e:
        raise HTTPException(e.status_code, e.detail)


@router.get("/{device_id}/commands")
def list_commands(request: Request, device_id: str, limit: int = Query(20, ge=1, le=200)):
    return request.app.state.db.list_commands(device_id, limit)
