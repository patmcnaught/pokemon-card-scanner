"""Grading workspace API: candidates, centering inspector data and images, manual guides,
grading decisions (set aside, sell raw, review later) and the profitability calculator."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from app.services import centering, grading
from app.services.database import get_database

router = APIRouter(prefix="/api", tags=["grading"])
_img_cache: "OrderedDict[tuple, bytes]" = OrderedDict()
_img_lock = threading.Lock()


def _catalog():
    from app.routers import operations as ops
    return ops._catalog


def _queue():
    from app.routers import operations as ops
    return ops._queue


def _card(card_id: str):
    c = get_database().get_card(card_id)
    if not c:
        raise HTTPException(404, "card not found")
    return c


def _threshold(db) -> float:
    from app.services.review import Economics
    return Economics.load(db).grading_usd


def _decision(d: dict) -> Optional[dict]:
    """The review decision (sell raw, review later). A reservation is never a decision: it lives
    in its own table (database.grading_reservations)."""
    dec = d.get("grading_decision")
    return dec if dec and dec.get("action") in ("sell_raw", "review_later") else None


_QUERY = object()


def _summary(card, profiles, settings, threshold, reservation=_QUERY) -> dict:
    d = card.details or {}
    g = grading.classify(card, profiles, settings, threshold)
    eff = grading.effective_centering(d)
    tgt = g["centering"]["grades"].get(settings.target_grade) or {}
    name = card.identification.name if card.identification else ((d.get("base_identity") or {}).get("name"))
    cond, src = grading._condition_evidence(card)
    sides = {}
    for s in ("front", "back"):
        m = eff.get(s) or {}
        sides[s] = {"source": m.get("source"), "status": m.get("status"), "confidence": m.get("confidence"),
                    "axes": {k: {"ratio": v.get("ratio"), "uncertainty_pts": v.get("uncertainty_pts"),
                                 "status": v.get("status"), "why": v.get("why")} for k, v in (m.get("axes") or {}).items()},
                    "verdict": (tgt.get(s) or {}).get("verdict"), "why": m.get("why")}
    return {"id": card.id, "sku": card.sku, "name": name,
            "set": card.identification.set_name if card.identification else None,
            "number": card.identification.number if card.identification else None,
            "printing": d.get("printing"), "market": (d.get("pricing") or {}).get("market"),
            "price_cents": card.price_cents, "class": g["class"], "label": g["label"], "reasons": g["reasons"],
            "checks": g["checks"], "centering": sides, "target": {"company": settings.company, "grade": settings.target_grade,
                                                                  "verdict": tgt.get("verdict"), "label": tgt.get("label")},
            "best_pass": g["centering"]["best_pass"], "condition_source": src or None,
            "condition_suggested": (cond or {}).get("suggested"), "decision": _decision(d),
            "reservation": get_database().get_reservation(card.id) if reservation is _QUERY else reservation,
            "ebay_status": card.ebay_status, "measured": bool(d.get("centering")),
            **_completeness(sides),
            "measured_at": (d.get("centering") or {}).get("at"), "box": card.box, "row": card.row, "position": card.position}


_CONF = {"manual": 4, "high": 3, "medium": 2, "low": 1, "none": 0}


def _completeness(sides: dict) -> dict:
    """How much of the centering is measured, what needs a person (axis and why), and the
    weakest side's confidence (manual guides count as the strongest)."""
    needs, n = [], 0
    for s in ("front", "back"):
        axes = sides[s].get("axes") or {}
        for k in ("left_right", "top_bottom", "left_bottom", "top_right"):
            if k not in axes and not (k in ("left_right", "top_bottom") and not axes):
                continue
            a = axes.get(k) or {}
            if a.get("status") == "measured":
                n += 1
            else:
                needs.append({"side": s, "axis": k, "why": a.get("why") or sides[s].get("why") or "not measured"})
    confs = [(sides[s].get("source") == "manual" and "manual") or sides[s].get("confidence") or "none" for s in ("front", "back")]
    return {"axes_measured": n, "axes_total": n + len(needs), "needs": needs,
            "confidence_min": min(confs, key=lambda c: _CONF.get(c, 0))}


