#!/usr/bin/env python3
"""
Offline rehearsal of the 63-card physical calibration test (milestone 11).

  python scripts/calscan_sim.py build  [--out ~/pcs-private/m11-sim] [--variants 3]
  python scripts/calscan_sim.py trials [--out ...] [--n 100] [--seed 1] [--no-surface]

Physical cards (63 in the stack, plus 4 extra cards that can be inserted in a repeat scan):
- 22 existing: the inventory records are the real 2026-12-29 scans (batch 165012); the stack's
  observations are augmented copies of the *other* real scan of the same physical card (batch
  141349), so inventory-vs-stack comparisons are genuine rescans (independent physical evidence).
- 10 real unseen cards (batch 113415, never in inventory).
- 31 synthetic unseen cards drawn from catalog reference images with a random miscut, among
  them 6 further copies of inventory products (the hard case: same product, different physical
  copy) and 2 products present twice in the stack. Their backs are one real back with its fine
  detail blurred away plus synthetic per-copy detail: their surface evidence is SYNTHETIC.
- 4 synthetic insert cards (only for repeat scans with added cards).

Every observation is processed like a calibration card (recognizer in fast mode, centering-v2,
perceptual hash), once per variant; trials then sample orders, variants and scenarios and run
the real reconciliation (calscan.reconcile_items). Repeat-scan observations of one card are
augmentations of the same underlying scan (optimistic for run 1 vs run 2 matching; the
inventory comparison is genuine). Nothing here touches a database, inventory or the scanner.
Private: output stays outside Git.
"""

from __future__ import annotations

import argparse
import glob
import json
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = Path("~/pcs-private/m11-sim").expanduser()
INV_BATCH = Path("~/pcs-private/scanner-link-test/data/scans/batch-20261229-165012").expanduser()
STACK_BATCH = Path("~/pcs-private/archive-8421-20261229/archive/scans/batch-20261229-141349").expanduser()
UNSEEN_BATCH = Path("~/pcs-private/physical/batch-20261229-113415").expanduser()
TRUTH = Path("~/pcs-private/m8-physical-regression/truth/truth.json").expanduser()
DPI = 600
PPM = DPI / 25.4
COPIES_OF_INVENTORY = (685510, 712934, 696687, 713288, 271837, 696683)


def _sides(folder: Path, pos: int):
    import cv2
    ps = sorted(glob.glob(f"{folder}/*-s{pos:04d}-p*.png"))
    im = [cv2.imread(p) for p in ps]
    blue = [float(((i[..., 0].astype(int) - i[..., 2].astype(int)) > 40).mean()) for i in im]
    return (ps[0], ps[1]) if blue[0] < blue[1] else (ps[1], ps[0])


# ------------------------------------------------------------------ synthetic physical cards

def _rounded_on_page(card, rng, bg=10, margin_mm=6.0):
    import cv2
    import numpy as np
    ch, cw = card.shape[:2]
    m = int(margin_mm * PPM)
    page = np.full((ch + 2 * m, cw + 2 * m, 3), bg, np.uint8)
    mask = np.zeros((ch, cw), np.uint8)
    rad = int(3.2 * PPM)
    cv2.rectangle(mask, (rad, 0), (cw - rad, ch), 255, -1)
    cv2.rectangle(mask, (0, rad), (cw, ch - rad), 255, -1)
    for cx, cy in ((rad, rad), (cw - rad, rad), (rad, ch - rad), (cw - rad, ch - rad)):
        cv2.circle(mask, (cx, cy), rad, 255, -1)
    roi = page[m:m + ch, m:m + cw]
    roi[mask > 0] = card[mask > 0]
    return page


def _miscut(face, rng, sd_mm=0.45):
    """Cut a 63 x 88 mm card from a printed face (edges extended), shifted like a real miscut."""
    import cv2
    cw, ch = int(round(63 * PPM)), int(round(88 * PPM))
    big = cv2.resize(face, (cw, ch), interpolation=cv2.INTER_CUBIC)
    pad = int(3 * PPM)
    canvas = cv2.copyMakeBorder(big, pad, pad, pad, pad, cv2.BORDER_REPLICATE)
    dx, dy = (float(rng.normal(0, sd_mm)) * PPM for _ in range(2))
    dx, dy = max(-2.5 * PPM, min(2.5 * PPM, dx)), max(-2.5 * PPM, min(2.5 * PPM, dy))
    x0, y0 = int(round(pad + dx)), int(round(pad + dy))
    return canvas[y0:y0 + ch, x0:x0 + cw].copy(), (round(dx / PPM, 3), round(dy / PPM, 3))


