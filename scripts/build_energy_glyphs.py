#!/usr/bin/env python3
"""
Build the reference glyphs for app/services/energy_symbol.py from catalog images of Basic
Energy cards (all eras). Output is an .npz outside Git (default data/energy_glyphs.npz).

  python scripts/build_energy_glyphs.py --images DIR [--out data/energy_glyphs.npz] [--fetch 22]
      [--exclude-set REGEX] [--evaluate]

--fetch N downloads up to N catalog images per type into DIR first (public product images).
--exclude-set leaves sets out of the references (default: World Championship decks, whose
"tournament legal" overprint crosses the glyph). --evaluate prints leave-one-out accuracy.
"""

from __future__ import annotations

import argparse
import os
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", required=True)
    ap.add_argument("--catalog", default=str(ROOT / "data" / "catalog.db"))
    ap.add_argument("--out", default=str(ROOT / "data" / "energy_glyphs.npz"))
    ap.add_argument("--fetch", type=int, default=0)
    ap.add_argument("--exclude-set", default=r"World Championship")
    ap.add_argument("--evaluate", action="store_true")
    a = ap.parse_args()
    os.environ["CATALOG_IMAGES_DIR"] = a.images
    import cv2
    import numpy as np
    from app.services.catalog_index import CatalogIndex
    from app.services.energy_symbol import ENERGY_TYPES, EnergySymbolClassifier, energy_type_of, glyph_mask
    cat = CatalogIndex(a.catalog)
    rows = cat.con.execute("SELECT product_id, name, set_name, card_type FROM products WHERE language='English' "
                           "AND (card_type='Basic Energy' OR name LIKE '%Energy%')").fetchall()
    prods = [(r[0], r[1], r[2], energy_type_of(r[1], r[3])) for r in rows]
    prods = [p for p in prods if p[3] and not re.search(r"(?i)jumbo", p[2])]
    if a.fetch:
        import httpx
        from app.services.visual_match import UA, reference_path
        c = httpx.Client(headers=UA, timeout=20)
        random.seed(8)
        for t in ENERGY_TYPES:
            ids = [p[0] for p in prods if p[3] == t]
            random.shuffle(ids)
            n = 0
            for pid in ids:
                if n >= a.fetch:
                    break
                p = cat.get(pid)
                n += bool(p and reference_path(p, client=c))
    masks, types, ids, skipped = [], [], [], 0
    for pid, name, set_name, t in prods:
        f = Path(a.images) / f"{pid}_400w.jpg"
        if not f.exists():
            continue
        if a.exclude_set and re.search(a.exclude_set, set_name):
            skipped += 1
            continue
        g = glyph_mask(cv2.imread(str(f)))
        if g is None:
            skipped += 1
            continue
        masks.append(g)
        types.append(t)
        ids.append(pid)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(a.out, masks=np.array(masks, bool), types=np.array(types), ids=np.array(ids))
    print(f"{len(masks)} reference glyphs -> {a.out} ({skipped} skipped); per type: "
          + ", ".join(f"{t} {types.count(t)}" for t in ENERGY_TYPES))
    if a.evaluate:
        clf = EnergySymbolClassifier(Path(a.out))
        right = wrong = unknown = 0
        for g, t, pid in zip(masks, types, ids):
            r = clf.classify_mask(g, exclude_ids=(pid,))
            if r.type is None:
                unknown += 1
            elif r.type == t:
                right += 1
            else:
                wrong += 1
                print(f"  wrong: {pid} {t} -> {r.type} {r.score} {r.margin}")
        print(f"leave-one-out: {right} right, {wrong} wrong, {unknown} unknown of {len(masks)}")


if __name__ == "__main__":
    main()
