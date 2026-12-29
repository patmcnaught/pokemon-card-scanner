"""
Persistent job queue in SQLite (same file as the inventory database).

- Durable states: queued -> running -> done | failed | cancelled.
- One job per (kind, target): enqueueing twice is a no-op (duplicate prevention);
  `force=True` re-queues a finished job (reprocessing).
- Retries with exponential backoff; TransientError (NAS offline, Ollama busy,
  scanner unreachable) retries longer than ordinary errors.
- Restart recovery: jobs left "running" by a crash go back to "queued".
- Pause/resume for the whole queue; per-kind concurrency.
- Claiming is a single BEGIN IMMEDIATE transaction, so two workers never take
  the same job.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL, target TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued', priority INTEGER NOT NULL DEFAULT 0,
  attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 5,
  run_after REAL NOT NULL DEFAULT 0, last_error TEXT, result TEXT,
  created_at REAL NOT NULL, updated_at REAL NOT NULL,
  UNIQUE(kind, target)
);
CREATE INDEX IF NOT EXISTS idx_jobs_claim ON jobs(status, kind, run_after, priority);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
"""


class TransientError(Exception):
    """Retry later (resource temporarily unavailable)."""


@dataclass
class Job:
    id: int
    kind: str
    target: str
    attempts: int
    max_attempts: int


