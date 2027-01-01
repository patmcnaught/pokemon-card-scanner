#!/usr/bin/env python3
"""
Collection scale benchmark (milestone 11): synthetic inventories of N cards served by an isolated
scratch server (no scanner, no language models, no processing of images), timing the pages'
API calls, startup and memory.

  python scripts/scale_bench.py --sizes 1000,10000,50000,100000 [--out ~/pcs-private/m11-scale] [--port 9031]
  python scripts/scale_bench.py --only-generate --sizes 10000

Cards use real catalog products (with duplicates), statuses and details shaped like processed
cards (identification, candidates, printing, route, condition, perceptual hash); no images, so
thumbnail timing uses one real-size image per request (what a browser asks for per visible row).
Results: <out>/scale-<commit>.json. Private: outside Git.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = Path("~/pcs-private/m11-scale").expanduser()


def generate(db_path: Path, n: int, seed: int = 11):
    from app.models import Card, CardStatus, Session
    from app.models.card import Condition
    from app.routers.pipeline import _apply_identity
    from app.services import collection_profile as cp
    from app.services.catalog_index import CatalogIndex
    from app.services.database import DatabaseService
    from app.services.routing import RoutingRules, route
    rng = random.Random(seed)
    cat = CatalogIndex(ROOT / "data" / "catalog.db")
    con = sqlite3.connect(ROOT / "data" / "catalog.db")
    pool = [r[0] for r in con.execute("SELECT product_id FROM products WHERE category=3 ORDER BY product_id")]
    rng.shuffle(pool)
    pool = pool[:max(50, n // 3)]                 # about three copies per product on average: duplicates
    if db_path.exists():
        db_path.unlink()
    db = DatabaseService(db_path)
    rules, profile = RoutingRules(), cp.CollectionProfile()
    per_batch = 500
    made = 0
    b = 0
    conds = list(Condition)
    t0 = time.time()
    while made < n:
        b += 1
        bid = f"batch-sim-{b:05d}"
        cards = []
        for k in range(min(per_batch, n - made)):
            seq = k
            box, rem = divmod(made, 2000)
            row, pos = divmod(rem, 100)
            r = rng.random()
            pid = rng.choice(pool)
            p = cat.get(pid)
            c = Card(id=f"{bid}-{seq:04d}", filename=f"{bid}-{seq:04d}.png", path="", status=CardStatus.REVIEW,
                     batch_id=bid, scan_seq=seq, sku=f"PKM-SIM-{made + 1:07d}", box=box + 1, row=row + 1, position=pos + 1,
                     divider=1, back_path="", pair_status="paired",
                     details={"phash": format(rng.getrandbits(64), "016x"), "id_version": "recognizer-v1",
                              "id_evidence": ["ocr: number read", "visual: top candidate"], "id_readers": ["ocr", "visual"],
                              "candidates": [{"product_id": x, "name": "c", "set": "s", "number": "1"} for x in rng.sample(pool, 3)]})
            if r < 0.78 and p is not None:
                printing = rng.choice(list(p.printings)) if (p.printings and rng.random() < 0.8) else None
                c.details["needs"] = [] if printing else ["finish"]
                _apply_identity(c, p, printing)
                c.status = CardStatus.MATCHED
                if rng.random() < 0.35:
                    c.condition = rng.choice(conds)
                    c.details = {**c.details, "condition_reviewed": True}
                if rng.random() < 0.2:
                    c.details = {**c.details, "identity_confirmed": True}
                c.details = {**c.details, "route": route(c, p, rules, profile, cat)}
            elif r < 0.97:
                c.details["needs"] = ["product"]
                c.details["base_identity"] = {"name": p.name.split(" - ")[0] if p else None, "number": p.number if p else None}
            else:
                c.status = CardStatus.QUARANTINED
                c.error = "pairing uncertain"
            cards.append(c)
            made += 1
        db.create_session(Session(id=bid, folder=f"/sim/{bid}", cards=cards))
    return {"cards": n, "products_pool": len(pool), "seconds": round(time.time() - t0, 1),
            "db_mb": round(db_path.stat().st_size / 1e6, 1)}


def _rss_mb(pid: int) -> float:
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return round(int(out or 0) / 1024, 1)


def bench_server(data_dir: Path, db_path: Path, port: int, thumb: Path) -> dict:
    import httpx
    import shutil
    if not (data_dir / "catalog.db").exists():       # the app reads the catalog from its data folder
        shutil.copy2(ROOT / "data" / "catalog.db", data_dir / "catalog.db")
    env = {**os.environ, "APP_DATA_DIR": str(data_dir), "SCANNER_DB_PATH": str(db_path), "PORT": str(port),
           "LOCAL_VISION_ENABLED": "false", "CLOUD_AI_ENABLED": "false", "AUTO_TRANSFER": "false",
           "PROCESSING_ENABLED": "true", "ESCALATE_MODEL": "", "SCAN_DIR": str(data_dir / "scans"),
           "ALLOWED_NETWORKS": "127.0.0.1/32", "SCANNER_TOKEN": ""}
    env.pop("SCANNER_TOKEN")
    t0 = time.time()
    proc = subprocess.Popen([str(ROOT / ".venv" / "bin" / "python"), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                             "--port", str(port), "--log-level", "warning"], cwd=str(ROOT), env=env,
                            stdout=subprocess.DEVNULL, stderr=open(data_dir / "server.log", "w"))
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(600):
            try:
                if httpx.get(base + "/api/settings/processing", timeout=60).status_code < 500:
                    break
            except Exception:
                time.sleep(0.2)
        startup = round(time.time() - t0, 2)
        rss_start = _rss_mb(proc.pid)
        cl = httpx.Client(base_url=base, timeout=600)

        def t(path, reps=3):
            times, size, code = [], 0, None
            for _ in range(reps):
                s = time.time()
                r = cl.get(path)
                times.append(time.time() - s)
                size, code = len(r.content), r.status_code
            return {"first_s": round(times[0], 3), "warm_s": round(min(times[1:] or times), 3), "bytes": size, "status": code}
        res = {"startup_s": startup, "rss_start_mb": rss_start}
        res["dashboard"] = t("/api/dashboard")
        res["valuation_summary"] = t("/api/inventory/valuation")
        res["analytics"] = t("/api/analytics/collection")
        res["analytics_drill"] = t("/api/analytics/cards?key=all&limit=100")
        res["inventory_search_all"] = t("/api/inventory/search?q=&limit=200")
        res["inventory_search_q"] = t("/api/inventory/search?q=pikachu&limit=200")
        res["inventory_page"] = t("/api/inventory/page?limit=100&offset=0")
        res["inventory_page_q"] = t("/api/inventory/page?q=pikachu&limit=100")
        res["review_queue"] = t("/api/review/queue?queue=actionable&limit=200")
        res["grading_candidates"] = t("/api/grading/candidates?limit=200")
        if thumb:
            res["thumbnail"] = t(f"/api/calscan/cards/none/image/front", reps=1)   # 404 path cost (no images)
        # a card changes (as when a batch is being processed): the next overview and queue requests
        con = sqlite3.connect(str(db_path), timeout=30)
        con.execute("UPDATE cards SET details = json_set(details, '$.bench_touch', ?) WHERE rowid = 1", (time.time(),))
        con.commit()
        con.close()
        time.sleep(6)          # past the 5 s overview window
        res["dashboard_after_change"] = t("/api/dashboard", reps=1)
        res["review_queue_after_change"] = t("/api/review/queue?queue=actionable&limit=200", reps=1)
        time.sleep(1)
        res["rss_after_mb"] = _rss_mb(proc.pid)
        return res
    finally:
        proc.terminate()
        try:
            proc.wait(20)
        except Exception:
            proc.kill()


def duplicate_timing(db_path: Path) -> dict:
    from app.services.database import DatabaseService
    from app.services.review import duplicate_map
    db = DatabaseService(db_path)
    t0 = time.time()
    cards = db.get_all_cards(limit=10 ** 9)
    load = time.time() - t0
    t0 = time.time()
    dups = duplicate_map(cards)
    return {"load_all_cards_s": round(load, 2), "duplicate_map_s": round(time.time() - t0, 2), "cards_with_duplicates": len(dups)}


def queue_timing(tmp: Path, n: int) -> dict:
    """Background queue: enqueue n jobs (duplicates are merged), then claim and complete 2,000."""
    from app.services.jobs import JobQueue
    f = tmp / "jobs-bench.db"
    if f.exists():
        f.unlink()
    q = JobQueue(f)
    t0 = time.time()
    for i in range(n):
        q.enqueue("price", f"card-{i}")
    enq = time.time() - t0
    t0 = time.time()
    done = 0
    while done < min(n, 2000):
        j = q.claim(["price"])
        if not j:
            break
        q.complete(j, {})
        done += 1
    per = (time.time() - t0) / max(1, done)
    t0 = time.time()
    st = q.stats()
    return {"enqueue": n, "enqueue_s": round(enq, 2), "claim_complete_ms": round(per * 1000, 2),
            "stats_s": round(time.time() - t0, 3), "queued_left": st.get("queued") if isinstance(st, dict) else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="1000,10000,50000,100000")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--port", type=int, default=9031)
    ap.add_argument("--only-generate", action="store_true")
    ap.add_argument("--label", default="")
    a = ap.parse_args()
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    commit = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    dirty = bool(subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=no"],
                                capture_output=True, text=True).stdout.strip())
    results = {"commit": commit + ("-dirty" if dirty else ""), "time": time.strftime("%Y-%m-%dT%H:%M:%S"), "sizes": {}}
    for n in [int(x) for x in a.sizes.split(",")]:
        d = out / f"n{n}"
        (d / "scans").mkdir(parents=True, exist_ok=True)
        db = d / "scanner.db"
        if not db.exists() or a.only_generate:
            print("generate", n, generate(db, n), flush=True)
        if a.only_generate:
            continue
        r = {"duplicates": duplicate_timing(db), "queue": queue_timing(d, n)}
        r.update(bench_server(d, db, a.port, thumb=False))
        results["sizes"][n] = r
        print(n, json.dumps(r), flush=True)
    if not a.only_generate:
        name = f"scale-{commit}{('-' + a.label) if a.label else ''}.json"
        (out / name).write_text(json.dumps(results, indent=1))
        print("wrote", out / name)


if __name__ == "__main__":
    main()
