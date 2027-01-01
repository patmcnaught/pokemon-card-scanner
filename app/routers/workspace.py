"""Dashboard, processing/AI status, settings and physical inventory API (milestone 4)."""

from __future__ import annotations

import os
import sqlite3
import time
from typing import Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.routers import pipeline as P
from app.services.database import get_database

router = APIRouter(prefix="/api", tags=["workspace"])
OLLAMA = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
_cache: dict = {}


def _cached(key: str, ttl: float, fn):
    v = _cache.get(key)
    if v and time.time() - v[0] < ttl:
        return v[1]
    out = fn()
    _cache[key] = (time.time(), out)
    return out


# ------------------------------------------------------------------ settings

@router.get("/settings/processing")
def get_processing():
    from app.services.recognizer import MODE_HELP, MODES
    rec = P._recognizer
    return {"mode": getattr(rec, "mode", get_database().get_setting("processing_mode", "balanced")),
            "modes": [{"id": m, "help": MODE_HELP[m]} for m in MODES],
            "escalation_model": getattr(getattr(rec, "escalate", None), "model", None),
            "recognizer_running": rec is not None}


class ModeReq(BaseModel):
    mode: str


@router.put("/settings/processing")
def put_processing(req: ModeReq):
    from app.services.recognizer import MODES
    if req.mode not in MODES:
        raise HTTPException(400, f"mode must be one of {MODES}")
    get_database().set_setting("processing_mode", req.mode)
    if P._recognizer is not None:
        P._recognizer.mode = req.mode          # applies to the next card
    return get_processing()


@router.get("/settings/collection-profile")
def get_profile():
    from app.services import collection_profile as cp
    prof = getattr(P._recognizer, "profile", None) or cp.load(get_database())
    return {**prof.to_dict(), "active_exclusions": prof.active(),
            "note": "Owner-confirmed collection facts. Excluded products stay in the catalog; "
                    "an exclusion never counts as evidence for the remaining candidates."}


@router.put("/settings/collection-profile")
def put_profile(body: dict):
    from app.services import collection_profile as cp
    db = get_database()
    prof = getattr(P._recognizer, "profile", None) or cp.load(db)
    try:
        prof.update(body)
    except ValueError as e:
        raise HTTPException(400, str(e))
    cp.save(db, prof)
    return get_profile()


@router.get("/settings/economics")
def get_econ():
    from dataclasses import asdict
    from app.services.review import Economics
    return asdict(Economics.load(get_database()))


@router.put("/settings/economics")
def put_econ(body: dict):
    from dataclasses import asdict
    from app.services.review import Economics
    db = get_database()
    e = Economics.load(db)
    for k, v in body.items():
        if k not in Economics.__dataclass_fields__:
            raise HTTPException(400, f"unknown setting {k}")
        if float(v) < 0:
            raise HTTPException(400, f"{k} must be >= 0")
        setattr(e, k, float(v))
    e.save(db)
    return asdict(e)


@router.get("/settings/routing")
def get_routing():
    from dataclasses import asdict
    from app.services.routing import ROUTES, RoutingRules
    return {**asdict(RoutingRules.load(get_database())), "routes": ROUTES,
            "note": "Reference values are TCGplayer market prices; bulk and lot realization are assumptions."}


@router.put("/settings/routing")
def put_routing(body: dict):
    """Thresholds apply to cards priced from now on; use Reprice all to apply them to existing cards."""
    from app.services.routing import RoutingRules
    db = get_database()
    r = RoutingRules.load(db)
    for k, v in body.items():
        if k not in RoutingRules.__dataclass_fields__:
            raise HTTPException(400, f"unknown setting {k}")
        try:
            setattr(r, k, float(v))
        except (TypeError, ValueError):
            raise HTTPException(400, f"{k} must be a number")
    try:
        r.validate()
    except ValueError as e:
        raise HTTPException(400, str(e))
    r.save(db)
    return get_routing()


@router.post("/settings/routing/apply")
def apply_routing():
    """Reprice (and so re-route) every identified card with the current thresholds."""
    from app.routers import pipeline as P
    if P._queue is None:
        raise HTTPException(503, "job queue not running")
    n = 0
    for s in get_database().list_sessions(limit=500):
        full = get_database().get_session(s.id)
        for c in (full.cards if full else []):
            if c.catalog_entry and not (c.details or {}).get("removed"):
                n += bool(P._queue.enqueue("price", c.id, priority=1, force=True))
    return {"queued": n}


