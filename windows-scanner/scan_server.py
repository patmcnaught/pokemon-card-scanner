"""
Windows Scanner Server (Fujitsu fi-7160 via TWAIN / PaperStream IP)

Acquires duplex scans and keeps them on local disk; Sol pulls finished batches
over HTTP and verifies every file's sha256 (app/services/scan_transfer.py).
The local batch folder is the buffer during network outages: nothing is
deleted here automatically.

Every page is written as soon as it is acquired, with manifest.json updated
after each page (batch_writer.py), so a jam, cancel, crash or restart keeps
everything scanned so far.

Run manually (it must not autostart on the gaming PC):
    set SCANNER_TOKEN=<long random string, same value in Sol's .env>
    python scan_server.py

NOTE: the TWAIN calls are unchanged from the previous version plus duplex and
DPI settings. They have NOT been exercised on the physical scanner from this
code revision (see TEST_RESULTS.md).
"""

import io
import os
import re
import secrets
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

import logging
from logging.handlers import RotatingFileHandler

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from batch_writer import MANIFEST_NAME, BatchWriter

import sys

# --simulate (or SCANNER_SIMULATE=1): no scanner needed; fake_twain delivers
# SIMULATE_CARDS synthetic cards. For testing the service and the link to Sol.
SIMULATE = "--simulate" in sys.argv or os.environ.get("SCANNER_SIMULATE") == "1"

if SIMULATE:
    import fake_twain
    _sim_dir = os.environ.get("SIMULATE_DIR")   # optional folder of page images, in feed order
    _pages = ([p.read_bytes() for p in sorted(Path(_sim_dir).iterdir()) if p.suffix.lower() in (".jpg", ".jpeg", ".png")]
              if _sim_dir else fake_twain.simple_pages(int(os.environ.get("SIMULATE_CARDS", "5"))))
    twain = fake_twain.install(fake_twain.FakeSource(_pages))
    TWAIN_AVAILABLE = True
else:
    try:  # Windows only
        import twain
        TWAIN_AVAILABLE = True
    except ImportError:
        TWAIN_AVAILABLE = False
        twain = None

OUTPUT_DIR = Path(os.environ.get("SCAN_OUTPUT_DIR", Path.home() / "PokemonScans"))
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
TOKEN = os.environ.get("SCANNER_TOKEN", "")
LOG_DIR = Path(os.environ.get("SCAN_LOG_DIR", OUTPUT_DIR / "logs"))
LOG_DIR.mkdir(parents=True, exist_ok=True)
log = logging.getLogger("scan_server")
if not log.handlers:
    log.setLevel(logging.INFO)
    _h = RotatingFileHandler(LOG_DIR / "scan_server.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8")
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(_h)
BATCH_RE = re.compile(r"^batch-\d{8}-\d{6}(-\d+)?$")

app = FastAPI(title="Pokemon Card Scanner - Windows TWAIN Server")


def require_token(x_scanner_token: str = Header(default="")) -> None:
    if not TOKEN:
        raise HTTPException(503, "SCANNER_TOKEN is not set on the scan server")
    if not secrets.compare_digest(x_scanner_token, TOKEN):
        raise HTTPException(401, "invalid scanner token")


class ScanRequest(BaseModel):
    dpi: int = Field(300, description="300 or 600")
    duplex: bool = True
    # Optional count of cards in the stack: a mismatch marks the batch for review.
    expected_sheets: Optional[int] = None


