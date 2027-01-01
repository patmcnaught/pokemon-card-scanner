"""
Rapid exception review (REVIEW_WORKFLOW.md).

- Queues: which cards need a person, and for what (identification, finish,
  edition, condition, image exceptions), with economic priority.
- Questions: only what remains unresolved for a card (finish choices, edition
  choices, candidate choice, catalog search, condition).
- Actions: each review action is one row in review_actions with the card's
  state before and after, so it can be undone; identity or printing changes
  invalidate pricing, drafts and publishing approval.
- Sessions and effort metrics: active interaction time is reported by the
  client per action (idle time excluded there) and summarised here.

Nothing here publishes, revises or ends eBay listings. Identification
confirmation never sets publishing approval.
"""

from __future__ import annotations

import json
import re
import sqlite3
import statistics
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from app.models import CardStatus
from app.models.card import Condition
from app.services.id_metrics import card_levels

STAMPED = re.compile(r"(?i)league|championship|prize pack|battle academy|prerelease|staff|pokemon center|"
                     r"stamp|trick or trade|holiday calendar|deck exclusive|blister exclusive|promo")
EDITION_WORD = re.compile(r"(?i)\b(1st edition|unlimited|shadowless)\b")

SCHEMA = """
CREATE TABLE IF NOT EXISTS review_sessions (
  id TEXT PRIMARY KEY, started_at REAL, updated_at REAL, ended_at REAL, status TEXT,
  queue TEXT, sort TEXT, position_card_id TEXT, queue_size_at_start INTEGER
);
CREATE TABLE IF NOT EXISTS review_actions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, group_id TEXT, card_id TEXT NOT NULL,
  action TEXT NOT NULL, payload TEXT, before TEXT, after TEXT, active_ms INTEGER DEFAULT 0,
  reference TEXT, created_at REAL, undone INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_review_actions_card ON review_actions(card_id);
CREATE INDEX IF NOT EXISTS idx_review_actions_session ON review_actions(session_id);
"""

# ------------------------------------------------------------------ economics

ECON_KEY = "economics"


@dataclass
class Economics:
    """Review-priority thresholds (USD, TCGplayer market reference). Settings, not facts."""
    high_value_usd: float = 20.0          # high-value review queue
    bulk_max_usd: float = 0.50            # bulk consideration: max plausible value below this
    min_listing_net_usd: float = 1.00     # minimum expected net proceeds for an individual listing
    condition_inspection_usd: float = 10.0
    grading_usd: float = 75.0             # potential grading candidate
    manual_pricing_usd: float = 100.0     # price needs a person
    unknown_value_usd: float = 5.0        # priority assumed for cards with no price signal (never "worthless")

    @classmethod
    def load(cls, db) -> "Economics":
        d = (db.get_setting(ECON_KEY, None) if db else None) or {}
        return cls(**{k: float(v) for k, v in d.items() if k in cls.__dataclass_fields__})

    def save(self, db) -> None:
        db.set_setting(ECON_KEY, asdict(self))


def _prices(product, printing: Optional[str] = None) -> list[float]:
    if not product:
        return []
    return [v.get("market") for k, v in (product.printings or {}).items()
            if v.get("market") is not None and (printing is None or k == printing)]


def value_range(card, catalog, econ: Economics) -> dict:
    """Minimum and maximum plausible market value over what is still possible for this card."""
    d = card.details or {}
    printing = d.get("printing")
    ce = card.catalog_entry
    products = []
    if ce and catalog and card.status == CardStatus.MATCHED:
        p = catalog.get(ce.product_id)
        opts = [o["product_id"] for o in (d.get("signals") or {}).get("printing_options", [])]
        if "printing" in (d.get("needs") or []) and opts:
            products = [(catalog.get(o), None) for o in opts]
        else:
            products = [(p, printing)]
    elif catalog:
        products = [(catalog.get(c["product_id"]), None) for c in (d.get("candidates") or [])[:8]]
    vals = [v for p, pr in products for v in _prices(p, pr)]
    if not vals:
        return {"min": None, "max": None, "spread": None, "known": False,
                "reason": "no price signal: value unknown (treated as possibly valuable)"}
    lo, hi = min(vals), max(vals)
    return {"min": round(lo, 2), "max": round(hi, 2), "spread": round(hi - lo, 2), "known": True,
            "reason": ("one price" if hi == lo else f"plausible range ${lo:.2f} to ${hi:.2f}")}


def expected_net(value: dict) -> Optional[float]:
    """Conservative: from the MINIMUM plausible value, never the maximum."""
    from app.services.pricing import suggest
    if value["min"] is None:
        return None
    return suggest(value["min"], None, False).get("expected_net")


def priority(value: dict, econ: Economics, needs: Iterable[str]) -> tuple[float, str]:
    """Value at stake for review effort. Wide spreads and high values first; unknown value is
    never treated as zero."""
    if not value["known"]:
        return econ.unknown_value_usd, "value unknown"
    stake = value["spread"] + 0.25 * value["min"]
    if value["max"] >= econ.high_value_usd:
        why = f"up to ${value['max']:.2f}"
    elif value["spread"] >= 1:
        why = f"choice changes value by ${value['spread']:.2f}"
    else:
        why = f"low stake (${value['min']:.2f} to ${value['max']:.2f})"
    return round(stake, 2), why


# ------------------------------------------------------------------ questions

FINISH_KEYS = [(re.compile(r"(?i)^normal$"), "N"), (re.compile(r"(?i)^reverse holo"), "R"),
               (re.compile(r"(?i)^holo"), "H"), (re.compile(r"(?i)^1st edition"), "F"),
               (re.compile(r"(?i)^unlimited"), "U")]