# ------------------------------------------------------------------ AI / processing status

def _ollama() -> dict:
    try:
        with httpx.Client(timeout=2.0) as c:
            tags = c.get(f"{OLLAMA}/api/tags").json().get("models", [])
            ps = c.get(f"{OLLAMA}/api/ps").json().get("models", [])
        return {"ok": True, "installed": [m["name"] for m in tags],
                "loaded": [{"name": m["name"], "size_gb": round(m.get("size", 0) / 1e9, 1),
                            "vram_gb": round(m.get("size_vram", 0) / 1e9, 1)} for m in ps]}
    except Exception as e:
        return {"ok": False, "error": type(e).__name__, "installed": [], "loaded": []}


def _job_rates(db_path) -> dict:
    con = sqlite3.connect(str(db_path), timeout=10)
    try:
        now = time.time()
        q = lambda sql, *a: con.execute(sql, a).fetchone()[0]
        try:
            queued = q("SELECT COUNT(*) FROM jobs WHERE kind IN ('identify','reidentify') AND status IN ('queued','running')")
            done_10 = q("SELECT COUNT(*) FROM jobs WHERE kind='identify' AND status='done' AND updated_at>?", now - 600)
            depth = {r[0]: r[1] for r in con.execute("SELECT kind, COUNT(*) FROM jobs WHERE status IN ('queued','running') GROUP BY kind")}
        except sqlite3.OperationalError:
            queued, done_10, depth = 0, 0, {}
    finally:
        con.close()
    per_min = done_10 / 10
    return {"queue_depth": depth, "identify_pending": queued, "cards_per_minute_10min": round(per_min, 2),
            "eta_minutes": round(queued / per_min, 1) if per_min else None}


@router.get("/ai/status")
def ai_status():
    rec = P._recognizer
    st = dict(getattr(rec, "stats", {}) or {})
    cards = st.get("cards") or 0
    oll = _cached("ollama", 5, _ollama)
    models = {"reader": getattr(getattr(rec, "llm", None), "model", os.getenv("LOCAL_VISION_MODEL", "qwen4:35b-a3b-nvfp4")),
              "escalation": getattr(getattr(rec, "escalate", None), "model", os.getenv("ESCALATE_MODEL", "qwen3-vl:32b"))}
    return {
        "mode": getattr(rec, "mode", get_database().get_setting("processing_mode", "balanced")),
        "recognizer_running": rec is not None,
        "models": {k: {"name": v, "installed": any(m == v or m.startswith(v + ":") for m in oll["installed"]),
                       "loaded": next((m for m in oll["loaded"] if m["name"] == v), None)} for k, v in models.items()},
        "ollama": oll,
        "stats_since_start": {**st, "avg_seconds_per_card": round(st.get("seconds_total", 0) / cards, 2) if cards else None,
                              "escalation_rate": round(st.get("escalations", 0) / cards, 3) if cards else None},
        "processing": _job_rates(get_database().db_path),
        "cloud": {"enabled": os.getenv("CLOUD_AI_ENABLED", "false").lower() == "true", "spend_usd": 0.0,
                  "note": "paid cloud inference is disabled; no cloud calls are made"},
    }


# ------------------------------------------------------------------ dashboard

def _scanner() -> dict:
    if os.getenv("SCANNER_PROBE", "0") != "1":
        return {"probed": False, "available": None,
                "note": "scanner not probed (SCANNER_PROBE=1 enables a status check of the Windows scan service)"}
    from app.services.scanner import get_scanner_service
    s = get_scanner_service().get_status()
    return {"probed": True, **s}


@router.get("/dashboard")
def dashboard():
    """Collection overview, reused until the inventory changes (up to 5 s old while cards are
    processed); connectivity and AI status are always live."""
    from app.services import doc_cache
    doc = dict(doc_cache.get("dashboard", get_database(), _dashboard_core, max_stale=5.0, background=True))
    doc["connectivity"] = {"sol": {"ok": True}, "scanner": _cached("scanner", 15, _scanner),
                           "local_ai": {"ok": _cached("ollama", 5, _ollama)["ok"]}}
    doc["ai"] = ai_status()
    return doc


