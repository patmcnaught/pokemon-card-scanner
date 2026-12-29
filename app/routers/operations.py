"""Unattended operation API: batch progress, blocked-card reasons, quarantine resolution,
pairing correction, reprocessing, draft approval, notifications and operational metrics."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.services import operations as ops
from app.services.database import get_database

router = APIRouter(prefix="/api", tags=["operations"])
_queue = None
_notifier = None
_catalog = None


def set_services(queue, notifier, catalog=None):
    global _queue, _notifier, _catalog
    _queue, _notifier, _catalog = queue, notifier, catalog


def _notifier_or_404():
    if _notifier is None:
        from app.services.notifications import Notifier
        return Notifier(get_database().db_path)
    return _notifier


# ------------------------------------------------------------------ batches


@router.get("/batches/progress")
def batches_progress(session_id: Optional[str] = None):
    return ops.batch_progress(get_database(), session_id)


@router.get("/batches/{session_id}/cards")
def batch_cards(session_id: str):
    """Every sheet of a batch in feed order with its state and blocking reasons."""
    db = get_database()
    s = db.get_session(session_id)
    if not s:
        raise HTTPException(404, "batch not found")
    jobs = ops._jobs_by_target(db.db_path, [c.id for c in s.cards])
    out = []
    for c in sorted(s.cards, key=lambda c: (c.scan_seq if c.scan_seq is not None else 1e9, c.id)):
        d = c.details or {}
        out.append({"id": c.id, "sku": c.sku, "scan_seq": c.scan_seq, "status": c.status.value,
                    "pair_status": c.pair_status, "name": c.identification.name if c.identification else None,
                    "set": c.catalog_entry.set_name if c.catalog_entry else None,
                    "number": c.catalog_entry.number if c.catalog_entry else None,
                    "draft_ready": bool((d.get("listing_draft") or {}).get("ready")), "approved": bool(c.approved),
                    "bulk": bool(d.get("bulk_route")) or (d.get("pricing") or {}).get("recommendation") == "bulk",
                    "price_cents": c.price_cents, "blockers": ops.card_blockers(c, jobs.get(c.id))})
    return out


@router.get("/cards/{card_id}/blockers")
def blockers(card_id: str):
    db = get_database()
    c = db.get_card(card_id)
    if not c:
        raise HTTPException(404, "card not found")
    return ops.card_blockers(c, ops._jobs_by_target(db.db_path, [card_id]).get(card_id))


# ------------------------------------------------------------------ quarantine and pairing


@router.get("/quarantine")
def quarantine(session_id: Optional[str] = None):
    """Quarantined sheets waiting for a person, with their images (served by index only)."""
    db = get_database()
    out = []
    for s in ops.full_sessions(db, session_id):
        for c in s.cards:
            if c.status.value != "quarantined" or (c.details or {}).get("removed"):
                continue
            files = (c.details or {}).get("quarantine_files") or []
            out.append({"card_id": c.id, "session_id": s.id, "sku": c.sku, "scan_seq": c.scan_seq,
                        "reason": c.error, "files": [{"n": i, "name": Path(f).name,
                                                      "url": f"/api/quarantine/{c.id}/files/{i}"} for i, f in enumerate(files)]})
    return out


@router.get("/quarantine/{card_id}/files/{n}")
def quarantine_file(card_id: str, n: int):
    c = get_database().get_card(card_id)
    files = ((c.details or {}).get("quarantine_files") or []) if c else []
    if not (0 <= n < len(files)) or not Path(files[n]).exists():
        raise HTTPException(404, "no such image")
    return FileResponse(files[n], headers={"Cache-Control": "private, max-age=3600"})


class ResolveReq(BaseModel):
    action: str                       # pair | front_only | not_a_card
    front: Optional[str] = None       # image file names (from GET /api/quarantine)
    back: Optional[str] = None


@router.post("/quarantine/{card_id}/resolve")
def resolve(card_id: str, req: ResolveReq):
    try:
        return ops.resolve_quarantine(get_database(), _queue, card_id, req.action, req.front, req.back)
    except ValueError as e:
        raise HTTPException(400, str(e))


class PairingReq(BaseModel):
    action: str = "swap"


@router.post("/cards/{card_id}/pairing")
def pairing(card_id: str, req: PairingReq):
    try:
        return ops.correct_pairing(get_database(), _queue, card_id, req.action)
    except KeyError:
        raise HTTPException(404, "card not found")
    except ValueError as e:
        raise HTTPException(400, str(e))


class ReprocessReq(BaseModel):
    card_ids: list[str]
    how: str = "second_pass"          # second_pass | full


@router.post("/cards/reprocess")
def reprocess(req: ReprocessReq):
    if req.how not in ("second_pass", "full"):
        raise HTTPException(400, "how must be second_pass or full")
    try:
        return ops.reprocess(get_database(), _queue, req.card_ids, req.how)
    except RuntimeError as e:
        raise HTTPException(503, str(e))


@router.post("/cards/{card_id}/condition/assess")
def assess_condition(card_id: str):
    """Ask for a condition suggestion (also for bulk or lot cards, which do not need one)."""
    db = get_database()
    c = db.get_card(card_id)
    if not c:
        raise HTTPException(404, "card not found")
    d = dict(c.details or {})
    d["condition_requested"] = True
    d.pop("condition_assessment", None)
    c.details = d
    db.update_card(c)
    if _queue is None:
        raise HTTPException(503, "job queue not running")
    return {"queued": bool(_queue.enqueue("condition", card_id, priority=1, force=True))}


# ------------------------------------------------------------------ drafts and approval


@router.get("/drafts")
def drafts(state: str = "all", session_id: Optional[str] = None):
    """Local eBay drafts: ready, blocked (with reasons), approved, bulk. Nothing is published."""
    db = get_database()
    cards = [c for s in ops.full_sessions(db, session_id) for c in s.cards if not (c.details or {}).get("removed")]
    jobs = ops._jobs_by_target(db.db_path, [c.id for c in cards])
    out = []
    for c in cards:
        d = c.details or {}
        draft = d.get("listing_draft")
        bulk = bool(d.get("bulk_route")) or (d.get("pricing") or {}).get("recommendation") == "bulk"
        st = "approved" if c.approved else "ready" if (draft or {}).get("ready") else "bulk" if bulk else "blocked"
        if state != "all" and st != state:
            continue
        out.append({"id": c.id, "sku": c.sku, "batch_id": c.batch_id, "scan_seq": c.scan_seq, "state": st,
                    "name": c.identification.name if c.identification else None,
                    "set": c.catalog_entry.set_name if c.catalog_entry else None,
                    "number": c.catalog_entry.number if c.catalog_entry else None,
                    "condition": c.condition.value if d.get("condition_reviewed") else None,
                    "price_cents": c.price_cents, "expected_net": (d.get("pricing") or {}).get("expected_net"),
                    "recommendation": (d.get("pricing") or {}).get("recommendation"),
                    "draft": draft, "blockers": ops.card_blockers(c, jobs.get(c.id))})
    return sorted(out, key=lambda x: (x["batch_id"] or "", x["scan_seq"] if x["scan_seq"] is not None else 1e9))


class ApproveReq(BaseModel):
    card_ids: list[str]
    approved: bool = True
    confirm: bool = False             # required when approving more than one card


@router.post("/drafts/approve")
def approve(req: ApproveReq):
    """Approve drafts for publishing (a separate, later step; nothing is sent to eBay here).
    Each card must pass every listing check; bulk approval needs explicit confirmation."""
    from app.services.publish_guard import listing_problems
    if req.approved and len(req.card_ids) > 1 and not req.confirm:
        raise HTTPException(400, "approving several drafts needs confirm=true")
    db = get_database()
    changed, refused = [], {}
    for cid in dict.fromkeys(req.card_ids):
        c = db.get_card(cid)
        if not c:
            refused[cid] = ["card not found"]
            continue
        if req.approved:
            p = listing_problems(c)
            if not ((c.details or {}).get("listing_draft") or {}).get("ready"):
                p = p or ["draft not ready"]
            if p:
                refused[cid] = p
                continue
        c.approved = req.approved
        db.update_card(c)
        changed.append(cid)
    return {"changed": changed, "refused": refused}


# ------------------------------------------------------------------ notifications and metrics


@router.get("/notifications")
def notifications(unread_only: bool = False, limit: int = 50):
    n = _notifier_or_404()
    return {"unread": n.unread_count(), "items": n.list(unread_only, limit)}


class ReadReq(BaseModel):
    ids: Optional[list[int]] = None   # None: all


@router.post("/notifications/read")
def notifications_read(req: ReadReq):
    return {"marked": _notifier_or_404().mark_read(req.ids)}


@router.get("/inventory/valuation")
def inventory_valuation():
    return ops.valuation(get_database(), _catalog)


@router.get("/metrics/operations")
def operations_metrics():
    return ops.operational_metrics(get_database(), _catalog)