def _finish_key(name: str, used: set) -> str:
    for pat, k in FINISH_KEYS:
        if pat.search(name) and k not in used:
            return k
    for k in "12345":
        if k not in used:
            return k
    return ""


def _edition_label(set_name: str, product_name: str) -> str:
    m = EDITION_WORD.search(f"{set_name} {product_name}")
    if m:
        return m.group(1).title().replace("1St", "1st")
    return set_name


def question(card, catalog) -> dict:
    """The one decision this card still needs, with keyboard keys for each option."""
    d = card.details or {}
    needs = set(d.get("needs") or [])
    if card.status in (CardStatus.QUARANTINED, CardStatus.MISSING_SCAN):
        return {"kind": "image", "prompt": card.error or "image exception", "options": []}
    if card.status in (CardStatus.REVIEW, CardStatus.ERROR, CardStatus.PENDING) or "product" in needs:
        cands = (d.get("candidates") or [])[:5]
        if not cands:
            return {"kind": "search", "prompt": "Not identified: search the catalog", "options": [],
                    "base_identity": d.get("base_identity")}
        opts = []
        names = {c["set"] for c in cands}
        for i, c in enumerate(cands):
            p = catalog.get(c["product_id"]) if catalog else None
            pr = _prices(p)
            diffs = []
            if len(names) > 1:
                diffs.append(c["set"])
            if STAMPED.search(c["set"] + " " + c["name"]):
                diffs.append("stamped / promo variant")
            opts.append({"key": str(i + 1), "product_id": c["product_id"], "label": c["name"], "set": c["set"],
                         "number": c["number"], "language": c.get("language"), "rarity": p.rarity if p else None,
                         "price_min": min(pr) if pr else None, "price_max": max(pr) if pr else None,
                         "printings": list(p.printings) if p else c.get("printings", []),
                         "visual_distance": c.get("visual_distance"), "differences": diffs,
                         # how the candidate was found (retrieval), not acceptance confidence
                         "support": c.get("support")})
        return {"kind": "candidates", "prompt": "Choose the matching catalog product", "options": opts}
    if "printing" in needs:
        opts, used = [], set()
        for o in (d.get("signals") or {}).get("printing_options", []):
            p = catalog.get(o["product_id"]) if catalog else None
            label = _edition_label(o["set"], p.name if p else "")
            k = _finish_key(label, used)
            used.add(k)
            pr = _prices(p)
            opts.append({"key": k, "product_id": o["product_id"], "label": label, "set": o["set"],
                         "price_min": min(pr) if pr else None, "price_max": max(pr) if pr else None})
        return {"kind": "edition", "prompt": "Which edition is this copy?", "options": opts}
    if "finish" in needs:
        p = catalog.get(card.catalog_entry.product_id) if (catalog and card.catalog_entry) else None
        printings = list((p.printings if p else {}) or {})
        if not printings:
            printings = ["Normal", "Holofoil", "Reverse Holofoil"]
        used, opts = set(), []
        for name in printings:
            k = _finish_key(name, used)
            used.add(k)
            m = ((p.printings or {}).get(name) or {}).get("market") if p else None
            opts.append({"key": k, "printing": name, "label": name, "price_min": m, "price_max": m})
        kind = "edition" if all(EDITION_WORD.search(o["printing"]) for o in opts) else "finish"
        return {"kind": kind, "prompt": "Which finish is this copy?" if kind == "finish" else
                "Which edition is this copy?", "options": opts,
                "note": "Static scans do not reliably show holofoil; check the physical card if unsure."}
    r = d.get("route") or {}
    if r.get("route") == "hold_variant" and not d.get("identity_confirmed") and catalog and card.catalog_entry:
        from app.services.premium import variant_family
        p0 = catalog.get(card.catalog_entry.product_id)
        prods = [p0] + [catalog.get(x["product_id"]) for x in variant_family(catalog, p0)]
        opts = []
        for i, p in enumerate([p for p in prods if p][:5]):
            pr = _prices(p)
            opts.append({"key": str(i + 1), "product_id": p.product_id, "label": p.name, "set": p.set_name,
                         "number": p.number, "language": p.language, "rarity": p.rarity,
                         "price_min": min(pr) if pr else None, "price_max": max(pr) if pr else None,
                         "printings": list(p.printings), "visual_distance": None,
                         "differences": ["collectible variant"] if i else ["as identified"]})
        return {"kind": "candidates", "prompt": f"Which card is this? {r.get('reason', '')}", "options": opts}
    if r.get("route") == "detailed_review" and not d.get("identity_confirmed"):
        return {"kind": "confirm", "prompt": f"High value ({r.get('reason')}): confirm the identity and printing",
                "options": [{"key": "1", "action": "accept", "label": "Identity and printing are correct"}]}
    if r and not r.get("condition_required") and not d.get("condition_requested"):
        return {"kind": "done", "prompt": f"{r.get('label', 'Routed')}: {r.get('reason', '')}", "options": [],
                "route": r.get("route")}
    if not d.get("condition_reviewed"):
        return {"kind": "condition", "prompt": "Condition of this copy",
                "options": [{"key": k, "condition": c.value, "label": c.to_tcgplayer()}
                            for k, c in zip("12345", Condition)]}
    return {"kind": "done", "prompt": "Nothing left to review", "options": []}


# ------------------------------------------------------------------ queues

