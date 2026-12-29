#!/usr/bin/env python3
"""
Build app/resources/set_codes.json: printed set code -> catalog sets, validated by OCR.

For every catalog set abbreviation, high-resolution benchmark images of that set (local,
gitignored) are OCR'd in the bottom strip and the printed "<CODE> <LANG>" is compared with
the catalog abbreviation. Status per (code, set): "verified" (printed code seen and equal),
"conflict" (a different code printed on that set's cards), "catalog" (no image to check;
older sets print no code at all). The file holds codes and set names only, no images.

  python scripts/set_codes.py            # writes app/resources/set_codes.json and prints a summary

Physically verified codes: when the private fixtures are present (PHYSICAL_FIXTURES_DIR,
default ~/pcs-private/physical), each owner-confirmed front with a printed code marks that
(code, set) "verified_physical". Only the code-to-set mapping is recorded, never a card.
"""

from __future__ import annotations

import collections
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.services import ocr  # noqa: E402
from app.services.catalog_index import CatalogIndex  # noqa: E402
from app.services.set_codes import MAP_FILE, SETCODE_RE, build_from_catalog  # noqa: E402

B = ROOT / "data" / "benchmark2"


def printed_codes(img_path: Path, tmp: Path) -> list[str]:
    img = cv2.imread(str(img_path))
    if img is None:
        return []
    h = img.shape[0]
    strip = cv2.resize(img[int(h * 0.86):], None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
    p = tmp / "strip.png"
    cv2.imwrite(str(p), strip)
    return [m.group(1) for l in ocr.read_lines(p) for m in SETCODE_RE.finditer(l.text)]


def main():
    cat = CatalogIndex(ROOT / "data" / "catalog.db")
    codes = build_from_catalog(cat)
    items = []
    for f in sorted(B.glob("dataset*.json")):
        items += json.loads(f.read_text())
    by_set = collections.defaultdict(list)
    for it in items:
        if it.get("product_id") and it.get("clean"):
            by_set[it["set"]].append(it)
    seen = collections.defaultdict(collections.Counter)
    checked = collections.Counter()
    wanted = {e["set"] for v in codes.values() for e in v}
    with tempfile.TemporaryDirectory() as td:
        for set_name in sorted(wanted & set(by_set)):
            for it in by_set[set_name][:4]:
                p = Path(it["clean"]); p = p if p.is_absolute() else B / p
                checked[set_name] += 1
                for c in printed_codes(p, Path(td)):
                    seen[set_name][c] += 1
    physical = collections.defaultdict(set)
    truth = Path(os.getenv("PHYSICAL_FIXTURES_DIR", str(Path.home() / "pcs-private" / "physical"))) / "truth.json"
    if truth.exists():
        for b in json.loads(truth.read_text())["batches"].values():
            for t in b["pages"].values():
                if t.get("product_id") and t.get("printed_code"):
                    prod = cat.get(int(t["product_id"]))
                    m = SETCODE_RE.search(t["printed_code"])
                    if prod and m:
                        physical[(m.group(1), prod.set_name)].add(t["printed_code"])
    conflicts = []
    for code, entries in codes.items():
        for e in entries:
            s = seen.get(e["set"], collections.Counter())
            e["checked_images"] = checked.get(e["set"], 0)
            e["printed_seen"] = dict(s)
            if (code, e["set"]) in physical:
                e["status"] = "verified_physical"
                e["physical_examples"] = len(physical[(code, e["set"])])
            elif s.get(code):
                e["status"] = "verified"
            elif s:
                e["status"] = "conflict"
                conflicts.append({"code": code, "set": e["set"], "printed": dict(s)})
    out = {"generated": str(date.today()), "source": "catalog set abbreviations, validated by OCR of benchmark images",
           "codes": dict(sorted(codes.items())), "conflicts": conflicts}
    MAP_FILE.parent.mkdir(parents=True, exist_ok=True)
    MAP_FILE.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    st = collections.Counter(e["status"] for v in codes.values() for e in v)
    shared = {k: [e["set"] for e in v] for k, v in codes.items() if len([e for e in v if e["language"] == "English"]) > 1}
    print(f"{len(codes)} codes, statuses {dict(st)}, {len(conflicts)} conflicts, {len(shared)} codes shared by several English sets")
    for c in conflicts[:15]:
        print("  conflict", c)


if __name__ == "__main__":
    main()
