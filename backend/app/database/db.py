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
            self._conn.commit()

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