QUEUES = {
    "actionable": "Actionable exceptions (default): identification, high value, finish, condition, image",
    "identification": "Identification exceptions",
    "approval": "Listing approval (draft ready)",
    "bulk_lot": "Bulk and lot inventory (no action needed)",
    "unresolved": "All unresolved identification (product, edition or finish)",
    "finish": "Finish confirmation only",
    "finish_deferred": "Finish deferred: no printing would be listed individually",
    "edition": "Edition confirmation only",
    "candidates": "Candidate selection",
    "missing_number": "Missing collector number",
    "stamp": "Possible promotional stamp",
    "japanese": "Japanese cards",
    "high_value": "High-value cards",
    "condition": "Condition assessment",
    "grading": "Potential grading candidates",
    "duplicates": "Possible duplicates / rescans",
    "bulk": "Low-value bulk candidates",
    "unidentified": "Unidentified cards",
    "image": "Scanner and image quality exceptions",
    "verify": "Flagged for additional verification",
}
SORTS = ("priority", "scan_order", "value", "spread", "confidence", "fastest", "set", "issue")
FASTEST = {"finish": 0, "edition": 1, "confirm": 1, "condition": 2, "candidates": 3, "search": 4, "image": 5, "done": 9}


def _hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


_ITEM_MEMO: dict = {}
_ITEM_LOCK = __import__("threading").Lock()


def duplicate_map(cards) -> dict:
    """card id -> ids of other cards whose front image hash is within 6 bits, or that share a resolved
    product in the same batch (possible double feed or rescan; never merged automatically)."""
    return duplicate_map_light([(c.id, (c.details or {}).get("phash"), c.batch_id,
                                 c.catalog_entry.product_id if c.catalog_entry else None) for c in cards])


def duplicate_map_light(rows) -> dict:
    """duplicate_map from (id, phash, batch_id, product_id) rows (read straight from SQLite)."""
    out: dict[str, set] = {}
    hashed = [(cid, int(ph, 16)) for cid, ph, _, _ in rows if ph]
    bands: dict = {}
    for cid, h in hashed:
        for b in range(4):
            bands.setdefault((b, (h >> (16 * b)) & 0xFFFF), []).append((cid, h))
    for group in bands.values():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                (a, ha), (b, hb) = group[i], group[j]
                if a != b and _hamming(ha, hb) <= 6:
                    out.setdefault(a, set()).add(b)
                    out.setdefault(b, set()).add(a)
    by_key: dict = {}
    for cid, _, batch, pid in rows:
        if pid is not None and batch:
            by_key.setdefault((batch, pid), []).append(cid)
    for ids in by_key.values():
        if len(ids) > 1:
            for a in ids:
                out.setdefault(a, set()).update(x for x in ids if x != a)
    return out


def finish_deferred(card, product, econ: Economics) -> bool:
    """Finish question that cannot change what happens to the card: the exact product is known,
    every printing has a market price, and even the most valuable printing would not reach the
    minimum net proceeds for an individual listing (so it goes to a lot or bulk). The finish stays
    unknown (never assumed) and an individual listing still requires it."""
    from app.services.pricing import suggest
    d = card.details or {}
    if card.status != CardStatus.MATCHED or set(d.get("needs") or []) != {"finish"} or not product:
        return False
    prices = [v.get("market") for v in (product.printings or {}).values()]
    if not prices or any(p is None for p in prices):
        return False
    return (suggest(max(prices), None, False).get("expected_net") or 0) < econ.min_listing_net_usd


def item(card, catalog, econ: Economics, dups: Optional[dict] = None) -> dict:
    d = card.details or {}
    q = question(card, catalog)
    val = value_range(card, catalog, econ)
    pri, why = priority(val, econ, d.get("needs") or [])
    product = catalog.get(card.catalog_entry.product_id) if (catalog and card.catalog_entry) else None
    lv = card_levels("matched" if card.status == CardStatus.MATCHED else card.status.value, d.get("needs") or [],
                     d.get("printing"), d.get("base_identity"), list(product.printings) if product else None,
                     bool(d.get("condition_reviewed")), bool((d.get("listing_draft") or {}).get("ready")),
                     bool(card.price_cents))
    cands = d.get("candidates") or []
    lang = (product.language if product else None) or (cands[0].get("language") if cands else None)
    flags = []
    if lang == "Japanese":
        flags.append("japanese")
    if val["max"] is not None and val["max"] >= econ.high_value_usd:
        flags.append("high_value")
    rt = (d.get("route") or {}).get("route")
    if rt in ("bulk", "lot") or (rt is None and val["known"] and val["max"] < econ.bulk_max_usd):
        flags.append("bulk")                       # the route decides; never for held or listing routes
    if d.get("bulk_manual"):
        flags.append("bulk")
    if val["max"] is not None and val["max"] >= econ.grading_usd:
        flags.append("grading")
    if val["max"] is not None and val["max"] >= econ.condition_inspection_usd:
        flags.append("inspect_condition")
    if val["max"] is not None and val["max"] >= econ.manual_pricing_usd:
        flags.append("manual_pricing")
    if any(STAMPED.search(c["set"] + " " + c["name"]) for c in cands[:5]):
        flags.append("stamp")
    if q["kind"] == "finish" and finish_deferred(card, product, econ):
        flags.append("finish_deferred")
    if card.status in (CardStatus.REVIEW,) and not (d.get("base_identity") or {}).get("number"):
        flags.append("missing_number")
    if not card.back_path and card.status not in (CardStatus.QUARANTINED, CardStatus.MISSING_SCAN):
        flags.append("missing_back")
    if d.get("pairing_warnings"):
        flags.append("pairing_warning")
    if d.get("verify_flag"):
        flags.append("verify")
    if dups and card.id in dups:
        flags.append("duplicate")
    reason = (d.get("id_evidence") or [""])[-1] if q["kind"] in ("candidates", "search") else q["prompt"]
    conf = d.get("id_confidence")
    return {
        "id": card.id, "sku": card.sku, "batch_id": card.batch_id, "scan_seq": card.scan_seq,
        "location": {"box": card.box, "row": card.row, "position": card.position, "divider": card.divider,
                     "provisional": card.location_provisional},
        "status": card.status.value, "needs": d.get("needs") or [], "question": q["kind"],
        "name": (product.name.split(" - ")[0] if product else
                 (d.get("base_identity") or {}).get("name") or (cands[0]["name"] if cands else None)),
        "set": product.set_name if product else None, "number": product.number if product else
        (d.get("base_identity") or {}).get("number"),
        "printing": d.get("printing"), "condition": card.condition.value if d.get("condition_reviewed") else None,
        "value": val, "expected_net": expected_net(val), "priority": pri, "priority_reason": why,
        "flags": sorted(set(flags)), "reason": reason, "confidence": conf, "candidate_count": len(cands),
        "levels": lv, "duplicates": sorted(dups.get(card.id, [])) if dups else [],
        "removed": d.get("removed"),
        "route": (d.get("route") or {}).get("route"), "route_reason": (d.get("route") or {}).get("reason"),
        "draft_ready": bool((d.get("listing_draft") or {}).get("ready")), "approved": bool(card.approved),
        "condition_suggestion": (d.get("condition_assessment") or {}).get("suggested"),
    }


