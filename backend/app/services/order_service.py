"""Orders: reserve machine -> pay (simulated) -> start cleaning -> follow device state to completion."""

import asyncio
import logging
import secrets
import time
from typing import Any, Optional

from app.config import Settings
from app.database.db import Database
from app.models.schemas import MODE_SECONDS, Action, CommandRequest, DeviceStatus, StateMessage
from app.services.broadcaster import Broadcaster
from app.services.cleaning_service import CleaningService, CommandError
from app.services.device_service import DeviceService

log = logging.getLogger(__name__)

MODES = [(m, label, MODE_SECONDS[m]) for m, label in (("QUICK", "快速"), ("STANDARD", "标准"), ("DEEP_CLEAN", "深度"))]
STARTABLE = {DeviceStatus.IDLE, DeviceStatus.COMPLETED, DeviceStatus.STOPPED}
ACTIVE_ORDER = ["CREATED", "PAID", "RUNNING"]  # CREATED reserves the machine until it expires
FINISH = {DeviceStatus.COMPLETED: "COMPLETED", DeviceStatus.STOPPED: "STOPPED", DeviceStatus.ERROR: "INTERRUPTED", DeviceStatus.IDLE: "INTERRUPTED"}


class OrderError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


class OrderService:
    def __init__(self, db: Database, devices: DeviceService, cleaning: CleaningService, broadcaster: Broadcaster, settings: Settings):
        self.db, self.devices, self.cleaning, self.bc, self.s = db, devices, cleaning, broadcaster, settings
        self._locks: dict[str, asyncio.Lock] = {}
        devices.state_listeners.append(self.on_device_state)

    # ------------------------------------------------------------------ pricing / availability
    def price(self, mode: str) -> int:
        return {"QUICK": self.s.price_quick_cents, "STANDARD": self.s.price_standard_cents, "DEEP_CLEAN": self.s.price_deep_clean_cents}[mode]

    def modes(self) -> list[dict[str, Any]]:
        return [{"mode": m, "label": label, "seconds": seconds, "price_cents": self.price(m)} for m, label, seconds in MODES]

    def _expire_stale(self, device_id: Optional[str] = None) -> None:
        now = time.time()
        for o in self.db.list_orders(device_id=device_id, statuses=["CREATED"], limit=100):
            if o["expires_at"] < now:
                self.db.update_order_if(o["id"], "CREATED", status="EXPIRED", message="超时未支付")

    def active_order(self, device_id: str) -> Optional[dict[str, Any]]:
        self._expire_stale(device_id)
        rows = self.db.list_orders(device_id=device_id, statuses=ACTIVE_ORDER, limit=1)
        return rows[0] if rows else None

    def machine_view(self, device_id: str, user_id: Optional[int] = None) -> dict[str, Any]:
        snap = self.devices.snapshot(device_id)
        if snap is None:
            raise OrderError(404, "机器不存在")
        state = snap["state"] or {}
        status = state.get("status")
        active = self.active_order(device_id)
        mine = active if active and user_id is not None and active["user_id"] == user_id else None
        available, reason = True, ""
        if not snap["online"]:
            available, reason = False, "机器离线，请稍后再试"
        elif active and not mine:
            available, reason = False, "机器正在被他人使用"
        elif status == "ERROR":
            available, reason = False, "机器故障，请联系管理员"
        elif status and DeviceStatus(status) not in STARTABLE and not mine:
            available, reason = False, "机器正在工作中"
        return {
            "device_id": device_id,
            "online": snap["online"],
            "status": status,
            "mode": state.get("mode"),
            "progress": state.get("progress", 0),
            "remaining_time": state.get("remaining_time", 0),
            "available": available,
            "reason": reason,
            "my_order": public_order(mine) if mine else None,
            "modes": self.modes(),
            "payment_mode": self.s.payment_mode,
            "venue": self._venue_brief(device_id),
        }

    def _venue_brief(self, device_id: str) -> Optional[dict[str, Any]]:
        vs = getattr(self, "venues", None)
        v = vs.venue_of(device_id) if vs else None
        if not v:
            return None
        sm = vs.summary(v, None, None)  # includes the live cleanliness score
        return {"id": v["id"], "name": v["name"], "address": v.get("address", ""), "score": sm["score"], "stars": sm["stars"], "grade": sm["grade"], "venue_count": len(vs.venues)}

    # ------------------------------------------------------------------ order lifecycle
    def _lock(self, device_id: str) -> asyncio.Lock:
        return self._locks.setdefault(device_id, asyncio.Lock())

    async def create(self, user: dict[str, Any], device_id: str, mode: str) -> dict[str, Any]:
        if mode not in {m for m, _, _ in MODES}:
            raise OrderError(422, "无效的清洁模式")
        async with self._lock(device_id):
            view = self.machine_view(device_id, user["id"])
            if view["my_order"] and view["my_order"]["status"] == "CREATED":
                # re-use my unpaid reservation (e.g. user switched mode before paying)
                oid = view["my_order"]["id"]
                self.db.update_order(oid, mode=mode, amount_cents=self.price(mode), expires_at=time.time() + self.s.order_expire_seconds)
                return public_order(self.db.get_order(oid))
            if not view["available"]:
                raise OrderError(409, view["reason"] or "机器暂不可用")
            now = time.time()
            order = {
                "id": "ord_" + time.strftime("%Y%m%d%H%M%S") + secrets.token_hex(3),
                "user_id": user["id"],
                "device_id": device_id,
                "mode": mode,
                "amount_cents": self.price(mode),
                "status": "CREATED",
                "pay_channel": self.s.payment_mode,
                "created_at": now,
                "expires_at": now + self.s.order_expire_seconds,
            }
            self.db.insert_order(order)
        await self._publish(order["id"])
        return public_order(self.db.get_order(order["id"]))

    def get_for_user(self, order_id: str, user: dict[str, Any]) -> dict[str, Any]:
        o = self.db.get_order(order_id)
        if not o or o["user_id"] != user["id"]:
            raise OrderError(404, "订单不存在")
        if o["status"] == "CREATED" and o["expires_at"] < time.time():
            self.db.update_order_if(o["id"], "CREATED", status="EXPIRED", message="超时未支付")
            o = self.db.get_order(order_id)
        return o

    async def cancel(self, order_id: str, user: dict[str, Any]) -> dict[str, Any]:
        o = self.get_for_user(order_id, user)
        if not self.db.update_order_if(o["id"], "CREATED", status="CANCELLED", message="用户取消"):
            raise OrderError(409, "订单已支付或已结束，不能取消")
        await self._publish(o["id"])
        return public_order(self.db.get_order(o["id"]))

    async def mark_paid(self, order_id: str, transaction_id: str) -> dict[str, Any]:
        """Payment confirmed (mock now; WeChat Pay notify later). Idempotent. Then starts the machine."""
        o = self.db.get_order(order_id)
        if not o:
            raise OrderError(404, "订单不存在")
        if o["status"] == "CREATED" and o["expires_at"] < time.time():
            raise OrderError(409, "订单已超时，请重新下单")
        if not self.db.update_order_if(order_id, "CREATED", status="PAID", paid_at=time.time(), transaction_id=transaction_id):
            return public_order(self.db.get_order(order_id))  # already handled (duplicate notify)
        await self._publish(order_id)
        await self._start(order_id)
        return public_order(self.db.get_order(order_id))

    async def _start(self, order_id: str) -> None:
        o = self.db.get_order(order_id)
        try:
            r = await self.cleaning.send_command(o["device_id"], CommandRequest(action=Action.START, parameters={"mode": o["mode"]}))
            ok, msg, cmd_id = r.result == "ACCEPTED", r.message, r.command_id
        except CommandError as e:
            ok, msg, cmd_id = False, e.detail, None
        if ok:
            self.db.update_order(order_id, status="RUNNING", started_at=time.time(), command_id=cmd_id, message="清洁中")
        else:
            log.warning("order %s paid but start failed: %s", order_id, msg)
            # Simulated payment -> refund immediately. With real WeChat Pay this would call the refund API.
            self.db.update_order(order_id, status="REFUNDED" if self.s.payment_mode == "mock" else "START_FAILED", command_id=cmd_id, message=f"启动失败（{msg}），已退款")
        await self._publish(order_id)

    async def on_device_state(self, device_id: str, msg: StateMessage) -> None:
        """Follow the device to completion for the running order."""
        result = FINISH.get(msg.status)
        if not result:
            return
        for o in self.db.list_orders(device_id=device_id, statuses=["RUNNING"], limit=5):
            if msg.status == DeviceStatus.IDLE and time.time() - (o["started_at"] or 0) < 10:
                continue  # stale IDLE right after start
            text = {"COMPLETED": "清洁完成，请取走瑜伽垫", "STOPPED": "清洁已停止", "INTERRUPTED": "清洁中断"}[result]
            if self.db.update_order_if(o["id"], "RUNNING", status=result, finished_at=time.time(), message=text):
                await self._publish(o["id"])

    async def _publish(self, order_id: str) -> None:
        o = self.db.get_order(order_id)
        await self.bc.broadcast("order", o["device_id"], public_order(o))


def public_order(o: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "device_id", "mode", "amount_cents", "status", "message", "created_at", "expires_at", "paid_at", "started_at", "finished_at", "pay_channel", "rating", "rating_comment")
    return {k: o.get(k) for k in keys}
