#!/usr/bin/env python3
"""
Replay the private correction dataset against the current (or another) recognizer.

  python scripts/correction_replay.py --db COPY_OF_scanner.db [--mode fast|balanced|thorough]
        [--status recorded,verified,development] [--json OUT]

Use a copy of the scanner database (sqlite3 DB ".backup COPY"): replay adds one result row per
example to that database and changes nothing else. Scans are read from their recorded paths and
checked against the recorded SHA-256 first. Results are compared per algorithm version, so an
improvement can be measured before anyone approves changing production behaviour.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--mode", default="fast", choices=("fast", "balanced", "thorough"))
    ap.add_argument("--status", default="recorded,verified,development")
    ap.add_argument("--config", default="r-vis", help="benchmark_v2 configuration (r-vis: no language model)")
    ap.add_argument("--json")
    a = ap.parse_args()
    from benchmark_v2 import make
    from app.services.catalog_index import CatalogIndex
    from app.services.learning import Learning
    from app.services import recognizer
    rec = make(a.config, CatalogIndex(ROOT / "data" / "catalog.db"))
    rec.mode = a.mode
    rec.version = f"{recognizer.VERSION}+{a.config}"
    out = Learning(a.db).replay(rec, mode=a.mode, statuses=tuple(a.status.split(",")))
    print(json.dumps({k: v for k, v in out.items() if k != "results"}, indent=1))
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
