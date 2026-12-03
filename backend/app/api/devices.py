"""Device queries: list, details, state, history."""

from fastapi import APIRouter, HTTPException, Query, Request

router = APIRouter(prefix="/api/devices", tags=["devices"])


def _svc(request: Request):
    return request.app.state.device_service


def _get_or_404(request: Request, device_id: str) -> dict:
    snap = _svc(request).snapshot(device_id)
    if snap is None:
        raise HTTPException(404, f"unknown device {device_id}")
    return snap


@router.get("")
def list_devices(request: Request):
    return _svc(request).list_snapshots()


@router.get("/{device_id}")
def get_device(request: Request, device_id: str):
    return _get_or_404(request, device_id)


@router.get("/{device_id}/state")
def get_state(request: Request, device_id: str):
    snap = _get_or_404(request, device_id)
    return {"device_id": device_id, "online": snap["online"], "state": snap["state"], "telemetry": snap["telemetry"]}


@router.get("/{device_id}/history")
def get_history(request: Request, device_id: str, limit: int = Query(50, ge=1, le=500)):
    _get_or_404(request, device_id)
    return _svc(request).db.list_sessions(device_id, limit)


@router.get("/{device_id}/events")
def get_events(request: Request, device_id: str, limit: int = Query(50, ge=1, le=500)):
    _get_or_404(request, device_id)
    return _svc(request).db.list_events(device_id, limit)
