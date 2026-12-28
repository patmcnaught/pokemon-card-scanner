"""
Batch writer for the Windows scan service.

Pure Python (no TWAIN import) so it can be tested on any OS.

Each acquired page is written to disk immediately (temp file + atomic rename)
and manifest.json is rewritten atomically after every page. A crash, jam or
network outage therefore never loses pages already acquired, and the manifest
always describes exactly what is on disk.

Side assignment:
- If the driver reports the page side (TWAIN extended image info TWEI_PAGESIDE),
  that is used and recorded as side_source="driver".
- Otherwise, in duplex mode, pages alternate front/back within a sheet
  (TWAIN duplex delivers the front then the back of each sheet), recorded as
  side_source="duplex_order".
- In simplex mode every page is a front of a new sheet (no backs: the pairing
  step will quarantine them, which is intended).

Manifest format (version 1), consumed by app/services/pairing.py:
{
  "version": 1, "batch_id": "...", "created_at": "...", "dpi": 300,
  "duplex": true, "status": "scanning|complete|stopped|error", "error": null,
  "pages": [{"seq": 1, "sheet": 1, "side": "front", "side_source": "driver",
             "file": "...", "sha256": "...", "bytes": 12345, "acquired_at": "..."}]
}
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

MANIFEST_NAME = "manifest.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".part")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class BatchWriter:
    def __init__(self, root: Path, batch_id: str, dpi: int = 300, duplex: bool = True):
        self.dir = Path(root) / batch_id
        self.dir.mkdir(parents=True, exist_ok=False)  # never reuse a batch folder
        self.manifest = {
            "version": 1,
            "batch_id": batch_id,
            "created_at": _now(),
            "dpi": dpi,
            "duplex": duplex,
            "status": "scanning",
            "error": None,
            "pages": [],
        }
        self._sheet = 0
        self._expect = "front"
        self._save()

    @property
    def pages(self) -> list[dict]:
        return self.manifest["pages"]

    def add_page(self, image_bytes: bytes, driver_side: Optional[str] = None, ext: str = "jpg") -> dict:
        """Write one acquired page. driver_side is 'front'/'back' when the driver reports it."""
        duplex = self.manifest["duplex"]
        if driver_side in ("front", "back"):
            side, source = driver_side, "driver"
        elif duplex:
            side, source = self._expect, "duplex_order"
        else:
            side, source = "front", "simplex"

        # A front always starts a new sheet. A back joins the current sheet only
        # if that sheet has a front and no back yet; otherwise it gets its own
        # sheet so pairing quarantines it rather than mis-assigning it.
        if side == "front" or not self._sheet_open_for_back():
            self._sheet += 1
        self._expect = "back" if (side == "front" and duplex) else "front"

        seq = len(self.pages) + 1
        name = f"{self.manifest['batch_id']}-s{self._sheet:04d}-{side}-p{seq:05d}.{ext}"
        _atomic_write(self.dir / name, image_bytes)
        page = {
            "seq": seq,
            "sheet": self._sheet,
            "side": side,
            "side_source": source,
            "file": name,
            "sha256": hashlib.sha256(image_bytes).hexdigest(),
            "bytes": len(image_bytes),
            "acquired_at": _now(),
        }
        self.pages.append(page)
        self._save()
        return page

    def _sheet_open_for_back(self) -> bool:
        sides = [p["side"] for p in self.pages if p["sheet"] == self._sheet]
        return sides == ["front"]

    def finish(self, status: str = "complete", error: Optional[str] = None) -> dict:
        self.manifest["status"] = status
        self.manifest["error"] = error
        self.manifest["finished_at"] = _now()
        self._save()
        return self.manifest

    def _save(self) -> None:
        _atomic_write(self.dir / MANIFEST_NAME, json.dumps(self.manifest, indent=2).encode())