def in_queue(it: dict, queue: str) -> bool:
    q, lv, f = it["question"], it["levels"], it["flags"]
    if it.get("removed"):
        return False
    return {
        "actionable": q in ("candidates", "search", "edition", "image", "confirm", "condition")
        or (q == "finish" and "finish_deferred" not in f),
        "identification": q in ("candidates", "search", "edition"),
        "approval": it.get("draft_ready") and not it.get("approved"),
        "bulk_lot": it.get("route") in ("bulk", "lot"),
        "unresolved": q in ("candidates", "search", "edition") or (q == "finish" and "finish_deferred" not in f),
        "finish": q == "finish" and "finish_deferred" not in f,
        "finish_deferred": q == "finish" and "finish_deferred" in f,
        "edition": q == "edition",
        "candidates": q == "candidates",
        "missing_number": "missing_number" in f and q in ("candidates", "search"),
        "stamp": "stamp" in f and q in ("candidates", "edition", "finish"),
        "japanese": "japanese" in f and q != "done",
        "high_value": ("high_value" in f or it.get("route") in ("priority", "detailed_review")) and q != "done",
        "condition": q == "condition",
        "grading": "grading" in f,
        "duplicates": "duplicate" in f,
        "bulk": "bulk" in f and q != "done",
        "unidentified": q == "search",
        "image": q == "image" or "missing_back" in f or "pairing_warning" in f,
        "verify": "verify" in f,
        "all": True,
    }.get(queue, False)


def sort_items(items: list[dict], sort: str) -> list[dict]:
    keyf = {
        "scan_order": lambda i: (i["batch_id"] or "", i["scan_seq"] if i["scan_seq"] is not None else 1e9),
        "value": lambda i: -(i["value"]["max"] if i["value"]["max"] is not None else 0) - (0 if i["value"]["known"] else 1e-6),
        "spread": lambda i: -(i["value"]["spread"] or 0),
        "confidence": lambda i: (i["confidence"] if i["confidence"] is not None else -1, -i["candidate_count"]),
        "fastest": lambda i: (FASTEST.get(i["question"], 8), i["batch_id"] or "", i["scan_seq"] or 0),
        "set": lambda i: (i["set"] or "~", i["number"] or ""),
        "issue": lambda i: (i["question"], i["reason"] or ""),
        "priority": lambda i: -i["priority"],
    }.get(sort)
    if keyf is None:
        raise ValueError(f"unknown sort {sort!r}")
    return sorted(items, key=keyf)


# ------------------------------------------------------------------ actions

SNAPSHOT_FIELDS = ("status", "identification", "catalog_entry", "condition", "price_cents", "approved", "details",
                   "box", "row", "position", "divider")


def snapshot(card) -> dict:
    return json.loads(card.model_dump_json(include=set(SNAPSHOT_FIELDS)))


def core(snap: dict) -> tuple:
    """Fields a review action decides; pricing/draft updates after the action do not block undo."""
    d = snap.get("details") or {}
    ce = snap.get("catalog_entry") or {}
    return (snap.get("status"), ce.get("product_id"), tuple(d.get("needs") or []), d.get("printing"),
            snap.get("condition"), bool(d.get("condition_reviewed")), bool(d.get("bulk_manual")),
            bool(d.get("verify_flag")), bool(d.get("identity_confirmed")))


def restore(card, snap: dict):
    from app.models.card import Card
    restored = Card.model_validate({**json.loads(card.model_dump_json()), **snap})
    for k in SNAPSHOT_FIELDS:
        setattr(card, k, getattr(restored, k))
    return card


def invalidate_listing(card, reason: str) -> list[str]:
    """Identity, printing or condition changed: stale price, draft and approval go."""
    d = dict(card.details or {})
    gone = [k for k in ("pricing", "listing_draft", "route", "bulk_route") if d.pop(k, None) is not None]
    if card.approved:
        gone.append("publishing approval")
    card.approved = False
    if not d.get("price_manual") and card.price_cents is not None:
        card.price_cents = None
        gone.append("suggested price")
    if gone:
        d.setdefault("invalidations", []).append({"at": time.time(), "reason": reason, "cleared": gone})
    card.details = d
    return gone


