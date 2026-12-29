#!/usr/bin/env python3
"""
Why did cards go to review? Buckets for a benchmark_v2 result file, plus the
question a reviewer would get (finish / edition / candidates / search) and
what a person would need per 1,000 cards. Reads result files only.

  python scripts/review_buckets.py data/benchmark2/results/<run>.json [...]
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

STAMPED = re.compile(r"(?i)league|championship|prize pack|battle academy|prerelease|staff|pokemon center|stamp|"
                     r"trick or trade|holiday calendar|deck exclusive|blister exclusive|miscellaneous")


def bucket(r: dict, cat) -> str:
    sig = r.get("signals") or {}
    if r["outcome"] != "review":
        return "accepted"
    if not r["in_candidates"]:
        if not r.get("base_ok"):
            return "retrieval: number/name not read"
        return "retrieval: true product not among candidates"
    ids = set(sig.get("numbered", []) + sig.get("corrected", []) + sig.get("named", []) + sig.get("jp_numbered", []))
    prods = [cat.get(i) for i in ids if cat.get(i)]
    truth = cat.get(r["product_id"])
    if truth and truth.language == "Japanese":
        return "Japanese: visual does not confirm one candidate"
    if truth and re.search(r"(?i)energy", truth.name) and len(prods) > 3:
        return "basic/special energy: many identical printings"
    if any(STAMPED.search(p.set_name + " " + p.name) for p in prods):
        return "stamped / promo variant among candidates"
    if len(prods) > 1:
        return "reprints with the same number and name (visual not decisive)"
    if not sig.get("numbered") and (sig.get("named") or sig.get("corrected")):
        return "number not read: name-only or corrected-number pool"
    return "other"


def question(r: dict) -> str:
    if r["outcome"] == "review":
        return "candidates" if r["in_candidates"] else "search"
    needs = r.get("needs") or []
    if "printing" in needs:
        return "edition"
    if "finish" in needs or not r.get("printing_known"):
        return "finish"
    return "none"


def deferred(r: dict, cat) -> bool:
    """Same rule as review.finish_deferred, from the catalog prices of the true product."""
    from app.services.pricing import suggest
    p = cat.get(r["product_id"])
    prices = [v.get("market") for v in (p.printings if p else {}).values()]
    return bool(prices) and None not in prices and (suggest(max(prices), None, False)["expected_net"] or 0) < 1.0


def main(files):
    from app.services.catalog_index import CatalogIndex
    cat = CatalogIndex(ROOT / "data" / "catalog.db")
    for f in files:
        rows = json.loads(Path(f).read_text())["rows"]
        n = len(rows)
        b = Counter(bucket(r, cat) for r in rows)
        q = Counter(question(r) for r in rows)
        q["finish (deferred: lot/bulk)"] = sum(question(r) == "finish" and r["outcome"] == "correct" and deferred(r, cat)
                                               for r in rows)
        print(f"\n## {Path(f).name} (n={n})")
        print("| Review cause | Cards | Share of all cards |\n|---|---|---|")
        for k, v in b.most_common():
            if k != "accepted":
                print(f"| {k} | {v} | {100 * v / n:.1f}% |")
        print("\n| Reviewer question (identification only; condition always needed) | Cards | Per 1,000 cards |\n|---|---|---|")
        for k in ("none", "finish", "finish (deferred: lot/bulk)", "edition", "candidates", "search"):
            print(f"| {k} | {q[k]} | {round(1000 * q[k] / n)} |")


if __name__ == "__main__":
    main(sys.argv[1:])
