"""
Batch writer for the Windows scan service.

Pure Python (no TWAIN import) so it can be tested on any OS.

Each acquired page is written to disk immediately (temp file + atomic rename)
and manifest.json is rewritten atomically after every page. A crash, jam or
network outage therefore never loses pages already acquired, and the manifest
always describes exactly what is on disk.

Sheet assignment (manifest version 2):
- If the driver reports a document (sheet) number for each page (TWAIN
  DAT_IMAGELAYOUT DocumentNumber or TWEI_DOCUMENTNUMBER), that number is the
  sheet: sheet_source="driver_document". Gaps in the numbers reveal sheets the
  driver dropped entirely.
- Otherwise, in duplex mode, pages are grouped two per sheet in acquisition
  order: sheet_source="duplex_order". A silently dropped page shifts every
  later sheet, so the pairing step verifies each sheet visually and
  quarantines everything after the first inconsistency.
- In simplex mode every page is its own sheet: sheet_source="simplex".

The scanner side of a page (TWEI_PAGESIDE: top or bottom of the sheet as fed)
is recorded when available. It is NOT the card face: which page is the card
back is decided visually on Sol (app/services/card_visual.py), because cards
can be loaded either way round.

Manifest format (version 2), consumed by app/services/pairing.py:
{
  "version": 2, "batch_id": "...", "created_at": "...", "dpi": 300,
  "duplex": true, "expected_sheets": null, "status": "scanning|complete|stopped|error",
  "error": null, "driver_metadata": {"document_number": true, "page_side": false},
  "pages": [{"seq": 1, "sheet": 1, "sheet_source": "driver_document",
             "sheet_side": "top", "driver_document": 1, "driver_page": 1,
             "file": "...", "sha256": "...", "bytes": 12345, "acquired_at": "..."}]
}
Version 1 manifests (with "side": "front"/"back") are still read.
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
    def __init__(self, root: Path, batch_id: str, dpi: int = 300, duplex: bool = True,
                 expected_sheets: Optional[int] = None):
        self.dir = Path(root) / batch_id
        self.dir.mkdir(parents=True, exist_ok=False)  # never reuse a batch folder
        self.manifest = {
            "version": 2,
            "batch_id": batch_id,
            "created_at": _now(),
            "dpi": dpi,
            "duplex": duplex,
            "expected_sheets": expected_sheets,
            "status": "scanning",
            "error": None,
            "driver_metadata": {"document_number": None, "page_side": None},
            "pages": [],
        }
        self._order_sheet = 0
        self._save()

    @property
    def pages(self) -> list[dict]:
        return self.manifest["pages"]

    def add_page(self, image_bytes: bytes, sheet_side: Optional[str] = None,
                 driver_document: Optional[int] = None, driver_page: Optional[int] = None,
                 ext: str = "jpg") -> dict:
        """Write one acquired page.

        sheet_side: "top"/"bottom" from TWEI_PAGESIDE, if the driver reports it.
        driver_document: the driver's sheet counter, if reported.
        """
        meta = self.manifest["driver_metadata"]
        meta["document_number"] = (driver_document is not None) if meta["document_number"] is None \
            else meta["document_number"] and driver_document is not None
        meta["page_side"] = (sheet_side is not None) if meta["page_side"] is None \
            else meta["page_side"] and sheet_side is not None

        duplex = self.manifest["duplex"]
        if driver_document is not None:
            sheet, source = int(driver_document), "driver_document"
        elif not duplex:
            self._order_sheet += 1
            sheet, source = self._order_sheet, "simplex"
        else:
            # Two pages per sheet in acquisition order. A reported "top" side
            # always starts a new sheet.
            current = [p for p in self.pages if p["sheet"] == self._order_sheet and p["sheet_source"] == "duplex_order"]
            if self._order_sheet == 0 or len(current) >= 2 or sheet_side == "top":
                self._order_sheet += 1
            sheet, source = self._order_sheet, "duplex_order"

        seq = len(self.pages) + 1
        name = f"{self.manifest['batch_id']}-s{sheet:04d}-p{seq:05d}.{ext}"
        _atomic_write(self.dir / name, image_bytes)
        page = {
            "seq": seq,
            "sheet": sheet,
            "sheet_source": source,
            "sheet_side": sheet_side,
            "driver_document": driver_document,
            "driver_page": driver_page,
            "file": name,
            "sha256": hashlib.sha256(image_bytes).hexdigest(),
            "bytes": len(image_bytes),
            "acquired_at": _now(),
        }
        self.pages.append(page)
        self._save()
        return page

    def finish(self, status: str = "complete", error: Optional[str] = None) -> dict:
        self.manifest["status"] = status
        self.manifest["error"] = error
        self.manifest["finished_at"] = _now()
        self._save()
        return self.manifest

    def _save(self) -> None:
        _atomic_write(self.dir / MANIFEST_NAME, json.dumps(self.manifest, indent=2).encode())
