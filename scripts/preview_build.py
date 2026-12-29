#!/usr/bin/env python3
"""
Build the isolated preview instance from the private physical scanner batches.

Everything goes under the preview folder (default ~/pcs-private/preview, outside Git):
  scanner.db            preview inventory (never the production database)
  data/                 derivatives, back library, link to the catalog, thresholds
  batches/<batch>/      copies of the scanner batches (the originals stay read-only)
  preview.env           settings for deploy/preview/run.sh (created once, with a random
                        APP_TOKEN; edit to change networks or port)

Each batch goes through the production pipeline exactly as an unattended scan would:
ingest (checksums, pairing), identification (mode below), pricing, local draft, image
derivatives. No eBay calls.

  python scripts/preview_build.py                 # all batches in ~/pcs-private/physical
  python scripts/preview_build.py --force         # rebuild (the old database is kept as .bak)
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = Path(os.getenv("PHYSICAL_PRIVATE_DIR", str(Path.home() / "pcs-private")))


def write_env(dest: Path, port: int) -> Path:
    env = dest / "preview.env"
    if env.exists():
        return env
    env.write_text("\n".join([
        "# Preview instance (private). deploy/preview/run.sh reads this file.",
        f"SCANNER_DB_PATH={dest / 'scanner.db'}",
        f"APP_DATA_DIR={dest / 'data'}",
        f"DATA_DIR={dest / 'data'}",
        f"BACK_TEMPLATES_DIR={PRIVATE / 'back_templates'}",
        f"STAMP_TEMPLATES_DIR={PRIVATE / 'stamp_templates'}",
        "ALLOWED_NETWORKS=127.0.0.0/8,::1/128,192.168.1.0/24",
        f"APP_TOKEN={secrets.token_urlsafe(18)}",
        "HOST=0.0.0.0",
        f"PORT={port}",
        "PROCESSING_ENABLED=true",
        "PROCESSING_MODE=balanced",
        "WATCHER_ENABLED=false",
        "NAS_SCAN_PATH=/nonexistent",
        "CATALOG_IMAGES_OFFLINE=1",
        "EBAY_ENV=sandbox",
        "OLLAMA_NUM_CTX=8192",
        "",
    ]))
    env.chmod(0o600)
    return env


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", default=str(PRIVATE / "preview"))
    ap.add_argument("--mode", default="balanced", choices=["fast", "balanced", "thorough"])
    ap.add_argument("--port", type=int, default=8420)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    dest = Path(a.dest).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    db_path = dest / "scanner.db"
    if db_path.exists():
        if not a.force:
            raise SystemExit(f"{db_path} exists; use --force to rebuild (the old one is kept as .bak)")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        db_path.rename(dest / f"scanner.db.{stamp}.bak")
        for d in ("batches", "data"):
            if (dest / d).exists():
                (dest / d).rename(dest / f"{d}.{stamp}.bak")
    data = dest / "data"
    data.mkdir(parents=True, exist_ok=True)
    if not (data / "catalog.db").exists():
        (data / "catalog.db").symlink_to(ROOT / "data" / "catalog.db")
    if (ROOT / "data" / "recognizer_thresholds.json").exists():
        shutil.copy(ROOT / "data" / "recognizer_thresholds.json", data / "recognizer_thresholds.json")
    env = write_env(dest, a.port)

    os.environ.update({"DATA_DIR": str(data), "BACK_TEMPLATES_DIR": str(PRIVATE / "back_templates"),
                       "STAMP_TEMPLATES_DIR": str(PRIVATE / "stamp_templates"), "OLLAMA_NUM_CTX": "8192",
                       "EBAY_ENV": "sandbox"})
    sys.path.insert(0, str(ROOT))
    from app.services import collection_profile, ocr
    from app.services.card_visual import default_library
    from app.services.catalog_index import CatalogIndex
    from app.services.database import DatabaseService
    from app.services.local_vision import OllamaVisionIdentifier
    from app.services.processing import Processing
    from app.services.recognizer import Config, Recognizer, Thresholds

    from app.services.visual_match import VisualMatcher

    class NoQueue:
        def enqueue(self, *a, **k):
            pass

    th_file = data / "recognizer_thresholds.json"
    th = Thresholds(**json.loads(th_file.read_text())) if th_file.exists() else Thresholds()
    cat = CatalogIndex(data / "catalog.db")
    db = DatabaseService(db_path)
    pipe = Recognizer(cat, ocr=ocr.read_lines, visual=VisualMatcher(), llm=OllamaVisionIdentifier(),
                      derivatives_dir=data / "derivatives", config=Config(thresholds=th),
                      escalate=OllamaVisionIdentifier(model=os.getenv("ESCALATE_MODEL", "qwen3-vl:32b"), timeout=600),
                      profile=collection_profile.load(db))
    pipe.mode = a.mode
    proc = Processing(db, NoQueue(), pipe, cat, None, data, None, default_library())
    batches = sorted(p.parent for p in (PRIVATE / "physical").glob("batch-*/manifest.json"))
    t0 = time.time()
    for src in batches:
        dst = dest / "batches" / src.name
        shutil.copytree(src, dst)
        for f in dst.iterdir():
            f.chmod(0o644)
        res = proc.ingest(str(dst))
        print(src.name, res)
        for c in db.get_session(src.name).cards:
            if c.pair_status in ("quarantined", "missing") or not c.path:
                print("   ", c.id, c.pair_status, c.error)
                continue
            r = proc.identify(c.id)
            proc.price(c.id)
            d = proc.draft(c.id)
            route = (db.get_card(c.id).details or {}).get("route") or {}
            cond = proc.condition(c.id) if route.get("condition_required") else {"skipped": f"route {route.get('route')}"}
            print("   ", c.id, r.get("status"), r.get("product"), route.get("route"), cond,
                  "draft ready" if d.get("ready") else d.get("problems"))
    print(f"preview built in {time.time() - t0:.0f} s: {db_path}\nsettings: {env}")


if __name__ == "__main__":
    main()
