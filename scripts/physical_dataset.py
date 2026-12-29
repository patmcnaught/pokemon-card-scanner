#!/usr/bin/env python3
"""
Turn real fi-7160 scans plus a hand-made truth CSV into a benchmark dataset, so
physical validation uses the same harness and metrics as the catalog benchmarks.

CSV columns (header required):
  file        front image path (absolute, or relative to the CSV)
  product_id  TCGplayer productId of the true product (blank = not in catalog)
  printing    true printing, e.g. Normal / Holofoil / Reverse Holofoil (optional)
  dpi         300 or 600 (optional)
  notes       free text, e.g. "duplicate copy", "missing back test" (optional)

  python scripts/physical_dataset.py truth.csv --name physical1
  python scripts/benchmark_v2.py run --configs r-vis-llm-esc --split physical1 --variant clean

Writes data/benchmark2/dataset_physical1.json (refuses to overwrite). Scans stay
where they are; nothing is copied or committed.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
B = ROOT / "data" / "benchmark2"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("--name", required=True, help="dataset name, e.g. physical1")
    a = ap.parse_args()
    from app.services.catalog_index import CatalogIndex
    cat = CatalogIndex(ROOT / "data" / "catalog.db")
    dest = B / f"dataset_{a.name}.json"
    if dest.exists():
        raise SystemExit(f"{dest} exists; refusing to overwrite a benchmark dataset")
    base = Path(a.csv).resolve().parent
    out, problems = [], []
    with open(a.csv, newline="") as f:
        for i, row in enumerate(csv.DictReader(f)):
            p = Path(row["file"])
            p = p if p.is_absolute() else base / p
            if not p.exists():
                problems.append(f"row {i + 2}: missing file {p}")
                continue
            pid = int(row["product_id"]) if (row.get("product_id") or "").strip() else None
            prod = cat.get(pid) if pid else None
            if pid and not prod:
                problems.append(f"row {i + 2}: unknown product_id {pid}")
                continue
            if prod and row.get("printing") and row["printing"] not in prod.printings:
                problems.append(f"row {i + 2}: printing {row['printing']!r} not in {list(prod.printings)}")
            out.append({"id": f"{a.name}-{i:04d}", "source": "fi-7160", "independent": True, "product_id": pid,
                        "name": prod.name if prod else "", "set": prod.set_name if prod else "",
                        "number": prod.number if prod else "", "language": prod.language if prod else "",
                        "series": "physical", "split": a.name, "printing": row.get("printing") or None,
                        "dpi": row.get("dpi") or None, "notes": row.get("notes") or "",
                        "clean": str(p), "sim": str(p)})
    for msg in problems:
        print("WARN", msg)
    B.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=1))
    print(f"{len(out)} cards -> {dest}")


if __name__ == "__main__":
    main()
