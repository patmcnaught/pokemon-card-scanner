#!/usr/bin/env python3
"""
Identification benchmark on TCGplayer catalog images (ground truth = productId).

These are catalog photos, not scans from the fi-7160. Each image is also run
as a "simulated scan" (placed on a scanner-bed background with skew, blur,
colour shift and JPEG compression). Visual catalog comparison is disabled
because the test image IS the catalog image (it would be trivially perfect).

Usage:
  python scripts/benchmark_id.py sample --n 130          # choose + download images
  python scripts/benchmark_id.py run --configs ocr,ocr+llm,llm [--model M] [--limit N]

Images and results go to data/benchmark/ (gitignored; do not commit images).
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import httpx
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.services.catalog_index import CatalogIndex, norm_name, split_number  # noqa: E402
from app.services.identify_pipeline import IdentifyPipeline, LOW_VALUE_USD  # noqa: E402

BENCH = ROOT / "data" / "benchmark"
UA = {"User-Agent": "pokemon-card-scanner/0.2 (personal inventory tool)"}

STRATA = {
    # name: (SQL where clause on products p, target count)
    "modern_sv": ("p.category=3 AND p.set_name LIKE 'SV%:%' AND p.set_name NOT LIKE '%Promo%'", 22),
    "swsh": ("p.category=3 AND p.set_name LIKE 'SWSH%' AND p.set_name NOT LIKE '%Promo%'", 16),
    "sm_xy_bw": ("p.category=3 AND (p.set_name LIKE 'SM %' OR p.set_name LIKE 'XY%' OR p.set_name LIKE 'BW%' "
                 "OR p.set_name LIKE 'SM0%' OR p.set_name LIKE 'SM1%')", 12),
    "vintage_wotc": ("p.category=3 AND p.set_name IN ('Base Set','Jungle','Fossil','Team Rocket','Base Set 2',"
                     "'Gym Heroes','Gym Challenge','Neo Genesis','Neo Discovery','Neo Revelation','Neo Destiny')", 16),
    "ex_dp_hgss": ("p.category=3 AND (p.set_name LIKE 'EX %' OR p.set_name IN ('Diamond and Pearl','Majestic Dawn',"
                   "'Secret Wonders','HeartGold SoulSilver','Unleashed','Triumphant','Platinum'))", 10),
    "japanese": ("p.category=85", 16),
    "trainer": ("p.category=3 AND p.card_type LIKE '%Trainer%' OR p.card_type LIKE '%Supporter%' OR p.card_type LIKE '%Item%'", 10),
    "energy": ("p.category=3 AND p.card_type LIKE '%Energy%'", 6),
    "secret_fullart": ("p.category=3 AND (p.rarity LIKE '%Secret%' OR p.rarity LIKE '%Illustration%' OR "
                       "p.rarity LIKE '%Ultra%' OR p.rarity LIKE '%Hyper%')", 12),
    "holo_rare": ("p.category=3 AND p.rarity LIKE 'Holo Rare%'", 8),
    "lookalike_pikachu": ("p.category=3 AND p.name_norm LIKE 'pikachu%'", 8),
}


def sample(n_target: int, seed: int = 11) -> None:
    rnd = random.Random(seed)
    con = sqlite3.connect(ROOT / "data" / "catalog.db")
    con.row_factory = sqlite3.Row
    picked, seen = [], set()
    for stratum, (where, k) in STRATA.items():
        rows = con.execute(f"SELECT p.* FROM products p WHERE ({where}) AND p.image_url IS NOT NULL "
                           "AND p.number_total IS NOT NULL").fetchall()
        rnd.shuffle(rows)
        got = 0
        for r in rows:
            if got >= k or r["product_id"] in seen:
                continue
            seen.add(r["product_id"])
            picked.append({"product_id": r["product_id"], "stratum": stratum, "name": r["name"],
                           "set": r["set_name"], "number": r["number"], "language": r["language"],
                           "url": r["image_url"].replace("_200w", "_in_1000x1000")})
            got += 1
    (BENCH / "images").mkdir(parents=True, exist_ok=True)
    ok = []
    with httpx.Client(headers=UA, timeout=30) as c:
        for it in picked:
            f = BENCH / "images" / f"{it['product_id']}.jpg"
            if not f.exists():
                r = c.get(it["url"])
                if r.status_code != 200 or len(r.content) < 5000:
                    continue
                f.write_bytes(r.content)
                time.sleep(0.05)
            ok.append(it)
    (BENCH / "sample.json").write_text(json.dumps(ok, indent=1))
    print(f"{len(ok)} images; strata {Counter(i['stratum'] for i in ok)}")


def simulate_scan(src: Path, dst: Path, rng: np.random.Generator) -> None:
    img = cv2.imread(str(src))
    h, w = img.shape[:2]
    # trim catalog white padding
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    ys, xs = np.where(g < 235)
    if len(xs):
        img = img[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    h, w = img.shape[:2]
    canvas = np.full((int(h * 1.18), int(w * 1.22), 3), 236, np.uint8)
    y0, x0 = int(h * 0.09), int(w * 0.11)
    canvas[y0:y0 + h, x0:x0 + w] = img
    M = cv2.getRotationMatrix2D((x0 + w / 2, y0 + h / 2), float(rng.uniform(-2.5, 2.5)), 1.0)
    out = cv2.warpAffine(canvas, M, (canvas.shape[1], canvas.shape[0]), borderValue=(236, 236, 236))
    out = cv2.GaussianBlur(out, (3, 3), 0.8)
    out = np.clip(out.astype(np.float32) * rng.uniform(0.92, 1.05, 3) + rng.normal(0, 3, out.shape), 0, 255)
    cv2.imwrite(str(dst), out.astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 82])


def run(configs: list[str], model: str | None, limit: int | None) -> None:
    from app.services.ocr import read_lines
    from app.services.local_vision import OllamaVisionIdentifier

    items = json.loads((BENCH / "sample.json").read_text())[: limit or None]
    cat = CatalogIndex(ROOT / "data" / "catalog.db")
    sim_dir = BENCH / "simulated"
    sim_dir.mkdir(exist_ok=True)
    rng = np.random.default_rng(5)
    for it in items:
        dst = sim_dir / f"{it['product_id']}.jpg"
        if not dst.exists():
            simulate_scan(BENCH / "images" / f"{it['product_id']}.jpg", dst, rng)
    read_lines(BENCH / "images" / f"{items[0]['product_id']}.jpg")  # OCR warm-up
    llm = OllamaVisionIdentifier(model=model) if any("llm" in c for c in configs) else None
    out = {"model": llm.model if llm else None, "n": len(items), "configs": {}}

    for config in configs:
        for variant in ("clean", "simulated"):
            pipe = IdentifyPipeline(
                cat, ocr=read_lines if config.startswith("ocr") else None,
                llm=llm if "llm" in config else None, visual=None,
                derivatives_dir=BENCH / "deriv" / config / variant,
                high_value_usd=1e9 if config == "ocr+llm" else None)
            rows = []
            for it in items:
                img = (BENCH / "images" if variant == "clean" else sim_dir) / f"{it['product_id']}.jpg"
                r = pipe.identify(img, key=str(it["product_id"]))
                got = r.product.product_id if r.product else None
                truth = cat.get(it["product_id"])
                if r.status == "matched":
                    outcome = "correct" if got == it["product_id"] else "false_positive"
                else:
                    outcome = "uncertain"
                low_value = r.product and max([v.get("market") or 0 for v in r.product.printings.values()] or [0]) < LOW_VALUE_USD
                in_cands = any(c.product.product_id == it["product_id"] for c in r.candidates)
                same_card = bool(r.product and norm_name(r.product.name) == norm_name(truth.name)
                                 and r.product.number_left == truth.number_left)
                rows.append({**{k: it[k] for k in ("product_id", "stratum", "name", "set", "number", "language")},
                             "status": r.status, "got": got, "got_set": r.product.set_name if r.product else None,
                             "outcome": outcome, "low_value_fp": bool(outcome == "false_positive" and low_value),
                             "same_name_number": same_card, "truth_in_candidates": in_cands,
                             "readers": r.readers, "seconds": r.seconds, "evidence": r.evidence[-2:]})
            out["configs"][f"{config}/{variant}"] = summarise(rows)
            out["configs"][f"{config}/{variant}"]["rows"] = rows
            s = out["configs"][f"{config}/{variant}"]
            print(f"{config:8s} {variant:9s} correct {s['correct']}/{s['n']}  FP {s['false_positive']} "
                  f"(low-value {s['low_value_fp']})  uncertain {s['uncertain']}  "
                  f"truth-in-candidates {s['truth_in_candidates']}  mean {s['mean_seconds']}s")
    stamp = time.strftime("%Y-%m-%d")
    dest = BENCH / f"results-{stamp}.json"
    dest.write_text(json.dumps(out, indent=1))
    print("saved", dest)


def summarise(rows: list[dict]) -> dict:
    c = Counter(r["outcome"] for r in rows)
    by = defaultdict(Counter)
    for r in rows:
        by[r["stratum"]][r["outcome"]] += 1
    return {"n": len(rows), "correct": c["correct"], "false_positive": c["false_positive"],
            "uncertain": c["uncertain"], "low_value_fp": sum(r["low_value_fp"] for r in rows),
            "truth_in_candidates": sum(r["truth_in_candidates"] for r in rows),
            "mean_seconds": round(sum(r["seconds"] for r in rows) / max(1, len(rows)), 2),
            "by_stratum": {k: dict(v) for k, v in by.items()}}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample"); s.add_argument("--n", type=int, default=130)
    r = sub.add_parser("run"); r.add_argument("--configs", default="ocr,ocr+llm,llm")
    r.add_argument("--model"); r.add_argument("--limit", type=int)
    a = ap.parse_args()
    if a.cmd == "sample":
        sample(a.n)
    else:
        run(a.configs.split(","), a.model, a.limit)
