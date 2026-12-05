"""Tiny SQLite layer (stdlib sqlite3). Single backend instance, so a process-wide lock is enough."""

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    device_id      TEXT PRIMARY KEY,
    online         INTEGER NOT NULL DEFAULT 0,
    last_seen      REAL,
    state_json     TEXT,
    telemetry_json TEXT,
    created_at     REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS commands (
    command_id      TEXT PRIMARY KEY,
    device_id       TEXT NOT NULL,
    action          TEXT NOT NULL,
    parameters_json TEXT NOT NULL,
    result          TEXT NOT NULL,          -- PENDING / ACCEPTED / REJECTED / FAILED / TIMEOUT
    message         TEXT,
    created_at      REAL NOT NULL,
    acked_at        REAL
);
CREATE INDEX IF NOT EXISTS idx_commands_device ON commands(device_id, created_at DESC);
CREATE TABLE IF NOT EXISTS cleaning_sessions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id      TEXT NOT NULL,
    mode           TEXT,
    started_at     REAL NOT NULL,
    ended_at       REAL,
    result         TEXT,                     -- COMPLETED / STOPPED / ERROR / INTERRUPTED; NULL = in progress
    final_progress INTEGER,
    error_code     INTEGER
);
CREATE INDEX IF NOT EXISTS idx_sessions_device ON cleaning_sessions(device_id, started_at DESC);
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id   TEXT NOT NULL,
    event       TEXT NOT NULL,
    message     TEXT,
    data_json   TEXT,
    device_ts   INTEGER,
    received_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_device ON events(device_id, received_at DESC);
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    provider      TEXT NOT NULL,             -- wechat / mock
    openid        TEXT NOT NULL,
    nickname      TEXT,
    created_at    REAL NOT NULL,
    last_login_at REAL NOT NULL,
    UNIQUE(provider, openid)
);
CREATE TABLE IF NOT EXISTS orders (
    id             TEXT PRIMARY KEY,
    user_id        INTEGER NOT NULL,
    device_id      TEXT NOT NULL,
    mode           TEXT NOT NULL,
    amount_cents   INTEGER NOT NULL,
    status         TEXT NOT NULL,            -- CREATED PAID RUNNING COMPLETED STOPPED INTERRUPTED START_FAILED REFUNDED EXPIRED CANCELLED
    pay_channel    TEXT,
    transaction_id TEXT,
    command_id     TEXT,
    message        TEXT,
    created_at     REAL NOT NULL,
    expires_at     REAL NOT NULL,
    paid_at        REAL,
    started_at     REAL,
    finished_at    REAL
);
CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_orders_device ON orders(device_id, status);
CREATE TABLE IF NOT EXISTS passes (
    id            TEXT PRIMARY KEY,
    user_id       INTEGER NOT NULL,
    product       TEXT NOT NULL,             -- pack5 / pack10 / monthly
    region        TEXT NOT NULL,
    currency      TEXT NOT NULL,
    price_cents   INTEGER NOT NULL,
    credits_total INTEGER,                   -- NULL for monthly (unlimited)
    credits_left  INTEGER,
    starts_at     REAL NOT NULL,
    expires_at    REAL,                      -- NULL = never (credit packs)
    paid_at       REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_passes_user ON passes(user_id, region);
CREATE TABLE IF NOT EXISTS mats (
    tag             TEXT PRIMARY KEY,          -- NFC tag UID on a studio-owned mat
    venue_id        TEXT NOT NULL,
    label           TEXT NOT NULL,
    created_at      REAL NOT NULL,
    clean_count     INTEGER NOT NULL DEFAULT 0,
    last_cleaned_at REAL
);
CREATE INDEX IF NOT EXISTS idx_mats_venue ON mats(venue_id);
"""


class Database:
    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(SCHEMA)
            self._migrate()
            self._conn.commit()

    def _migrate(self) -> None:
        """Additive migrations for databases created by older versions."""
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(orders)").fetchall()}
        for name, typ in (("rating", "INTEGER"), ("rating_comment", "TEXT"), ("rated_at", "REAL"),
                          ("currency", "TEXT"), ("region", "TEXT"), ("list_amount_cents", "INTEGER"),
                          ("mat_tag", "TEXT"), ("billed_to", "TEXT"), ("venue_id", "TEXT"), ("studio_fee_cents", "INTEGER"),
                          ("pass_id", "TEXT")):
            if name not in cols:
                self._conn.execute(f"ALTER TABLE orders ADD COLUMN {name} {typ}")

    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def _all(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def _one(self, sql: str, params: tuple = ()) -> Optional[dict[str, Any]]:
        rows = self._all(sql, params)
        return rows[0] if rows else None

    # --- devices ---
    def ensure_device(self, device_id: str) -> None:
        self._exec("INSERT OR IGNORE INTO devices(device_id, created_at) VALUES (?, ?)", (device_id, time.time()))

    def list_devices(self) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM devices ORDER BY device_id")

    def get_device(self, device_id: str) -> Optional[dict[str, Any]]:
        return self._one("SELECT * FROM devices WHERE device_id = ?", (device_id,))

    def update_device(self, device_id: str, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        self._exec(f"UPDATE devices SET {cols} WHERE device_id = ?", (*fields.values(), device_id))

    # --- commands ---
    def insert_command(self, command_id: str, device_id: str, action: str, parameters: dict) -> None:
        self._exec(
            "INSERT INTO commands(command_id, device_id, action, parameters_json, result, created_at) VALUES (?,?,?,?,?,?)",
            (command_id, device_id, action, json.dumps(parameters), "PENDING", time.time()),
        )

    def update_command(self, command_id: str, result: str, message: str, acked: bool) -> None:
        self._exec(
            "UPDATE commands SET result = ?, message = ?, acked_at = ? WHERE command_id = ?",
            (result, message, time.time() if acked else None, command_id),
        )

    def list_commands(self, device_id: str, limit: int) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM commands WHERE device_id = ? ORDER BY created_at DESC LIMIT ?", (device_id, limit))

    # --- cleaning sessions ---
    def open_session(self, device_id: str, mode: Optional[str]) -> int:
        cur = self._exec(
            "INSERT INTO cleaning_sessions(device_id, mode, started_at) VALUES (?, ?, ?)", (device_id, mode, time.time())
        )
        return int(cur.lastrowid)

    def get_open_session(self, device_id: str) -> Optional[dict[str, Any]]:
        return self._one(
            "SELECT * FROM cleaning_sessions WHERE device_id = ? AND ended_at IS NULL ORDER BY started_at DESC LIMIT 1",
            (device_id,),
        )

    def close_session(self, session_id: int, result: str, final_progress: int, error_code: int) -> None:
        self._exec(
            "UPDATE cleaning_sessions SET ended_at = ?, result = ?, final_progress = ?, error_code = ? WHERE id = ?",
            (time.time(), result, final_progress, error_code, session_id),
        )

    def update_session_mode(self, session_id: int, mode: Optional[str]) -> None:
        self._exec("UPDATE cleaning_sessions SET mode = ? WHERE id = ?", (mode, session_id))

    def list_sessions(self, device_id: str, limit: int) -> list[dict[str, Any]]:
        return self._all(
            "SELECT * FROM cleaning_sessions WHERE device_id = ? ORDER BY started_at DESC LIMIT ?", (device_id, limit)
        )

    # --- events ---
    def insert_event(self, device_id: str, event: str, message: str, data: dict, device_ts: int) -> None:
        self._exec(
            "INSERT INTO events(device_id, event, message, data_json, device_ts, received_at) VALUES (?,?,?,?,?,?)",
            (device_id, event, message, json.dumps(data, ensure_ascii=False), device_ts, time.time()),
        )

    def list_events(self, device_id: str, limit: int) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM events WHERE device_id = ? ORDER BY received_at DESC LIMIT ?", (device_id, limit))

    # --- users ---
    def upsert_user(self, provider: str, openid: str, nickname: Optional[str] = None) -> dict[str, Any]:
        now = time.time()
        self._exec(
            "INSERT INTO users(provider, openid, nickname, created_at, last_login_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(provider, openid) DO UPDATE SET last_login_at = excluded.last_login_at",
            (provider, openid, nickname, now, now),
        )
        return self._one("SELECT * FROM users WHERE provider = ? AND openid = ?", (provider, openid))

    def get_user(self, user_id: int) -> Optional[dict[str, Any]]:
        return self._one("SELECT * FROM users WHERE id = ?", (user_id,))

    # --- orders ---
    def insert_order(self, order: dict[str, Any]) -> None:
        cols = ", ".join(order)
        self._exec(f"INSERT INTO orders({cols}) VALUES ({', '.join('?' for _ in order)})", tuple(order.values()))

    def get_order(self, order_id: str) -> Optional[dict[str, Any]]:
        return self._one("SELECT * FROM orders WHERE id = ?", (order_id,))

    def update_order(self, order_id: str, **fields: Any) -> None:
        cols = ", ".join(f"{k} = ?" for k in fields)
        self._exec(f"UPDATE orders SET {cols} WHERE id = ?", (*fields.values(), order_id))

    def update_order_if(self, order_id: str, expected_status: str, **fields: Any) -> bool:
        """Atomic status transition: only applies when the order is still in expected_status."""
        cols = ", ".join(f"{k} = ?" for k in fields)
        cur = self._exec(f"UPDATE orders SET {cols} WHERE id = ? AND status = ?", (*fields.values(), order_id, expected_status))
        return cur.rowcount == 1

    def list_orders(self, user_id: Optional[int] = None, device_id: Optional[str] = None, statuses: Optional[list[str]] = None, limit: int = 50) -> list[dict[str, Any]]:
        where, params = [], []
        if user_id is not None:
            where.append("user_id = ?"); params.append(user_id)
        if device_id is not None:
            where.append("device_id = ?"); params.append(device_id)
        if statuses:
            where.append(f"status IN ({', '.join('?' for _ in statuses)})"); params.extend(statuses)
        sql = "SELECT * FROM orders" + (f" WHERE {' AND '.join(where)}" if where else "") + " ORDER BY created_at DESC LIMIT ?"
        return self._all(sql, (*params, limit))

    # --- venue statistics (cleanliness score) ---
    def session_stats(self, device_ids: list[str], since: float) -> dict[str, Any]:
        if not device_ids:
            return {"completed": 0, "ended": 0, "last_completed_at": None}
        q = ", ".join("?" for _ in device_ids)
        row = self._one(
            f"SELECT SUM(result = 'COMPLETED') AS completed, COUNT(*) AS ended, "
            f"MAX(CASE WHEN result = 'COMPLETED' THEN ended_at END) AS last_completed_at "
            f"FROM cleaning_sessions WHERE device_id IN ({q}) AND ended_at IS NOT NULL AND started_at >= ?",
            (*device_ids, since),
        ) or {}
        return {"completed": row.get("completed") or 0, "ended": row.get("ended") or 0, "last_completed_at": row.get("last_completed_at")}

    def last_completed_at(self, device_ids: list[str]) -> Optional[float]:
        if not device_ids:
            return None
        q = ", ".join("?" for _ in device_ids)
        row = self._one(f"SELECT MAX(ended_at) AS t FROM cleaning_sessions WHERE device_id IN ({q}) AND result = 'COMPLETED'", tuple(device_ids))
        return row["t"] if row else None

    def rating_stats(self, device_ids: list[str], since: float) -> dict[str, Any]:
        if not device_ids:
            return {"avg": None, "count": 0}
        q = ", ".join("?" for _ in device_ids)
        row = self._one(
            f"SELECT AVG(rating) AS avg, COUNT(rating) AS count FROM orders WHERE device_id IN ({q}) AND rating IS NOT NULL AND rated_at >= ?",
            (*device_ids, since),
        ) or {}
        return {"avg": row.get("avg"), "count": row.get("count") or 0}

    # --- business stats (admin dashboard) ---
    def business_stats(self, since: float, device_id: Optional[str] = None) -> dict[str, Any]:
        dev = " AND device_id = ?" if device_id else ""
        args = (since, device_id) if device_id else (since,)
        rev = self._all(
            "SELECT COALESCE(currency, 'CNY') AS currency, SUM(amount_cents) AS cents FROM orders "
            f"WHERE paid_at IS NOT NULL AND paid_at >= ? AND status NOT IN ('REFUNDED','START_FAILED'){dev} GROUP BY COALESCE(currency, 'CNY')",
            args,
        )
        # pass sales are platform-wide (not tied to a machine), so they're only included in the all-device view
        ps = [] if device_id else self._all(
            "SELECT currency, SUM(price_cents) AS cents, COUNT(*) AS n FROM passes WHERE paid_at >= ? GROUP BY currency", (since,)
        )
        for p in ps:
            hit = next((r for r in rev if r["currency"] == p["currency"]), None)
            if hit:
                hit["cents"] = (hit["cents"] or 0) + (p["cents"] or 0)
            else:
                rev.append({"currency": p["currency"], "cents": p["cents"]})
        o = self._one(
            "SELECT COALESCE(SUM(CASE WHEN status NOT IN ('REFUNDED','START_FAILED') AND COALESCE(currency, 'CNY') = 'CNY' THEN amount_cents END), 0) AS revenue_cents, "
            "COALESCE(SUM(status NOT IN ('REFUNDED','START_FAILED')), 0) AS paid_orders, "
            "COALESCE(SUM(status IN ('REFUNDED','START_FAILED')), 0) AS refunds "
            f"FROM orders WHERE paid_at IS NOT NULL AND paid_at >= ?{dev}",
            args,
        ) or {}
        sb = self._all(
            "SELECT COALESCE(currency, 'CNY') AS currency, COUNT(*) AS n, COALESCE(SUM(studio_fee_cents), 0) AS fee FROM orders "
            f"WHERE billed_to = 'venue' AND status = 'COMPLETED' AND finished_at >= ?{dev} GROUP BY COALESCE(currency, 'CNY')",
            args,
        )
        c = self._one(
            "SELECT COUNT(*) AS cleanings, COALESCE(SUM(result = 'COMPLETED'), 0) AS completed, "
            "COALESCE(SUM(ended_at - started_at), 0) AS cleaning_seconds "
            f"FROM cleaning_sessions WHERE ended_at IS NOT NULL AND started_at >= ?{dev}",
            args,
        ) or {}
        return {
            "revenue_cents": next((int(r["cents"] or 0) for r in rev if r["currency"] == "CNY"), 0),  # CNY, incl. pass sales
            "passes_sold": sum(int(p["n"]) for p in ps),
            "revenue_by_currency": {r["currency"]: int(r["cents"] or 0) for r in rev},
            "studio_cleans": sum(int(r["n"]) for r in sb),                       # studio mats, billed to the studio
            "studio_fee_by_currency": {r["currency"]: int(r["fee"] or 0) for r in sb},
            "paid_orders": int(o.get("paid_orders") or 0),
            "refunds": int(o.get("refunds") or 0),
            "cleanings": int(c.get("cleanings") or 0),
            "completed": int(c.get("completed") or 0),
            "cleaning_seconds": round(c.get("cleaning_seconds") or 0),
        }

    # --- completion summary (user side) ---
    def count_user_orders(self, user_id: int, status: str) -> int:
        row = self._one("SELECT COUNT(*) AS n FROM orders WHERE user_id = ? AND status = ?", (user_id, status))
        return int(row["n"]) if row else 0

    def completed_rank_today(self, device_ids: list[str], day_start: float, until: float) -> int:
        """How many paid cleanings finished at these machines today up to `until` (inclusive)."""
        if not device_ids:
            return 0
        q = ", ".join("?" for _ in device_ids)
        row = self._one(
            f"SELECT COUNT(*) AS n FROM orders WHERE device_id IN ({q}) AND status = 'COMPLETED' AND finished_at >= ? AND finished_at <= ?",
            (*device_ids, day_start, until + 0.001),
        )
        return int(row["n"]) if row else 0

    def merge_user_orders(self, from_user: int, to_user: int) -> int:
        """Guest -> member: move the guest's orders to the member account."""
        cur = self._exec("UPDATE orders SET user_id = ? WHERE user_id = ?", (to_user, from_user))
        return cur.rowcount

    # --- studio mats (NFC tags) ---
    def add_mat(self, tag: str, venue_id: str, label: str) -> None:
        self._exec("INSERT OR IGNORE INTO mats(tag, venue_id, label, created_at) VALUES (?,?,?,?)", (tag, venue_id, label, time.time()))

    def get_mat(self, tag: str) -> Optional[dict[str, Any]]:
        return self._one("SELECT * FROM mats WHERE tag = ?", (tag,))

    def list_mats(self, venue_id: str) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM mats WHERE venue_id = ? ORDER BY created_at, label", (venue_id,))

    def mark_mat_cleaned(self, tag: str, at: float) -> None:
        self._exec("UPDATE mats SET clean_count = clean_count + 1, last_cleaned_at = ? WHERE tag = ?", (at, tag))

    def mat_summary(self, venue_id: str, since: float) -> dict[str, Any]:
        row = self._one(
            "SELECT COUNT(*) AS n, MAX(last_cleaned_at) AS last, SUM(last_cleaned_at >= ?) AS cleaned_since FROM mats WHERE venue_id = ?",
            (since, venue_id),
        ) or {}
        return {"count": int(row.get("n") or 0), "last_cleaned_at": row.get("last"), "cleaned_today": int(row.get("cleaned_since") or 0)}

    # --- prepaid passes ---
    def insert_pass(self, p: dict[str, Any]) -> None:
        cols = ", ".join(p)
        self._exec(f"INSERT INTO passes({cols}) VALUES ({', '.join('?' for _ in p)})", tuple(p.values()))

    def user_passes(self, user_id: int, region: str) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM passes WHERE user_id = ? AND region = ? ORDER BY paid_at", (user_id, region))

    def take_credit(self, pass_id: str) -> bool:
        cur = self._exec("UPDATE passes SET credits_left = credits_left - 1 WHERE id = ? AND credits_left > 0", (pass_id,))
        return cur.rowcount == 1

    def return_credit(self, pass_id: str) -> None:
        self._exec("UPDATE passes SET credits_left = credits_left + 1 WHERE id = ? AND credits_total IS NOT NULL", (pass_id,))

    def merge_user_passes(self, from_user: int, to_user: int) -> None:
        self._exec("UPDATE passes SET user_id = ? WHERE user_id = ?", (to_user, from_user))
