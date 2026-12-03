"""Application settings, loaded from environment variables / backend/.env."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- MQTT (EMQX Cloud) ---
    mqtt_host: str = "localhost"
    mqtt_port: int = 8883
    mqtt_username: str = ""
    mqtt_password: str = ""
    mqtt_tls: bool = True
    # Path to the CA cert downloaded from the EMQX console. Empty = use system/certifi CAs.
    mqtt_ca_cert: str = ""
    mqtt_client_id: str = "yoga-backend"
    mqtt_keepalive: int = 30
    topic_prefix: str = "yoga-cleaner"

    # --- Protocol timing ---
    ack_timeout_seconds: float = 5.0
    # Mark device offline if nothing heard for this long (backup for LWT). Device heartbeat = 30s.
    offline_timeout_seconds: float = 90.0

    # --- Storage / API ---
    db_path: str = "data/yoga.db"
    # Comma separated device IDs to pre-register so they show up before the first message.
    device_ids: str = "yoga-001"
    cors_origins: str = "http://localhost:3000"
    # Directory of the exported Next.js dashboard (served at /). Ignored if missing.
    frontend_dist: str = "../frontend/out"

    @property
    def device_id_list(self) -> list[str]:
        return [d.strip() for d in self.device_ids.split(",") if d.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
