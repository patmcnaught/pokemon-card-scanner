"""Queue control, batch ingest, inventory labels and local listing drafts."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from app.services.database import get_database

router = APIRouter(prefix="/api", tags=["pipeline"])

_queue = None
_scan_root: Optional[Path] = None
_catalog = None
_recognizer = None
_db = None


def set_services(queue, scan_root: Optional[Path], catalog=None, recognizer=None, db=None) -> None:
    global _queue, _scan_root, _catalog, _recognizer, _db
    _queue, _scan_root = queue, Path(scan_root) if scan_root else None
    _catalog = catalog or _catalog
    _recognizer = recognizer or _recognizer
    _db = db or _db


def q():
    if _queue is None:
        raise HTTPException(503, "job queue not running")
    return _queue


@router.get("/jobs")
async def job_stats():
    return q().stats()


@router.post("/jobs/pause")
async def pause():
    q().set_paused(True)
    return {"paused": True}


@router.post("/jobs/resume")
async def resume():
    q().set_paused(False)
    return {"paused": False}


@router.post("/jobs/retry-failed")
async def retry_failed(kind: Optional[str] = None):
    return {"requeued": q().retry_failed(kind)}


@router.post("/jobs/{job_id}/cancel")
async def cancel(job_id: int):
    return {"cancelled": q().cancel(job_id)}


class IngestRequest(BaseModel):
    folder: str


@router.post("/batches/ingest")
async def ingest(req: IngestRequest):
    """Queue a batch folder (with manifest.json) for pairing and processing."""
    folder = Path(req.folder).resolve()
    if _scan_root and not str(folder).startswith(str(_scan_root.resolve())):
        raise HTTPException(400, f"folder must be inside the scan directory {_scan_root}")
    if not (folder / "manifest.json").exists():
        raise HTTPException(400, "not a scan batch folder (no manifest.json)")
    return {"queued": q().enqueue("ingest", str(folder), priority=5), "folder": str(folder)}


@router.post("/transfer/now")
async def transfer_now():
    return {"queued": q().enqueue("transfer", "scanner", force=True, priority=6)}


@router.get("/cards/{card_id}/draft")
async def get_draft(card_id: str):
    card = get_database().get_card(card_id)
    if not card:
        raise HTTPException(404, "card not found")
    return (card.details or {}).get("listing_draft") or {"ready": False, "problems": ["no draft yet"]}


@router.get("/sessions/{session_id}/drafts")
async def session_drafts(session_id: str):
    s = get_database().get_session(session_id)
    if not s:
        raise HTTPException(404, "session not found")
    out = []
    for c in sorted(s.cards, key=lambda c: (c.scan_seq if c.scan_seq is not None else 1e9, c.id)):
        d = (c.details or {}).get("listing_draft") or {}
        out.append({"card_id": c.id, "sku": c.sku, "status": c.status.value, "title": d.get("title"),
                    "price": d.get("price"), "ready": d.get("ready", False), "problems": d.get("problems", []),
                    "recommendation": ((c.details or {}).get("pricing") or {}).get("recommendation")})
    return out


@router.get("/inventory/labels", response_class=HTMLResponse)
async def labels(session_id: Optional[str] = None, box: Optional[int] = None):
    db = get_database()
    sessions = [db.get_session(session_id)] if session_id else [db.get_session(s.id) for s in db.list_sessions(1000, 0)]
    cards = []
    for s in sessions:
        if not s:
            continue
        for c in s.cards:
            if c.sku and (box is None or c.box == box):
                cards.append({"sku": c.sku, "box": c.box, "row": c.row, "divider": c.divider,
                              "position": c.position, "location_provisional": c.location_provisional,
                              "name": c.identification.name if c.identification else c.status.value})
    cards.sort(key=lambda c: (c["box"], c["row"], c["position"]))
    from app.services.inventory import label_html
    return label_html(cards)


class CorrectionRequest(BaseModel):
    product_id: int
    printing: Optional[str] = None
    reason: str


def _apply_identity(card, product, printing: Optional[str]):
    from app.models.card import CardStatus, Confidence, Identification, Language, Variant
    from app.models.catalog import CatalogEntry
    prices = [v.get("market") for k, v in product.printings.items() if (not printing or k == printing) and v.get("market")]
    market = min(prices) if prices else None   # cheapest when the printing is not confirmed
    card.catalog_entry = CatalogEntry(product_id=product.product_id, set_name=product.set_name,
                                      product_name=product.name, number=product.number, rarity=product.rarity,
                                      market_price=market)
    card.identification = Identification(
        name=product.name.split(" - ")[0], set_name=product.set_name, number=product.number, variant=Variant.NORMAL,
        language=Language.JAPANESE if product.language == "Japanese" else Language.ENGLISH,
        confidence=Confidence.HIGH, source="manual")
    d = dict(card.details or {})
    needs = [n for n in (d.get("needs") or []) if n not in ("product", "printing")]
    if printing:
        d["printing"] = d["price_printing"] = printing
        needs = [n for n in needs if n != "finish"]
    elif len(product.printings) > 1:
        needs = sorted(set(needs) | {"finish"})
    d["needs"] = needs
    card.details = d
    card.status = CardStatus.MATCHED
    card.approved = False


@router.post("/cards/{card_id}/correct")
async def correct_card(card_id: str, req: CorrectionRequest):
    """Manually correct a card's identity. The original prediction is preserved."""
    from app.services.corrections import Corrections
    db = get_database()
    card = db.get_card(card_id)
    if not card:
        raise HTTPException(404, "card not found")
    if _catalog is None:
        raise HTTPException(503, "catalog not loaded")
    product = _catalog.get(req.product_id)
    if not product:
        raise HTTPException(400, "unknown product_id")
    if req.printing and product.printings and req.printing not in product.printings:
        raise HTTPException(400, f"printing must be one of {list(product.printings)}")
    from app.services.learning import Learning
    Learning(db.db_path).record(card, dict(card.details or {}), card.catalog_entry.product_id if card.catalog_entry else None,
                                card.status.value, req.product_id, req.printing, req.reason, "identity", "correct-endpoint")
    rec = Corrections(db.db_path).record(card, req.product_id, req.printing, req.reason)
    d = dict(card.details or {})
    d.setdefault("prediction_original", rec["original"])
    d["correction"] = {"id": rec["correction_id"], "product_id": req.product_id, "reason": req.reason}
    card.details = d
    _apply_identity(card, product, req.printing)
    db.update_card(card)
    if _queue:
        _queue.enqueue("price", card_id, force=True)
    return {"card_id": card_id, "correction_id": rec["correction_id"], "needs": card.details.get("needs")}