def _synthetic_back(base_back, rng):
    import cv2
    import numpy as np
    smooth = cv2.GaussianBlur(base_back, (0, 0), 2.5)          # the real back's own detail removed
    card, shift = _miscut(smooth, rng)
    tex = cv2.GaussianBlur(rng.normal(0, 7, card.shape).astype(np.float32), (0, 0), 0.8)
    return np.clip(card.astype(np.float32) + tex, 0, 255).astype(np.uint8), shift


CATALOG_DIRS = (ROOT / "data" / "catalog_images", Path("~/pcs-private/scanner-link-test/data/catalog_images").expanduser())


def _catalog_image(pid: int):
    """Catalog reference image (read only; the live data folder holds the inventory products')."""
    for d in CATALOG_DIRS:
        for p in sorted(d.glob(f"{pid}_*.jpg")):
            return p
    raise FileNotFoundError(f"no catalog image for {pid}")


def _render_synthetic(pid: int, base_back, rng):
    import cv2
    face = cv2.imread(str(_catalog_image(pid)))
    front, fs = _miscut(face, rng)
    back, bs = _synthetic_back(base_back, rng)
    return _rounded_on_page(front, rng), _rounded_on_page(back, rng), {"front_shift_mm": fs, "back_shift_mm": bs}


# ------------------------------------------------------------------ scan augmentation

def augment(img, rng, flip: bool, exposure):
    import cv2
    import numpy as np
    h, w = img.shape[:2]
    bg = float(np.median(np.concatenate([img[:20, :20].ravel(), img[-20:, -20:].ravel()])))
    if flip:
        img = cv2.rotate(img, cv2.ROTATE_180)
    ang = float(rng.uniform(-0.8, 0.8))
    tx, ty = (float(rng.uniform(-2.0, 2.0)) * PPM for _ in range(2))
    M = cv2.getRotationMatrix2D((w / 2, h / 2), ang, 1.0)
    M[:, 2] += (tx, ty)
    out = cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_CUBIC, borderValue=(bg, bg, bg))
    t = [int(rng.uniform(0, 1.0) * PPM) for _ in range(4)]     # small crop differences
    out = out[t[0]:h - t[1], t[2]:w - t[3]]
    gain, gamma = exposure
    f = np.clip((out.astype(np.float32) / 255.0) ** gamma * gain, 0, 1) * 255
    s = float(rng.uniform(0, 1.0))
    if s > 0.2:
        f = cv2.GaussianBlur(f, (0, 0), s)
    f = f + rng.normal(0, float(rng.uniform(1, 4)), f.shape)
    return np.clip(f, 0, 255).astype(np.uint8), {"angle": round(ang, 2), "shift_mm": [round(tx / PPM, 2), round(ty / PPM, 2)],
                                                 "crop_px": t, "gain": round(gain, 3), "gamma": round(gamma, 3),
                                                 "blur": round(s, 2), "flip": flip}


# ------------------------------------------------------------------ build