class TwainScanner:
    """TWAIN control for the Fujitsu fi-7160 (PaperStream IP driver)."""

    SUPPORTED_MODELS = ["fujitsu", "fi-7160", "fi-7180", "fi-7260", "fi-7280", "paperstream"]

    def __init__(self):
        self._sm = None
        self._source = None
        self._tk = None

    def initialize(self, parent_window=None) -> bool:
        if not TWAIN_AVAILABLE:
            return False
        try:
            self._sm = twain.SourceManager(parent_window)
            return True
        except Exception as e:
            print(f"Failed to initialize TWAIN: {e}")
            return False

    def find_scanner(self) -> Optional[str]:
        if not self._sm and not self.initialize():
            return None
        try:
            sources = self._sm.source_list
            for name in sources:
                if any(m in name.lower() for m in self.SUPPORTED_MODELS):
                    return name
            return sources[0] if sources else None
        except Exception as e:
            print(f"Error finding scanner: {e}")
            return None

    def open(self, dpi: int, duplex: bool) -> bool:
        """Open and configure the scanner. Returns whether duplex is enabled.

        Must run in the thread that will acquire: the TWAIN message loop needs a
        window owned by that thread (a hidden Tk root, as pytwain.acquire does).
        """
        if not self._sm and SIMULATE:
            self.initialize(None)
        if not self._sm:
            from tkinter import Tk
            self._tk = Tk()
            self._tk.withdraw()
            if not self.initialize(self._tk):
                raise RuntimeError("TWAIN not available")
        name = self.find_scanner()
        if not name:
            raise RuntimeError("no scanner found")
        self._source = self._sm.open_source(name)
        return self._configure(dpi, duplex)

    def _set(self, cap, ttype, value, required=False) -> bool:
        try:
            self._source.set_capability(cap, ttype, value)
            return True
        except Exception as e:
            if required:
                raise RuntimeError(f"scanner refused required setting {cap}: {e}")
            log.warning("could not set capability %s: %s", cap, e)
            return False

    def _configure(self, dpi: int, duplex: bool) -> bool:
        """Apply settings. Returns whether duplex is actually enabled."""
        self._set(twain.ICAP_PIXELTYPE, twain.TWTY_UINT16, twain.TWPT_RGB, required=True)
        self._set(twain.ICAP_XRESOLUTION, twain.TWTY_FIX32, float(dpi), required=True)
        self._set(twain.ICAP_YRESOLUTION, twain.TWTY_FIX32, float(dpi), required=True)
        self._set(twain.CAP_FEEDERENABLED, twain.TWTY_BOOL, True)
        duplex_on = False
        if duplex:
            duplex_on = self._set(twain.CAP_DUPLEXENABLED, twain.TWTY_BOOL, True)
        # Do not trust the set call alone: ask the driver what is current.
        try:
            duplex_on = bool(self._source.get_capability_current(twain.CAP_DUPLEXENABLED)) if duplex else False
        except Exception:
            pass
        return duplex_on

    def acquire(self, writer: BatchWriter, cancel: threading.Event, sheet_source: str = "auto") -> None:
        """
        Acquire pages until the feeder is empty, writing each one immediately.

        Uses pytwain's event loop (Source._acquire): the driver signals
        MSG_XFERREADY before images can be transferred. The previous code called
        XferImageNatively right after RequestAcquire (state 5, too early) and then
        Source.GetXferStatus() / twain.TWXF_PENDING, neither of which exists in
        pytwain 2.3.0, so it could deliver at most one image per batch.

        sheet_source: which driver number to trust as the sheet number:
        "extimageinfo" (TWEI_DOCUMENTNUMBER), "layout" (DAT_IMAGELAYOUT),
        "order" (none; duplex order), or "auto" (extimageinfo when delivered).
        """
        from PIL import Image
        from twain_ext import enable_ext_image_info, transfer_page

        want_ext = enable_ext_image_info(self._source)
        self._set(twain.ICAP_XFERMECH, twain.TWTY_UINT16, twain.TWSX_NATIVE, required=True)

        def on_xfer_ready() -> int:
            if cancel.is_set():
                raise twain.exceptions.CancelAll
            handle, pending, meta = transfer_page(self._source, want_ext)
            if handle is None:  # transfer cancelled by the driver
                raise twain.exceptions.CancelAll
            try:
                bmp = twain.dib_to_bm_file(handle)
            finally:
                twain.GlobalHandleFree(handle)
            img = Image.open(io.BytesIO(bmp))
            if img.mode != "RGB":
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=95, subsampling=0,
                     dpi=(writer.manifest["dpi"], writer.manifest["dpi"]))
            doc = {"auto": meta.ext_document, "extimageinfo": meta.ext_document,
                   "layout": meta.layout_document}.get(sheet_source)
            page = writer.add_page(buf.getvalue(), sheet_side=meta.side, driver_document=doc,
                                   driver_page=meta.ext_page or meta.layout_page)
            page["driver_raw"] = dict(meta.__dict__)  # kept for diagnosis and calibration
            writer._save()
            log.info("page %s sheet %s side %s raw %s pending %s", page["seq"], page["sheet"],
                     page["sheet_side"], meta.__dict__, pending)
            return pending

        self._source._acquire(on_xfer_ready, show_ui=False, modal=False)
        if cancel.is_set():
            raise InterruptedError("cancelled by user")

    def close(self):
        for attr in ("_source", "_sm", "_tk"):
            obj = getattr(self, attr)
            if obj:
                try:
                    obj.close() if hasattr(obj, "close") else obj.destroy()
                except Exception:
                    pass
                setattr(self, attr, None)

    def get_status(self) -> dict:
        if not TWAIN_AVAILABLE:
            return {"available": False, "ready": False, "error": "TWAIN not available"}
        try:
            device = self.find_scanner()
            return {"available": True, "device": device, "ready": bool(device),
                    "error": None if device else "No scanner found"}
        except Exception as e:
            return {"available": False, "ready": False, "error": str(e)}


# ---------------------------------------------------------------- scan job

_job_lock = threading.Lock()
_job: dict = {"state": "idle"}
_cancel = threading.Event()