@router.post("/cards/{card_id}/confirm-identity")
async def confirm_identity(card_id: str):
    """Human confirms the predicted identity: the scan becomes a reference for that product."""
    from app.services.corrections import Corrections
    db = get_database()
    card = db.get_card(card_id)
    if not card or not card.catalog_entry:
        raise HTTPException(400, "card has no identified product")
    Corrections(db.db_path).add_reference(card.catalog_entry.product_id, card.id, card.path, "confirmed")
    card.details = {**(card.details or {}), "identity_confirmed": True}
    db.update_card(card)
    return {"card_id": card_id, "product_id": card.catalog_entry.product_id}


@router.get("/corrections")
async def list_corrections(limit: int = 200):
    from app.services.corrections import Corrections
    return Corrections(get_database().db_path).list(limit)


# ------------------------------------------------------------------ learning dataset (milestone 11)

@router.get("/learning/corrections")
def learning_list(status: Optional[str] = None, limit: int = 500):
    from app.services.learning import Learning
    rows = Learning(get_database().db_path).list(status, limit)
    names = {}
    for r in rows:
        for k in ("corrected_product_id",):
            pid = r.get(k)
            if pid and _catalog and pid not in names:
                p = _catalog.get(pid)
                names[pid] = p.name if p else None
        op = (r.get("original") or {}).get("product_id")
        if op and _catalog and op not in names:
            p = _catalog.get(op)
            names[op] = p.name if p else None
    from collections import Counter
    return {"corrections": rows, "names": {str(k): v for k, v in names.items()},
            "counts": dict(Counter(r["status"] for r in rows)),
            "note": "Private. Promotion adds an example to the development set only; production never changes from here."}


class LearningStatus(BaseModel):
    status: str
    note: Optional[str] = None


@router.post("/learning/corrections/{cid}/status")
def learning_status(cid: int, body: LearningStatus):
    from app.services.learning import Learning
    try:
        return Learning(get_database().db_path).set_status(cid, body.status, body.note)
    except KeyError:
        raise HTTPException(404, "correction not found")
    except PermissionError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/learning/development-set")
def learning_devset():
    from app.services.learning import Learning
    return {"examples": Learning(get_database().db_path).development_examples(_catalog),
            "split": "development", "note": "Verified corrections only; never validation."}

