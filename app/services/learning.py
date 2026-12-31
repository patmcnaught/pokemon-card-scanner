"""Human correction dataset (milestone 11): private, auditable, replayable.

Every time a person changes an identification (review selection of another product, a finish or
edition correction, or the correction endpoint) one row keeps what the system predicted and what
the person decided:
  original prediction, ranked candidates with scores, confidence, supporting evidence, the
  corrected identity and printing (when confirmed), the reason, the algorithm version, the scan
  files and their SHA-256, and the time.

Lifecycle: recorded -> verified (a person explicitly checks the correction) -> development (a
verified example may join the development set). Promotion only adds the example to an exported
development dataset: production behaviour never changes from here. Validation sets are never
touched: a corrected card is inventory the system has seen, so it can only be development.

Replay runs a recognizer (for example a newer algorithm) on every example and stores the outcome
per algorithm version, so an improvement can be measured before anyone approves it.
Rows live in the scanner database (outside Git), like the scans they point to."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS id_corrections (
  id INTEGER PRIMARY KEY AUTOINCREMENT, card_id TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL,
  original TEXT NOT NULL, candidates TEXT, confidence REAL, evidence TEXT, algorithm TEXT,
  corrected_product_id INTEGER, corrected_printing TEXT, reason TEXT,
  front_path TEXT, back_path TEXT, front_sha TEXT, back_sha TEXT,
  status TEXT NOT NULL DEFAULT 'recorded', verified_at REAL, verified_note TEXT, promoted_at REAL,
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_idcorr_card ON id_corrections(card_id);
CREATE TABLE IF NOT EXISTS id_correction_replays (
  id INTEGER PRIMARY KEY AUTOINCREMENT, correction_id INTEGER NOT NULL, algorithm TEXT, mode TEXT,
  outcome TEXT NOT NULL, got_product_id INTEGER, status TEXT, top5 TEXT, seconds REAL, created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_idreplay_corr ON id_correction_replays(correction_id, id);
"""
STATUSES = ("recorded", "verified", "development", "revoked")


def _sha(path) -> Optional[str]:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


