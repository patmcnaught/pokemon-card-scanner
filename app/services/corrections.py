"""
Manual corrections and the confirmed-reference library.

- A correction keeps the original prediction (product, candidates, evidence,
  signals, pipeline version) and records the corrected catalog identity,
  printing and reason. The physical inventory record stays the same card.
- Human-verified identities (corrections and explicit identity confirmations)
  add the card's own scan as a reference image for that exact product. Visual
  matching then compares new scans with these references as well as with the
  catalog image. A reference only supports its own product, so it cannot pull a
  different printing or variant: other candidates are still scored on their own.
- Unverified predictions are never added.
- `export_regression` writes corrected cards as a benchmark dataset so every
  correction becomes a regression case.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS corrections (
  id INTEGER PRIMARY KEY AUTOINCREMENT, card_id TEXT NOT NULL,
  original TEXT, corrected_product_id INTEGER NOT NULL, corrected_printing TEXT,
  reason TEXT, image_path TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS confirmed_references (
  id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER NOT NULL, card_id TEXT,
  image_path TEXT NOT NULL, source TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
  UNIQUE(product_id, card_id)
);
CREATE INDEX IF NOT EXISTS idx_confref_product ON confirmed_references(product_id);
"""

ORIGINAL_KEYS = ("id_status", "id_version", "id_readers", "id_confidence", "id_evidence", "candidates",
                 "printing", "needs", "base_identity", "signals")


class Corrections:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self):
        c = sqlite3.connect(str(self.db_path), timeout=30)
        c.row_factory = sqlite3.Row
        return c

    def record(self, card, product_id: int, printing: Optional[str], reason: str) -> dict:
        d = card.details or {}
        original = {k: d.get(k) for k in ORIGINAL_KEYS}
        original["product_id"] = card.catalog_entry.product_id if card.catalog_entry else None
        original["status"] = card.status.value
        with self._conn() as c:
            cur = c.execute("INSERT INTO corrections (card_id, original, corrected_product_id, corrected_printing, "
                            "reason, image_path) VALUES (?,?,?,?,?,?)",
                            (card.id, json.dumps(original), product_id, printing, reason, card.path))
            cid = cur.lastrowid
        self.add_reference(product_id, card.id, card.path, "correction")
        return {"correction_id": cid, "original": original}

    def add_reference(self, product_id: int, card_id: str, image_path: str, source: str) -> None:
        if not image_path or not Path(image_path).exists():
            return
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO confirmed_references (product_id, card_id, image_path, source) "
                      "VALUES (?,?,?,?)", (product_id, card_id, image_path, source))

    def references(self, product_id: int) -> list[str]:
        with self._conn() as c:
            return [r["image_path"] for r in c.execute(
                "SELECT image_path FROM confirmed_references WHERE product_id=? ORDER BY id DESC LIMIT 5",
                (product_id,)) if Path(r["image_path"]).exists()]

    def list(self, limit: int = 200) -> list[dict]:
        with self._conn() as c:
            return [{**dict(r), "original": json.loads(r["original"] or "{}")}
                    for r in c.execute("SELECT * FROM corrections ORDER BY id DESC LIMIT ?", (limit,))]

    def export_regression(self, dest: Path, catalog) -> int:
        rows = []
        for r in self.list(100000):
            p = catalog.get(r["corrected_product_id"]) if catalog else None
            rows.append({"id": f"correction-{r['id']}", "source": "correction", "independent": True,
                         "product_id": r["corrected_product_id"], "name": p.name if p else "",
                         "set": p.set_name if p else "", "number": p.number if p else "",
                         "language": p.language if p else "", "series": "corrections", "split": "regression",
                         "clean": r["image_path"], "sim": r["image_path"], "reason": r["reason"]})
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(rows, indent=1))
        return len(rows)
