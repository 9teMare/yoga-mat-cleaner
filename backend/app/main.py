"""FastAPI entrypoint.  Run:  uvicorn app.main:app --host 0.0.0.0 --port 8000"""

import asyncio
import hmac
import logging
import mimetypes
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import admin, cleaning, devices, user, voice, ws
from app.config import get_settings
from app.database.db import Database
from app.mcp_server import bind_services, mcp_server
from app.mqtt.client import MqttClient
from app.mqtt.publisher import Publisher
from app.mqtt.subscriber import Subscriber, build_handlers
from app.services.auth_service import AuthService
from app.services.broadcaster import Broadcaster
from app.services.cleaning_service import CleaningService
from app.services.device_service import DeviceService
from app.services.mat_service import MatService
from app.services.order_service import OrderService
from app.services.venue_service import VenueService
from app.services.wechat import WeChatClient
from app.voice.agent import VoiceAgent
from app.voice.mimo import MimoClient

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    loop = asyncio.get_running_loop()
    db = Database(settings.db_path)
    broadcaster = Broadcaster()
    device_service = DeviceService(db, broadcaster, settings)

    # MqttClient needs the dispatcher, the dispatcher needs services, services need the publisher.
    subscriber_ref: dict[str, Subscriber] = {}
    mqtt_client = MqttClient(settings, lambda t, p, r: subscriber_ref["s"].dispatch(t, p, r))
    publisher = Publisher(mqtt_client, settings)
    cleaning_service = CleaningService(db, device_service, publisher, broadcaster, settings)
    subscriber_ref["s"] = Subscriber(settings, loop, build_handlers(device_service, cleaning_service))

    app.state.db = db
    app.state.broadcaster = broadcaster
    app.state.device_service = device_service
    app.state.cleaning_service = cleaning_service
    app.state.mqtt = mqtt_client
    app.state.settings = settings

    bind_services(device_service, cleaning_service)
    mimo = MimoClient(settings)
    app.state.mimo = mimo
    app.state.voice_agent = VoiceAgent(mimo)
    app.state.auth = AuthService(db, settings)
    wechat = WeChatClient(settings)
    app.state.wechat = wechat
    app.state.order_service = OrderService(db, device_service, cleaning_service, broadcaster, settings)
    app.state.venue_service = VenueService(db, device_service, settings)
    app.state.order_service.venues = app.state.venue_service
    app.state.mat_service = MatService(db, app.state.venue_service, broadcaster)
    app.state.order_service.mats = app.state.mat_service
    app.state.venue_service.mats = app.state.mat_service
    device_service.event_listeners.append(app.state.mat_service.handle_device_event)

    mqtt_client.start()
    watchdog = asyncio.create_task(device_service.offline_watchdog())
    async with AsyncExitStack() as stack:
        if _mcp_http_app is not None:
            await stack.enter_async_context(mcp_server.session_manager.run())
        try:
            yield
        finally:
            watchdog.cancel()
            mqtt_client.stop()
            await mimo.close()
            await wechat.close()


class _BearerAuth:
    """Protects the MCP HTTP endpoint: it can control the machine."""

    def __init__(self, app, token: str):
        self.app, self.token = app, token.encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            auth = dict(scope.get("headers") or []).get(b"authorization", b"")
            if not hmac.compare_digest(auth, b"Bearer " + self.token):
                await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"text/plain")]})
                await send({"type": "http.response.body", "body": b"unauthorized"})
                return
        await self.app(scope, receive, send)


# MCP over Streamable HTTP for external clients, only when MCP_TOKEN is configured. URL: /mcp/
_mcp_http_app = mcp_server.streamable_http_app(streamable_http_path="/", host="0.0.0.0") if settings.mcp_token else None


app = FastAPI(title="Yoga Mat Cleaner Backend", version="1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(devices.router)
app.include_router(cleaning.router)
app.include_router(ws.router)
app.include_router(voice.router)
app.include_router(user.router)
app.include_router(admin.router)
if _mcp_http_app is not None:
    app.mount("/mcp", _BearerAuth(_mcp_http_app, settings.mcp_token))


@app.get("/api/health", tags=["health"])
def health():
    mqtt_ok = app.state.mqtt.connected
    return {"status": "ok" if mqtt_ok else "degraded", "mqtt_connected": mqtt_ok, "broker": f"{settings.mqtt_host}:{settings.mqtt_port}"}


mimetypes.add_type("application/manifest+json", ".webmanifest")

# Serve the exported Next.js dashboard from the same server (mounted last so /api and /ws win).
_dist = Path(settings.frontend_dist)
if _dist.is_dir():
    app.mount("/", StaticFiles(directory=_dist, html=True), name="frontend")
