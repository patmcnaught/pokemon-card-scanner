"""
Unattended operation: batch progress and completion, why each card is blocked, quarantine
resolution, pairing correction, reprocessing, the watchdog (stalled jobs, disk space) and the
operational metrics. Everything here works on the existing records: no slot is ever
reallocated, no card record is created or duplicated, original scans are never touched.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Optional

from app.models import CardStatus

ACTIVE = ("queued", "running")
CARD_JOBS = ("identify", "reidentify", "price", "draft")
STALL_MINUTES = float(os.getenv("STALL_MINUTES", "30"))
MIN_FREE_GB = float(os.getenv("MIN_FREE_GB", "5"))

NEEDS_TEXT = {
    "product": "identification: choose the card (candidates or catalog search)",
    "printing": "edition or printing: choose (e.g. 1st Edition, Shadowless)",
    "finish": "finish: confirm holo / reverse holo / normal",
}


def full_sessions(db, session_id: Optional[str] = None, limit: int = 500) -> list:
    """Sessions with their cards (list_sessions returns summaries without cards)."""
    if session_id:
        s = db.get_session(session_id)
        return [s] if s else []
    return [s for s in (db.get_session(x.id) for x in db.list_sessions(limit=limit)) if s]


def _jobs_by_target(db_path: Path, targets: list[str]) -> dict[str, list[dict]]:
    if not targets:
        return {}
    out: dict[str, list[dict]] = {}
    c = sqlite3.connect(str(db_path), timeout=30)
    c.row_factory = sqlite3.Row
    try:
        if not c.execute("SELECT name FROM sqlite_master WHERE name='jobs'").fetchone():
            return {}
        for i in range(0, len(targets), 500):
            chunk = targets[i:i + 500]
            marks = ",".join("?" * len(chunk))
            for r in c.execute(f"SELECT kind, target, status, attempts, last_error, updated_at FROM jobs "
                               f"WHERE target IN ({marks})", chunk):
                out.setdefault(r["target"], []).append(dict(r))
    finally:
        c.close()
    return out


def bulk_route(card) -> Optional[str]:
    return (card.details or {}).get("bulk_route")


def card_blockers(card, jobs: Optional[list[dict]] = None) -> list[dict]:
    """Every reason this card is not ready, in plain words, with the stage it belongs to."""
    from app.services.publish_guard import listing_problems
    d = card.details or {}
    out: list[dict] = []
    if d.get("removed"):
        return [{"stage": "storage", "reason": f"removed from storage ({d['removed'].get('reason')})"}]
    if card.status == CardStatus.QUARANTINED:
        return [{"stage": "pairing", "reason": f"quarantined: {card.error or 'images could not be paired with certainty'}",
                 "action": "resolve the sheet (choose front and back)"}]
    if card.status == CardStatus.MISSING_SCAN:
        return [{"stage": "scan", "reason": card.error or "the scanner skipped this sheet",
                 "action": "rescan the card; its slot is kept"}]
    for j in jobs or []:
        if j["kind"] in CARD_JOBS and j["status"] in ACTIVE:
            out.append({"stage": "processing", "reason": f"{j['kind']} {j['status']}"})
        elif j["kind"] in CARD_JOBS and j["status"] == "failed":
            out.append({"stage": "processing", "reason": f"{j['kind']} failed: {(j.get('last_error') or '')[:200]}",
                        "action": "reprocess the card"})
    if any(b["stage"] == "processing" and "failed" not in b["reason"] for b in out):
        return out                       # still being worked on: other reasons may change
    if card.status in (CardStatus.PENDING, CardStatus.IDENTIFYING) and not out:
        out.append({"stage": "processing", "reason": "waiting for identification"})
    needs = list(d.get("needs") or [])
    if card.status == CardStatus.REVIEW and "product" not in needs and not card.catalog_entry:
        needs.insert(0, "product")
    for n in needs:
        out.append({"stage": "review", "reason": NEEDS_TEXT.get(n, n), "action": "open in review"})
    if bulk_route(card) and not out:
        return [{"stage": "routing", "reason": bulk_route(card) + " (no action needed; kept in inventory with photos)"}]
    if card.status == CardStatus.MATCHED:
        draft = d.get("listing_draft") or {}
        for p in listing_problems(card):
            if "finish/printing" in p and any(b["stage"] == "review" for b in out):
                continue
            out.append({"stage": "listing", "reason": p})
        if not draft:
            out.append({"stage": "listing", "reason": "no draft yet"})
    return out


def batch_progress(db, session_id: Optional[str] = None, ignore_running: Optional[str] = None) -> list[dict]:
    """ignore_running: a card whose own running job is the caller (its last step is finishing)."""
    out = []
    for s in full_sessions(db, session_id):
        cards = s.cards
        jobs = _jobs_by_target(db.db_path, [c.id for c in cards])
        n = {"sheets": len(cards), "paired": 0, "quarantined": 0, "missing": 0, "identified": 0, "review": 0,
             "processing": 0, "failed": 0, "draft_ready": 0, "approved": 0, "bulk": 0, "removed": 0, "blocked": 0}
        last = 0.0
        for c in cards:
            d = c.details or {}
            js = [j for j in jobs.get(c.id, []) if not (c.id == ignore_running and j["status"] == "running")]
            last = max([last] + [j["updated_at"] for j in js])
            if d.get("removed"):
                n["removed"] += 1
                continue
            n["paired"] += c.pair_status == "paired"
            n["quarantined"] += c.status == CardStatus.QUARANTINED
            n["missing"] += c.status == CardStatus.MISSING_SCAN
            n["identified"] += c.status == CardStatus.MATCHED
            n["review"] += c.status == CardStatus.REVIEW
            n["processing"] += any(j["kind"] in CARD_JOBS and j["status"] in ACTIVE for j in js) or \
                c.status in (CardStatus.PENDING, CardStatus.IDENTIFYING)
            n["failed"] += any(j["kind"] in CARD_JOBS and j["status"] == "failed" for j in js)
            ready = bool((d.get("listing_draft") or {}).get("ready"))
            n["draft_ready"] += ready
            n["approved"] += bool(c.approved)
            bulk = bool(bulk_route(c))
            n["bulk"] += bulk
            n["blocked"] += not ready and not c.approved
        open_cards = n["blocked"] - n["bulk"]
        state = "processing" if n["processing"] else \
            "needs attention" if (n["quarantined"] or n["review"] or n["failed"] or n["missing"]) else \
            "awaiting review" if open_cards > 0 else "complete"
        out.append({"session_id": s.id, "created_at": str(s.created_at) if getattr(s, "created_at", None) else None,
                    "state": state, "counts": n, "last_activity": last or None,
                    "notified": bool(db.get_setting(f"batch_notified:{s.id}", False))})
    return out


def check_completion(db, notifier, session_id: str, ignore_running: Optional[str] = None) -> Optional[str]:
    """When a batch has nothing left to process, notify once: completed, or intervention required."""
    if notifier is None or db.get_setting(f"batch_notified:{session_id}", False):
        return None
    p = batch_progress(db, session_id, ignore_running)
    if not p or p[0]["state"] == "processing":
        return None
    c = p[0]["counts"]
    exceptions = c["quarantined"] + c["review"] + c["failed"] + c["missing"]
    summary = (f"{c['sheets']} sheets: {c['identified']} identified, {c['draft_ready']} draft-ready, "
               f"{c['bulk']} recommended for bulk, {exceptions} need you "
               f"({c['review']} review, {c['quarantined']} quarantined, {c['failed']} failed, {c['missing']} missing)")
    kind = "intervention_required" if exceptions else "batch_completed"
    title = f"Batch {session_id} {'needs attention' if exceptions else 'complete'}"
    notifier.notify(kind, title, summary, key=f"batch:{session_id}", data={"session_id": session_id, "counts": c})
    db.set_setting(f"batch_notified:{session_id}", True)
    return kind


# ------------------------------------------------------------------ resolution actions


def _resolve_quarantine_rows(db, card) -> int:
    files = set((card.details or {}).get("quarantine_files") or [])
    conn = sqlite3.connect(str(db.db_path), timeout=30)
    try:
        n = 0
        for qid, fjson in conn.execute("SELECT id, files FROM quarantine WHERE session_id=? AND resolved=0",
                                       (card.batch_id,)).fetchall():
            if set(json.loads(fjson)) <= files or files <= set(json.loads(fjson)):
                conn.execute("UPDATE quarantine SET resolved=1 WHERE id=?", (qid,))
                n += 1
        conn.commit()
        return n
    finally:
        conn.close()


def resolve_quarantine(db, queue, card_id: str, action: str, front: Optional[str] = None,
                       back: Optional[str] = None) -> dict:
    """A person decides a quarantined sheet. Only that sheet's own images can be used, and the
    sheet keeps its slot and SKU. pair: front + back; front_only: no usable back;
    not_a_card: a blank or extra page (the record stays, marked removed)."""
    from app.services import inventory
    card = db.get_card(card_id)
    if not card or card.status != CardStatus.QUARANTINED:
        raise ValueError("card is not quarantined")
    files = list((card.details or {}).get("quarantine_files") or [])
    names = {Path(f).name: f for f in files}
    d = dict(card.details or {})
    hist = d.setdefault("pairing_history", [])
    if action == "not_a_card":
        hist.append({"at": time.time(), "action": action, "files": files})
        card.details = d
        db.update_card(card)
        inventory.remove(db, card_id, "other", note="quarantined sheet resolved: not a card")
        _resolve_quarantine_rows(db, db.get_card(card_id))
        return {"card_id": card_id, "action": action}
    if action not in ("pair", "front_only"):
        raise ValueError("action must be pair, front_only or not_a_card")
    if front not in names or (action == "pair" and (back not in names or back == front)):
        raise ValueError("front and back must be two different images of this sheet")
    card.path, card.filename = names[front], front
    if action == "pair":
        card.back_path, card.back_filename, card.pair_status = names[back], back, "paired"
    else:
        card.back_path, card.back_filename, card.pair_status = None, None, "missing_back"
    card.pair_method = "manual (quarantine resolved)"
    card.status, card.error = CardStatus.PENDING, None
    hist.append({"at": time.time(), "action": action, "front": front, "back": back})
    card.details = d
    db.update_card(card)
    _resolve_quarantine_rows(db, card)
    queued = bool(queue and queue.enqueue("identify", card_id, priority=2, force=True))
    return {"card_id": card_id, "action": action, "identify_queued": queued}


def correct_pairing(db, queue, card_id: str, action: str = "swap") -> dict:
    """Front and back were assigned the wrong way round: swap them and identify again."""
    from app.services.review import invalidate_listing
    card = db.get_card(card_id)
    if not card:
        raise KeyError("card not found")
    if card.ebay_listing_id or card.ebay_status not in (None, "not_listed"):
        raise ValueError("listed cards cannot change images here")
    if action != "swap" or not card.back_path:
        raise ValueError("only swapping an existing front and back is supported")
    d = dict(card.details or {})
    d.setdefault("pairing_history", []).append({"at": time.time(), "action": "swap",
                                                "front": card.back_filename, "back": card.filename})
    d.pop("identity_confirmed", None)
    d.pop("derivatives", None)
    card.path, card.back_path = card.back_path, card.path
    card.filename, card.back_filename = card.back_filename, card.filename
    card.pair_method = f"{card.pair_method or 'manifest'}+swapped"
    card.details = d
    invalidate_listing(card, "front and back swapped")
    card.status = CardStatus.PENDING
    db.update_card(card)
    queued = bool(queue and queue.enqueue("identify", card_id, priority=2, force=True))
    return {"card_id": card_id, "swapped": True, "identify_queued": queued}


def reprocess(db, queue, card_ids: list[str], how: str = "second_pass") -> dict:
    """second_pass: thorough pass on unresolved cards (same record); full: identify again.
    Cards a person already confirmed, listed cards and quarantined sheets are skipped."""
    if queue is None:
        raise RuntimeError("job queue not running")
    queued, skipped = [], {}
    for cid in dict.fromkeys(card_ids):
        c = db.get_card(cid)
        if not c:
            skipped[cid] = "not found"
            continue
        d = c.details or {}
        if d.get("identity_confirmed") or (c.identification and c.identification.source == "manual"):
            skipped[cid] = "identity confirmed by a person"
        elif c.ebay_listing_id or c.ebay_status not in (None, "not_listed"):
            skipped[cid] = "listed on eBay"
        elif c.status in (CardStatus.QUARANTINED, CardStatus.MISSING_SCAN):
            skipped[cid] = "resolve the sheet first"
        elif queue.enqueue("reidentify" if how == "second_pass" else "identify", cid, priority=0, force=True):
            queued.append(cid)
        else:
            skipped[cid] = "already queued"
    return {"queued": queued, "skipped": skipped}


# ------------------------------------------------------------------ watchdog


def disk_free_gb(path: Path) -> Optional[float]:
    try:
        p = Path(path)
        while not p.exists() and p != p.parent:
            p = p.parent
        return shutil.disk_usage(p).free / 1e9
    except OSError:
        return None


def watchdog(db, notifier, paths: list[Path], stall_minutes: float = STALL_MINUTES,
             min_free_gb: float = MIN_FREE_GB) -> dict:
    """Periodic checks: jobs running far too long, low disk space, batches that finished."""
    report: dict = {"stalled": [], "low_disk": []}
    conn = sqlite3.connect(str(db.db_path), timeout=30)
    try:
        has_jobs = conn.execute("SELECT name FROM sqlite_master WHERE name='jobs'").fetchone()
        rows = conn.execute("SELECT kind, target, updated_at FROM jobs WHERE status='running' AND updated_at < ?",
                            (time.time() - stall_minutes * 60,)).fetchall() if has_jobs else []
    finally:
        conn.close()
    report["stalled"] = [{"kind": k, "target": t, "minutes": round((time.time() - u) / 60)} for k, t, u in rows]
    if notifier is not None:
        if report["stalled"]:
            notifier.notify("processing_stalled", f"{len(rows)} job(s) running for more than {stall_minutes:.0f} minutes",
                            ", ".join(f"{r['kind']} {r['target']}" for r in report["stalled"][:5]), key="stalled",
                            data={"jobs": report["stalled"][:20]})
        else:
            notifier.resolve("stalled")
    for p in paths:
        free = disk_free_gb(p)
        if free is not None and free < min_free_gb:
            report["low_disk"].append({"path": str(p), "free_gb": round(free, 1)})
    if notifier is not None:
        if report["low_disk"]:
            notifier.notify("storage_critical", "Low disk space on Sol",
                            "; ".join(f"{x['path']}: {x['free_gb']} GB free" for x in report["low_disk"]) +
                            f" (minimum {min_free_gb:g} GB): new transfers wait until space is freed", key="disk")
        else:
            notifier.resolve("disk")
        for b in batch_progress(db):
            if b["state"] != "processing" and not b["notified"]:
                check_completion(db, notifier, b["session_id"])
    return report


# ------------------------------------------------------------------ metrics


def operational_metrics(db, catalog=None) -> dict:
    """Primary metrics are human effort; processing time is secondary. Measured values come
    from recorded review actions (active time); estimated values are labelled as such."""
    from app.services.review import question
    cards = [c for s in full_sessions(db) for c in s.cards if not (c.details or {}).get("removed")]
    total = len(cards)
    conn = sqlite3.connect(str(db.db_path), timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        has = lambda t: conn.execute("SELECT name FROM sqlite_master WHERE name=?", (t,)).fetchone()
        actions = [dict(r) for r in conn.execute("SELECT * FROM review_actions WHERE undone=0")] if has("review_actions") else []
        retried = conn.execute("SELECT COUNT(*) FROM jobs WHERE status='done' AND attempts > 1").fetchone()[0] if has("jobs") else 0
        failed = conn.execute("SELECT COUNT(*) FROM jobs WHERE status='failed'").fetchone()[0] if has("jobs") else 0
    finally:
        conn.close()
    pct = lambda n: round(100 * n / total, 1) if total else None
    ident = finish = cond = draft = bulk = wrong_auto = 0
    by_batch: dict[str, int] = {}
    for c in cards:
        d = c.details or {}
        needs = set(d.get("needs") or [])
        orig = d.get("prediction_original") or {}
        acted = {a["action"] for a in actions if a["card_id"] == c.id}
        ident += bool(needs & {"product", "printing"}) or c.status in (CardStatus.REVIEW, CardStatus.QUARANTINED) \
            or bool(acted & {"select", "edition"})
        finish += "finish" in needs or "printing" in acted
        needs_cond = (d.get("route") or {}).get("condition_required", True)
        cond += (needs_cond and not d.get("condition_reviewed")) or "condition" in acted
        draft += bool((d.get("listing_draft") or {}).get("ready"))
        bulk += bool(bulk_route(c))
        if orig.get("status") == "matched" and d.get("review_selection") and \
                d["review_selection"].get("product_id") != orig.get("product_id"):
            wrong_auto += 1
    for a in actions:
        b = a["card_id"].rsplit("-", 1)[0]
        by_batch[b] = by_batch.get(b, 0) + 1
    active_ms = sum(a.get("active_ms") or 0 for a in actions)
    measured_cards = len({a["card_id"] for a in actions})
    est_seconds = 0.0
    for c in cards:          # estimate for what is still open: 2 s per click question, 30 s per search
        try:
            k = question(c, catalog)["kind"]
        except Exception:
            k = "done"
        est_seconds += {"candidates": 2, "edition": 2, "finish": 2, "condition": 4, "search": 30}.get(k, 0)
    return {
        "cards": total,
        "human_minutes_per_100_cards": {
            "measured": round(active_ms / 60000 / measured_cards * 100, 1) if measured_cards else None,
            "measured_on_cards": measured_cards,
            "estimated_remaining": round(est_seconds / 60 / total * 100, 1) if total else None,
            "estimate_basis": "2 s per one-click question, 4 s per condition, 30 s per catalog search (assumption, not measured)",
        },
        "identification_intervention_pct": pct(ident),
        "finish_intervention_pct": pct(finish),
        "condition_intervention_pct": pct(cond),
        "manual_actions_per_batch": by_batch,
        "incorrect_automatic_acceptances": wrong_auto,
        "cards_recovered_after_interruptions": retried,
        "failed_jobs": failed,
        "draft_ready_pct": pct(draft),
        "bulk_recommended_pct": pct(bulk),
    }


# ------------------------------------------------------------------ valuation


def valuation(db, catalog=None) -> dict:
    """Inventory value under the shared definitions (app/services/valuation.py) plus workload:
    cards requiring attention, processing completion and estimated remaining human time.
    Reused until the inventory or a setting changes (milestone 11)."""
    from app.services import doc_cache
    return doc_cache.get("valuation", db, lambda: _valuation(db, catalog))


def _valuation(db, catalog=None) -> dict:
    from app.services import collection_profile as cp
    from app.services import routing
    from app.services import valuation as val
    from app.services.review import Economics, question
    rules = routing.RoutingRules.load(db)
    cards = [c for s in full_sessions(db) for c in s.cards if not (c.details or {}).get("removed")]
    summ = val.summarize(cards, catalog, rules, cp.load(db), Economics.load(db))
    summ.pop("_per_card")
    jobs = _jobs_by_target(db.db_path, [c.id for c in cards])
    processing = attention = 0
    est_seconds = 0.0
    cond = {"provisional_suggestions": {}, "assessed": 0, "model_technical_failures": 0, "model_abstentions": 0,
            "person_confirmed": 0, "validated_against_known_condition": 0}
    for c in cards:
        d = c.details or {}
        ca = d.get("condition_assessment")
        if ca:
            cond["assessed"] += 1
            g = ca.get("suggested") or "no suggestion"
            cond["provisional_suggestions"][g] = cond["provisional_suggestions"].get(g, 0) + 1
            outs = [a.get("outcome") for a in ca.get("model_attempts") or []]
            cond["model_technical_failures"] += outs.count("technical_failure")
            cond["model_abstentions"] += outs.count("abstained")
        cond["person_confirmed"] += bool(d.get("condition_reviewed"))
        if any(j["kind"] in CARD_JOBS and j["status"] in ACTIVE for j in jobs.get(c.id, [])) or \
                c.status in (CardStatus.PENDING, CardStatus.IDENTIFYING):
            processing += 1
        try:
            q = question(c, catalog)["kind"]
        except Exception:
            q = "done"
        if q != "done":
            attention += 1
            est_seconds += {"candidates": 2, "edition": 2, "finish": 2, "confirm": 3, "condition": 4,
                            "search": 30, "image": 20}.get(q, 0)
    return {
        "cards": len(cards), **summ,
        "by_set": summ["by_set"][:12],
        "cards_requiring_attention": attention,
        "processing_complete_pct": round(100 * (len(cards) - processing) / len(cards), 1) if cards else None,
        "estimated_remaining_human_minutes": round(est_seconds / 60, 1),
        "estimate_basis": "2 s per one-click question, 3 s per identity confirmation, 4 s per condition, 20 s per image "
                          "exception, 30 s per catalog search (assumptions, not measurements)",
        "notes": val.definitions(rules),
        "condition": {**cond, "note": "suggestions are provisional (thresholds uncalibrated); person-confirmed "
                                      "conditions are the owner's; none are validated against cards of known "
                                      "condition until the physical calibration (CONDITION_ASSESSMENT.md)"},
    }