class ReviewService:
    def __init__(self, db, catalog=None, queue=None):
        self.db, self.catalog, self.queue = db, catalog, queue
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self):
        c = sqlite3.connect(str(self.db.db_path), timeout=30)
        c.row_factory = sqlite3.Row
        return c

    # ---------------------------------------------------------- reads
    def all_cards(self):
        return [c for s in self.db.list_sessions(100000, 0) for c in (self.db.get_session_cards(s.id) or [])]

    def cached_items(self, econ: "Economics") -> list[dict]:
        """Review items of every card, recomputed only for cards whose row changed (revision
        counter), whose duplicate set changed, or after a settings change (milestone 11)."""
        revs = self.db.card_revisions() if hasattr(self.db, "card_revisions") else None
        if revs is None:
            cards = self.all_cards()
            dups = duplicate_map(cards)
            return [item(c, self.catalog, econ, dups) for c in cards]
        with self.db._get_conn() as conn:
            light = conn.execute("SELECT id, json_extract(details, '$.phash'), batch_id, "
                                 "json_extract(catalog_entry, '$.product_id') FROM cards").fetchall()
        dups = duplicate_map_light(light)
        ekey = json.dumps(asdict(econ), sort_keys=True, default=str)
        memo = _ITEM_MEMO.setdefault(str(self.db.db_path), {})
        with _ITEM_LOCK:
            need = [cid for cid, rev in revs
                    if memo.get(cid, (None,))[0] != (rev, ekey, tuple(sorted(dups.get(cid, ()))))]
            revmap = dict(revs)
            for c in (self.db.get_cards_by_ids(need) if need else []):
                memo[c.id] = ((revmap.get(c.id), ekey, tuple(sorted(dups.get(c.id, ())))),
                              item(c, self.catalog, econ, dups))
            live = {cid for cid, _ in revs}
            for cid in [k for k in memo if k not in live]:
                del memo[cid]
            return [memo[cid][1] for cid, _ in revs if cid in memo]

    def items(self, queue: str = "unresolved", sort: str = "scan_order", limit: int = 500) -> dict:
        from app.services import doc_cache
        return doc_cache.get(f"review_items:{queue}:{sort}:{limit}", self.db, lambda: self._items(queue, sort, limit))

    def _items(self, queue: str, sort: str, limit: int) -> dict:
        econ = Economics.load(self.db)
        its = self.cached_items(econ)
        counts = {q: sum(in_queue(i, q) for i in its) for q in QUEUES}
        chosen = sort_items([i for i in its if in_queue(i, queue)], sort)
        return {"queue": queue, "sort": sort, "total": len(chosen), "items": chosen[:limit], "counts": counts,
                "queues": QUEUES, "sorts": list(SORTS)}

    def detail(self, card_id: str) -> dict:  # noqa: C901
        card = self.db.get_card(card_id)
        if not card:
            raise KeyError(card_id)
        econ = Economics.load(self.db)
        d = card.details or {}
        it = item(card, self.catalog, econ)
        product = self.catalog.get(card.catalog_entry.product_id) if (self.catalog and card.catalog_entry) else None
        with self._conn() as c:
            hist = [dict(r) for r in c.execute(
                "SELECT id, action, payload, active_ms, created_at, undone FROM review_actions WHERE card_id=? "
                "ORDER BY id DESC LIMIT 20", (card_id,))]
        return {**it, "question_detail": question(card, self.catalog),
                "evidence": d.get("id_evidence") or [], "base_identity": d.get("base_identity"),
                "extracted_text": [e for e in (d.get("id_evidence") or []) if e.startswith(("ocr", "region", "number"))],
                "readers": d.get("id_readers"), "id_seconds": d.get("id_seconds"), "id_version": d.get("id_version"),
                "pricing": d.get("pricing"), "draft": d.get("listing_draft"),
                "product": {"product_id": product.product_id, "name": product.name, "set": product.set_name,
                            "number": product.number, "rarity": product.rarity, "language": product.language,
                            "printings": product.printings} if product else None,
                "printing_status": _printing_status(card, product, self.catalog, self.db),
                "pair_status": card.pair_status, "pair_method": card.pair_method, "has_back": bool(card.back_path),
                "image_notes": {s: (((d.get("derivatives") or {}).get("crop") or {}).get(s) or {}).get("how")
                                if isinstance(((d.get("derivatives") or {}).get("crop") or {}).get(s), dict) else None
                                for s in ("front", "back")},
                "image_margins_mm": {s: (((d.get("derivatives") or {}).get("crop") or {}).get(s) or {}).get("margins_mm")
                                     if isinstance(((d.get("derivatives") or {}).get("crop") or {}).get(s), dict) else None
                                     for s in ("front", "back")},
                "card_box": {s: ((((d.get("derivatives") or {}).get("crop") or {}).get(s) or {}).get("card_box")
                                 if isinstance(((d.get("derivatives") or {}).get("crop") or {}).get(s), dict) else None)
                             or [0, 0, 1, 1] for s in ("front", "back")},
                "identity_confirmed": bool(d.get("identity_confirmed")), "prediction_original": d.get("prediction_original"),
                "invalidations": d.get("invalidations", [])[-5:], "history": hist,
                "photos": [{"n": i, "kind": ph.get("kind")} for i, ph in enumerate(d.get("supplemental_photos") or [])],
                "condition_assessment": d.get("condition_assessment"), "route": d.get("route"),
                "regions": d.get("regions") or {}, "condition_requested": bool(d.get("condition_requested")),
                "approved": card.approved, "price_cents": card.price_cents, "ebay_status": card.ebay_status}

    # ---------------------------------------------------------- writes
    def act(self, card_id: str, action: str, payload: Optional[dict] = None, session_id: Optional[str] = None,
            active_ms: int = 0, group_id: Optional[str] = None) -> dict:
        from app.routers.pipeline import _apply_identity
        payload = payload or {}
        card = self.db.get_card(card_id)
        if not card:
            raise KeyError(card_id)
        if card.ebay_status not in (None, "not_listed", "draft") and action in (
                "select", "printing", "edition", "condition"):
            raise PermissionError("card has an eBay listing; identity changes are not allowed from review")
        before = snapshot(card)
        reference = None
        d = dict(card.details or {})
        if action == "select":                       # choose a catalog product (candidate or search)
            product = self.catalog.get(int(payload["product_id"])) if self.catalog else None
            if not product:
                raise ValueError("unknown product")
            printing = payload.get("printing")
            if printing and product.printings and printing not in product.printings:
                raise ValueError(f"printing must be one of {list(product.printings)}")
            top = (d.get("candidates") or [{}])[0].get("product_id")
            predicted = card.catalog_entry.product_id if card.catalog_entry else None
            if predicted != product.product_id:      # a correction: keep it for the learning dataset
                _learn(self.db, card, d, predicted, card.status.value, product.product_id, printing,
                       payload.get("reason") or ("chosen from the candidates" if payload.get("via", "candidate") == "candidate"
                                                 else "chosen by catalog search"), "identity", "review")
            d.setdefault("prediction_original", {k: d.get(k) for k in ("id_status", "candidates", "needs", "printing",
                                                                        "base_identity", "id_evidence")}
                         | {"product_id": predicted, "status": card.status.value})
            d["review_selection"] = {"product_id": product.product_id, "was_top_candidate": top == product.product_id,
                                     "changed_prediction": predicted is not None and predicted != product.product_id,
                                     "via": payload.get("via", "candidate")}
            card.details = d
            _apply_identity(card, product, printing)
            d = card.details
            d["identity_confirmed"] = True
            if len(product.printings or {}) == 1:
                d["printing"] = d["price_printing"] = next(iter(product.printings))
                d["needs"] = [n for n in d.get("needs", []) if n != "finish"]
            card.details = d
            reference = (product.product_id, card.id)
            invalidate_listing(card, "identity changed in review")
        elif action in ("printing", "edition"):     # finish or edition of this physical copy
            if "product_id" in payload:              # family: the edition is a different catalog product
                product = self.catalog.get(int(payload["product_id"])) if self.catalog else None
                opts = {o["product_id"] for o in (d.get("signals") or {}).get("printing_options", [])}
                if not product or (opts and product.product_id not in opts):
                    raise ValueError("not one of this card's edition options")
                if not card.catalog_entry or card.catalog_entry.product_id != product.product_id:
                    _learn(self.db, card, d, card.catalog_entry.product_id if card.catalog_entry else None,
                           card.status.value, product.product_id, payload.get("printing"),
                           payload.get("reason") or "edition chosen in review", "edition", "review")
                d["review_selection"] = {"product_id": product.product_id, "via": "edition"}
                card.details = d
                _apply_identity(card, product, payload.get("printing"))
                d = card.details
                if len(product.printings or {}) == 1:
                    d["printing"] = d["price_printing"] = next(iter(product.printings))
                    d["needs"] = [n for n in d.get("needs", []) if n != "finish"]
            else:
                pr = payload["printing"]
                product = self.catalog.get(card.catalog_entry.product_id) if (self.catalog and card.catalog_entry) else None
                if product and product.printings and pr not in product.printings:
                    raise ValueError(f"printing must be one of {list(product.printings)}")
                if d.get("printing") and d.get("printing") != pr:     # a predicted printing corrected
                    _learn(self.db, card, d, card.catalog_entry.product_id if card.catalog_entry else None,
                           card.status.value, card.catalog_entry.product_id if card.catalog_entry else None, pr,
                           payload.get("reason") or "printing corrected in review", "printing", "review")
                d["printing"] = d["price_printing"] = pr
                d["needs"] = [n for n in d.get("needs", []) if n not in ("finish",)]
                d["printing_confirmed_by"] = "review"
                if card.catalog_entry and product:
                    card.catalog_entry.market_price = (product.printings.get(pr) or {}).get("market")
            d["identity_confirmed"] = True
            card.details = d
            if card.catalog_entry:
                reference = (card.catalog_entry.product_id, card.id)
            invalidate_listing(card, "printing confirmed in review")
        elif action == "accept":                     # confirm the proposed identity as it stands
            if card.status != CardStatus.MATCHED or not card.catalog_entry:
                raise ValueError("nothing to accept: no proposed product")
            d["identity_confirmed"] = True
            card.details = d
            reference = (card.catalog_entry.product_id, card.id)
        elif action == "condition":
            card.condition = Condition(payload["condition"])
            d["condition_reviewed"] = True
            card.details = d
            invalidate_listing(card, "condition set in review")
        elif action == "bulk":
            d["bulk_manual"] = not d.get("bulk_manual")
            card.details = d
        elif action == "request_condition":          # assess condition although the route does not need it
            d["condition_requested"] = not d.get("condition_requested")
            card.details = d
        elif action == "verify":
            d["verify_flag"] = payload.get("note") or True
            card.details = d
        elif action == "unverify":
            d.pop("verify_flag", None)
            card.details = d
        elif action == "skip":
            pass
        else:
            raise ValueError(f"unknown action {action!r}")
        changed = action != "skip"
        if changed:
            self.db.update_card(card)
        if reference and Path(card.path or "").exists():
            from app.services.corrections import Corrections
            Corrections(self.db.db_path).add_reference(reference[0], card.id, card.path, f"review:{action}")
        with self._conn() as c:
            cur = c.execute("INSERT INTO review_actions (session_id, group_id, card_id, action, payload, before, after, "
                            "active_ms, reference, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (session_id, group_id, card_id, action, json.dumps(payload), json.dumps(before),
                             json.dumps(snapshot(card)), int(max(0, active_ms)), json.dumps(reference) if reference else None,
                             time.time()))
            action_id = cur.lastrowid
            if session_id:
                c.execute("UPDATE review_sessions SET updated_at=?, position_card_id=? WHERE id=?",
                          (time.time(), card_id, session_id))
        if changed and card.catalog_entry and action in ("select", "printing", "edition", "condition"):
            if self.queue:
                self.queue.enqueue("price", card_id, force=True)   # re-price, then re-draft
            else:
                self.reprice(card_id)                              # no worker running: price now (no draft)
        return {"action_id": action_id, "card": self.detail(card_id)}

    def reprice(self, card_id: str) -> None:
        """Fresh suggested price from the current identity and printing (same rules as the price job)."""
        from app.services.pricing import suggest
        card = self.db.get_card(card_id)
        if not card or not card.catalog_entry:
            return
        d = dict(card.details or {})
        rec = suggest(card.catalog_entry.market_price, d.get("price_printing"), bool(d.get("printing")),
                      retrieved_at=self.catalog.built_at() if self.catalog and hasattr(self.catalog, "built_at") else None)
        d["pricing"] = rec
        card.details = d
        if not d.get("price_manual") and rec.get("suggested_price"):
            card.price_cents = int(round(rec["suggested_price"] * 100))
        self.db.update_card(card)

    def undo(self, action_id: Optional[int] = None, session_id: Optional[str] = None) -> dict:
        """Undo one action (default: the session's latest). Refused if the card changed since."""
        with self._conn() as c:
            if action_id is None:
                r = c.execute("SELECT * FROM review_actions WHERE undone=0 AND action!='skip' AND "
                              "(session_id=? OR ? IS NULL) ORDER BY id DESC LIMIT 1", (session_id, session_id)).fetchone()
            else:
                r = c.execute("SELECT * FROM review_actions WHERE id=?", (action_id,)).fetchone()
        if not r or r["undone"]:
            raise LookupError("nothing to undo")
        card = self.db.get_card(r["card_id"])
        if r["action"] != "skip":
            if core(snapshot(card)) != core(json.loads(r["after"])):
                raise RuntimeError("card identity changed after this action (another edit); undo refused")
            restore(card, json.loads(r["before"]))
            invalidate_listing(card, "review action undone")   # never restore a price, draft or approval
            self.db.update_card(card)
            if self.queue and card.catalog_entry:
                self.queue.enqueue("price", card.id, force=True)
        if r["reference"]:
            pid, cid = json.loads(r["reference"])
            with self._conn() as c:
                c.execute("DELETE FROM confirmed_references WHERE product_id=? AND card_id=? AND source LIKE 'review:%'",
                          (pid, cid))
        if r["action"] in ("select", "printing", "edition"):   # the correction was taken back
            try:
                from app.services.learning import Learning
                Learning(self.db.db_path).revoke_since(r["card_id"], (r["created_at"] or 0) - 1.0, "undone in review")
            except Exception:
                pass
        with self._conn() as c:
            c.execute("UPDATE review_actions SET undone=1 WHERE id=?", (r["id"],))
        return {"undone": r["id"], "card_id": r["card_id"], "action": r["action"]}

    def bulk(self, card_ids: list[str], action: str, payload: dict, confirm: bool, session_id: Optional[str] = None) -> dict:
        """Grouped review: the same choice applied to an explicit list of physical cards, each recorded
        separately. Requires confirm=True (consequential)."""
        if not confirm:
            raise PermissionError("bulk changes need explicit confirmation (confirm=true)")
        if action not in ("printing", "condition", "bulk", "verify", "accept"):
            raise ValueError("this action cannot be applied in bulk")
        if not card_ids:
            raise ValueError("no cards selected")
        gid = uuid.uuid4().hex[:12]
        done, failed = [], []
        for cid in card_ids:
            try:
                self.act(cid, action, payload, session_id, 0, gid)
                done.append(cid)
            except (ValueError, KeyError, PermissionError) as e:
                failed.append({"card_id": cid, "error": str(e)})
        return {"group_id": gid, "applied": done, "failed": failed}

    # ---------------------------------------------------------- sessions
    def start_session(self, queue: str, sort: str) -> dict:
        sid = uuid.uuid4().hex[:12]
        n = self.items(queue, sort, 0)["total"]
        now = time.time()
        with self._conn() as c:
            c.execute("UPDATE review_sessions SET status='paused', updated_at=? WHERE status='active'", (now,))
            c.execute("INSERT INTO review_sessions (id, started_at, updated_at, status, queue, sort, queue_size_at_start) "
                      "VALUES (?,?,?,?,?,?,?)", (sid, now, now, "active", queue, sort, n))
        return self.session(sid)

    def set_session(self, sid: str, status: Optional[str] = None, position: Optional[str] = None) -> dict:
        with self._conn() as c:
            if status:
                if status not in ("active", "paused", "ended"):
                    raise ValueError("status must be active, paused or ended")
                if status == "active":
                    c.execute("UPDATE review_sessions SET status='paused' WHERE status='active' AND id!=?", (sid,))
                c.execute("UPDATE review_sessions SET status=?, updated_at=?, ended_at=? WHERE id=?",
                          (status, time.time(), time.time() if status == "ended" else None, sid))
            if position:
                c.execute("UPDATE review_sessions SET position_card_id=?, updated_at=? WHERE id=?",
                          (position, time.time(), sid))
        return self.session(sid)

    def current_session(self) -> Optional[dict]:
        with self._conn() as c:
            r = c.execute("SELECT id FROM review_sessions WHERE status IN ('active','paused') "
                          "ORDER BY updated_at DESC LIMIT 1").fetchone()
        return self.session(r["id"]) if r else None

    def session(self, sid: str) -> dict:
        with self._conn() as c:
            s = c.execute("SELECT * FROM review_sessions WHERE id=?", (sid,)).fetchone()
            acts = [dict(r) for r in c.execute("SELECT * FROM review_actions WHERE session_id=? ORDER BY id", (sid,))]
        if not s:
            raise KeyError(sid)
        return {**dict(s), "summary": summarize_actions(acts, s["queue_size_at_start"])}

    def metrics(self) -> dict:
        with self._conn() as c:
            acts = [dict(r) for r in c.execute("SELECT * FROM review_actions ORDER BY id")]
            sessions = [dict(r) for r in c.execute("SELECT * FROM review_sessions ORDER BY started_at DESC LIMIT 20")]
        cards = self.all_cards()
        econ = Economics.load(self.db)
        deferred = {c.id for c in cards if c.catalog_entry and self.catalog and
                    finish_deferred(c, self.catalog.get(c.catalog_entry.product_id), econ)}
        return {"overall": summarize_actions(acts, None, cards, deferred),
                "sessions": [{**s, "summary": summarize_actions([a for a in acts if a["session_id"] == s["id"]],
                                                                s["queue_size_at_start"])} for s in sessions]}