@router.get("/grading/candidates")
def candidates(cls: Optional[str] = None, decision: Optional[str] = None, sort: str = "class", q: str = "",
               completeness: Optional[str] = None, confidence: Optional[str] = None, limit: int = 1000):
    """Every identified, not removed card with its grading candidate class and reasons."""
    from app.services.review import ReviewService
    db = get_database()
    profiles, settings, thr = grading.load_profiles(db), grading.GradingSettings.load(db), _threshold(db)
    from app.services import doc_cache

    def base_rows():
        # every candidate row, reused until a card, reservation, decision or setting changes
        reserved = db.reservations()
        out = []
        for c in ReviewService(db, _catalog()).all_cards():
            d = c.details or {}
            if d.get("removed") or not c.path:
                continue
            out.append(_summary(c, profiles, settings, thr, reservation=reserved.get(c.id)))
        return out
    rows = [r for r in doc_cache.get("grading_rows", db, base_rows)
            if not q or all(w in " ".join(str(x or "") for x in (r["sku"], r["name"], r["set"], r["number"])).lower()
                            for w in q.lower().split())]
    counts = {k: sum(1 for r in rows if r["class"] == k) for k in grading.CLASSES}
    dcounts = {k: sum(1 for r in rows if (r["decision"] or {}).get("action") == k) for k in ("sell_raw", "review_later")}
    dcounts["set_aside"] = sum(1 for r in rows if r["reservation"])
    if cls:
        rows = [r for r in rows if r["class"] == cls]
    if decision == "none":
        rows = [r for r in rows if not r["decision"] and not r["reservation"]]
    elif decision in ("set_aside", "reserved"):
        rows = [r for r in rows if r["reservation"]]
    elif decision:
        rows = [r for r in rows if (r["decision"] or {}).get("action") == decision]
    ccounts = {"complete": sum(1 for r in rows if not r["needs"]), "partial": sum(1 for r in rows if r["needs"] and r["axes_measured"]),
               "none": sum(1 for r in rows if not r["axes_measured"])}
    if completeness == "complete":
        rows = [r for r in rows if not r["needs"]]
    elif completeness == "needs":
        rows = [r for r in rows if r["needs"]]
    elif completeness == "partial":
        rows = [r for r in rows if r["needs"] and r["axes_measured"]]
    elif completeness == "none":
        rows = [r for r in rows if not r["axes_measured"]]
    if confidence in _CONF:
        rows = [r for r in rows if _CONF.get(r["confidence_min"], 0) >= _CONF[confidence]]
    order = {k: i for i, k in enumerate(grading.CLASSES)}
    keys = {"class": lambda r: (order[r["class"]], -(r["market"] or 0)),
            "value": lambda r: -(r["market"] or 0),
            "centering": lambda r: max([a["worst"] for a in _worst(r)] or [999]),
            "sku": lambda r: r["sku"] or ""}
    rows.sort(key=keys.get(sort, keys["class"]))
    return {"total": len(rows), "counts": counts, "decision_counts": dcounts, "completeness_counts": ccounts,
            "items": rows[:limit],
            "settings": vars(settings), "threshold_usd": thr, "classes": grading.CLASS_LABELS,
            "decisions": grading.DECISION_LABELS}


def _worst(r):
    out = []
    for s in ("front", "back"):
        for a in r["centering"][s]["axes"].values():
            if a.get("status") == "measured" and a.get("ratio"):
                x, y = (int(v) for v in a["ratio"].split("/"))
                out.append({"worst": max(x, y)})
    return out