def _dashboard_core():
    from app.models import CardStatus
    from app.services.review import ReviewService, Economics, item, duplicate_map, in_queue
    db = get_database()
    svc = ReviewService(db, P._catalog, P._queue)
    econ = Economics.load(db)
    cards = svc.all_cards()
    its = svc.cached_items(econ)
    active = [i for i in its if not i.get("removed")]
    lv = lambda k: sum(bool(i["levels"].get(k)) for i in active)
    q = lambda kind: sum(i["question"] == kind for i in active)
    from app.services import operations as opsvc
    v = opsvc.valuation(db, P._catalog)       # the one valuation service; no candidate sums here
    sessions = db.list_sessions(1, 0)
    latest = sessions[0] if sessions else None
    st = lambda s: sum(c.status == s for c in cards)
    return {
        "current_batch": {"id": latest.id, "cards": latest.total_scanned} if latest else None,
        "counts": {
            "total": len(cards), "removed": len(cards) - len(active),
            "awaiting_processing": st(CardStatus.PENDING) + st(CardStatus.IDENTIFYING),
            "identified": lv("exact_product_known") + lv("product_family_known"),
            "awaiting_identification_review": q("candidates") + q("search"),
            "needs_finish": sum(in_queue(i, "finish") for i in active),
            "finish_deferred": sum(in_queue(i, "finish_deferred") for i in active),
            "needs_edition": q("edition"),
            "fully_resolved": lv("exact_printing_known"),
            "needs_condition": q("condition"),
            "image_exceptions": sum(in_queue(i, "image") for i in active),   # incl. missing backs, pairing warnings
            "drafts_ready": sum(bool(((c.details or {}).get("listing_draft") or {}).get("ready")) for c in cards),
            "approved": sum(c.approved for c in cards),
            "active_listings": sum(c.ebay_status in ("listed", "active", "published") for c in cards),
            "sold": sum(c.ebay_status == "sold" or ((c.details or {}).get("removed") or {}).get("reason") == "sold"
                        for c in cards),
        },
        "value": {
            "reference_value": v["reference_value_usd"], "reference_value_cards": v["reference_value_cards"],
            "estimated_realizable_net": v["estimated_realizable_net_usd"],
            "confirmed_listing_value": v["confirmed_listing_value_usd"],
            "held_minimum": v["held_minimum_usd"], "held_minimum_cards": v["held_minimum_cards"],
            "review_speculative": v["review_speculative"],
            "ebay_valuation": None, "actual_sales": None,
            "notes": v["notes"],
        },
        "review_queues": {k: sum(1 for i in its if in_queue(i, k))
                          for k in ("unresolved", "finish", "finish_deferred", "edition", "candidates", "condition",
                                    "high_value", "image",
                                    "duplicates", "bulk", "unidentified")},
    }


# ------------------------------------------------------------------ inventory

@router.get("/inventory/search")
def inventory_search(q: str = "", box: Optional[int] = None, batch: Optional[str] = None, limit: int = 200,
                     include_removed: bool = False, offset: int = 0):
    """Find physical cards by SKU, inventory id, name, set or number. Filtering, ordering and
    paging run in SQLite (milestone 11: 100,000 cards), only the returned page is decoded."""
    import json as _json
    db = get_database()
    where, args = [], []
    if not include_removed:
        where.append("(json_extract(details, '$.removed') IS NULL OR json_extract(details, '$.removed') IN (0, 'false'))")
    if box is not None:
        where.append("box = ?")
        args.append(box)
    if batch:
        where.append("batch_id = ?")
        args.append(batch)
    hay = ("lower(coalesce(sku,'') || ' ' || coalesce(inventory_uuid,'') || ' ' || id || ' ' || "
           "coalesce(json_extract(identification, '$.name'), json_extract(details, '$.base_identity.name'), '') || ' ' || "
           "coalesce(json_extract(identification, '$.set_name'), '') || ' ' || coalesce(json_extract(identification, '$.number'), ''))")
    for w in q.strip().lower().split():
        where.append(f"instr({hay}, ?) > 0")
        args.append(w)
    sql = ("SELECT * FROM cards" + (" WHERE " + " AND ".join(where) if where else "") +
           " ORDER BY coalesce(box, 0), coalesce(row_num, 0), coalesce(position, 0), rowid LIMIT ? OFFSET ?")
    limit = max(1, min(5000, limit))
    with db._get_conn() as conn:
        rows = conn.execute(sql, args + [limit, max(0, offset)]).fetchall()
        cards = [db._row_to_card(r) for r in rows]
    out = []
    for c in cards:
        d = c.details or {}
        name = c.identification.name if c.identification else ((d.get("base_identity") or {}).get("name") or "")
        out.append({"id": c.id, "sku": c.sku, "inventory_uuid": c.inventory_uuid, "batch_id": c.batch_id,
                    "scan_seq": c.scan_seq, "box": c.box, "row": c.row, "position": c.position, "divider": c.divider,
                    "provisional": c.location_provisional, "status": c.status.value, "name": name or None,
                    "set": c.identification.set_name if c.identification else None,
                    "number": c.identification.number if c.identification else None,
                    "printing": d.get("printing"), "condition": c.condition.value if d.get("condition_reviewed") else None,
                    "price_cents": c.price_cents, "ebay_status": c.ebay_status, "removed": d.get("removed"),
                    "location_history": d.get("location_history", [])})
    _ = _json
    return out