def _new_batch_id() -> str:
    base = "batch-" + datetime.now().strftime("%Y%m%d-%H%M%S")
    bid, n = base, 1
    while (OUTPUT_DIR / bid).exists():
        n += 1
        bid = f"{base}-{n}"
    return bid


def _run_scan(batch_id: str, req: ScanRequest) -> None:
    scanner = TwainScanner()
    writer = None
    try:
        duplex_on = scanner.open(req.dpi, req.duplex)
        writer = BatchWriter(OUTPUT_DIR, batch_id, dpi=req.dpi, duplex=duplex_on,
                             expected_sheets=req.expected_sheets)
        _job["writer"] = writer
        if req.duplex and not duplex_on:
            writer.manifest["warning"] = "duplex requested but driver did not enable it"
        scanner.acquire(writer, _cancel, os.environ.get("SCANNER_SHEET_SOURCE", "auto"))
        writer.finish("complete")
        _job["state"] = "complete"
    except InterruptedError as e:
        if writer:
            writer.finish("stopped", str(e))
        _job.update(state="stopped", error=str(e))
    except Exception as e:  # jam, multifeed, driver error, disconnect
        log.exception("scan %s failed", batch_id)
        if writer:
            writer.finish("error", str(e))
        _job.update(state="error", error=str(e))
    finally:
        scanner.close()
        _job.pop("writer", None)
        _job_lock.release()


@app.get("/")
async def root():
    return {"service": "pokemon-card-scanner windows", "twain_available": TWAIN_AVAILABLE,
            "simulate": SIMULATE}


@app.get("/status", dependencies=[Depends(require_token)])
async def status():
    s = TwainScanner().get_status() if _job.get("state") != "scanning" else {"available": True, "ready": False}
    writer = _job.get("writer")
    return {**s, "job": {k: v for k, v in _job.items() if k != "writer"},
            "pages_so_far": len(writer.pages) if writer else None,
            "output_dir": str(OUTPUT_DIR)}


@app.post("/scan", status_code=202, dependencies=[Depends(require_token)])
async def start_scan(req: ScanRequest):
    if req.dpi not in (300, 600):
        raise HTTPException(400, "dpi must be 300 or 600")
    if not _job_lock.acquire(blocking=False):
        raise HTTPException(409, "a scan is already running")
    _cancel.clear()
    batch_id = _new_batch_id()
    _job.clear()
    _job.update(state="scanning", batch_id=batch_id, dpi=req.dpi, duplex=req.duplex)
    threading.Thread(target=_run_scan, args=(batch_id, req), daemon=True).start()
    return {"batch_id": batch_id}


@app.post("/scan/cancel", dependencies=[Depends(require_token)])
async def cancel_scan():
    _cancel.set()
    return {"cancelling": _job.get("state") == "scanning"}


def _batch_dir(batch_id: str) -> Path:
    if not BATCH_RE.match(batch_id):
        raise HTTPException(400, "bad batch id")
    d = OUTPUT_DIR / batch_id
    if not (d / MANIFEST_NAME).exists():
        raise HTTPException(404, "batch not found")
    return d


@app.get("/batches", dependencies=[Depends(require_token)])
async def list_batches():
    import json
    out = []
    for d in sorted(OUTPUT_DIR.iterdir()):
        m = d / MANIFEST_NAME
        if d.is_dir() and BATCH_RE.match(d.name) and m.exists():
            try:
                data = json.loads(m.read_text())
                out.append({"batch_id": d.name, "status": data.get("status"), "pages": len(data.get("pages", []))})
            except Exception:
                out.append({"batch_id": d.name, "status": "unreadable", "pages": None})
    return out


@app.get("/batches/{batch_id}/manifest", dependencies=[Depends(require_token)])
async def get_manifest(batch_id: str):
    return FileResponse(_batch_dir(batch_id) / MANIFEST_NAME, media_type="application/json")


@app.get("/batches/{batch_id}/files/{name}", dependencies=[Depends(require_token)])
async def get_file(batch_id: str, name: str):
    import json
    d = _batch_dir(batch_id)
    listed = {p["file"] for p in json.loads((d / MANIFEST_NAME).read_text())["pages"]}
    if name not in listed:  # only files the manifest lists; no path traversal
        raise HTTPException(404, "file not in manifest")
    return FileResponse(d / name, media_type="image/jpeg")


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("Set SCANNER_TOKEN before starting (same value as SCANNER_TOKEN in Sol's .env).")
    print(f"TWAIN available: {TWAIN_AVAILABLE}; simulate: {SIMULATE}; output: {OUTPUT_DIR}; log: {LOG_DIR}")
    log.info("starting; simulate=%s output=%s", SIMULATE, OUTPUT_DIR)
    uvicorn.run(app, host=os.environ.get("SCANNER_BIND", "0.0.0.0"), port=int(os.environ.get("SCANNER_PORT", "8080")))
