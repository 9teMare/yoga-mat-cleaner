"""WeChat mini program server APIs: login (code2session), access token, unlimited mini program code (小程序码)."""

import logging
import time
from typing import Any, Optional

import httpx

from app.config import Settings

log = logging.getLogger(__name__)
API = "https://api.weixin.qq.com"


class WeChatError(Exception):
    pass


class WeChatClient:
    def __init__(self, settings: Settings):
        self.s = settings
        self._http = httpx.AsyncClient(base_url=API, timeout=10)
        self._token: Optional[str] = None
        self._token_exp = 0.0

    @property
    def enabled(self) -> bool:
        return bool(self.s.wechat_appid and self.s.wechat_secret)

    async def close(self) -> None:
        await self._http.aclose()

    @staticmethod
    def _check(data: dict[str, Any], what: str) -> dict[str, Any]:
        if data.get("errcode"):
            raise WeChatError(f"{what} 失败: errcode={data.get('errcode')} {data.get('errmsg')}")
        return data

    async def code2session(self, code: str) -> dict[str, Any]:
        """wx.login() code -> {openid, session_key, unionid?}. Codes are single-use and short-lived."""
        if not self.enabled:
            raise WeChatError("未配置 WECHAT_APPID / WECHAT_SECRET")
        r = await self._http.get(
            "/sns/jscode2session",
            params={"appid": self.s.wechat_appid, "secret": self.s.wechat_secret, "js_code": code, "grant_type": "authorization_code"},
        )
        data = self._check(r.json(), "code2session")
        if not data.get("openid"):
            raise WeChatError(f"code2session 未返回 openid: {data}")
        return data

    async def access_token(self) -> str:
        """Stable access token (cached until 5 min before expiry)."""
        if self._token and time.time() < self._token_exp:
            return self._token
        r = await self._http.post(
            "/cgi-bin/stable_token",
            json={"grant_type": "client_credential", "appid": self.s.wechat_appid, "secret": self.s.wechat_secret},
        )
        data = self._check(r.json(), "获取 access_token")
        self._token = data["access_token"]
        self._token_exp = time.time() + int(data.get("expires_in", 7200)) - 300
        return self._token

    async def unlimited_code(self, scene: str, page: str, env_version: str = "release", width: int = 430) -> bytes:
        """小程序码 that opens `page` with options.scene = scene (<= 32 chars). Returns PNG bytes."""
        if not self.enabled:
            raise WeChatError("未配置 WECHAT_APPID / WECHAT_SECRET")
        token = await self.access_token()
        r = await self._http.post(
            "/wxa/getwxacodeunlimit",
            params={"access_token": token},
            json={"scene": scene, "page": page, "check_path": env_version == "release", "env_version": env_version, "width": width},
        )
        if r.headers.get("content-type", "").startswith("image/"):
            return r.content
        self._check(r.json(), "生成小程序码")
        raise WeChatError(f"生成小程序码失败: {r.text[:200]}")
