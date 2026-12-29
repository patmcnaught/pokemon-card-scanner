#!/usr/bin/env python3
"""
Build the milestone 3 identification benchmark (data/benchmark2/, gitignored).

Independent English set: query images from pokemontcg.io (its own card images),
references from TCGplayer (via TCGCSV). Ground truth = TCGplayer productId,
found by mapping each pokemontcg.io set to a TCGCSV group (validated by card
overlap) and the card by number + name. Cards whose true product is ambiguous
inside the group (e.g. pattern variants) are excluded and counted.
Japanese set: TCGplayer images (same source as the references: flagged
"independent": false).

Splits are by base card (normalized name) so the same card never appears in
two splits: dev 40%, calibration 30%, test 30%.

Usage: python scripts/build_benchmark.py [--english 1100] [--japanese 150]
Images and metadata stay local. Do not commit them (copyright: TCGCSV's FAQ
notes card images are a grey area; pokemontcg.io states no image terms).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import cv2
import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from app.services.catalog_index import norm_name, norm_number_part  # noqa: E402
from app.services.identify_pipeline import name_similarity  # noqa: E402
from scan_sim import load_card, simulate  # noqa: E402

B = ROOT / "data" / "benchmark2"
UA = {"User-Agent": "pokemon-card-scanner/0.3 (private benchmark)"}
GH = "https://raw.githubusercontent.com/PokemonTCG/pokemon-tcg-data/master"

QUOTA = {"Base": 70, "Gym": 30, "Neo": 50, "E-Card": 40, "EX": 120, "Diamond & Pearl": 70, "Platinum": 40,
         "HeartGold & SoulSilver": 50, "Black & White": 100, "XY": 110, "Sun & Moon": 120,
         "Sword & Shield": 140, "Scarlet & Violet": 140, "Mega Evolution": 40, "POP": 15, "Other": 40}


def split_of(name: str) -> str:
    h = int(hashlib.sha1(norm_name(name).encode()).hexdigest(), 16) % 10
    return "dev" if h < 4 else "calib" if h < 7 else "test"


def get(client, url, path: Path) -> bytes:
    if path.exists():
        return path.read_bytes()
    r = client.get(url)
    r.raise_for_status()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(r.content)
    time.sleep(0.05)
    return r.content


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--english", type=int, default=1100)
    ap.add_argument("--japanese", type=int, default=150)
    ap.add_argument("--fresh-holdout", action="store_true",
                    help="new held-out set: only base names in the test hash bucket that are not in dataset.json")
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--holdout-name", default="test2")
    ap.add_argument("--force", action="store_true", help="allow overwriting an existing dataset file")
    ap.add_argument("--any-bucket", action="store_true",
                    help="fresh holdout from base names never used in ANY dataset, whatever their hash bucket "
                         "(the test bucket's English names are exhausted after test3); still unseen data: "
                         "calibration used only the calibration split's cards")
    a = ap.parse_args()
    target = B / (f"dataset_{a.holdout_name}.json" if a.fresh_holdout else "dataset.json")
    if target.exists() and not a.force:
        raise SystemExit(f"{target} exists; refusing to overwrite a benchmark dataset (use --force deliberately)")
    used_names = set()
    if a.fresh_holdout:
        for f in B.glob("dataset*.json"):   # every base name used in any earlier set
            used_names |= {norm_name(d["name"]) for d in json.loads(f.read_text())}
    scale = a.english / sum(QUOTA.values())
    rnd = random.Random(a.seed)
    con = sqlite3.connect(ROOT / "data" / "catalog.db")
    con.row_factory = sqlite3.Row
    by_group = defaultdict(list)
    for r in con.execute("SELECT * FROM products WHERE category=3"):
        by_group[r["group_id"]].append(r)
    index = defaultdict(set)   # number_left -> groups
    for g, rows in by_group.items():
        for r in rows:
            index[r["number_left"]].add(g)
    group_name = {g: rows[0]["set_name"] for g, rows in by_group.items()}

    client = httpx.Client(headers=UA, timeout=60, follow_redirects=True)
    sets = json.loads(get(client, f"{GH}/sets/en.json", B / "meta" / "sets.json"))
    stats = Counter()
    pool = defaultdict(list)
    mapping = {}
    for s in sets:
        cards = json.loads(get(client, f"{GH}/cards/en/{s['id']}.json", B / "meta" / "cards" / f"{s['id']}.json"))
        votes = Counter()
        for c in cards:
            left = norm_number_part(c["number"])
            for g in index.get(left, ()):
                if any(r["number_left"] == left and name_similarity(c["name"], r["name"]) >= 0.86 for r in by_group[g]):
                    votes[g] += 1
        if not votes:
            stats["sets unmapped"] += 1
            continue
        g, n = votes.most_common(1)[0]
        if n < max(8, 0.6 * len(cards)):
            stats["sets unmapped"] += 1
            continue
        mapping[s["id"]] = {"group_id": g, "group": group_name[g], "overlap": round(n / len(cards), 2)}
        for c in cards:
            left = norm_number_part(c["number"])
            hits = [r for r in by_group[g] if r["number_left"] == left and name_similarity(c["name"], r["name"]) >= 0.86]
            if len(hits) != 1:
                stats["cards excluded: ambiguous or missing truth"] += 1
                continue
            r = hits[0]
            if a.fresh_holdout and ((split_of(r["name"]) != "test" and not a.any_bucket) or norm_name(r["name"]) in used_names):
                continue
            pool[s["series"]].append({
                "id": c["id"], "source": "pokemontcg", "independent": True, "product_id": r["product_id"],
                "name": r["name"], "set": r["set_name"], "number": r["number"], "language": "English",
                "series": s["series"], "rarity": c.get("rarity", ""), "supertype": c.get("supertype", ""),
                "url": c["images"]["large"], "split": a.holdout_name if a.fresh_holdout else split_of(r["name"])})
    (B / "meta" / "set_mapping.json").write_text(json.dumps(mapping, indent=1))

    chosen = []
    for series, items in pool.items():
        k = int(round(QUOTA.get(series, 20) * scale))
        # stratify inside the series by supertype/rarity bucket
        buckets = defaultdict(list)
        for it in items:
            rar = it["rarity"].lower()
            b = ("energy" if it["supertype"] == "Energy" else "trainer" if it["supertype"] == "Trainer" else
                 "special" if any(x in rar for x in ("secret", "ultra", "illustration", "hyper", "rainbow", "full", "vmax", "vstar", " ex", " gx", "amazing", "radiant", "shiny")) else
                 "holo" if "holo" in rar else "promo" if "promo" in rar else "common")
            buckets[b].append(it)
        order = list(buckets)
        while k > 0 and any(buckets.values()):
            for b in order:
                if buckets[b] and k > 0:
                    chosen.append(buckets[b].pop(rnd.randrange(len(buckets[b]))))
                    k -= 1
    # Japanese, same-source
    jp = [dict(r) for r in con.execute("SELECT * FROM products WHERE category=85 AND image_url != '' AND number_total IS NOT NULL")]
    rnd.shuffle(jp)
    if a.fresh_holdout:
        jp = [r for r in jp if (split_of(r["name"]) == "test" or a.any_bucket) and norm_name(r["name"]) not in used_names]
    for r in jp[: a.japanese]:
        chosen.append({"id": f"tcg-{r['product_id']}", "source": "tcgplayer", "independent": False,
                       "product_id": r["product_id"], "name": r["name"], "set": r["set_name"], "number": r["number"],
                       "language": "Japanese", "series": "Japanese", "rarity": r["rarity"] or "", "supertype": r["card_type"] or "",
                       "url": r["image_url"].replace("_200w", "_in_1000x1000"),
                       "split": a.holdout_name if a.fresh_holdout else split_of(r["name"])})

    out = []
    for i, it in enumerate(chosen):
        raw = B / "raw" / f"{it['id']}{'.png' if it['source'] == 'pokemontcg' else '.jpg'}"
        try:
            get(client, it["url"], raw)
            card = load_card(raw)
            clean = B / "clean" / f"{it['id']}.jpg"
            if not clean.exists():
                clean.parent.mkdir(parents=True, exist_ok=True)
                scale_h = min(1.0, 1000 / card.shape[0])
                cv2.imwrite(str(clean), cv2.resize(card, None, fx=scale_h, fy=scale_h, interpolation=cv2.INTER_AREA),
                            [cv2.IMWRITE_JPEG_QUALITY, 92])
            sim = B / "sim" / f"{it['id']}.jpg"
            if not sim.exists():
                sim.parent.mkdir(parents=True, exist_ok=True)
                cv2.imwrite(str(sim), simulate(card, seed=(50000 + 100000 * (a.holdout_name != "test2") if a.fresh_holdout else 1000) + i), [cv2.IMWRITE_JPEG_QUALITY, 95])
            raw.unlink()     # keep only the derived clean/sim JPEGs
            out.append({**it, "clean": str(clean.relative_to(B)), "sim": str(sim.relative_to(B))})
        except Exception as e:
            stats[f"download/convert failed: {type(e).__name__}"] += 1
        if i % 100 == 0:
            print(f"{i}/{len(chosen)}", flush=True)
    (B / (f"dataset_{a.holdout_name}.json" if a.fresh_holdout else "dataset.json")).write_text(json.dumps(out, indent=1))
    print("cards:", len(out), "| splits:", Counter(o["split"] for o in out), "| series:", Counter(o["series"] for o in out))
    print("sets mapped:", len(mapping), "|", dict(stats))


if __name__ == "__main__":
    main()