@router.post("/grading/measure-all")
def measure_all(force: bool = False):
    """Queue centering and corner/edge measurements for cards without them, and for cards whose
    stored centering came from an older algorithm version (selective re-measurement after an
    upgrade; saved manual guides are carried into the new measurement). force: every card."""
    from app.services.review import ReviewService
    db, q = get_database(), _queue()
    if q is None:
        raise HTTPException(503, "job queue not running")
    n = new = outdated = 0
    for c in ReviewService(db, _catalog()).all_cards():
        d = c.details or {}
        if d.get("removed") or not c.path:
            continue
        cen = d.get("centering") or {}
        stale = bool(cen) and cen.get("version") != centering.VERSION
        if cen and not stale and not force:
            continue
        ok = bool(q.enqueue("grading", c.id, priority=-2, max_attempts=2, force=True) if (force or stale) else
                  q.enqueue("grading", c.id, priority=-2, max_attempts=2))
        n += ok
        new += ok and not cen
        outdated += ok and stale
    return {"queued": n, "unmeasured": new, "outdated": outdated, "version": centering.VERSION}


@router.get("/grading/settings")
def get_settings():
    db = get_database()
    return {"settings": vars(grading.GradingSettings.load(db)), "profiles": grading.load_profiles(db),
            "threshold_usd": _threshold(db)}


@router.put("/grading/settings")
def put_settings(body: dict):
    db = get_database()
    s = grading.GradingSettings.load(db)
    profiles = grading.load_profiles(db)
    for k, v in body.items():
        if k not in grading.GradingSettings.__dataclass_fields__:
            raise HTTPException(400, f"unknown setting {k}")
        if k in ("company", "target_grade"):
            v = str(v)
        elif v is not None:
            v = float(v)
            if v < 0 or (k == "marketplace_fee_pct" and v >= 100):
                raise HTTPException(400, f"{k} out of range")
        setattr(s, k, v)
    prof = profiles["profiles"].get(s.company)
    if not prof or not prof.get("enabled"):
        raise HTTPException(400, f"grading profile {s.company} is not configured")
    if s.target_grade not in prof.get("grades", {}):
        raise HTTPException(400, f"{s.company} has no grade {s.target_grade}")
    s.save(db)
    return get_settings()


# ------------------------------------------------------------------ centering inspector

@router.get("/cards/{card_id}/centering")
def card_centering(card_id: str):
    c = _card(card_id)
    db = get_database()
    d = c.details or {}
    profiles, settings = grading.load_profiles(db), grading.GradingSettings.load(db)
    return {"id": c.id, "sku": c.sku, "auto": d.get("centering"), "manual": d.get("centering_manual") or {},
            "effective": grading.effective_centering(d), "layout": d.get("centering_layout") or "standard",
            "evaluation": grading.centering_eval(d, profiles, settings.company), "settings": vars(settings),
            "summary": _summary(c, profiles, settings, _threshold(db)), "has_back": bool(c.back_path),
            "condition": _condition_regions(c),
            "references": {s: _ref_brief(db.get_reference(c.id, s)) for s in ("front", "back")}}


def _ref_brief(ref):
    if not ref:
        return None
    return {k: ref.get(k) for k in ("split", "reason", "note", "source", "verified_at", "axes", "guides", "geometry")}


def _condition_regions(card) -> dict:
    """Corner and edge measurements per side for the inspector's edge and corner review."""
    cond, src = grading._condition_evidence(card)
    out = {"source": src or None, "sides": {}}
    for side, m in ((cond or {}).get("measured") or {}).items():
        if not isinstance(m, dict):
            continue
        out["sides"][side] = {"measurable": m.get("measurable"), "why": m.get("why"),
                              "corners": {k: {x: v.get(x) for x in ("wear", "missing", "whitening", "measurable", "why")}
                                          for k, v in (m.get("corners") or {}).items()},
                              "edges": {k: {x: v.get(x) for x in ("whitening", "assessable", "nicks", "edge_visible")}
                                        for k, v in (m.get("edges") or {}).items()}}
    out["observations"] = [{k: o.get(k) for k in ("side", "region", "kind", "severity")}
                           for o in (cond or {}).get("observations") or [] if o.get("kind") != "scanner artifact"]
    return out


