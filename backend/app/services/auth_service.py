"""End-user accounts and signed bearer tokens (HMAC, no external deps)."""

import base64
import hashlib
import hmac
import json
import secrets
import time
from pathlib import Path
from typing import Any, Optional

from app.config import Settings
from app.database.db import Database

TOKEN_TTL = 30 * 24 * 3600


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class AuthService:
    def __init__(self, db: Database, settings: Settings):
        self.db = db
        self.secret = (settings.user_token_secret or self._load_or_create_secret(settings.db_path)).encode()

    @staticmethod
    def _load_or_create_secret(db_path: str) -> str:
        p = Path(db_path).parent / "user_token.secret"
        if p.exists():
            return p.read_text().strip()
        p.parent.mkdir(parents=True, exist_ok=True)
        s = secrets.token_hex(32)
        p.write_text(s)
        p.chmod(0o600)
        return s

    def issue(self, user_id: int) -> str:
        body = _b64(json.dumps({"uid": user_id, "exp": int(time.time()) + TOKEN_TTL}).encode())
        sig = _b64(hmac.new(self.secret, body.encode(), hashlib.sha256).digest())
        return f"{body}.{sig}"

    def verify(self, token: str) -> Optional[dict[str, Any]]:
        try:
            body, sig = token.split(".", 1)
            expected = _b64(hmac.new(self.secret, body.encode(), hashlib.sha256).digest())
            if not hmac.compare_digest(sig, expected):
                return None
            data = json.loads(_unb64(body))
            if data["exp"] < time.time():
                return None
            return self.db.get_user(int(data["uid"]))
        except Exception:
            return None

    def login(self, provider: str, openid: str, nickname: Optional[str] = None) -> dict[str, Any]:
        user = self.db.upsert_user(provider, openid, nickname)
        return {"token": self.issue(user["id"]), "user": public_user(user)}


def public_user(u: dict[str, Any]) -> dict[str, Any]:
    return {"id": u["id"], "provider": u["provider"], "nickname": u["nickname"] or f"用户{u['id']:04d}", "is_member": u["provider"] != "guest"}
