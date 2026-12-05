"""Venues (yoga studios / gyms hosting machines) and their cleanliness score.

Score (0-100, shown as x.x / 5) — weighted, from real platform data:
  清洁频次 40%  completed cleanings in the last 7 days (1 per machine per day = full marks)
  完成率   20%  completed / all ended sessions, last 30 days
  设备在线 20%  share of machines online now
  用户评价 20%  average post-cleaning star rating, last 30 days
Components without data are skipped and the remaining weights re-normalised.
Demo venues use the same formula on random demo stats (seeded by venue + date: stable within a day).
"""

import json
import logging
import math
import random
import time
from pathlib import Path
from typing import Any, Optional

from app.config import Settings
from app.database.db import Database
from app.services.device_service import DeviceService

log = logging.getLogger(__name__)
SEED = Path(__file__).resolve().parents[1] / "seed" / "venues.json"
WEIGHTS = {"frequency": 0.4, "completion": 0.2, "availability": 0.2, "rating": 0.2}
LABELS = {"frequency": "清洁频次", "completion": "完成率", "availability": "设备在线", "rating": "用户评价"}
STARTABLE = {"IDLE", "COMPLETED", "STOPPED"}


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def score_from(stats: dict[str, Any]) -> dict[str, Any]:
    """stats: machines, online, completed_7d, completion_rate|None, rating_avg|None, rating_count."""
    machines = max(1, stats.get("machines") or 0)
    parts: dict[str, Optional[float]] = {
        "frequency": min(1.0, (stats.get("completed_7d") or 0) / (7 * machines)) if stats.get("machines") else None,
        "completion": stats.get("completion_rate"),
        "availability": (stats.get("online") or 0) / machines if stats.get("machines") else None,
        "rating": (stats["rating_avg"] - 1) / 4 if stats.get("rating_avg") is not None and stats.get("rating_count") else None,
    }
    used = {k: v for k, v in parts.items() if v is not None}
    if not used or (stats.get("completed_7d") or 0) == 0 and not stats.get("rating_count"):
        # a machine that has never cleaned anything has no meaningful cleanliness score yet
        return {"score": None, "stars": None, "grade": "暂无评分", "grade_key": "none", "breakdown": _breakdown(parts)}
    wsum = sum(WEIGHTS[k] for k in used)
    score = round(100 * sum(WEIGHTS[k] * v for k, v in used.items()) / wsum)
    grade = "优秀" if score >= 90 else "良好" if score >= 75 else "一般" if score >= 60 else "待改进"
    key = "excellent" if score >= 90 else "good" if score >= 75 else "fair" if score >= 60 else "poor"
    return {"score": score, "stars": round(score / 20, 1), "grade": grade, "grade_key": key, "breakdown": _breakdown(parts)}


def _breakdown(parts: dict[str, Optional[float]]) -> list[dict[str, Any]]:
    return [{"key": k, "label": LABELS[k], "weight": WEIGHTS[k], "value": None if v is None else round(v * 100)} for k, v in parts.items()]


