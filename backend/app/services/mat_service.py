"""Studio mats with NFC tags.

A studio-owned mat carries an NFC tag. When the mat's head enters the machine, the machine reads the tag and
publishes  event MAT_DETECTED {"tag": "<uid>" | null}. The backend classifies the mat:

  studio   -> tag registered to THIS machine's studio: free for the user, billed to the studio per clean
  foreign  -> tag registered to another studio: treated as a personal mat (user pays)
  personal -> no tag: the user's own mat (user pays)

Until the hardware reader exists, the user page can simulate a detection (SIMULATE_NFC=true); both paths go
through detect(). Each studio mat also keeps its own cleaning log (count + last cleaned).
"""

import hashlib
import logging
import secrets
import time
from typing import Any, Optional

from app.database.db import Database

log = logging.getLogger(__name__)
DETECTION_TTL = 40  # seconds a detection stays valid for ordering


def fake_uid(seed: str) -> str:
    """Deterministic, realistic-looking 7-byte NFC UID (04:xx:...) for seeded demo mats."""
    h = hashlib.sha256(seed.encode()).hexdigest()[:12].upper()
    return "04:" + ":".join(h[i:i + 2] for i in range(0, 12, 2))


class MatService:
    def __init__(self, db: Database, venues, broadcaster=None):
        self.db, self.venues, self.bc = db, venues, broadcaster
        self._detections: dict[str, dict[str, Any]] = {}
        # seed demo studio mats for venues that declare "studio_mats": N
        for v in venues.venues:
            for i in range(1, int(v.get("studio_mats", 0)) + 1):
                db.add_mat(fake_uid(f"{v['id']}-{i}"), v["id"], f"公用垫 #{i:02d}")

    # ------------------------------------------------------------------ registry
    def list(self, venue_id: str) -> list[dict[str, Any]]:
        return self.db.list_mats(venue_id)

    def add(self, venue_id: str, label: Optional[str] = None) -> dict[str, Any]:
        """Register a new studio mat (simulates writing a fresh tag and sticking it on the mat)."""
        n = len(self.db.list_mats(venue_id)) + 1
        tag = "04:" + ":".join(secrets.token_hex(1).upper() for _ in range(6))
        self.db.add_mat(tag, venue_id, label or f"公用垫 #{n:02d}")
        return self.db.get_mat(tag)

    def summary(self, venue_id: str) -> dict[str, Any]:
        today = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
        return self.db.mat_summary(venue_id, today)

    # ------------------------------------------------------------------ detection
    def detect(self, device_id: str, tag: Optional[str]) -> dict[str, Any]:
        venue = self.venues.venue_of(device_id)
        mat = self.db.get_mat(tag) if tag else None
        if mat and venue and mat["venue_id"] == venue["id"]:
            kind = "studio"
        elif mat:
            kind = "foreign"
        else:
            kind = "personal"
        det = {
            "device_id": device_id,
            "tag": tag,
            "kind": kind,
            "label": mat["label"] if mat else None,
            "mat_venue_id": mat["venue_id"] if mat else None,
            "venue_name": venue["name"] if venue else None,
            "venue_name_en": venue.get("name_en") if venue else None,
            "at": time.time(),
        }
        self._detections[device_id] = det
        log.info("mat detected on %s: %s (%s)", device_id, tag or "no tag", kind)
        return det

    def current(self, device_id: str) -> Optional[dict[str, Any]]:
        det = self._detections.get(device_id)
        if det and time.time() - det["at"] <= DETECTION_TTL:
            return det
        return None

    def consume(self, device_id: str) -> None:
        self._detections.pop(device_id, None)

    async def handle_device_event(self, device_id: str, event) -> None:
        """Real hardware path: event MAT_DETECTED {"tag": ...} published by the machine's NFC reader."""
        if event.event == "MAT_DETECTED":
            self.detect(device_id, (event.data or {}).get("tag") or None)