class Learning:
    def __init__(self, db_path):
        self.db_path = Path(db_path)
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self):
        c = sqlite3.connect(str(self.db_path), timeout=30)
        c.row_factory = sqlite3.Row
        return c

    # ------------------------------------------------------------------ recording

    def record(self, card, before_details: dict, before_product_id: Optional[int], before_status: str,
               corrected_product_id: Optional[int], corrected_printing: Optional[str], reason: str,
               kind: str, source: str) -> int:
        d = before_details or {}
        original = {"product_id": before_product_id, "status": before_status, "printing": d.get("printing"),
                    "needs": d.get("needs"), "base_identity": d.get("base_identity"), "id_status": d.get("id_status"),
                    "readers": d.get("id_readers")}
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO id_corrections (card_id, kind, source, original, candidates, confidence, evidence, algorithm, "
                "corrected_product_id, corrected_printing, reason, front_path, back_path, front_sha, back_sha, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (card.id, kind, source, json.dumps(original), json.dumps((d.get("candidates") or [])[:10]),
                 d.get("id_confidence"), json.dumps((d.get("id_evidence") or [])[-12:]), d.get("id_version"),
                 corrected_product_id, corrected_printing, reason, card.path, card.back_path,
                 _sha(card.path) if card.path else None, _sha(card.back_path) if card.back_path else None, time.time()))
            return cur.lastrowid

    # ------------------------------------------------------------------ review of the dataset

    def get(self, cid: int) -> Optional[dict]:
        with self._conn() as c:
            r = c.execute("SELECT * FROM id_corrections WHERE id=?", (cid,)).fetchone()
        return self._row(r) if r else None

    def list(self, status: Optional[str] = None, limit: int = 500) -> list[dict]:
        q, a = "SELECT * FROM id_corrections", []
        if status:
            q += " WHERE status=?"
            a.append(status)
        with self._conn() as c:
            rows = [self._row(r) for r in c.execute(q + " ORDER BY id DESC LIMIT ?", a + [limit])]
            last = {r["correction_id"]: dict(r) for r in c.execute(
                "SELECT * FROM id_correction_replays WHERE id IN (SELECT MAX(id) FROM id_correction_replays "
                "GROUP BY correction_id)")}
        for r in rows:
            r["last_replay"] = last.get(r["id"])
        return rows

    @staticmethod
    def _row(r) -> dict:
        d = dict(r)
        for k in ("original", "candidates", "evidence"):
            d[k] = json.loads(d[k]) if d.get(k) else None
        return d

    def set_status(self, cid: int, status: str, note: Optional[str] = None) -> dict:
        """recorded -> verified (a person checked it) -> development; any -> revoked."""
        if status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}")
        cur = self.get(cid)
        if not cur:
            raise KeyError(cid)
        if status == "development" and cur["status"] != "verified":
            raise PermissionError("only a verified correction can join the development set")
        if status == "verified" and cur["corrected_product_id"] is None:
            raise ValueError("a correction without a corrected product cannot be verified")
        now = time.time()
        with self._conn() as c:
            if status == "verified":
                c.execute("UPDATE id_corrections SET status=?, verified_at=?, verified_note=? WHERE id=?",
                          (status, now, note, cid))
            elif status == "development":
                c.execute("UPDATE id_corrections SET status=?, promoted_at=? WHERE id=?", (status, now, cid))
            else:
                c.execute("UPDATE id_corrections SET status=?, verified_note=COALESCE(?, verified_note) WHERE id=?",
                          (status, note, cid))
        return self.get(cid)

    def revoke_since(self, card_id: str, since: float, note: str) -> int:
        """Revoke a card's corrections recorded since `since` (an undone review action)."""
        with self._conn() as c:
            return c.execute("UPDATE id_corrections SET status='revoked', verified_note=? WHERE card_id=? AND "
                             "created_at>=? AND status IN ('recorded','verified')", (note, card_id, since)).rowcount

    def development_examples(self, catalog=None) -> list[dict]:
        """Benchmark rows (scripts/benchmark_v2.py format) for promoted examples: development split
        only, grouped by product so that front, back and rescans of one card stay together."""
        out = []
        for r in self.list("development", 100000):
            p = catalog.get(r["corrected_product_id"]) if catalog else None
            out.append({"id": f"correction-{r['id']}", "source": "human-correction", "independent": True,
                        "product_id": r["corrected_product_id"], "printing": r["corrected_printing"],
                        "name": p.name if p else "", "set": p.set_name if p else "", "number": p.number if p else "",
                        "language": p.language if p else "", "rarity": p.rarity if p else None,
                        "series": "corrections", "split": "development", "group": f"product:{r['corrected_product_id']}",
                        "sim": r["front_path"], "clean": r["front_path"], "front_sha": r["front_sha"],
                        "card_id": r["card_id"]})
        return out

    # ------------------------------------------------------------------ replay

    def replay(self, recognizer, ids=None, mode: Optional[str] = None, statuses=("recorded", "verified", "development")) -> dict:
        """Run `recognizer` on each example's original scan (checksum verified) and record the
        outcome against the corrected identity. Nothing else changes."""
        rows = [r for r in self.list(limit=100000) if r["status"] in statuses and (ids is None or r["id"] in ids)]
        alg = getattr(recognizer, "version", None) or getattr(__import__("app.services.recognizer", fromlist=["VERSION"]),
                                                               "VERSION", None)
        counts = {"correct": 0, "wrong": 0, "review": 0, "missing_image": 0, "checksum_mismatch": 0}
        results = []
        for r in rows:
            if not r["front_path"] or not Path(r["front_path"]).exists():
                outcome, got, st, top, sec = "missing_image", None, None, [], 0.0
            elif r["front_sha"] and _sha(r["front_path"]) != r["front_sha"]:
                outcome, got, st, top, sec = "checksum_mismatch", None, None, [], 0.0
            else:
                kw = {"mode": mode} if mode else {}
                t0 = time.time()
                res = recognizer.identify(Path(r["front_path"]), key=f"replay-{r['id']}", **kw)
                sec = round(time.time() - t0, 2)
                got = res.product.product_id if res.product else None
                st = res.status
                top = [c.product.product_id for c in (res.candidates or [])[:5]]
                outcome = "review" if st != "matched" else ("correct" if got == r["corrected_product_id"] else "wrong")
            counts[outcome] += 1
            with self._conn() as c:
                c.execute("INSERT INTO id_correction_replays (correction_id, algorithm, mode, outcome, got_product_id, "
                          "status, top5, seconds, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                          (r["id"], alg, mode, outcome, got, st, json.dumps(top), sec, time.time()))
            results.append({"id": r["id"], "outcome": outcome, "got": got, "expected": r["corrected_product_id"],
                            "top5_hit": r["corrected_product_id"] in top})
        return {"algorithm": alg, "mode": mode, "examples": len(rows), "counts": counts, "results": results}