class VenueService:
    def __init__(self, db: Database, devices: DeviceService, settings: Settings):
        self.db, self.devices, self.s = db, devices, settings
        path = Path(settings.venues_file) if settings.venues_file else SEED
        self.venues: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))["venues"]
        for v in self.venues:
            for did in v.get("device_ids", []):
                db.ensure_device(did)
        log.info("loaded %d venues from %s", len(self.venues), path)

    def venue_of(self, device_id: str) -> Optional[dict[str, Any]]:
        return next((v for v in self.venues if device_id in v.get("device_ids", [])), None)

    def _live_stats(self, v: dict[str, Any]) -> dict[str, Any]:
        ids = v.get("device_ids", [])
        snaps = [s for s in (self.devices.snapshot(d) for d in ids) if s]
        now = time.time()
        s7 = self.db.session_stats(ids, now - 7 * 86400)
        s30 = self.db.session_stats(ids, now - 30 * 86400)
        r30 = self.db.rating_stats(ids, now - 30 * 86400)
        last = self.db.last_completed_at(ids)
        return {
            "machines": len(ids),
            "online": sum(1 for s in snaps if s["online"]),
            "available": sum(1 for s in snaps if s["online"] and (s["state"] or {}).get("status") in STARTABLE),
            "completed_7d": s7["completed"],
            "completion_rate": (s30["completed"] / s30["ended"]) if s30["ended"] else None,
            "rating_avg": round(r30["avg"], 2) if r30["avg"] is not None else None,
            "rating_count": r30["count"],
            "last_cleaned_at": last,
        }

    @staticmethod
    def _demo_stats(v: dict[str, Any]) -> dict[str, Any]:
        """Random demo numbers, seeded by venue id + date so they don't jump around between refreshes."""
        rng = random.Random(f"{v['id']}-{time.strftime('%Y-%m-%d')}")
        machines = rng.randint(1, 3)
        online = 0 if rng.random() < 0.1 else machines - (1 if machines > 1 and rng.random() < 0.25 else 0)
        rating_count = rng.randint(3, 120)
        # a fixed point in today's timeline -> "last cleaned" grows naturally as the day goes on
        day_start = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
        last = min(time.time() - 60, day_start + rng.uniform(6 * 3600, 20 * 3600)) if online else time.time() - rng.uniform(1, 3) * 86400
        return {
            "machines": machines,
            "online": online,
            "available": rng.randint(0, online),
            "completed_7d": rng.randint(machines, machines * 10),
            "completion_rate": round(rng.uniform(0.7, 1.0), 2),
            "rating_avg": round(rng.uniform(3.5, 5.0), 1),
            "rating_count": rating_count,
            "last_cleaned_at": last,
        }

    def _stats(self, v: dict[str, Any]) -> dict[str, Any]:
        return self._demo_stats(v) if v.get("demo") else self._live_stats(v)

    def summary(self, v: dict[str, Any], lat: Optional[float], lng: Optional[float]) -> dict[str, Any]:
        st = self._stats(v)
        sc = score_from(st)
        return {
            "id": v["id"],
            "name": v["name"],
            "name_en": v.get("name_en", v["name"]),
            "type": v.get("type", "瑜伽馆"),
            "type_en": v.get("type_en", "Yoga studio" if v.get("type", "瑜伽馆") == "瑜伽馆" else "Gym"),
            "address": v.get("address", ""),
            "address_en": v.get("address_en", v.get("address", "")),
            "lat": v["lat"],
            "lng": v["lng"],
            "hours": v.get("hours", ""),
            "demo": bool(v.get("demo")),
            "distance_km": round(haversine_km(lat, lng, v["lat"], v["lng"]), 2) if lat is not None and lng is not None else None,
            "machines": st.get("machines", 0),
            "online": st.get("online", 0),
            "available": st.get("available", 0),
            "last_cleaned_at": st.get("last_cleaned_at"),
            "rating_avg": st.get("rating_avg"),
            "rating_count": st.get("rating_count", 0),
            "completed_7d": st.get("completed_7d", 0),
            **{k: sc[k] for k in ("score", "stars", "grade", "grade_key")},
        }

    def nearby(self, lat: Optional[float], lng: Optional[float], limit: int = 20) -> dict[str, Any]:
        located = lat is not None and lng is not None
        clat, clng = (lat, lng) if located else (self.s.default_lat, self.s.default_lng)
        items = [self.summary(v, clat, clng) for v in self.venues]
        items.sort(key=lambda x: (x["distance_km"], -(x["score"] or 0)))
        return {"located": located, "center": {"lat": clat, "lng": clng}, "venues": items[:limit]}

    def detail(self, venue_id: str, lat: Optional[float], lng: Optional[float]) -> Optional[dict[str, Any]]:
        v = next((x for x in self.venues if x["id"] == venue_id), None)
        if not v:
            return None
        st = self._stats(v)
        out = self.summary(v, lat, lng)
        out["score_breakdown"] = score_from(st)["breakdown"]
        mats = getattr(self, "mats", None)
        if mats and not v.get("demo"):
            out["studio_mats"] = mats.summary(v["id"])  # count / cleaned today / last cleaned
        out["completion_rate"] = st.get("completion_rate")
        if not v.get("demo"):
            out["devices"] = []
            for did in v.get("device_ids", []):
                s = self.devices.snapshot(did) or {"online": False, "state": None}
                state = s["state"] or {}
                out["devices"].append({
                    "device_id": did,
                    "online": s["online"],
                    "status": state.get("status"),
                    "remaining_time": state.get("remaining_time", 0),
                    "available": s["online"] and state.get("status") in STARTABLE,
                })
        return out
