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

    # --- Voice assistant (Xiaomi MiMo, OpenAI-compatible chat/completions) ---
    # Token Plan key looks like tp-xxxx; pay-as-you-go keys (sk-xxxx) use https://api.xiaomimimo.com/v1
    mimo_api_key: str = ""
    mimo_base_url: str = "https://token-plan-cn.xiaomimimo.com/v1"
    mimo_chat_model: str = "mimo-v2.6-flash"
    mimo_asr_model: str = "mimo-v2.5-asr"
    mimo_tts_model: str = "mimo-v2.5-tts"
    mimo_tts_voice: str = "冰糖"  # 冰糖/茉莉 (女), 苏打/白桦 (男)
    mimo_tts_style: str = "亲切自然的智能家居助手，语气轻快温柔，语速适中偏快"
    mimo_timeout_seconds: float = 30.0

    # --- MCP over HTTP for external clients (Claude Desktop, Cursor...). Disabled unless a token is set. ---
    mcp_token: str = ""

    # --- End users (scan QR -> login -> pay -> clean) ---
    # Public URL of this server, used in the printed QR code, e.g. https://47.112.204.239:8443
    public_base_url: str = ""
    # WeChat mini program (login via wx.login + code2session; mini program codes). Empty = WeChat login disabled.
    wechat_appid: str = ""
    wechat_secret: str = ""
    # "develop" | "trial" | "release": which mini program version a generated 小程序码 opens
    wechat_env_version: str = "release"
    # Allow the simulated login (H5 demo / before WeChat is set up)
    allow_mock_login: bool = True
    # Payment is simulated for now ("mock"); WeChat Pay needs a business entity + merchant account
    payment_mode: str = "mock"
    # List prices per region (smallest currency unit). Guests pay list price; members get member_discount.
    price_quick_cents: int = 300          # cn, CNY
    price_standard_cents: int = 500
    price_deep_clean_cents: int = 800
    oversea_currency: str = "USD"
    oversea_price_quick_cents: int = 200  # oversea
    oversea_price_standard_cents: int = 300
    oversea_price_deep_clean_cents: int = 400
    # Prepaid passes (members only): credits = 1 clean of any mode, never expire, usable at every partner studio;
    # monthly = unlimited cleans for 30 days. Replaces the old member discount.
    pass5_cents: int = 2000               # cn, CNY
    pass10_cents: int = 3500
    monthly_cents: int = 4900
    oversea_pass5_cents: int = 1000       # oversea, USD
    oversea_pass10_cents: int = 1700
    oversea_monthly_cents: int = 2500
    # Studio mats carry an NFC tag: cleaning them is free for the user and billed to the studio per clean.
    studio_per_clean_cents: int = 50          # cn, CNY
    oversea_studio_per_clean_cents: int = 10  # oversea, USD
    # Until the hardware NFC reader exists, let the user page simulate "which mat the machine read".
    simulate_nfc: bool = True
    order_expire_seconds: int = 300
    # Optional efficacy claim shown after cleaning. ONLY fill in with a third-party lab report for THIS machine,
    # e.g. CLEAN_CLAIM_TEXT=对金黄色葡萄球菌、大肠杆菌杀灭率≥99.9%  CLEAN_CLAIM_SOURCE=XX检测中心 报告编号XXXX
    # (China's Advertising Law forbids disease-prevention claims and unsourced data for non-medical products.)
    clean_claim_text: str = ""
    clean_claim_source: str = ""
    # Venue list (nearby studios / gyms). Defaults to the bundled seed file.
    venues_file: str = ""
    # Map centre when the user denies location (GCJ-02): Shenzhen Nanshan
    default_lat: float = 22.5405
    default_lng: float = 113.9534
    # HMAC secret for user tokens. Empty = generated once and stored next to the database.
    user_token_secret: str = ""

    @property
    def device_id_list(self) -> list[str]:
        return [d.strip() for d in self.device_ids.split(",") if d.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
