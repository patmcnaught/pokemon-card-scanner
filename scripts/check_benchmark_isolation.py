#!/usr/bin/env python3
"""Verify benchmark isolation and write a manifest of dataset hashes (data/benchmark2/MANIFEST.json)."""
import hashlib, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.services.catalog_index import norm_name
B = ROOT / "data/benchmark2"
sets = {}
for d in json.loads((B / "dataset.json").read_text()):
    sets.setdefault(d["split"], []).append(d)
for f in sorted(B.glob("dataset_test*.json")):
    sets[f.stem.replace("dataset_", "")] = json.loads(f.read_text())
names = {k: {norm_name(d["name"]) for d in v} for k, v in sets.items()}
prods = {k: {d["product_id"] for d in v} for k, v in sets.items()}
problems = []
keys = list(sets)
for i, a in enumerate(keys):
    for b in keys[i + 1:]:
        if names[a] & names[b]:
            problems.append(f"{a} and {b} share {len(names[a] & names[b])} base names")
        if prods[a] & prods[b]:
            problems.append(f"{a} and {b} share {len(prods[a] & prods[b])} products")
manifest = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(B.glob("dataset*.json"))}
manifest["_sizes"] = {k: len(v) for k, v in sets.items()}
manifest["_problems"] = problems
(B / "MANIFEST.json").write_text(json.dumps(manifest, indent=1))
print("sets:", manifest["_sizes"])
print("isolation:", "OK (no shared base names or products)" if not problems else problems)
