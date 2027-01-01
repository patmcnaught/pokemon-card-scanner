"""Whole-result caches for collection-wide pages (milestone 11 scalability).

A result is reused while nothing it depends on changed: the card change counter (database
triggers), the settings, grading reservations and decisions. Pages that are only overviews
(dashboard, analytics) may accept a result a few seconds old while cards are being processed,
so a busy batch does not recompute them on every poll; interactive lists pass max_stale=0."""

from __future__ import annotations

import hashlib
import sqlite3
import threading
import time

_docs: dict = {}
_locks: dict = {}
_guard = threading.Lock()


def state_key(db) -> tuple:
    con = sqlite3.connect(str(db.db_path), timeout=30)
    try:
        try:
            v = con.execute("SELECT n FROM data_version WHERE name='cards'").fetchone()
        except sqlite3.Error:
            v = con.execute("SELECT COUNT(*), MAX(updated_at) FROM cards").fetchone()
        extra = []
        for q in ("SELECT COUNT(*), group_concat(card_id) FROM grading_reservations",
                  "SELECT MAX(id) FROM grading_events",
                  "SELECT group_concat(key || '=' || value) FROM settings",
                  "SELECT COUNT(*), MAX(updated_at) FROM centering_references",
                  "SELECT COUNT(*), MAX(rowid) FROM quarantine",
                  "SELECT COUNT(*), MAX(rowid) FROM external_ops"):
            try:
                extra.append(con.execute(q).fetchone())
            except sqlite3.Error:
                extra.append(None)
    finally:
        con.close()
    return (str(db.db_path), tuple(v) if v else None, hashlib.sha1(repr(extra).encode()).hexdigest())


def get(name: str, db, compute, max_stale: float = 0.0, force: bool = False, background: bool = False):
    """compute() when the state changed. With max_stale, a result younger than that is reused even
    if the state changed. With background (overview pages only), a changed state returns the last
    result at once and recomputes it in a background thread, so a busy batch never makes a page
    wait; the first computation after a start is still synchronous."""
    key = state_key(db)
    with _guard:
        lock = _locks.setdefault(name, threading.Lock())
    hit = _docs.get(name)
    now = time.time()
    if hit and not force and hit[2] == key[0]:
        if hit[0] == key or (max_stale and now - hit[1] < max_stale):
            return hit[3]
        if background:
            if lock.acquire(blocking=False):
                def refresh():
                    try:
                        k = state_key(db)
                        _docs[name] = (k, time.time(), k[0], compute())
                    except Exception:
                        pass
                    finally:
                        lock.release()
                threading.Thread(target=refresh, name=f"doc-cache-{name}", daemon=True).start()
            return hit[3]
    with lock:
        hit = _docs.get(name)
        if hit and not force and hit[2] == key[0] and hit[0] == key:
            return hit[3]
        out = compute()
        _docs[name] = (key, time.time(), key[0], out)
        return out


def clear() -> None:
    with _guard:
        _docs.clear()
