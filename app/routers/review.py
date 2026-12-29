"""Rapid exception review API (REVIEW_WORKFLOW.md). No eBay calls."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.routers import pipeline as P
from app.services.database import get_database

router = APIRouter(prefix="/api", tags=["review"])


def svc():
    from app.services.review import ReviewService
    return ReviewService(get_database(), P._catalog, P._queue)


def _err(e: Exception):
    code = {KeyError: 404, LookupError: 404, PermissionError: 409, RuntimeError: 409, ValueError: 400}
    for t, c in code.items():
        if isinstance(e, t):
            raise HTTPException(c, str(e).strip("'"))
    raise e


@router.get("/review/queue")
def review_queue(queue: str = "unresolved", sort: str = "scan_order", limit: int = 500):
    try:
        return svc().items(queue, sort, limit)
    except Exception as e:
        _err(e)


@router.get("/review/cards/{card_id}")
def review_card(card_id: str):
    try:
        return svc().detail(card_id)
    except Exception as e:
        _err(e)


class ActionReq(BaseModel):
    action: str
    payload: dict = {}
    session_id: Optional[str] = None
    active_ms: int = 0


@router.post("/review/cards/{card_id}/action")
def review_action(card_id: str, req: ActionReq):
    try:
        return svc().act(card_id, req.action, req.payload, req.session_id, req.active_ms)
    except Exception as e:
        _err(e)


class UndoReq(BaseModel):
    action_id: Optional[int] = None
    session_id: Optional[str] = None


@router.post("/review/undo")
def review_undo(req: UndoReq):
    try:
        return svc().undo(req.action_id, req.session_id)
    except Exception as e:
        _err(e)


class BulkReq(BaseModel):
    card_ids: list[str]
    action: str
    payload: dict = {}
    confirm: bool = False
    session_id: Optional[str] = None


@router.post("/review/bulk")
def review_bulk(req: BulkReq):
    try:
        return svc().bulk(req.card_ids, req.action, req.payload, req.confirm, req.session_id)
    except Exception as e:
        _err(e)


class SessionReq(BaseModel):
    queue: str = "unresolved"
    sort: str = "scan_order"


@router.post("/review/sessions")
def start_session(req: SessionReq):
    return svc().start_session(req.queue, req.sort)


@router.get("/review/sessions/current")
def current_session():
    return svc().current_session()


class SessionPatch(BaseModel):
    status: Optional[str] = None
    position: Optional[str] = None


@router.patch("/review/sessions/{sid}")
def patch_session(sid: str, req: SessionPatch):
    try:
        return svc().set_session(sid, req.status, req.position)
    except Exception as e:
        _err(e)


@router.get("/review/sessions/{sid}")
def get_session(sid: str):
    try:
        return svc().session(sid)
    except Exception as e:
        _err(e)


@router.get("/review/metrics")
def review_metrics():
    return svc().metrics()


class SecondPassReq(BaseModel):
    card_ids: list[str] = []
    queue: Optional[str] = None


@router.post("/review/second-pass")
def second_pass(req: SecondPassReq):
    """Queue unresolved cards for a thorough second pass on their existing records."""
    if P._queue is None:
        raise HTTPException(503, "job queue not running")
    ids = req.card_ids or ([i["id"] for i in svc().items(req.queue, "scan_order", 100000)["items"]
                            if i["question"] in ("candidates", "search", "edition", "finish")] if req.queue else [])
    n = sum(P._queue.enqueue("reidentify", cid, priority=0, force=True) for cid in ids)
    return {"queued": n, "requested": len(ids)}


@router.get("/review/catalog-search")
def catalog_search(q: str, limit: int = 30, language: Optional[str] = None):
    if P._catalog is None:
        raise HTTPException(503, "catalog not loaded")
    return [{"product_id": p.product_id, "name": p.name, "set": p.set_name, "number": p.number,
             "language": p.language, "rarity": p.rarity, "printings": list(p.printings),
             "price_max": max([v.get("market") or 0 for v in p.printings.values()] or [0]) or None}
            for p in P._catalog.search(q, limit, language)]


# ------------------------------------------------------------------ images

SIDES = {"front": "path", "back": "back_path"}
VARIANTS = ("listing", "condition", "thumb", "recognition", "original")


@router.get("/cards/{card_id}/image/{side}")
def card_image(card_id: str, side: str, raw: bool = False, variant: str = "listing"):
    """Card scan derivatives: listing (default; whole card with background margin), condition
    (lossless whole card), thumb (small), recognition (the recognizer's crop, front only) or
    original (the immutable scan; raw=true is the same). A missing derivative falls back to
    the original scan, never to another crop."""
    if side not in SIDES:
        raise HTTPException(400, "side must be front or back")
    if variant not in VARIANTS:
        raise HTTPException(400, f"variant must be one of {', '.join(VARIANTS)}")
    card = get_database().get_card(card_id)
    if not card:
        raise HTTPException(404, "card not found")
    der = (card.details or {}).get("derivatives") or {}
    path = None if (raw or variant == "original") else der.get(f"{variant}_{side}")
    path = path or getattr(card, SIDES[side])
    if not path or not Path(path).exists():
        raise HTTPException(404, f"no {side} image")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})


@router.get("/catalog/products/{product_id}/image")
def product_image(product_id: int):
    """Catalog reference image (cached locally; fetched on demand unless CATALOG_IMAGES_OFFLINE=1)."""
    import os
    from app.services.visual_match import reference_path
    if P._catalog is None:
        raise HTTPException(503, "catalog not loaded")
    p = P._catalog.get(product_id)
    if not p:
        raise HTTPException(404, "unknown product")
    path = reference_path(p, offline=os.getenv("CATALOG_IMAGES_OFFLINE", "0") == "1")
    if not path:
        raise HTTPException(404, "no reference image")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})


# ------------------------------------------------------------------ supplemental photos

PHOTO_KINDS = ("flat", "angled_light", "stamp_closeup", "edge_closeup", "other")


@router.post("/cards/{card_id}/photos")
async def add_photo(card_id: str, kind: str = "angled_light", file: UploadFile = File(...)):
    """Attach a supplemental photo (e.g. a phone photo under angled light to show foil, or a stamp
    close-up). Stored locally next to the card; used only by a person reviewing the card. No
    automatic finish decision is made from it."""
    import os
    import time as _t
    import cv2
    import numpy as np
    if kind not in PHOTO_KINDS:
        raise HTTPException(400, f"kind must be one of {PHOTO_KINDS}")
    db = get_database()
    card = db.get_card(card_id)
    if not card:
        raise HTTPException(404, "card not found")
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(413, "photo larger than 15 MB")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(400, "not a readable image")
    root = Path(os.getenv("SUPPLEMENTAL_DIR", str(Path(db.db_path).parent / "supplemental")))
    out = root / card_id / f"{int(_t.time() * 1000)}_{kind}.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
    d = dict(card.details or {})
    d.setdefault("supplemental_photos", []).append({"path": str(out), "kind": kind, "at": _t.time(),
                                                   "width": img.shape[1], "height": img.shape[0]})
    card.details = d
    db.update_card(card)
    return {"card_id": card_id, "photos": len(d["supplemental_photos"]), "kind": kind}


@router.get("/cards/{card_id}/photos/{n}")
def get_photo(card_id: str, n: int):
    card = get_database().get_card(card_id)
    photos = ((card.details or {}).get("supplemental_photos") or []) if card else []
    if not (0 <= n < len(photos)) or not Path(photos[n]["path"]).exists():
        raise HTTPException(404, "no such photo")
    return FileResponse(photos[n]["path"])
