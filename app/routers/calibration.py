"""Centering calibration API: mark a side's guides as a human-verified reference, list the
references with the automatic result compared, re-run the current detector against them
(nothing written to cards), and export or import them privately (JSON, no images)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from app.services import calibration as cal
from app.services import centering
from app.services.database import get_database

router = APIRouter(prefix="/api", tags=["calibration"])


class Verify(BaseModel):
    reason: str
    note: Optional[str] = None
    split: Optional[str] = None       # moves the whole physical card group
    group: Optional[str] = None       # explicit physical card group (identity uncertain)


class Regroup(BaseModel):
    card_ids: list[str]
    group: Optional[str] = None       # None: back to each card's default group
    split: Optional[str] = None


def _card(card_id: str):
    c = get_database().get_card(card_id)
    if not c:
        raise HTTPException(404, "card not found")
    return c


def _side(side: str):
    if side not in ("front", "back"):
        raise HTTPException(400, "side must be front or back")


@router.get("/calibration/reasons")
def reasons():
    return {"reasons": cal.REASONS, "splits": cal.SPLITS, "validation_share": cal.VALIDATION_SHARE}


@router.put("/cards/{card_id}/centering/reference/{side}")
def verify(card_id: str, side: str, body: Verify):
    """Store this side's current guides (manual, or the automatic ones confirmed) as a verified
    reference. Re-verifying keeps the split and the image hash already recorded."""
    _side(side)
    c = _card(card_id)
    db = get_database()
    existing = db.get_reference(card_id, side)
    if body.split is not None and body.split not in cal.SPLITS:
        raise HTTPException(400, "split must be development or validation")
    try:
        ref = cal.build_reference(c, side, body.reason, body.note, None, existing=existing, group=body.group,
                                  sibling=db.get_reference(card_id, "back" if side == "front" else "front"))
    except ValueError as e:
        raise HTTPException(409 if "first" in str(e) or "do not measure" in str(e) else 400, str(e))
    info = cal.assign_split(db, ref, body.split, existing=existing)
    db.put_reference(ref)
    return {"reference": ref, "group": {"key": ref["group"], "source": ref["group_source"], **info},
            "compare": cal.compare(ref, ((c.details or {}).get("centering") or {}).get(side))}


@router.put("/calibration/group")
def regroup(body: Regroup):
    """Declare that these cards are one physical card (or reset them to their default groups);
    their references then share one split."""
    if not body.card_ids:
        raise HTTPException(400, "card_ids is empty")
    try:
        return cal.regroup(get_database(), body.card_ids, body.group, body.split)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/cards/{card_id}/centering/reference/{side}")
def unverify(card_id: str, side: str):
    _side(side)
    if not get_database().delete_reference(card_id, side):
        raise HTTPException(404, "no reference on this side")
    return {"deleted": True}


@router.get("/calibration/references")
def references(split: Optional[str] = None):
    """Every reference with the card's stored automatic measurement compared (it may come from
    an older algorithm version: see auto_version; use re-run for the current detector)."""
    if split and split not in cal.SPLITS:
        raise HTTPException(400, "split must be development or validation")
    db = get_database()
    rows = []
    for ref in db.references(split):
        c = db.get_card(ref["card_id"])
        auto = (((c.details or {}).get("centering") or {}).get(ref["side"]) if c else None) or {}
        rows.append({**cal._row_head(ref), "note": ref.get("note"), "auto_version": auto.get("version"),
                     "compare": cal.compare(ref, auto), "axes": ref.get("axes")})
    return {"rows": rows, "summary": cal.summarize(rows), "version": centering.VERSION,
            "group_conflicts": db.reference_group_conflicts(),
            "last_rerun": db.get_setting("calibration_last_rerun")}


def _measure(card, side: str) -> dict:
    import cv2
    from app.services import print_layout
    d = card.details or {}
    img = cv2.imread(str(card.path if side == "front" else card.back_path))
    if img is None:
        return {"status": "abstained", "why": "image could not be read"}
    return centering.measure(img, d.get("scan_dpi"), side, d.get("centering_layout") or "standard",
                             print_layout.for_card(card))


@router.post("/calibration/rerun")
def rerun(split: Optional[str] = None):
    """Run the current detector on every reference scan and compare (about a second per side).
    Card measurements are not changed."""
    if split and split not in cal.SPLITS:
        raise HTTPException(400, "split must be development or validation")
    db = get_database()
    res = cal.rerun(db, db.references(split), _measure)
    db.set_setting("calibration_last_rerun", {"version": res["version"], "at": res["at"], "split": split,
                                              "summary": res["summary"]})
    return res


@router.get("/calibration/export")
def export():
    doc = cal.export_doc(get_database().references())
    return Response(cal.dumps(doc), media_type="application/json",
                    headers={"Content-Disposition": "attachment; filename=centering-references.json",
                             "Cache-Control": "no-store"})


@router.post("/calibration/import")
def import_refs(doc: dict):
    from app.services.review import ReviewService
    from app.routers import operations as ops
    db = get_database()
    try:
        cards = ReviewService(db, ops._catalog).all_cards()
    except Exception:
        cards = [c for s in db.list_sessions(100000, 0) for c in (db.get_session_cards(s.id) or [])]
    try:
        return cal.import_doc(db, doc, cards)
    except ValueError as e:
        raise HTTPException(400, str(e))
