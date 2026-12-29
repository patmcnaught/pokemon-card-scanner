#!/usr/bin/env python3
"""
Synthetic demo inventory for UI testing and screenshots (data/demo/, gitignored).

Card images are DRAWN placeholders (coloured frame, name, number, a set-symbol
shape, optional stamp), never real card art or private scans, so screenshots
are safe to commit. Catalog metadata (names, sets, numbers, TCGplayer market
prices) comes from the local catalog index; every identification state is
constructed to exercise the review UI, not produced by the recognizer.

  python scripts/demo_fixtures.py            # builds data/demo/ (refuses to overwrite)
  SCANNER_DB_PATH=data/demo/scanner.db CATALOG_IMAGES_DIR=data/demo/catalog_images \
  CATALOG_IMAGES_OFFLINE=1 PROCESSING_ENABLED=false LOCAL_VISION_ENABLED=false \
  .venv/bin/python -m uvicorn app.main:app --port 9010
"""

from __future__ import annotations

import argparse
import random
import shutil
import sqlite3
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DEMO = ROOT / "data" / "demo"
W, H = 630, 880

FRAME = {"Pokemon": (60, 180, 230), "Trainer": (190, 190, 190), "Energy": (90, 200, 120)}


def draw_card(path: Path, name: str, number: str, set_name: str, hp: str | None, seed: int,
              stamp: str | None = None, holo: bool = False, back: bool = False, japanese: bool = False):
    rnd = random.Random(seed)
    img = np.full((H, W, 3), 245, np.uint8)
    if back:
        img[:] = (150, 70, 30)
        for r in range(40, 400, 36):
            cv2.circle(img, (W // 2, H // 2), r, (200, 120, 60), 3)
        cv2.circle(img, (W // 2, H // 2), 70, (40, 200, 230), -1)
        cv2.putText(img, "SYNTHETIC BACK", (150, 820), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (240, 240, 240), 2)
        cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 90])
        return
    col = tuple(int(c) for c in np.array(FRAME["Pokemon"]) * (0.6 + 0.4 * rnd.random()))
    cv2.rectangle(img, (0, 0), (W - 1, H - 1), col, 26)
    cv2.rectangle(img, (40, 40), (W - 40, 92), (250, 250, 250), -1)
    cv2.putText(img, name[:24], (52, 80), cv2.FONT_HERSHEY_DUPLEX, 1.0, (20, 20, 20), 2)
    if hp:
        cv2.putText(img, f"HP {hp}", (W - 170, 80), cv2.FONT_HERSHEY_DUPLEX, 0.9, (30, 30, 200), 2)
    # "art" box: abstract shapes from the seed
    x0, y0, x1, y1 = 52, 104, W - 52, 470
    art = np.zeros((y1 - y0, x1 - x0, 3), np.uint8)
    art[:] = (rnd.randint(60, 200), rnd.randint(60, 200), rnd.randint(60, 200))
    for _ in range(7):
        c = (rnd.randint(0, 255), rnd.randint(0, 255), rnd.randint(0, 255))
        cv2.circle(art, (rnd.randint(0, x1 - x0), rnd.randint(0, y1 - y0)), rnd.randint(20, 120), c, -1)
    if holo:   # diagonal sheen pattern stands in for foil
        for k in range(-400, 800, 22):
            cv2.line(art, (k, 0), (k + 300, y1 - y0), (255, 255, 255), 2)
        art = cv2.addWeighted(art, 0.75, np.full_like(art, 200), 0.25, 0)
    img[y0:y1, x0:x1] = art
    if stamp:
        cx, cy = x1 - 60, y1 - 50
        cv2.circle(img, (cx, cy), 34, (30, 160, 230), -1)
        cv2.putText(img, stamp[:6], (cx - 30, cy + 6), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    for i in range(3):
        yy = 520 + i * 80
        cv2.rectangle(img, (60, yy), (W - 60, yy + 56), (235, 235, 235), -1)
        cv2.putText(img, ["Attack", "Ability", "Weakness"][i], (72, yy + 36), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (90, 90, 90), 2)
    cv2.putText(img, number, (52, H - 46), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (20, 20, 20), 2)
    cv2.putText(img, ("JP " if japanese else "") + "synthetic demo", (200, H - 46), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                (120, 120, 120), 1)
    pts = np.array([[W - 90, H - 70], [W - 60, H - 40], [W - 90, H - 30], [W - 110, H - 50]], np.int32)
    cv2.fillPoly(img, [pts], (40, 40, 40))
    # scan look: white margin, slight rotation
    canvas = np.full((H + 80, W + 80, 3), 252, np.uint8)
    canvas[40:40 + H, 40:40 + W] = img
    M = cv2.getRotationMatrix2D((canvas.shape[1] / 2, canvas.shape[0] / 2), rnd.uniform(-0.8, 0.8), 1)
    canvas = cv2.warpAffine(canvas, M, (canvas.shape[1], canvas.shape[0]), borderValue=(252, 252, 252))
    cv2.imwrite(str(path), canvas, [cv2.IMWRITE_JPEG_QUALITY, 92])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if DEMO.exists():
        if not a.force:
            raise SystemExit(f"{DEMO} exists (use --force to rebuild the synthetic demo)")
        shutil.rmtree(DEMO)
    (DEMO / "scans").mkdir(parents=True)
    (DEMO / "catalog_images").mkdir()
    from app.models import Card, CardStatus, Session
    from app.models.card import Condition
    from app.routers.pipeline import _apply_identity
    from app.services.catalog_index import CatalogIndex
    from app.services.database import DatabaseService
    from app.services.listing_draft import build_draft
    from app.services.pricing import suggest
    from app.services.visual_match import phash
    from app.services.card_visual import crop_card

    cat = CatalogIndex(ROOT / "data" / "catalog.db")
    con = sqlite3.connect(ROOT / "data" / "catalog.db")
    rnd = random.Random(7)

    def ids(sql, n):
        rows = [r[0] for r in con.execute(sql)]
        rnd.shuffle(rows)
        return rows[:n]

    single = ids("SELECT p.product_id FROM products p JOIN prices pr USING(product_id) WHERE p.category=3 AND p.hp != '' "
                 "GROUP BY p.product_id HAVING COUNT(*)=1 AND MAX(pr.market) BETWEEN 0.6 AND 15", 300)
    finish = ids("SELECT product_id FROM prices WHERE subtype='Reverse Holofoil' AND market > 0.2 AND product_id IN "
                 "(SELECT product_id FROM prices WHERE subtype='Normal')", 200)
    edition = ids("SELECT product_id FROM prices WHERE subtype='1st Edition Holofoil' AND market > 5", 60)
    bulk = ids("SELECT p.product_id FROM products p JOIN prices pr USING(product_id) WHERE p.category=3 "
               "GROUP BY p.product_id HAVING COUNT(*)=1 AND MAX(pr.market) < 0.3", 100)
    japanese = ids("SELECT p.product_id FROM products p JOIN prices pr USING(product_id) WHERE p.category=85 "
                   "AND p.number_total IS NOT NULL GROUP BY p.product_id HAVING COUNT(*)=1", 100)
    fam_pairs = [(a, b) for a, b in con.execute(
        "SELECT a.product_id, b.product_id FROM products a JOIN products b ON a.number=b.number AND a.name=b.name "
        "WHERE a.set_name='Base Set' AND b.set_name='Base Set (Shadowless)'")]
    ties = [(a, b) for a, b in con.execute(
        "SELECT a.product_id, b.product_id FROM products a JOIN products b ON a.number_left=b.number_left "
        "AND a.name_norm=b.name_norm AND a.product_id<b.product_id WHERE a.category=3 AND b.category=3 "
        "AND (b.set_name LIKE '%Prize Pack%' OR b.set_name LIKE '%League%' OR b.set_name LIKE '%Deck Exclusive%' "
        "OR b.set_name LIKE '%Prerelease%') AND a.set_name NOT LIKE '%Prize Pack%' LIMIT 400")]
    rnd.shuffle(fam_pairs)
    rnd.shuffle(ties)
    valuable = [r[0] for r in con.execute(
        "SELECT a.product_id FROM products a JOIN prices p USING(product_id) WHERE a.category=3 AND p.market > 150 "
        "AND a.set_name IN ('Base Set','Jungle','Fossil','Team Rocket','Neo Genesis') GROUP BY a.product_id LIMIT 30")]

    plan = ([("resolved", p) for p in single[:34]] + [("finish", p) for p in finish[:20]] +
            [("edition_print", p) for p in edition[:4]] + [("family", pr) for pr in fam_pairs[:5]] +
            [("tie", pr) for pr in ties[:12]] + [("valuable_finish", p) for p in valuable[:3]] +
            [("japanese", p) for p in japanese[:5]] + [("japanese_tie", japanese[5 + i]) for i in range(3)] +
            [("missing_back", p) for p in single[40:44]] + [("unidentified", None) for _ in range(6)] +
            [("bulk", p) for p in bulk[:10]] + [("condition_done", p) for p in single[50:58]] +
            [("draft_ready", p) for p in single[60:64]])
    dup_src = single[:3]
    plan += [("duplicate", p) for p in dup_src]
    rnd.shuffle(plan)

    db = DatabaseService(DEMO / "scanner.db")
    from app.services import inventory
    slots = inventory.allocate(db.db_path, len(plan))
    batches = ["batch-20261228-090000", "batch-20261228-101500", "batch-20261228-113000"]
    cards = {b: [] for b in batches}
    for i, ((kind, ref), slot) in enumerate(zip(plan, slots)):
        bid = batches[min(2, i * 3 // len(plan))]
        seq = len(cards[bid])
        cid = f"{bid}-{seq:04d}"
        front, back = DEMO / "scans" / f"{cid}_front.jpg", DEMO / "scans" / f"{cid}_back.jpg"
        pid = ref[0] if isinstance(ref, tuple) else ref
        p = cat.get(pid) if pid else None
        name = p.name.split(" - ")[0] if p else rnd.choice(["Unknown Mon", "Faded Trainer", "Scuffed Card"])
        stamp = None
        if kind == "tie":
            other = cat.get(ref[1])
            stamp = "PROMO" if rnd.random() < 0.5 else None
        draw_card(front, name, p.number if p else "??/???", p.set_name if p else "", p.hp if p else None,
                  seed=(pid or 0) * 7 + (i if kind != "duplicate" else 0), stamp=stamp,
                  holo=kind in ("finish", "valuable_finish") and rnd.random() < 0.5, japanese=kind.startswith("japanese"))
        if kind != "missing_back":
            draw_card(back, "", "", "", None, 1, back=True)
        for q in (ref if isinstance(ref, tuple) else (ref,)):
            if q and not (DEMO / "catalog_images" / f"{q}_400w.jpg").exists():
                qp = cat.get(q)
                ref_img = DEMO / "catalog_images" / f"{q}_400w.jpg"
                draw_card(ref_img, qp.name.split(" - ")[0], qp.number, qp.set_name, qp.hp, seed=q * 7,
                          stamp="PROMO" if any(w in qp.set_name for w in ("Prize", "League", "Exclusive", "Prerelease")) else None)
                im = cv2.imread(str(ref_img))
                cv2.imwrite(str(ref_img), cv2.resize(im[40:-40, 40:-40], (400, 558)))
        # the same derivative builder as production (original, condition, listing, thumbnail)
        from app.services.processing import Processing
        builder = Processing(db=None, queue=None, data_dir=DEMO)
        derivs, crop_info = {}, {}
        for side, src in (("front", front), ("back", back)):
            if src.exists():
                made = builder._derivatives(str(src), cid, side, None)
                crop_info[side] = made.pop("_info", None)
                derivs.update(made)
        derivs["crop"] = crop_info
        lb = derivs.get("listing_back")
        summ = lambda prod, d=None: {"product_id": prod.product_id, "name": prod.name, "set": prod.set_name,
                                     "number": prod.number, "language": prod.language, "name_score": 1.0,
                                     "visual_distance": d, "printings": list(prod.printings), "evidence": []}
        details = {"id_version": "recognizer-v1 (synthetic demo state)", "id_readers": ["ocr", "visual"],
                   "id_seconds": round(rnd.uniform(0.15, 2.5), 2),
                   "derivatives": derivs,
                   "phash": format(phash(crop_card(cv2.imread(str(front)))), "016x")}
        card = Card(id=cid, filename=front.name, path=str(front), back_filename=back.name if lb else None,
                    back_path=str(back) if lb else None, pair_status="paired" if lb else "missing_back",
                    pair_method="driver" if lb else None, status=CardStatus.REVIEW, batch_id=bid, scan_seq=seq,
                    inventory_uuid=slot.inventory_uuid, sku=slot.sku, box=slot.box, row=slot.row,
                    position=slot.position, divider=slot.divider, details=details)
        if kind in ("tie", "japanese_tie", "unidentified", "family"):
            if kind == "tie":
                a_, b_ = cat.get(ref[0]), cat.get(ref[1])
                card.details.update({"candidates": [summ(a_, 0.41), summ(b_, 0.43)], "needs": ["product"],
                                     "base_identity": {"name": name, "number": a_.number}, "id_confidence": 0.5,
                                     "id_evidence": [f"ocr: number {a_.number} matches", "a stamped variant is among the "
                                                     "candidates: visual alone is not enough"]})
            elif kind == "japanese_tie":
                alts = [x for x in cat.by_number(p.number_left, p.number_total, "Japanese") if x.product_id != pid][:2]
                card.details.update({"candidates": [summ(p, 0.52)] + [summ(x, 0.55) for x in alts], "needs": ["product"],
                                     "base_identity": {"name": None, "number": p.number}, "id_confidence": 0.4,
                                     "id_evidence": ["Japanese card: number matches but visual does not confirm one candidate"]})
            elif kind == "family":
                a_ = cat.get(ref[0])
                _apply_identity(card, a_, None)
                card.details.update({"needs": ["printing"], "base_identity": {"name": name, "number": a_.number},
                                     "signals": {"printing_options": [{"product_id": ref[0], "set": "Base Set"},
                                                                      {"product_id": ref[1], "set": "Base Set (Shadowless)"}]},
                                     "candidates": [summ(a_), summ(cat.get(ref[1]))], "id_confidence": 1.0,
                                     "id_evidence": ["number + total + name agree", "edition options: Base Set, Base Set (Shadowless)"]})
            else:
                card.details.update({"candidates": [], "needs": ["product"], "base_identity": {"name": None, "number": None},
                                     "id_evidence": ["no catalog candidate", "OCR text: 'HP 6O', 'Basic'"]})
        else:
            _apply_identity(card, p, None)
            d = card.details
            prints = list(p.printings)
            if len(prints) == 1:
                d["printing"] = d["price_printing"] = prints[0]
                d["needs"] = []
            else:
                d["needs"] = ["finish"]
            d.update({"base_identity": {"name": name, "number": p.number}, "id_confidence": 1.0,
                      "candidates": [summ(p, 0.35)], "id_evidence": [f"ocr: number {p.number} matches; name score 1.00",
                                                                    "number + total + name agree; unique candidate"]})
            card.details = d
            if kind in ("condition_done", "draft_ready"):
                card.condition = rnd.choice([Condition.NM, Condition.NM, Condition.LP])
                card.details["condition_reviewed"] = True
                card.details["identity_confirmed"] = True
            m = (p.printings.get(card.details.get("price_printing") or "") or {}).get("market")
            if m:
                rec = suggest(m, card.details.get("price_printing"), bool(card.details.get("printing")))
                card.details["pricing"] = rec
                card.price_cents = int(round(rec["suggested_price"] * 100))
            if kind == "draft_ready":
                card.details["listing_draft"] = build_draft(card, p, card.sku, "sandbox")
        cards[bid].append(card)
    # condition suggestions (measurements on the synthetic scans; no model) for some cards awaiting
    # a condition review, so the review screen shows the suggestion panel and overlays
    from app.services.condition import assess
    shown = 0
    for cs in cards.values():
        for c in cs:
            if shown < 12 and c.status == CardStatus.MATCHED and not c.details.get("condition_reviewed") \
                    and not c.details.get("needs") and c.back_path:
                c.details["condition_assessment"] = assess(c.path, c.back_path, 252, model=None)   # drawn cards: ~252 DPI
                shown += 1
    # one quarantined sheet in the last batch: its two images could not be paired with certainty
    # (exercises quarantine resolution in the browser checks)
    last = cards[list(cards)[-1]][-1]
    files = [last.path] + ([last.back_path] if last.back_path else [])
    last.status, last.pair_status, last.pair_method = CardStatus.QUARANTINED, "quarantined", None
    last.identification = last.catalog_entry = None
    last.error = "sheet has unclassified page + unclassified page, expected one front and one back"
    last.details = {"quarantine_files": files, "derivatives": {}}
    last.price_cents = None
    for bid, cs in cards.items():
        s = Session(id=bid, folder=str(DEMO / "scans"), cards=cs)
        s.total_scanned = len(cs)
        db.create_session(s)
    db.add_quarantine(f"{last.batch_id}:sheet-{last.scan_seq + 1:04d}", last.batch_id, str(DEMO / "scans"), files, last.error)
    print(f"demo inventory: {sum(len(c) for c in cards.values())} cards in {len(batches)} batches at {DEMO}")


if __name__ == "__main__":
    main()
