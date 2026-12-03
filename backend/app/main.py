"""FastAPI entrypoint.  Run:  uvicorn app.main:app --host 0.0.0.0 --port 8000"""

import asyncio
import logging
import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import cleaning, devices, ws
from app.config import get_settings
from app.database.db import Database
from app.mqtt.client import MqttClient
from app.mqtt.publisher import Publisher
from app.mqtt.subscriber import Subscriber, build_handlers
from app.services.broadcaster import Broadcaster
from app.services.cleaning_service import CleaningService
from app.services.device_service import DeviceService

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

    mqtt_client.start()
    watchdog = asyncio.create_task(device_service.offline_watchdog())
    try:
        yield
    finally:
        watchdog.cancel()
        mqtt_client.stop()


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


@app.get("/api/health", tags=["health"])
def health():
    mqtt_ok = app.state.mqtt.connected
    return {"status": "ok" if mqtt_ok else "degraded", "mqtt_connected": mqtt_ok, "broker": f"{settings.mqtt_host}:{settings.mqtt_port}"}


mimetypes.add_type("application/manifest+json", ".webmanifest")

# Serve the exported Next.js dashboard from the same server (mounted last so /api and /ws win).
_dist = Path(settings.frontend_dist)
if _dist.is_dir():
    app.mount("/", StaticFiles(directory=_dist, html=True), name="frontend")
