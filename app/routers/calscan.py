"""Physical calibration scans API (milestone 10): start a calibration scan on the Windows scan
server (registered before it can finish, so it never reaches inventory), follow its batches,
read the reconciliation with the inventory and the calibration report, and record a person's
match decisions. Nothing here writes inventory records."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from app.services import calscan
from app.services.database import get_database

router = APIRouter(prefix="/api/calscan", tags=["calibration scans"])


class StartCal(BaseModel):
    run: int = 1                        # 1: first pass; 2: repeat scan in the same physical order
    expected_sheets: Optional[int] = None
    label: Optional[str] = None


class Resolve(BaseModel):
    decision: Optional[str] = None      # existing | same_as | unseen | unresolved | None (clear)
    target: Optional[str] = None        # inventory card id (existing) or calibration card id (same_as)
    note: Optional[str] = None


def _queue():
    from app.routers import operations as ops
    return ops._queue


@router.post("/start")
async def start(body: StartCal):
    """Start a 600 DPI duplex calibration scan. The batch id the scan server returns is
    registered as calibration at once (scans take far longer than this), so the transfer job
    routes it to the calibration folder and inventory ingest refuses it."""
    from app.routers.scanner import StartScanRequest, _remote
    if body.run not in (1, 2):
        raise HTTPException(400, "run must be 1 (first pass) or 2 (repeat scan)")
    store = calscan.get_store()
    req = StartScanRequest(expected_sheets=body.expected_sheets)
    if req.dpi != 600 or not req.duplex:
        raise HTTPException(409, "calibration scans need the 600 DPI duplex configuration")
    r = await asyncio.get_event_loop().run_in_executor(None, lambda: _remote("POST", "/scan", json=req.model_dump()))
    bid = (r or {}).get("batch_id")
    if not bid:
        raise HTTPException(502, "scan server returned no batch id")
    try:
        store.register_batch(bid, body.run, body.label, body.expected_sheets)
    except Exception as e:
        # never let an unregistered calibration scan finish: it would be ingested as inventory
        await asyncio.get_event_loop().run_in_executor(None, lambda: _remote("POST", "/scan/cancel"))
        raise HTTPException(500, f"calibration batch could not be registered; scan cancelled ({type(e).__name__})")
    return {"batch_id": bid, "run": body.run, "mode": "calibration", "store": str(store.root)}


@router.get("/batches")
def batches():
    st = calscan.get_store()
    out = []
    for b in st.batches():
        cs = st.cards(b["batch_id"])
        out.append({**b, "cards": len(cs), "processed": sum(1 for c in cs if c.get("processed_at"))})
    return {"batches": out, "store": str(st.root)}


@router.get("/cards")
def cards(batch: Optional[str] = None):
    st = calscan.get_store()
    rec = st.reconcile_rows()
    rows = []
    for c in st.cards(batch):
        ident = c.get("ident") or {}
        cen = c.get("centering") or {}
        rows.append({k: c.get(k) for k in ("id", "batch_id", "run", "position", "status", "pair_status", "pair_method",
                                           "error", "front_sha", "back_sha", "checksums_ok", "processed_at")}
                    | {"ident": {k: ident.get(k) for k in ("status", "confidence", "product", "printing", "needs", "mode")},
                       "centering": {s: {"status": (cen.get(s) or {}).get("status"), "confidence": (cen.get(s) or {}).get("confidence"),
                                         "axes": {k: {kk: v.get(kk) for kk in ("status", "ratio", "uncertainty_pts", "why")}
                                                  for k, v in ((cen.get(s) or {}).get("axes") or {}).items()}}
                                     for s in ("front", "back")},
                       "condition": {k: (c.get("condition") or {}).get(k) for k in ("suggested", "confidence", "reasons")},
                       "reconcile": rec.get(c["id"])})
    return {"cards": rows}


@router.get("/report")
def report():
    return calscan.report(get_database(), calscan.get_store())


@router.post("/reconcile")
def reconcile_now():
    q = _queue()
    if q is not None and q.count("cal_process"):
        raise HTTPException(409, "calibration cards are still being processed")
    rows = calscan.reconcile(get_database(), calscan.get_store())
    return {"cards": len(rows)}


@router.post("/cards/{cal_id}/resolve")
def resolve(cal_id: str, body: Resolve):
    """A person's decision about a calibration card's physical identity (stored in the
    calibration store only; inventory is never merged or changed)."""
    st = calscan.get_store()
    c = st.card(cal_id)
    if not c:
        raise HTTPException(404, "calibration card not found")
    if body.decision not in (None, "existing", "same_as", "unseen", "unresolved"):
        raise HTTPException(400, "decision must be existing, same_as, unseen, unresolved or empty")
    if body.decision == "existing" and not (body.target and get_database().get_card(body.target)):
        raise HTTPException(400, "existing needs the inventory card id as target")
    if body.decision == "same_as" and not (body.target and st.card(body.target) and body.target != cal_id):
        raise HTTPException(400, "same_as needs another calibration card id as target")
    st.resolve(cal_id, body.decision, body.target, body.note)
    calscan.reconcile(get_database(), st)
    return {"reconcile": st.reconcile_rows().get(cal_id)}


@router.get("/cards/{cal_id}/image/{side}")
def image(cal_id: str, side: str, size: int = 480):
    """A small JPEG of a calibration card side (from the original scan, never stored)."""
    import cv2
    from app.services.card_visual import customer_crop
    if side not in ("front", "back"):
        raise HTTPException(400, "side must be front or back")
    c = calscan.get_store().card(cal_id)
    path = c and (c["front_path"] if side == "front" else c["back_path"])
    img = cv2.imread(path) if path else None
    if img is None:
        raise HTTPException(404, "image not found")
    view, _ = customer_crop(img, c.get("dpi"))
    s = max(64, min(1200, size)) / max(view.shape[:2])
    small = cv2.resize(view, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return Response(buf.tobytes(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600"})


@router.get("/export")
def export():
    st = calscan.get_store()
    doc = {"format": "pcs-calibration-scans", "version": calscan.VERSION, "exported_at": time.time(),
           "note": "Private: card identities and measurements, no images. Keep outside Git.",
           "report": calscan.report(get_database(), st), "cards": st.cards(), "reconcile": st.reconcile_rows(),
           "resolutions": st.resolutions()}
    return Response(json.dumps(doc, indent=1, default=float), media_type="application/json",
                    headers={"Content-Disposition": "attachment; filename=calibration-scans.json", "Cache-Control": "no-store"})