class JobQueue:
    def __init__(self, db_path: Path, base_backoff: float = 5.0, max_backoff: float = 900.0):
        self.db_path = Path(db_path)
        self.base_backoff, self.max_backoff = base_backoff, max_backoff
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.db_path), timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        return c

    # ---------------------------------------------------------- producers
    def enqueue(self, kind: str, target: str, priority: int = 0, max_attempts: int = 5,
                delay: float = 0.0, force: bool = False) -> bool:
        now = time.time()
        c = self._conn()
        try:
            cur = c.execute("INSERT OR IGNORE INTO jobs (kind, target, priority, max_attempts, run_after, "
                            "created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                            (kind, target, priority, max_attempts, now + delay, now, now))
            if cur.rowcount:
                return True
            if force:
                cur = c.execute("UPDATE jobs SET status='queued', attempts=0, last_error=NULL, run_after=?, "
                                "updated_at=? WHERE kind=? AND target=? AND status IN ('done','failed','cancelled')",
                                (now + delay, now, kind, target))
                return bool(cur.rowcount)
            return False
        finally:
            c.close()

    def recover(self) -> int:
        """Called at startup: jobs interrupted by a crash or restart run again."""
        c = self._conn()
        try:
            return c.execute("UPDATE jobs SET status='queued', updated_at=? WHERE status='running'",
                             (time.time(),)).rowcount
        finally:
            c.close()

    # ---------------------------------------------------------- control
    def paused(self) -> bool:
        c = self._conn()
        try:
            r = c.execute("SELECT value FROM settings WHERE key='queue_paused'").fetchone()
            return bool(r and json.loads(r[0]))
        finally:
            c.close()

    def set_paused(self, value: bool) -> None:
        c = self._conn()
        try:
            c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('queue_paused', ?)", (json.dumps(value),))
        finally:
            c.close()

    def cancel(self, job_id: int) -> bool:
        c = self._conn()
        try:
            return bool(c.execute("UPDATE jobs SET status='cancelled', updated_at=? WHERE id=? AND status='queued'",
                                  (time.time(), job_id)).rowcount)
        finally:
            c.close()

    def retry_failed(self, kind: Optional[str] = None) -> int:
        c = self._conn()
        try:
            q = "UPDATE jobs SET status='queued', attempts=0, run_after=?, updated_at=? WHERE status='failed'"
            args = [time.time(), time.time()]
            if kind:
                q += " AND kind=?"
                args.append(kind)
            return c.execute(q, args).rowcount
        finally:
            c.close()

    # ---------------------------------------------------------- workers
    def claim(self, kinds: list[str]) -> Optional[Job]:
        if self.paused():
            return None
        c = self._conn()
        try:
            c.execute("BEGIN IMMEDIATE")
            marks = ",".join("?" * len(kinds))
            row = c.execute(f"SELECT * FROM jobs WHERE status='queued' AND kind IN ({marks}) AND run_after<=? "
                            "ORDER BY priority DESC, id LIMIT 1", (*kinds, time.time())).fetchone()
            if not row:
                c.execute("COMMIT")
                return None
            c.execute("UPDATE jobs SET status='running', attempts=attempts+1, updated_at=? WHERE id=?",
                      (time.time(), row["id"]))
            c.execute("COMMIT")
            return Job(row["id"], row["kind"], row["target"], row["attempts"] + 1, row["max_attempts"])
        except Exception:
            c.execute("ROLLBACK")
            raise
        finally:
            c.close()

    def complete(self, job: Job, result=None) -> None:
        c = self._conn()
        try:
            c.execute("UPDATE jobs SET status='done', result=?, last_error=NULL, updated_at=? WHERE id=?",
                      (json.dumps(result) if result is not None else None, time.time(), job.id))
        finally:
            c.close()

    def fail(self, job: Job, error: str, transient: bool = False) -> str:
        limit = job.max_attempts * (4 if transient else 1)
        c = self._conn()
        try:
            if job.attempts < limit:
                delay = min(self.max_backoff, self.base_backoff * (2 ** (job.attempts - 1)))
                c.execute("UPDATE jobs SET status='queued', run_after=?, last_error=?, updated_at=? WHERE id=?",
                          (time.time() + delay, error[:2000], time.time(), job.id))
                return "retry"
            c.execute("UPDATE jobs SET status='failed', last_error=?, updated_at=? WHERE id=?",
                      (error[:2000], time.time(), job.id))
            return "failed"
        finally:
            c.close()

    def count(self, kind: str, statuses: tuple = ("queued", "running")) -> int:
        c = self._conn()
        try:
            marks = ",".join("?" * len(statuses))
            return int(c.execute(f"SELECT COUNT(*) FROM jobs WHERE kind=? AND status IN ({marks})",
                                 (kind, *statuses)).fetchone()[0])
        finally:
            c.close()

    def stats(self) -> dict:
        c = self._conn()
        try:
            rows = c.execute("SELECT kind, status, COUNT(*) n FROM jobs GROUP BY kind, status").fetchall()
            failed = [dict(r) for r in c.execute(
                "SELECT id, kind, target, attempts, last_error FROM jobs WHERE status='failed' "
                "ORDER BY updated_at DESC LIMIT 20")]
        finally:
            c.close()
        out: dict = {"paused": self.paused(), "by_kind": {}, "recent_failures": failed}
        for r in rows:
            out["by_kind"].setdefault(r["kind"], {})[r["status"]] = r["n"]
        return out


Handler = Callable[[str], object]


class Runner:
    """Runs handlers (blocking functions) in threads, with per-kind concurrency."""

    def __init__(self, queue: JobQueue, handlers: dict[str, Handler], concurrency: dict[str, int],
                 poll: float = 1.0, on_error: Optional[Callable[[Job, BaseException], None]] = None,
                 after: Optional[Callable[[Job], None]] = None):
        self.q, self.handlers, self.concurrency, self.poll = queue, handlers, concurrency, poll
        self.on_error = on_error
        self.after = after          # called once the job's outcome is recorded (never while it is running)
        self._tasks: list[asyncio.Task] = []
        self._stop = asyncio.Event()

    async def _worker(self, kind: str):
        while not self._stop.is_set():
            job = await asyncio.to_thread(self.q.claim, [kind])
            if not job:
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=self.poll)
                except asyncio.TimeoutError:
                    pass
                continue
            try:
                result = await asyncio.to_thread(self.handlers[kind], job.target)
                await asyncio.to_thread(self.q.complete, job, result)
            except TransientError as e:
                await asyncio.to_thread(self.q.fail, job, f"transient: {e}", True)
            except Exception as e:
                await asyncio.to_thread(self.q.fail, job, "".join(traceback.format_exception_only(type(e), e)).strip())
                if self.on_error:
                    self.on_error(job, e)
            if self.after:
                try:
                    await asyncio.to_thread(self.after, job)
                except Exception:
                    pass

    def start(self) -> None:
        self.q.recover()
        for kind in self.handlers:
            for _ in range(max(1, self.concurrency.get(kind, 1))):
                self._tasks.append(asyncio.create_task(self._worker(kind)))

    async def stop(self) -> None:
        self._stop.set()
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def drain(self, timeout: float = 30.0) -> None:
        """Wait until no queued/running jobs remain (tests)."""
        end = time.time() + timeout
        while time.time() < end:
            s = await asyncio.to_thread(self.q.stats)
            active = sum(n for k in s["by_kind"].values() for st, n in k.items() if st in ("queued", "running"))
            if not active:
                return
            await asyncio.sleep(0.05)
        raise TimeoutError("queue did not drain")