@router.post("/cards/{card_id}/centering/measure")
def measure_now(card_id: str, layout: Optional[str] = None):
    """Run the automatic centering measurement now (about half a second per side)."""
    c = _card(card_id)
    d = c.details or {}
    lay = layout or d.get("centering_layout") or "standard"
    if lay not in centering.PAIRS:
        raise HTTPException(400, f"layout must be one of {', '.join(centering.PAIRS)}")
    from app.services import print_layout
    res = centering.measure_card(c.path, c.back_path, d.get("scan_dpi"), layout=lay, print_layout=print_layout.for_card(c))
    res["at"] = time.time()
    keys = {"centering": res, "centering_layout": lay}
    if d.get("centering_manual"):
        keys["centering_manual"] = centering.carry_manual(d["centering_manual"], res)
    get_database().merge_details(card_id, keys)
    with _img_lock:
        for k in [k for k in _img_cache if k[0] == card_id]:
            _img_cache.pop(k, None)
    return card_centering(card_id)


MODES = ("normal", "gray", "edges", "sharpen")


def _mode(view, mode: str):
    """Inspection modes, computed locally at full resolution: grayscale, edge enhancement
    (gradient magnitude, brighter where brightness changes) and sharpening (unsharp mask)."""
    import cv2
    import numpy as np
    if mode == "gray":
        return cv2.cvtColor(cv2.cvtColor(view, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
    if mode == "edges":
        g = cv2.GaussianBlur(cv2.cvtColor(view, cv2.COLOR_BGR2GRAY), (3, 3), 0).astype(np.float32)
        mag = cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))
        mag = np.clip(mag * (255.0 / max(1.0, float(np.percentile(mag, 99.5)))), 0, 255).astype(np.uint8)
        return cv2.cvtColor(mag, cv2.COLOR_GRAY2BGR)
    if mode == "sharpen":
        blur = cv2.GaussianBlur(view, (0, 0), 2.0)
        return cv2.addWeighted(view, 1.8, blur, -0.8, 0)
    return view