# ------------------------------------------------------------------ effort metrics

RESOLVING = ("select", "printing", "edition", "accept", "condition")


def summarize_actions(acts: list[dict], queue_size: Optional[int] = None, cards=None,
                      deferred: Optional[set] = None) -> dict:
    """Measured from recorded actions only. active_ms is interaction time reported by the
    client with idle gaps removed; nothing here is simulated."""
    live = [a for a in acts if not a["undone"]]
    per_card: dict[str, dict] = {}
    for a in live:
        pc = per_card.setdefault(a["card_id"], {"ms": 0, "actions": 0, "id_actions": 0, "search": False,
                                                 "correction": False, "resolved": False, "verify": False})
        pc["ms"] += a["active_ms"] or 0
        pc["actions"] += 1
        payload = json.loads(a["payload"] or "{}")
        if a["action"] in ("select", "printing", "edition", "accept"):
            pc["id_actions"] += 1
        if a["action"] == "select" and payload.get("via") == "search":
            pc["search"] = True
        if a["action"] == "select":
            after = json.loads(a["after"] or "{}").get("details", {})
            if (after.get("review_selection") or {}).get("changed_prediction") or not (
                    after.get("review_selection") or {}).get("was_top_candidate", True):
                pc["correction"] = True
        if a["action"] in RESOLVING:
            pc["resolved"] = True
        if a["action"] == "verify":
            pc["verify"] = True
    times = sorted(pc["ms"] for pc in per_card.values() if pc["ms"] > 0)
    reviewed = len(per_card)
    active_min = sum(times) / 60000
    out = {
        "cards_reviewed": reviewed,
        "actions": len(live),
        "undone": sum(a["undone"] for a in acts),
        "active_minutes": round(active_min, 2),
        "median_seconds_per_card": round(statistics.median(times) / 1000, 2) if times else None,
        "p95_seconds_per_card": round(times[int(0.95 * (len(times) - 1))] / 1000, 2) if times else None,
        "actions_per_card": round(len(live) / reviewed, 2) if reviewed else None,
        "cards_per_minute": round(reviewed / active_min, 2) if active_min else None,
        "corrections_per_100": round(100 * sum(p["correction"] for p in per_card.values()) / reviewed, 1) if reviewed else None,
        "completion_rate": round(sum(p["resolved"] for p in per_card.values()) / queue_size, 3) if queue_size else None,
        "measured": True,
    }
    if cards is not None:
        n = len(cards) or 1
        cat = effort_categories(cards, per_card, deferred)
        out["effort_categories"] = cat
        # minutes of identification review per 1,000 cards, from measured time on this inventory
        id_ms = sum(pc["ms"] for pc in per_card.values() if pc["id_actions"])
        out["human_minutes_per_1000_cards_identification"] = round(id_ms / 60000 / n * 1000, 1) if id_ms else None
        out["inventory_cards"] = len(cards)
    return out