def build(out: Path, variants: int, seed: int):
    import cv2
    import numpy as np
    from app.services import calscan, centering, print_layout
    from app.services.card_visual import crop_card
    from app.services.visual_match import phash
    sys.path.insert(0, str(ROOT / "scripts"))
    from benchmark_v2 import make
    from app.services.catalog_index import CatalogIndex
    out.mkdir(parents=True, exist_ok=True)
    (out / "img").mkdir(exist_ok=True)
    rng = np.random.default_rng(seed)
    truth = json.loads(TRUTH.read_text())["batches"]
    cat = CatalogIndex(ROOT / "data" / "catalog.db")
    pipe = make("r-vis", cat)
    pipe.mode = "fast"

    def feats(front, back, pid_hint=None, run_ident=True):
        t0 = time.time()
        ident = None
        pid = pid_hint
        if run_ident:
            r = pipe.identify(Path(front), key=Path(front).stem, dpi=DPI)
            p = r.product
            ident = {"status": r.status, "product": ({"product_id": p.product_id, "name": p.name, "set_name": p.set_name,
                                                      "number": p.number} if p else None)}
            pid = p.product_id if p else None
        cen = centering.measure_card(front, back, DPI, print_layout=print_layout.for_product(pid))
        img = cv2.imread(front)
        f = {"phash": format(phash(crop_card(img, DPI)), "016x"), **calscan.geometry(cen)}
        return ident, f, {"axes": calscan._axes(cen)}, round(time.time() - t0, 2)

    # inventory: the real batch 165012 scans
    inv = []
    for pos in range(1, 23):
        t = truth["batch-20261229-165012"]["positions"][str(pos)]
        fr, bk = _sides(INV_BATCH, pos)
        _, f, ax, sec = feats(fr, bk, t["product_id"], run_ident=False)
        p = cat.get(t["product_id"]) if t["product_id"] else None
        inv.append({"ref": f"inv:inv-{pos}", "physical": f"inv:inv-{pos}", "kind": "inventory", "card_id": f"inv-{pos}",
                    "sku": f"SIM-{pos:03d}", "path": fr, "back_path": bk, "dpi": DPI, "name": t["identity"],
                    "set": p.set_name if p else t["set"], "number": p.number if p else t["number"],
                    "product_id": t["product_id"], "slot": [1, 1, pos], "features": {**f, **ax}})
        print("inventory", pos, sec, flush=True)
    # physical cards in the stack
    phys = []
    for pos in range(1, 23):
        fr, bk = _sides(STACK_BATCH, pos)
        phys.append({"key": f"inv:inv-{pos}", "kind": "existing", "source": "real 141349", "front": fr, "back": bk,
                     "product_id": truth["batch-20261229-141349"]["positions"][str(pos)]["product_id"]})
    for pos in range(1, 11):
        fr, bk = _sides(UNSEEN_BATCH, pos)
        phys.append({"key": f"u:real-{pos}", "kind": "unseen", "source": "real 113415", "front": fr, "back": bk})
    base_back = cv2.imread(_sides(UNSEEN_BATCH, 1)[1])
    base_back = crop_card(base_back, DPI)
    have = {int(p.name.split("_")[0]) for p in (ROOT / "data" / "catalog_images").glob("*_400w.jpg")}
    import sqlite3
    con = sqlite3.connect(ROOT / "data" / "catalog.db")
    eng = [r[0] for r in con.execute("SELECT product_id FROM products WHERE category=3 AND number IS NOT NULL "
                                     "AND number != '' ORDER BY product_id") if r[0] in have]
    prng = random.Random(seed)
    others = prng.sample([p for p in eng if p not in COPIES_OF_INVENTORY], 27)
    synth = list(COPIES_OF_INVENTORY) + others[:23] + others[:2] + others[23:27]   # 6 + 23 + 2 duplicates + 4 inserts
    for n, pid in enumerate(synth, 1):
        f, b, info = _render_synthetic(pid, base_back, rng)
        fp, bp = out / "img" / f"syn-{n:02d}-front.png", out / "img" / f"syn-{n:02d}-back.png"
        cv2.imwrite(str(fp), f, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        cv2.imwrite(str(bp), b, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        kind = "insert" if n > 31 else "unseen"
        phys.append({"key": f"u:syn-{n}", "kind": kind, "source": "synthetic catalog-derived", "front": str(fp), "back": str(bp),
                     "product_id": pid, "copy_of_inventory_product": pid in COPIES_OF_INVENTORY, **info})
    # observations
    obs = defaultdict(list)
    for ph in phys:
        for v in range(variants):
            flip = bool(rng.random() < 0.15)
            expo = (float(rng.uniform(0.88, 1.12)), float(rng.uniform(0.9, 1.1)))
            paths = []
            augs = []
            for side in ("front", "back"):
                img, a = augment(cv2.imread(ph[side]), rng, flip, expo)
                p = out / "img" / f"{ph['key'].replace(':', '_')}-v{v}-{side}.png"
                cv2.imwrite(str(p), img, [cv2.IMWRITE_PNG_COMPRESSION, 1])
                paths.append(str(p))
                augs.append(a)
            ident, f, ax, sec = feats(paths[0], paths[1])
            obs[ph["key"]].append({"front": paths[0], "back": paths[1], "ident": ident, "features": {**f, **ax},
                                   "augment": augs, "seconds": sec})
            print("obs", ph["key"], v, (ident.get("product") or {}).get("product_id"), sec, flush=True)
    (out / "pool.json").write_text(json.dumps({"inventory": inv, "physical": phys, "observations": obs,
                                               "variants": variants, "seed": seed, "built": time.strftime("%Y-%m-%dT%H:%M:%S")},
                                              indent=1))


# ------------------------------------------------------------------ trials

def _item(o, run, pos):
    p = (o["ident"] or {}).get("product") or {}
    return {"ref": f"cal:r{run}-{pos}", "kind": "calibration", "card_id": f"r{run}-{pos}", "path": o["front"],
            "back_path": o["back"], "dpi": DPI, "name": (p.get("name") or "").split(" - ")[0] or None,
            "set": p.get("set_name"), "number": p.get("number"), "product_id": p.get("product_id"), "run": run,
            "position": pos, "features": o["features"]}


def trials(out: Path, n: int, seed: int, use_surface: bool):
    from app.services import calscan, fingerprint
    fingerprint._prep.n = fingerprint._rot.n = 600
    pool = json.loads((out / "pool.json").read_text())
    inv, phys, obs = pool["inventory"], pool["physical"], pool["observations"]
    stack = [p for p in phys if p["kind"] != "insert"]
    inserts = [p for p in phys if p["kind"] == "insert"]
    surf_cache = {}
    cohort = [x["back_path"] for x in inv if x.get("back_path")][:8]

    def surface(c, p):
        if not use_surface:
            return {"verdict": "unavailable", "score": None}
        k = (c.get("back_path"), p.get("back_path"))
        if k not in surf_cache:     # the same cohort rule as the application (calscan.reconcile_items)
            surf_cache[k] = fingerprint.compare_with_cohort(k[0], k[1], cohort, DPI, DPI, DPI)
        return surf_cache[k]
    sift = calscan._Sift()
    rng = random.Random(seed)
    agg = Counter()
    per_trial = []
    scen_count = Counter()
    for t in range(n):
        t0 = time.time()
        order1 = stack[:]
        rng.shuffle(order1)
        v1 = {p["key"]: rng.randrange(pool["variants"]) for p in phys}
        v2 = {k: rng.choice([x for x in range(pool["variants"]) if x != v] or [v]) for k, v in v1.items()}
        # repeat scan scenario
        scen = rng.choices(["same order", "reversed stack", "partly reordered"], weights=(60, 15, 25))[0]
        order2 = order1[:] if scen != "reversed stack" else order1[::-1]
        if scen == "partly reordered":
            for _ in range(rng.randint(2, 6)):
                i = rng.randrange(len(order2) - 1)
                order2[i], order2[i + 1] = order2[i + 1], order2[i]
        missing = rng.sample(range(len(order2)), rng.randint(0, 3))
        double_feed = rng.random() < 0.2          # a double feed loses one sheet in run 1 (quarantined)
        lost1 = {rng.randrange(len(order1))} if double_feed else set()
        order2 = [p for i, p in enumerate(order2) if i not in missing]
        for ins in rng.sample(inserts, rng.randint(0, 2)):
            order2.insert(rng.randrange(len(order2) + 1), ins)
        scen_count[scen] += 1
        truth = {}
        run1 = []
        for pos, p in enumerate(order1, 1):
            if pos - 1 in lost1:
                continue
            run1.append(_item(obs[p["key"]][v1[p["key"]]], 1, pos))
            truth[f"r1-{pos}"] = p["key"]
        run2 = []
        for pos, p in enumerate(order2, 1):
            run2.append(_item(obs[p["key"]][v2[p["key"]]], 2, pos))
            truth[f"r2-{pos}"] = p["key"]
        rows = calscan.reconcile_items(inv, {1: run1, 2: run2}, {}, sift=sift, surface=surface)
        seconds = time.time() - t0

        def resolve(pid):
            if pid is None:
                return None
            if pid.startswith("inv:"):
                return pid
            return truth.get(pid[4:]) if pid.startswith("cal:") else None
        seen1 = {truth[k] for k in truth if k.startswith("r1-")}
        m = Counter()
        groups = defaultdict(set)
        for cid, r in rows.items():
            run = r["run"]
            tk = truth[cid]
            known = tk.startswith("inv:") or (run == 2 and tk in seen1)
            got = resolve(r.get("physical_id")) if r["class"] == "existing" else None
            pre = f"run{run}_"
            m[pre + "cards"] += 1
            if known:
                m[pre + "true_existing"] += 1
                if r["class"] == "existing" and got == tk:
                    m[pre + "correct_existing"] += 1
                elif r["class"] == "existing":
                    m[pre + "false_existing"] += 1
                else:
                    m[pre + "missed_existing"] += 1
                    m[pre + f"missed_as_{r['class']}"] += 1
                    if r["class"] == "possible" and resolve((r.get("match") or "").replace("inv:", "inv:")) == tk:
                        m[pre + "missed_but_correct_proposal"] += 1
            else:
                m[pre + "true_unseen"] += 1
                if r["class"] == "unseen":
                    m[pre + "unseen_correct"] += 1
                elif r["class"] == "existing":
                    m[pre + "false_existing"] += 1
                    m[pre + "false_merge_of_unseen"] += 1
                else:
                    m[pre + f"unseen_as_{r['class']}"] += 1
            if r["class"] == "existing" and got != tk:
                tp = next((p.get("product_id") for p in phys if p["key"] == tk), None)
                gp = next((p.get("product_id") for p in phys if p["key"] == got), None)
                if tp and tp == gp:
                    m[pre + "wrong_physical_copy"] += 1
            if r["class"] == "possible":
                m[pre + "ambiguous"] += 1
            groups[tk].add(r["split"])
            if r["split"] == "validation" and tk.startswith("inv:"):
                m["leak_inventory_card_in_validation"] += 1
            if r["split"] == "development" and not tk.startswith("inv:"):
                m["leak_unseen_card_in_development"] += 1
        m["leak_physical_split_across"] = sum(1 for s in groups.values() if {"development", "validation"} <= s)
        m["seconds"] = round(seconds, 2)
        per_trial.append({"trial": t, "scenario": scen, "missing": len(missing), "double_feed": double_feed,
                          "inserted": sum(1 for p in order2 if p["kind"] == "insert"), **m})
        agg.update({k: v for k, v in m.items() if k != "seconds"})
        print(f"trial {t:3d} {scen:17s} {seconds:6.1f}s run1 {m['run1_correct_existing']}/{m['run1_true_existing']} "
              f"false {m['run1_false_existing']} | run2 {m['run2_correct_existing']}/{m['run2_true_existing']} "
              f"false {m['run2_false_existing']} | leaks {m['leak_inventory_card_in_validation'] + m['leak_physical_split_across']}",
              flush=True)
    secs = [p["seconds"] for p in per_trial]
    summary = {"trials": n, "seed": seed, "surface": use_surface, "scenarios": dict(scen_count), "totals": dict(agg),
               "seconds_mean": round(sum(secs) / len(secs), 2), "seconds_max": max(secs),
               "pool_built": pool["built"], "time": time.strftime("%Y-%m-%dT%H:%M:%S")}
    name = f"trials-{'surface' if use_surface else 'nosurface'}-{n}-s{seed}.json"
    (out / name).write_text(json.dumps({"summary": summary, "trials": per_trial}, indent=1))
    print(json.dumps(summary, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", default=str(OUT))
    b.add_argument("--variants", type=int, default=3)
    b.add_argument("--seed", type=int, default=20261231)
    t = sub.add_parser("trials")
    t.add_argument("--out", default=str(OUT))
    t.add_argument("--n", type=int, default=100)
    t.add_argument("--seed", type=int, default=1)
    t.add_argument("--no-surface", action="store_true")
    a = ap.parse_args()
    if a.cmd == "build":
        build(Path(a.out).expanduser(), a.variants, a.seed)
    else:
        trials(Path(a.out).expanduser(), a.n, a.seed, not a.no_surface)


if __name__ == "__main__":
    main()
