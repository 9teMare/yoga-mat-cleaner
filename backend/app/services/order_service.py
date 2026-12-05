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
MODE_EN = {"QUICK": "Quick", "STANDARD": "Standard", "DEEP_CLEAN": "Deep"}
REGIONS = ("cn", "oversea")


def is_member(user: Optional[dict[str, Any]]) -> bool:
    """Guests (anonymous, auto-created) pay list price; any signed-in account is a member."""
    return bool(user) and user.get("provider") != "guest"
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
    def currency(self, region: str) -> str:
        return self.s.oversea_currency if region == "oversea" else "CNY"

    def price(self, mode: str, region: str = "cn") -> int:
        """List price (guests)."""
        if region == "oversea":
            return {"QUICK": self.s.oversea_price_quick_cents, "STANDARD": self.s.oversea_price_standard_cents, "DEEP_CLEAN": self.s.oversea_price_deep_clean_cents}[mode]
        return {"QUICK": self.s.price_quick_cents, "STANDARD": self.s.price_standard_cents, "DEEP_CLEAN": self.s.price_deep_clean_cents}[mode]

    def price_for(self, user: Optional[dict[str, Any]], mode: str, region: str) -> int:
        """Single clean: same price for everyone (savings come from prepaid passes, not a member discount)."""
        return self.price(mode, region)

    def modes(self, region: str = "cn", user: Optional[dict[str, Any]] = None) -> list[dict[str, Any]]:
        return [
            {
                "mode": m, "label": label, "label_en": MODE_EN[m], "seconds": seconds,
                "price_cents": self.price(m, region),
                "your_price_cents": self.price_for(user, m, region),
                "currency": self.currency(region),
            }
            for m, label, seconds in MODES
        ]

    # ------------------------------------------------------------------ prepaid passes
    def products(self, region: str = "cn") -> list[dict[str, Any]]:
        o = region == "oversea"
        p5, p10, mo = ((self.s.oversea_pass5_cents, self.s.oversea_pass10_cents, self.s.oversea_monthly_cents) if o
                       else (self.s.pass5_cents, self.s.pass10_cents, self.s.monthly_cents))
        cur = self.currency(region)
        return [
            {"product": "pack5", "credits": 5, "days": None, "price_cents": p5, "per_clean_cents": p5 // 5, "currency": cur},
            {"product": "pack10", "credits": 10, "days": None, "price_cents": p10, "per_clean_cents": p10 // 10, "currency": cur},
            {"product": "monthly", "credits": None, "days": 30, "price_cents": mo, "per_clean_cents": None, "currency": cur},
        ]

    def wallet(self, user: Optional[dict[str, Any]], region: str = "cn") -> dict[str, Any]:
        if not is_member(user):
            return {"credits_left": 0, "monthly_until": None}
        now = time.time()
        rows = self.db.user_passes(user["id"], region)
        monthly = [r["expires_at"] for r in rows if r["product"] == "monthly" and (r["expires_at"] or 0) > now]
        return {
            "credits_left": sum(r["credits_left"] or 0 for r in rows if r["credits_total"] is not None),
            "monthly_until": max(monthly) if monthly else None,
        }

    def purchase(self, user: dict[str, Any], product: str, region: str) -> dict[str, Any]:
        """Buy a pass (payment simulated). Members only: credits belong to an account, usable on any device/studio."""
        if not is_member(user):
            raise OrderError(403, "请先登录再购买次卡或包月")
        prod = next((p for p in self.products(region) if p["product"] == product), None)
        if not prod:
            raise OrderError(422, "无效的套餐")
        now = time.time()
        starts = now
        if product == "monthly":  # renewing extends the current month instead of overlapping it
            starts = max(now, self.wallet(user, region)["monthly_until"] or now)
        self.db.insert_pass({
            "id": "pass_" + time.strftime("%Y%m%d%H%M%S") + secrets.token_hex(3),
            "user_id": user["id"], "product": product, "region": region, "currency": prod["currency"],
            "price_cents": prod["price_cents"], "credits_total": prod["credits"], "credits_left": prod["credits"],
            "starts_at": starts, "expires_at": starts + 30 * 86400 if product == "monthly" else None, "paid_at": now,
        })
        return self.wallet(user, region)

    def _pick_pass(self, user: dict[str, Any], region: str) -> Optional[tuple[str, str]]:
        """Monthly first (free), then the oldest credit pack. Returns (pass_id, channel)."""
        if not is_member(user):
            return None
        now = time.time()
        rows = self.db.user_passes(user["id"], region)
        for r in rows:
            if r["product"] == "monthly" and r["starts_at"] <= now < (r["expires_at"] or 0):
                return r["id"], "monthly"
        for r in rows:
            if r["credits_total"] is not None and (r["credits_left"] or 0) > 0:
                return r["id"], "credit"
        return None

    def _expire_stale(self, device_id: Optional[str] = None) -> None:
        now = time.time()
        for o in self.db.list_orders(device_id=device_id, statuses=["CREATED"], limit=100):
            if o["expires_at"] < now:
                self.db.update_order_if(o["id"], "CREATED", status="EXPIRED", message="超时未支付")

    def active_order(self, device_id: str) -> Optional[dict[str, Any]]:
        self._expire_stale(device_id)
        rows = self.db.list_orders(device_id=device_id, statuses=ACTIVE_ORDER, limit=1)
        return rows[0] if rows else None

    def machine_view(self, device_id: str, user: Optional[dict[str, Any]] = None, region: str = "cn") -> dict[str, Any]:
        user_id = user["id"] if user else None
        snap = self.devices.snapshot(device_id)
        if snap is None:
            raise OrderError(404, "机器不存在")
        state = snap["state"] or {}
        status = state.get("status")
        active = self.active_order(device_id)
        mine = active if active and user_id is not None and active["user_id"] == user_id else None
        available, reason, code = True, "", ""
        if not snap["online"]:
            available, reason, code = False, "机器离线，请稍后再试", "offline"
        elif active and not mine:
            available, reason, code = False, "机器正在被他人使用", "in_use"
        elif status == "ERROR":
            available, reason, code = False, "机器故障，请联系管理员", "fault"
        elif status and DeviceStatus(status) not in STARTABLE and not mine:
            available, reason, code = False, "机器正在工作中", "working"
        return {
            "device_id": device_id,
            "online": snap["online"],
            "status": status,
            "mode": state.get("mode"),
            "progress": state.get("progress", 0),
            "remaining_time": state.get("remaining_time", 0),
            "available": available,
            "reason": reason,
            "reason_code": code,
            "my_order": public_order(mine) if mine else None,
            "modes": self.modes(region, user),
            "currency": self.currency(region),
            "is_member": is_member(user),
            "wallet": self.wallet(user, region),
            "products": self.products(region),
            "payment_mode": self.s.payment_mode,
            "venue": self._venue_brief(device_id),
        }

    def _venue_brief(self, device_id: str) -> Optional[dict[str, Any]]:
        vs = getattr(self, "venues", None)
        v = vs.venue_of(device_id) if vs else None
        if not v:
            return None
        sm = vs.summary(v, None, None)  # includes the live cleanliness score
        return {"id": v["id"], "name": v["name"], "name_en": sm["name_en"], "address": v.get("address", ""), "score": sm["score"],
                "stars": sm["stars"], "grade": sm["grade"], "grade_key": sm["grade_key"], "venue_count": len(vs.venues)}

    # ------------------------------------------------------------------ order lifecycle
    def _lock(self, device_id: str) -> asyncio.Lock:
        return self._locks.setdefault(device_id, asyncio.Lock())

    def studio_fee(self, region: str) -> int:
        return self.s.oversea_studio_per_clean_cents if region == "oversea" else self.s.studio_per_clean_cents

    async def create(self, user: dict[str, Any], device_id: str, mode: str, region: str = "cn") -> dict[str, Any]:
        if mode not in {m for m, _, _ in MODES}:
            raise OrderError(422, "无效的清洁模式")
        if region not in REGIONS:
            raise OrderError(422, "无效的地区")
        mats = getattr(self, "mats", None)
        det = mats.current(device_id) if mats else None
        if det and det["kind"] == "studio":
            return await self._create_studio_order(user, device_id, mode, region, det)
        picked = self._pick_pass(user, region)
        if picked:  # monthly pass / credit pack: free at the machine, starts right away
            return await self._create_pass_order(user, device_id, mode, region, det, *picked)
        amount, list_amount, currency = self.price_for(user, mode, region), self.price(mode, region), self.currency(region)
        async with self._lock(device_id):
            view = self.machine_view(device_id, user, region)
            if view["my_order"] and view["my_order"]["status"] == "CREATED":
                # re-use my unpaid reservation (user switched mode / logged in / region before paying)
                oid = view["my_order"]["id"]
                self.db.update_order(oid, mode=mode, amount_cents=amount, list_amount_cents=list_amount, currency=currency, region=region,
                                     mat_tag=det["tag"] if det else None, expires_at=time.time() + self.s.order_expire_seconds)
                return public_order(self.db.get_order(oid))
            if not view["available"]:
                raise OrderError(409, view["reason"] or "机器暂不可用")
            now = time.time()
            order = {
                "id": "ord_" + time.strftime("%Y%m%d%H%M%S") + secrets.token_hex(3),
                "user_id": user["id"],
                "device_id": device_id,
                "mode": mode,
                "amount_cents": amount,
                "list_amount_cents": list_amount,
                "currency": currency,
                "region": region,
                "billed_to": "user",
                "mat_tag": det["tag"] if det else None,  # a foreign studio's mat is cleaned as a personal mat
                "venue_id": (self._venue_brief(device_id) or {}).get("id"),
                "status": "CREATED",
                "pay_channel": self.s.payment_mode,
                "created_at": now,
                "expires_at": now + self.s.order_expire_seconds,
            }
            self.db.insert_order(order)
        if mats:
            mats.consume(device_id)
        await self._publish(order["id"])
        return public_order(self.db.get_order(order["id"]))

    async def _create_studio_order(self, user: dict[str, Any], device_id: str, mode: str, region: str, det: dict[str, Any]) -> dict[str, Any]:
        """Studio-owned mat (NFC tag of this studio): free for the user, billed to the studio, starts right away."""
        async with self._lock(device_id):
            view = self.machine_view(device_id, user, region)
            mine = view["my_order"]
            if mine and mine["status"] == "CREATED":
                self.db.update_order_if(mine["id"], "CREATED", status="CANCELLED", message="改为门店公用垫")
            elif not view["available"]:
                raise OrderError(409, view["reason"] or "机器暂不可用")
            now = time.time()
            order = {
                "id": "ord_" + time.strftime("%Y%m%d%H%M%S") + secrets.token_hex(3),
                "user_id": user["id"], "device_id": device_id, "mode": mode,
                "amount_cents": 0, "list_amount_cents": self.price(mode, region), "currency": self.currency(region), "region": region,
                "billed_to": "venue", "venue_id": (self._venue_brief(device_id) or {}).get("id"), "mat_tag": det["tag"],
                "studio_fee_cents": self.studio_fee(region),
                "pay_channel": "studio", "status": "CREATED",
                "created_at": now, "expires_at": now + self.s.order_expire_seconds,
            }
            self.db.insert_order(order)
        self.mats.consume(device_id)
        return await self.mark_paid(order["id"], f"STUDIO-{det['tag']}")

    async def _create_pass_order(self, user, device_id, mode, region, det, pass_id: str, channel: str) -> dict[str, Any]:
        async with self._lock(device_id):
            view = self.machine_view(device_id, user, region)
            mine = view["my_order"]
            if mine and mine["status"] == "CREATED":
                self.db.update_order_if(mine["id"], "CREATED", status="CANCELLED", message="改用次卡/包月")
            elif not view["available"]:
                raise OrderError(409, view["reason"] or "机器暂不可用")
            if channel == "credit" and not self.db.take_credit(pass_id):
                raise OrderError(409, "次卡次数不足")
            now = time.time()
            order = {
                "id": "ord_" + time.strftime("%Y%m%d%H%M%S") + secrets.token_hex(3),
                "user_id": user["id"], "device_id": device_id, "mode": mode,
                "amount_cents": 0, "list_amount_cents": self.price(mode, region), "currency": self.currency(region), "region": region,
                "billed_to": "pass", "pass_id": pass_id, "pay_channel": channel,
                "venue_id": (self._venue_brief(device_id) or {}).get("id"), "mat_tag": det["tag"] if det else None,
                "status": "CREATED", "created_at": now, "expires_at": now + self.s.order_expire_seconds,
            }
            self.db.insert_order(order)
        if getattr(self, "mats", None):
            self.mats.consume(device_id)
        return await self.mark_paid(order["id"], f"{channel.upper()}-{pass_id}")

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
        elif o.get("pay_channel") == "credit":
            self.db.return_credit(o["pass_id"])  # give the credit back
            self.db.update_order(order_id, status="REFUNDED", command_id=cmd_id, message=f"启动失败（{msg}），次卡次数已退回")
        elif o.get("pay_channel") == "monthly":
            self.db.update_order(order_id, status="START_FAILED", command_id=cmd_id, message=f"启动失败（{msg}）")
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
                if result == "COMPLETED" and o.get("mat_tag") and self.db.get_mat(o["mat_tag"]):
                    self.db.mark_mat_cleaned(o["mat_tag"], time.time())  # per-mat cleaning log
                await self._publish(o["id"])

    async def _publish(self, order_id: str) -> None:
        o = self.db.get_order(order_id)
        await self.bc.broadcast("order", o["device_id"], public_order(o))


def public_order(o: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "device_id", "mode", "amount_cents", "list_amount_cents", "currency", "region", "status", "message", "created_at",
            "expires_at", "paid_at", "started_at", "finished_at", "pay_channel", "rating", "rating_comment", "billed_to", "mat_tag", "pass_id")
    out = {k: o.get(k) for k in keys}
    out["currency"] = out["currency"] or "CNY"
    out["list_amount_cents"] = out["list_amount_cents"] or out["amount_cents"]
    out["billed_to"] = out["billed_to"] or "user"
    return out