def effort_categories(cards, per_card: dict, deferred: Optional[set] = None) -> dict:
    deferred = deferred or set()
    out = {"no_identification_intervention": 0, "finish_deferred_low_value": 0, "one_confirmation": 0,
           "multiple_selections": 0,
           "manual_catalog_search": 0, "supplemental_photo_or_verification": 0, "unresolved": 0,
           "condition_review_required": 0, "listing_approval_required": 0}
    for c in cards:
        d = c.details or {}
        pc = per_card.get(c.id)
        needs = set(d.get("needs") or [])
        unresolved = c.status != CardStatus.MATCHED or bool(needs & {"product", "printing", "finish"})
        if pc and pc["search"]:
            out["manual_catalog_search"] += 1
        elif pc and pc["verify"] and unresolved:
            out["supplemental_photo_or_verification"] += 1
        elif unresolved and c.id in deferred and not pc:
            out["finish_deferred_low_value"] += 1
        elif unresolved:
            out["unresolved"] += 1
        elif not pc or pc["id_actions"] == 0:
            out["no_identification_intervention"] += 1
        elif pc["id_actions"] == 1:
            out["one_confirmation"] += 1
        else:
            out["multiple_selections"] += 1
        if not d.get("condition_reviewed"):
            out["condition_review_required"] += 1
        if (d.get("listing_draft") or {}).get("ready") and not c.approved:
            out["listing_approval_required"] += 1
    return out


def _printing_status(card, product, catalog, db) -> Optional[dict]:
    """Product vs exact printing, with plausible printings and reference values (milestone 11)."""
    try:
        from app.services import collection_profile, premium
        return premium.printing_status(card, product, catalog, collection_profile.load(db))
    except Exception as e:      # never block the review page on this panel
        return {"error": type(e).__name__}


def _learn(db, card, details, before_pid, before_status, pid, printing, reason, kind, source) -> None:
    """Record a correction in the private learning dataset (never blocks the review action)."""
    try:
        from app.services.learning import Learning
        Learning(db.db_path).record(card, dict(details), before_pid, before_status, pid, printing, reason, kind, source)
    except Exception:
        pass