@router.get("/cards/{card_id}/centering/image/{side}")
def centering_image(card_id: str, side: str, mode: str = "normal"):
    """The exact image the guide coordinates refer to: the original scan cropped and rotated as
    the measurement did (full 600 DPI resolution, high-quality JPEG), optionally in an
    inspection mode (gray, edges, sharpen)."""
    import cv2
    if side not in ("front", "back"):
        raise HTTPException(400, "side must be front or back")
    if mode not in MODES:
        raise HTTPException(400, f"mode must be one of {', '.join(MODES)}")
    c = _card(card_id)
    m = ((c.details or {}).get("centering") or {}).get(side) or {}
    path = c.path if side == "front" else c.back_path
    if not path:
        raise HTTPException(404, f"no {side} image")
    key = (card_id, side, tuple(m.get("crop") or ()), m.get("angle_deg"), mode)
    with _img_lock:
        if key in _img_cache:
            _img_cache.move_to_end(key)
            return Response(_img_cache[key], media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600"})
    img = cv2.imread(str(path))
    if img is None:
        raise HTTPException(404, f"{side} image unreadable")
    view = _mode(centering.deskewed_view(img, m) if m.get("crop") else img, mode)
    ok, buf = cv2.imencode(".jpg", view, [cv2.IMWRITE_JPEG_QUALITY, 95])
    data = buf.tobytes()
    with _img_lock:
        _img_cache[key] = data
        while len(_img_cache) > 24:
            _img_cache.popitem(last=False)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600"})


class Guides(BaseModel):
    outer: dict
    inner: dict
    layout: Optional[str] = None


@router.put("/cards/{card_id}/centering/manual/{side}")
def save_manual(card_id: str, side: str, g: Guides):
    """Save guides a person placed (fractions of the inspector image) and the centering they give."""
    if side not in ("front", "back"):
        raise HTTPException(400, "side must be front or back")
    c = _card(card_id)
    d = c.details or {}
    auto = (d.get("centering") or {}).get(side) or {}
    if not auto.get("view_px"):
        raise HTTPException(409, "measure the card first (the guides refer to the measured image)")
    lay = g.layout or d.get("centering_layout") or "standard"
    if lay not in centering.PAIRS:
        raise HTTPException(400, "unknown layout")
    for part in (g.outer, g.inner):
        for k, v in part.items():
            if k not in centering.SIDES or not isinstance(v, (int, float)) or not 0 <= v <= 1:
                raise HTTPException(400, f"guide {k} must be a fraction between 0 and 1")
    res = centering.manual_measurement(auto, {"outer": g.outer, "inner": g.inner}, lay)
    res["at"] = time.time()
    man = dict(d.get("centering_manual") or {})
    man[side] = res
    get_database().merge_details(card_id, {"centering_manual": man, "centering_layout": lay})
    return card_centering(card_id)


@router.delete("/cards/{card_id}/centering/manual/{side}")
def reset_manual(card_id: str, side: str):
    c = _card(card_id)
    man = dict((c.details or {}).get("centering_manual") or {})
    man.pop(side, None)
    get_database().merge_details(card_id, {"centering_manual": man})
    return card_centering(card_id)


# ------------------------------------------------------------------ decisions and finance

class Decision(BaseModel):
    action: Optional[str] = None      # sell_raw | review_later | set_aside (= reserve) | None (clear the decision)
    note: Optional[str] = None
    release_reservation: bool = False  # sell_raw on a reserved card: release it (also needs confirm)
    confirm: bool = False


class Release(BaseModel):
    confirm: bool = False
    note: Optional[str] = None


class Reserve(BaseModel):
    note: Optional[str] = None


def _reserve(card, note, source) -> None:
    if card.ebay_listing_id or card.ebay_status in ("published", "publishing"):
        raise HTTPException(409, f"card is already {card.ebay_status} on eBay: end the listing first")
    db = get_database()
    db.reserve_for_grading(card.id, note, source)
    dec = (card.details or {}).get("grading_decision") or {}
    if dec.get("action") == "sell_raw":     # a reservation contradicts "sell raw": that decision ends
        db.merge_details(card.id, pop_keys=("grading_decision",))
        db.grading_event(card.id, "decision_cleared", "sell raw ended by the reservation", source)


@router.post("/cards/{card_id}/grading/reserve")
def reserve(card_id: str, body: Reserve):
    """Set aside for grading: blocks approval and every publishing path until released."""
    c = _card(card_id)
    _reserve(c, body.note, "api")
    return card_centering(card_id)["summary"]


@router.post("/cards/{card_id}/grading/release")
def release(card_id: str, body: Release):
    """The only way to remove a reservation; needs confirm=true."""
    _card(card_id)
    if not body.confirm:
        raise HTTPException(400, "releasing a grading reservation needs confirm=true")
    if not get_database().release_reservation(card_id, "released", body.note, "api"):
        raise HTTPException(409, "card is not reserved for grading")
    return card_centering(card_id)["summary"]


@router.get("/cards/{card_id}/grading/history")
def history(card_id: str):
    _card(card_id)
    db = get_database()
    return {"reservation": db.get_reservation(card_id), "events": db.grading_events(card_id)}


@router.post("/cards/{card_id}/grading/decision")
def decide(card_id: str, body: Decision):
    """Review decision. review_later and clearing (null) never touch a reservation; sell_raw on a
    reserved card is refused unless release_reservation and confirm are both true (the release is
    recorded); set_aside reserves (same as /grading/reserve)."""
    allowed = ("set_aside", "sell_raw", "review_later")
    if body.action is not None and body.action not in allowed:
        raise HTTPException(400, f"action must be one of {', '.join(allowed)} or null")
    c = _card(card_id)
    db = get_database()
    if body.action == "set_aside":
        _reserve(c, body.note, "api:decision")
        return card_centering(card_id)["summary"]
    reserved = db.get_reservation(card_id) is not None
    if body.action == "sell_raw" and reserved:
        if not (body.release_reservation and body.confirm):
            raise HTTPException(409, "card is reserved for grading: selling raw needs release_reservation=true "
                                     "and confirm=true (the reservation is released and recorded)")
        db.release_reservation(card_id, "released_for_sell_raw", body.note, "api:decision")
    now = time.time()
    if body.action:
        db.merge_details(card_id, {"grading_decision": {"action": body.action, "note": body.note, "at": now}})
        db.grading_event(card_id, f"decision:{body.action}", body.note, "api")
    else:
        db.merge_details(card_id, pop_keys=("grading_decision",))
        db.grading_event(card_id, "decision_cleared", body.note, "api")
    return card_centering(card_id)["summary"]


class Finance(BaseModel):
    raw_value: Optional[float] = None
    graded: dict = {}
    grading_fee: Optional[float] = None
    shipping_insurance: Optional[float] = None
    marketplace_fee_pct: Optional[float] = None
    marketplace_fixed_fee: Optional[float] = None


def _finance(card, db, f: Optional[dict] = None) -> dict:
    from app.services.pricing import PricingSettings
    d = card.details or {}
    f = f if f is not None else (d.get("grading_finance") or {})
    s = grading.GradingSettings.load(db)
    ps = PricingSettings()
    market = (d.get("pricing") or {}).get("market")
    inputs = {"raw_value": f.get("raw_value", market),
              "graded": {g: (f.get("graded") or {}).get(g) for g in ("10", "9", "8")},
              "grading_fee": f.get("grading_fee", s.grading_fee),
              "shipping_insurance": f.get("shipping_insurance", s.shipping_insurance),
              "marketplace_fee_pct": f.get("marketplace_fee_pct", s.marketplace_fee_pct if s.marketplace_fee_pct is not None else ps.fvf_percent),
              "marketplace_fixed_fee": f.get("marketplace_fixed_fee", s.marketplace_fixed_fee if s.marketplace_fixed_fee is not None else ps.per_order_fee)}
    res = grading.profitability(inputs["raw_value"], inputs["graded"], inputs["grading_fee"], inputs["shipping_insurance"],
                                inputs["marketplace_fee_pct"], inputs["marketplace_fixed_fee"])
    return {"inputs": inputs, "result": res, "market_reference": market,
            "sources": {"raw_value": "entered" if "raw_value" in f else "TCGplayer market (catalog)",
                        "marketplace_fee_pct": "entered" if "marketplace_fee_pct" in f else "pricing settings (assumption to verify)"}}


@router.get("/cards/{card_id}/grading/finance")
def get_finance(card_id: str):
    return _finance(_card(card_id), get_database())


@router.put("/cards/{card_id}/grading/finance")
def put_finance(card_id: str, body: Finance):
    c = _card(card_id)
    f = {k: v for k, v in body.model_dump().items() if v is not None and k != "graded"}
    graded = {}
    for g, v in (body.graded or {}).items():
        if g not in ("10", "9", "8"):
            raise HTTPException(400, "graded prices for 10, 9 and 8 only")
        if v is not None:
            if float(v) < 0:
                raise HTTPException(400, "prices must be >= 0")
            graded[g] = float(v)
    for k, v in f.items():
        if float(v) < 0 or (k == "marketplace_fee_pct" and float(v) >= 100):
            raise HTTPException(400, f"{k} out of range")
    f["graded"] = graded
    get_database().merge_details(card_id, {"grading_finance": f})
    return _finance(c, get_database(), f)
