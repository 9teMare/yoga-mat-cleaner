"""Admin-side endpoints for the user flow: order list and printable machine QR codes."""

import io
import time
from typing import Optional

import segno
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from app.services.order_service import public_order
from app.services.wechat import WeChatError

router = APIRouter(tags=["admin"])
MINI_PROGRAM_PAGE = "pages/machine/machine"


def public_base(request: Request) -> str:
    s = request.app.state.settings
    if s.public_base_url:
        return s.public_base_url.rstrip("/")
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    host = request.headers.get("host", request.url.netloc)
    return f"{proto}://{host}"


@router.get("/api/orders")
def list_orders(request: Request, device_id: Optional[str] = None, limit: int = Query(50, ge=1, le=500)):
    db = request.app.state.db
    out = []
    for o in db.list_orders(device_id=device_id, limit=limit):
        u = db.get_user(o["user_id"]) or {}
        out.append({**public_order(o), "user": {"id": o["user_id"], "provider": u.get("provider")}})
    return out


@router.get("/api/devices/{device_id}/qrcode.svg")
def machine_qrcode(request: Request, device_id: str):
    """QR code for the machine sticker -> H5 user page (works in WeChat and any phone camera)."""
    if request.app.state.device_service.snapshot(device_id) is None:
        raise HTTPException(404, "unknown device")
    url = f"{public_base(request)}/u/?d={device_id}"
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="svg", scale=8, border=2, dark="#111111")
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"X-QR-URL": url})


@router.get("/api/devices/{device_id}/wxacode.png")
async def machine_wxacode(request: Request, device_id: str, env: Optional[str] = None):
    """WeChat 小程序码: opens pages/machine/machine with options.scene = device_id."""
    if request.app.state.device_service.snapshot(device_id) is None:
        raise HTTPException(404, "unknown device")
    s = request.app.state.settings
    try:
        png = await request.app.state.wechat.unlimited_code(device_id, MINI_PROGRAM_PAGE, env or s.wechat_env_version)
    except WeChatError as e:
        raise HTTPException(400, str(e))
    return Response(png, media_type="image/png")


@router.get("/api/stats")
def business_stats(request: Request, device_id: Optional[str] = None):
    """Revenue (simulated payments) and cleaning time: today / last 7 days / all time (server local time)."""
    db = request.app.state.db
    now = time.time()
    today = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
    return {
        "payment_mode": request.app.state.settings.payment_mode,
        "today": db.business_stats(today, device_id),
        "week": db.business_stats(now - 7 * 86400, device_id),
        "total": db.business_stats(0, device_id),
    }
