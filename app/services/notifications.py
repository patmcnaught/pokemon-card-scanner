"""
Notifications for unattended processing: batch completed, intervention required, scanner
unavailable, processing stalled, transfer failure, storage and application errors.

Stored in the app database and shown on the dashboard (and as browser notifications when the
owner allows them). Deduplicated by key: a repeated condition updates one unread notice
(count and time) instead of creating new ones, so an outage that lasts an hour is one notice.
Other services (e-mail, push) can be added later as sinks; none send anything externally now.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL, severity TEXT NOT NULL, title TEXT NOT NULL, body TEXT,
  key TEXT, data TEXT, count INTEGER NOT NULL DEFAULT 1,
  created_at REAL NOT NULL, updated_at REAL NOT NULL, read_at REAL
);
CREATE INDEX IF NOT EXISTS idx_notifications_key ON notifications(key, read_at);
"""

KINDS = {
    "batch_completed": "info", "intervention_required": "warning", "scanner_unavailable": "warning",
    "processing_stalled": "warning", "transfer_failed": "error", "storage_critical": "error", "app_error": "error",
}

Sink = Callable[[dict], None]
_sinks: list[Sink] = []
_lock = threading.Lock()


def add_sink(sink: Sink) -> None:
    """Future integrations (e-mail, push): called with each new notification."""
    _sinks.append(sink)


class Notifier:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.db_path), timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        return c

    def notify(self, kind: str, title: str, body: str = "", key: Optional[str] = None,
               data: Optional[dict] = None, severity: Optional[str] = None) -> int:
        """Create a notice, or bump the unread one with the same key. Returns its id."""
        sev = severity or KINDS.get(kind, "info")
        now = time.time()
        with _lock:
            c = self._conn()
            try:
                if key:
                    r = c.execute("SELECT id FROM notifications WHERE key=? AND read_at IS NULL", (key,)).fetchone()
                    if r:
                        c.execute("UPDATE notifications SET count=count+1, updated_at=?, title=?, body=?, data=? "
                                  "WHERE id=?", (now, title, body, json.dumps(data or {}), r["id"]))
                        return int(r["id"])
                cur = c.execute("INSERT INTO notifications (kind, severity, title, body, key, data, created_at, "
                                "updated_at) VALUES (?,?,?,?,?,?,?,?)",
                                (kind, sev, title, body, key, json.dumps(data or {}), now, now))
                nid = int(cur.lastrowid)
            finally:
                c.close()
        for s in list(_sinks):
            try:
                s({"id": nid, "kind": kind, "severity": sev, "title": title, "body": body, "data": data or {}})
            except Exception:
                pass
        return nid

    def resolve(self, key: str) -> int:
        """The condition cleared (scanner back, disk space freed): mark its notice read."""
        c = self._conn()
        try:
            return c.execute("UPDATE notifications SET read_at=? WHERE key=? AND read_at IS NULL",
                             (time.time(), key)).rowcount
        finally:
            c.close()

    def list(self, unread_only: bool = False, limit: int = 50) -> list[dict]:
        c = self._conn()
        try:
            q = "SELECT * FROM notifications" + (" WHERE read_at IS NULL" if unread_only else "")
            rows = c.execute(q + " ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
        finally:
            c.close()
        return [{**dict(r), "data": json.loads(r["data"] or "{}")} for r in rows]

    def unread_count(self) -> int:
        c = self._conn()
        try:
            return int(c.execute("SELECT COUNT(*) FROM notifications WHERE read_at IS NULL").fetchone()[0])
        finally:
            c.close()

    def mark_read(self, ids: Optional[list[int]] = None) -> int:
        c = self._conn()
        try:
            if ids is None:
                return c.execute("UPDATE notifications SET read_at=? WHERE read_at IS NULL", (time.time(),)).rowcount
            marks = ",".join("?" * len(ids))
            return c.execute(f"UPDATE notifications SET read_at=? WHERE read_at IS NULL AND id IN ({marks})",
                             (time.time(), *ids)).rowcount
        finally:
            c.close()