@router.get("/inventory/storage")
def storage():
    from app.services import inventory
    db = get_database()
    con = sqlite3.connect(str(db.db_path))
    try:
        layout = inventory.get_layout(con)
        nxt = con.execute("SELECT value FROM settings WHERE key=?", (inventory.SETTINGS_KEY_NEXT,)).fetchone()
    finally:
        con.close()
    import json
    return {"layout": layout, "next_slot": json.loads(nxt[0]) if nxt else {"box": 1, "row": 1, "position": 1}}


@router.put("/inventory/storage")
def put_storage(body: dict):
    """Storage layout and the next starting slot. The next slot may only move forward: slots already
    handed out are never reused."""
    from app.services import inventory
    try:
        return inventory.configure(get_database().db_path, body.get("layout"), body.get("next_slot"))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/inventory/batches")
def batches():
    db = get_database()
    return [{"id": s.id, "cards": s.total_scanned} for s in db.list_sessions(200, 0)]


@router.get("/inventory/batches/{batch_id}/layout")
def batch_layout(batch_id: str):
    """Physical feed order of a batch with each sheet's storage slot and state (quarantined and
    skipped sheets keep their slots)."""
    db = get_database()
    s = db.get_session(batch_id)
    if not s:
        raise HTTPException(404, "batch not found")
    cards = sorted(s.cards, key=lambda c: c.scan_seq if c.scan_seq is not None else 1e9)
    return {"batch_id": batch_id, "cards": [
        {"id": c.id, "scan_seq": c.scan_seq, "sku": c.sku, "box": c.box, "row": c.row, "position": c.position,
         "divider": c.divider, "provisional": c.location_provisional, "status": c.status.value,
         "name": c.identification.name if c.identification else None,
         "needs": (c.details or {}).get("needs") or [], "removed": (c.details or {}).get("removed")} for c in cards]}


class MoveReq(BaseModel):
    box: int
    row: int
    position: int
    reason: str = "moved"


@router.post("/inventory/cards/{card_id}/move")
def move(card_id: str, req: MoveReq):
    from app.services import inventory
    try:
        return inventory.move(get_database(), card_id, req.box, req.row, req.position, req.reason)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e))


class RemoveReq(BaseModel):
    reason: str = "sold"
    note: Optional[str] = None


@router.post("/inventory/cards/{card_id}/remove")
def remove(card_id: str, req: RemoveReq):
    """Mark a physical card as removed from storage (sold, lost, rescan duplicate). Its slot is not reused."""
    from app.services import inventory
    try:
        return inventory.remove(get_database(), card_id, req.reason, req.note)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e))


@router.post("/inventory/cards/{card_id}/restore")
def restore(card_id: str):
    from app.services import inventory
    try:
        return inventory.remove(get_database(), card_id, None, None)
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e))


# ------------------------------------------------------------------ collection analytics (milestone 11)

@router.get("/analytics/collection")
def analytics_collection(refresh: bool = False):
    from app.services import analytics
    return analytics.public(analytics.compute(get_database(), P._catalog, force=refresh))


@router.get("/analytics/cards")
def analytics_cards(key: str, offset: int = 0, limit: int = 100, sort: str = "value"):
    from app.services import analytics
    try:
        return analytics.drill(analytics.compute(get_database(), P._catalog), key, offset, limit, sort)
    except KeyError:
        raise HTTPException(404, f"no metric {key!r}")
