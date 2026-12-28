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

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from batch_writer import MANIFEST_NAME, BatchWriter

try:  # Windows only
    import twain
    TWAIN_AVAILABLE = True
except ImportError:
    TWAIN_AVAILABLE = False
    twain = None

OUTPUT_DIR = Path(os.environ.get("SCAN_OUTPUT_DIR", Path.home() / "PokemonScans"))
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
TOKEN = os.environ.get("SCANNER_TOKEN", "")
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


class TwainScanner:
    """TWAIN control for the Fujitsu fi-7160 (PaperStream IP driver)."""

    SUPPORTED_MODELS = ["fujitsu", "fi-7160", "fi-7180", "fi-7260", "fi-7280", "paperstream"]

    def __init__(self):
        self._sm = None
        self._source = None

    def initialize(self) -> bool:
        if not TWAIN_AVAILABLE:
            return False
        try:
            self._sm = twain.SourceManager(0)
            return True
        except Exception as e:
            print(f"Failed to initialize TWAIN: {e}")
            return False

    def find_scanner(self) -> Optional[str]:
        if not self._sm and not self.initialize():
            return None
        try:
            sources = self._sm.GetSourceList()
            for name in sources:
                if any(m in name.lower() for m in self.SUPPORTED_MODELS):
                    return name
            return sources[0] if sources else None
        except Exception as e:
            print(f"Error finding scanner: {e}")
            return None

    def open(self, dpi: int, duplex: bool) -> bool:
        """Open and configure the scanner. Returns whether duplex is enabled."""
        if not self._sm and not self.initialize():
            raise RuntimeError("TWAIN not available")
        name = self.find_scanner()
        if not name:
            raise RuntimeError("no scanner found")
        self._source = self._sm.OpenSource(name)
        return self._configure(dpi, duplex)

    def _set(self, cap, ttype, value, required=False) -> bool:
        try:
            self._source.SetCapability(cap, ttype, value)
            return True
        except Exception as e:
            if required:
                raise RuntimeError(f"scanner refused required setting {cap}: {e}")
            print(f"Warning: could not set capability {cap}: {e}")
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
            duplex_on = bool(self._source.GetCapabilityCurrent(twain.CAP_DUPLEXENABLED)) if duplex else False
        except Exception:
            pass
        return duplex_on

    def acquire(self, writer: BatchWriter, cancel: threading.Event) -> None:
        """Acquire pages until the feeder is empty, writing each immediately."""
        from PIL import Image

        self._source.RequestAcquire(0, 0)  # no driver UI
        while True:
            if cancel.is_set():
                raise InterruptedError("cancelled by user")
            try:
                rv = self._source.XferImageNatively()
            except twain.excDSTransferCancelled:
                return
            except Exception as e:
                if any(k in str(e).lower() for k in ("no document", "empty", "feeder")):
                    return
                raise
            if rv:
                handle, _remaining = rv
                bmp = twain.DIBToBMFile(handle)
                twain.GlobalHandleFree(handle)
                img = Image.open(io.BytesIO(bmp))
                if img.mode != "RGB":
                    img = img.convert("RGB")
                buf = io.BytesIO()
                # High-quality JPEG keeps file sizes manageable at 600 DPI.
                img.save(buf, format="JPEG", quality=95, subsampling=0,
                         dpi=(writer.manifest["dpi"], writer.manifest["dpi"]))
                # Driver-reported page side (TWEI_PAGESIDE) is not read yet:
                # pytwain support for extended image info is unverified.
                writer.add_page(buf.getvalue(), driver_side=None)
            if self._source.GetXferStatus() != twain.TWXF_PENDING:
                return

    def close(self):
        for attr in ("_source", "_sm"):
            obj = getattr(self, attr)
            if obj:
                try:
                    obj.destroy()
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
        writer = BatchWriter(OUTPUT_DIR, batch_id, dpi=req.dpi, duplex=duplex_on)
        _job["writer"] = writer
        if req.duplex and not duplex_on:
            writer.manifest["warning"] = "duplex requested but driver did not enable it"
        scanner.acquire(writer, _cancel)
        writer.finish("complete")
        _job["state"] = "complete"
    except InterruptedError as e:
        if writer:
            writer.finish("stopped", str(e))
        _job.update(state="stopped", error=str(e))
    except Exception as e:  # jam, multifeed, driver error, disconnect
        if writer:
            writer.finish("error", str(e))
        _job.update(state="error", error=str(e))
    finally:
        scanner.close()
        _job.pop("writer", None)
        _job_lock.release()


@app.get("/")
async def root():
    return {"service": "pokemon-card-scanner windows", "twain_available": TWAIN_AVAILABLE}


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
    print(f"TWAIN available: {TWAIN_AVAILABLE}; output: {OUTPUT_DIR}")
    uvicorn.run(app, host=os.environ.get("SCANNER_BIND", "0.0.0.0"), port=int(os.environ.get("SCANNER_PORT", "8080")))
