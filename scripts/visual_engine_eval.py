#!/usr/bin/env python3
"""Compare visual engines on multi-candidate pools from a benchmark run (truth in pool)."""
import json, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.services.catalog_index import CatalogIndex
from app.services.visual_match import VisualMatcher

run = json.loads(Path(sys.argv[1]).read_text())["rows"]
data = {d["id"]: d for d in json.loads((ROOT / "data/benchmark2/dataset.json").read_text())}
cat = CatalogIndex(ROOT / "data/catalog.db")
vm = VisualMatcher(engines=("featureprint", "sift", "phash"))
stats = {"pools": 0, "fp": 0, "sift": 0, "phash": 0, "agree": 0, "agree_correct": 0}
t = 0.0; comps = 0
for r in run:
    sig = r.get("signals") or {}
    pool = sig.get("numbered") or sig.get("corrected") or sig.get("named") or []
    if len(pool) < 2 or r["product_id"] not in pool:
        continue
    prods = [cat.get(p) for p in pool[:16]]
    t0 = time.time()
    sc = vm.score(ROOT / "data/benchmark2" / data[r["id"]]["sim"], prods)
    t += time.time() - t0; comps += len(prods)
    ok = [s for s in sc if s.featureprint is not None]
    if len(ok) < 2:
        continue
    stats["pools"] += 1
    fp = min(ok, key=lambda s: s.featureprint).product_id
    sf = max(ok, key=lambda s: s.sift or 0).product_id
    ph = min(ok, key=lambda s: s.phash if s.phash is not None else 99).product_id
    truth = r["product_id"]
    stats["fp"] += fp == truth; stats["sift"] += sf == truth; stats["phash"] += ph == truth
    if fp == sf:
        stats["agree"] += 1; stats["agree_correct"] += fp == truth
n = stats["pools"]
print(f"pools {n}: top-1 featureprint {stats['fp']}/{n}, SIFT {stats['sift']}/{n}, pHash {stats['phash']}/{n}; "
      f"featureprint+SIFT agree {stats['agree']}/{n} of which correct {stats['agree_correct']}; "
      f"{1000*t/max(1,comps):.0f} ms per comparison (incl. first-time reference downloads)")
